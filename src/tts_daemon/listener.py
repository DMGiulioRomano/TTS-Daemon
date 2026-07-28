"""``tts-daemon listen``: hear a remote daemon on your own machine.

Playback happens where the daemon runs, which is exactly backwards for the
self-hosted case: the daemon lives on a headless box and you sit in front of a
laptop. The alternatives were both bad — run a second daemon locally and lose
the shared queue, or call ``/v1/synthesize`` and pipe bytes into a player by
hand.

A listener closes that gap with pieces the server already has: it follows the
gateway's **event stream** (SSE — no extra dependency in a client that may be
installed without the server extras), fetches each utterance's audio from
``/v1/synthesize`` as it becomes current, and plays it through the same
``players/`` adapters the server uses, so format routing, interruption and the
"no playback command found" hint all come for free.

**Topology.** The documented setup is a server with ``playback.backend: null``
whose listeners are the only output; there, ``speaking`` means "handed to
listeners". A server that also plays locally works too — a listener is then a
best-effort echo, slightly behind, which falls out of the same code. Listeners
are *subscribers*, not consumers: several may run at once and each hears
everything. Nothing about them is stored server-side, which is what allows
that.

**Interruption crosses the wire** because ``queue.cleared`` is published on
every ``stop``/``interrupt`` even when the server's own queue was empty (the
headless case), so the listener stops the clip it is playing right then rather
than after it drains.
"""

from __future__ import annotations

import json
import logging
import queue as queue_module
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterable, Iterator
from typing import Any

from tts_daemon.client import GatewayClient, GatewayClientError
from tts_daemon.core.interfaces import AudioPlayer
from tts_daemon.core.models import AudioClip, AudioFormat

logger = logging.getLogger(__name__)

#: An event as it comes off the stream: ``(type, data)``.
StreamEvent = tuple[str, dict[str, Any]]

#: Reconnect backoff: quick first retry (a server restart is brief), doubling
#: up to a ceiling so a long outage is not a busy loop.
INITIAL_RECONNECT_DELAY = 1.0
MAX_RECONNECT_DELAY = 30.0

#: The stream is idle between utterances; the server's SSE heartbeat (~15s) is
#: what proves the connection is alive, so the read timeout must clear it.
STREAM_TIMEOUT = 60.0

#: Events that mean "stop playing right now".
_CANCEL_EVENTS = frozenset({"queue.cleared"})


class RemoteListener:
    """Plays a remote gateway's utterances on this machine.

    The event stream is read on the calling thread and playback runs on a
    worker, so a clip that is playing never delays reacting to an interrupt.
    """

    def __init__(
        self,
        *,
        open_stream: Callable[[], Iterable[StreamEvent]],
        fetch_audio: Callable[[dict[str, Any]], AudioClip],
        player: AudioPlayer,
        announce: Callable[[str], None] = lambda line: None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._open_stream = open_stream
        self._fetch_audio = fetch_audio
        self._player = player
        self._announce = announce
        self._sleep = sleep

        self._work: queue_module.Queue[tuple[int, dict[str, Any]] | None] = queue_module.Queue()
        self._lock = threading.Lock()
        #: Bumped by every cancellation; work queued before the bump is stale.
        self._generation = 0
        self._playing_id: str | None = None
        self._worker = threading.Thread(
            target=self._play_loop, name="tts-daemon-listen", daemon=True
        )
        self._closed = False
        self._worker.start()

    # -------------------------------------------------------------- running

    def run(self, *, max_connections: int | None = None) -> int:
        """Follow the stream, reconnecting until interrupted.

        ``max_connections`` bounds the number of connection attempts (tests
        use it; ``None`` means "until Ctrl-C").
        """
        delay = INITIAL_RECONNECT_DELAY
        attempts = 0
        announced_outage = False
        try:
            while max_connections is None or attempts < max_connections:
                attempts += 1
                try:
                    connected = self._consume()
                except Exception as exc:  # network, protocol, a dead server
                    logger.debug("Listener stream ended: %s", exc)
                    connected = False
                    if not announced_outage:
                        # Say it once, not once per retry: a server restart
                        # should not scroll the terminal.
                        self._announce(f"disconnected ({exc}); reconnecting…")
                        announced_outage = True
                else:
                    announced_outage = False
                if connected:
                    delay = INITIAL_RECONNECT_DELAY  # a working connection resets the backoff
                    announced_outage = False
                if max_connections is not None and attempts >= max_connections:
                    break
                self._sleep(delay)
                delay = min(delay * 2, MAX_RECONNECT_DELAY)
            return 0
        except KeyboardInterrupt:
            return 130
        finally:
            self.close()

    def _consume(self) -> bool:
        """Read one connection's worth of events. Returns whether it opened."""
        opened = False
        for event_type, data in self._open_stream():
            opened = True
            self.handle(event_type, data)
        return opened

    def handle(self, event_type: str, data: dict[str, Any]) -> None:
        """React to one gateway event."""
        if event_type in _CANCEL_EVENTS:
            self._interrupt()
            return
        if event_type == "utterance.cancelled":
            if data.get("id") == self._current_id():
                self._interrupt()
            return
        if event_type == "utterance.speaking":
            # `speaking` is the right trigger: it is ordered, and an utterance
            # cancelled while still queued never reaches it, so a listener does
            # not fetch audio nobody will hear.
            with self._lock:
                generation = self._generation
            self._work.put((generation, data))

    # ------------------------------------------------------------- playback

    def _play_loop(self) -> None:
        while True:
            item = self._work.get()
            if item is None:
                return
            generation, snapshot = item
            if self._is_stale(generation):
                continue
            try:
                clip = self._fetch_audio(snapshot)
            except Exception as exc:
                # One utterance we could not fetch must not end the session:
                # the next one may well work (a transient 502, a provider that
                # has since recovered).
                logger.warning(
                    "Could not fetch audio for utterance %s: %s", snapshot.get("id"), exc
                )
                self._announce(f"skipped [{snapshot.get('id')}]: {exc}")
                continue
            if self._is_stale(generation):
                continue
            self._announce(f"▶ [{snapshot.get('id')}] {_ellipsis(snapshot.get('text', ''))}")
            with self._lock:
                self._playing_id = snapshot.get("id")
            try:
                self._player.play(clip)
            except Exception as exc:
                logger.warning("Local playback failed: %s", exc)
                self._announce(f"playback failed: {exc}")
            finally:
                with self._lock:
                    self._playing_id = None

    def _interrupt(self) -> None:
        """Drop everything pending and stop the clip playing right now."""
        with self._lock:
            self._generation += 1
        _drain(self._work)
        self._player.stop()

    def _is_stale(self, generation: int) -> bool:
        with self._lock:
            return generation != self._generation

    def _current_id(self) -> str | None:
        with self._lock:
            return self._playing_id

    def close(self) -> None:
        """Stop playback and the worker thread. Idempotent."""
        with self._lock:
            if self._closed:
                return
            self._closed = True
        _drain(self._work)
        self._work.put(None)
        self._player.stop()
        self._worker.join(timeout=5.0)
        self._player.close()


def _drain(work: queue_module.Queue[Any]) -> None:
    while True:
        try:
            work.get_nowait()
        except queue_module.Empty:
            return


def _ellipsis(text: str, limit: int = 60) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


# ------------------------------------------------------------- the real wiring


def stream_events(
    base_url: str,
    *,
    token: str | None = None,
    types: Iterable[str] | None = None,
    timeout: float = STREAM_TIMEOUT,
) -> Iterator[StreamEvent]:
    """Yield ``(type, data)`` from a gateway's ``GET /v1/events`` SSE stream.

    Standard library only, like the rest of the client: a listener may be
    installed without the server extras.
    """
    url = base_url.rstrip("/") + "/v1/events"
    if types:
        url += "?" + urllib.parse.urlencode({"types": ",".join(types)})
    headers = {"Accept": "text/event-stream"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, headers=headers, method="GET")
    with urllib.request.urlopen(request, timeout=timeout) as response:
        yield from parse_sse(_decoded_lines(response))


def _decoded_lines(response: Any) -> Iterator[str]:
    for raw in response:
        yield raw.decode("utf-8", "replace").rstrip("\n").rstrip("\r")


def parse_sse(lines: Iterable[str]) -> Iterator[StreamEvent]:
    """Turn SSE lines into ``(type, data)`` pairs.

    Comments (the ``: ping`` heartbeat) and frames with unparseable data are
    skipped; a stream must not die because one frame was odd.
    """
    event_type = "message"
    payload: list[str] = []
    for line in lines:
        if not line:  # blank line: dispatch the frame
            if payload:
                raw = "\n".join(payload)
                try:
                    data = json.loads(raw)
                except json.JSONDecodeError:
                    logger.debug("Ignoring unparseable SSE payload: %r", raw[:200])
                else:
                    if isinstance(data, dict):
                        yield event_type, data.get("data", data)
            event_type = "message"
            payload = []
            continue
        if line.startswith(":"):
            continue  # comment / heartbeat
        field, _, value = line.partition(":")
        value = value[1:] if value.startswith(" ") else value
        if field == "event":
            event_type = value
        elif field == "data":
            payload.append(value)


def audio_fetcher(client: GatewayClient) -> Callable[[dict[str, Any]], AudioClip]:
    """A callable that turns an utterance snapshot into a local clip.

    The snapshot carries everything ``/v1/synthesize`` needs, and the server's
    synthesis cache makes the second rendering of the same text cheap.
    """

    def fetch(snapshot: dict[str, Any]) -> AudioClip:
        data, media_type = client.synthesize_audio(
            snapshot["text"],
            provider=snapshot.get("provider"),
            voice=snapshot.get("voice"),
            speed=snapshot.get("speed"),
        )
        return AudioClip(data=data, format=AudioFormat.from_media_type(media_type))

    return fetch


def build_listener(
    base_url: str,
    *,
    token: str | None = None,
    player: AudioPlayer,
    announce: Callable[[str], None] = lambda line: None,
) -> RemoteListener:
    """Wire a listener against a real gateway."""
    client = GatewayClient(base_url, token=token)
    return RemoteListener(
        open_stream=lambda: stream_events(base_url, token=token),
        fetch_audio=audio_fetcher(client),
        player=player,
        announce=announce,
    )


def check_reachable(base_url: str, *, token: str | None = None) -> str:
    """Confirm the gateway answers before we start listening to nothing.

    Returns its version. Raises :class:`GatewayClientError` with the usual
    actionable message when it does not.
    """
    health = GatewayClient(base_url, token=token, timeout=10.0).health()
    version = health.get("version", "?")
    if not isinstance(version, str):  # pragma: no cover - defensive
        raise GatewayClientError(f"{base_url} does not look like a tts-daemon gateway")
    return version
