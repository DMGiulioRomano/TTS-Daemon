"""``tts-daemon listen``: a fake event source and a fake player, no sockets.

The listener is driven directly here — ordering, interruption across the wire,
reconnect with backoff — because the parts it integrates (SSE, `/v1/synthesize`,
`players/`) each have their own tests already.
"""

from __future__ import annotations

import threading
import time
from typing import Any

import pytest

from tests.conftest import make_clip
from tts_daemon.core.interfaces import AudioPlayer
from tts_daemon.core.models import AudioClip, AudioFormat
from tts_daemon.listener import RemoteListener, parse_sse


class RecordingPlayer(AudioPlayer):
    """Plays instantly, records everything, and can be held open on demand."""

    def __init__(self) -> None:
        self.played: list[AudioClip] = []
        self.stops = 0
        self.closed = False
        self.hold = threading.Event()  # set -> play() blocks until stop()
        self._released = threading.Event()

    def play(self, clip: AudioClip) -> bool:
        self.played.append(clip)
        if self.hold.is_set():
            if not self._released.wait(timeout=5.0):
                raise AssertionError("play() was never released by the test")
            self._released.clear()
            return False
        return True

    def stop(self) -> None:
        self.stops += 1
        self._released.set()

    def close(self) -> None:
        self.closed = True


def _snapshot(utterance_id: str, text: str = "hello") -> dict[str, Any]:
    return {
        "id": utterance_id,
        "text": text,
        "provider": "tone",
        "voice": None,
        "speed": 1.0,
        "state": "speaking",
    }


def _wait_for(predicate, timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.005)
    raise AssertionError("condition was never met")


@pytest.fixture()
def player() -> RecordingPlayer:
    return RecordingPlayer()


def _listener(player: RecordingPlayer, **kwargs: Any) -> RemoteListener:
    return RemoteListener(
        open_stream=kwargs.pop("open_stream", lambda: iter(())),
        fetch_audio=kwargs.pop("fetch_audio", lambda snapshot: make_clip(snapshot["text"])),
        player=player,
        **kwargs,
    )


class TestPlayback:
    def test_speaking_events_are_played_in_order(self, player: RecordingPlayer) -> None:
        listener = _listener(player)
        try:
            listener.handle("utterance.speaking", _snapshot("a", "first"))
            listener.handle("utterance.speaking", _snapshot("b", "second"))
            _wait_for(lambda: len(player.played) == 2)
        finally:
            listener.close()
        assert [clip.format for clip in player.played] == [AudioFormat.WAV, AudioFormat.WAV]

    def test_queued_and_finished_events_are_ignored(self, player: RecordingPlayer) -> None:
        """Only `speaking` triggers a fetch: it is ordered, and it never fires
        for an utterance cancelled while still queued."""
        listener = _listener(player)
        try:
            listener.handle("utterance.queued", _snapshot("a"))
            listener.handle("utterance.synthesizing", _snapshot("a"))
            listener.handle("utterance.finished", _snapshot("a"))
            time.sleep(0.05)
            assert player.played == []
        finally:
            listener.close()

    def test_a_failed_fetch_skips_that_utterance_and_keeps_listening(
        self, player: RecordingPlayer
    ) -> None:
        attempts: list[str] = []

        def fetch(snapshot: dict[str, Any]) -> AudioClip:
            attempts.append(snapshot["id"])
            if snapshot["id"] == "bad":
                raise RuntimeError("502 from the gateway")
            return make_clip(snapshot["text"])

        listener = _listener(player, fetch_audio=fetch)
        try:
            listener.handle("utterance.speaking", _snapshot("bad"))
            listener.handle("utterance.speaking", _snapshot("good"))
            _wait_for(lambda: len(player.played) == 1)
        finally:
            listener.close()
        assert attempts == ["bad", "good"]


class TestInterruption:
    def test_queue_cleared_stops_the_clip_playing_now(self, player: RecordingPlayer) -> None:
        player.hold.set()
        listener = _listener(player)
        try:
            listener.handle("utterance.speaking", _snapshot("a"))
            _wait_for(lambda: len(player.played) == 1)  # now blocked inside play()
            listener.handle("queue.cleared", {"cancelled": 0})
            _wait_for(lambda: player.stops >= 1)
        finally:
            player.hold.clear()
            listener.close()

    def test_queue_cleared_drops_everything_still_pending(self, player: RecordingPlayer) -> None:
        player.hold.set()
        listener = _listener(player)
        try:
            listener.handle("utterance.speaking", _snapshot("a"))
            _wait_for(lambda: len(player.played) == 1)
            listener.handle("utterance.speaking", _snapshot("b"))
            listener.handle("utterance.speaking", _snapshot("c"))
            listener.handle("queue.cleared", {"cancelled": 2})
            player.hold.clear()
            time.sleep(0.1)
            # b and c were queued before the interrupt: they must not be heard.
            assert len(player.played) == 1
        finally:
            listener.close()

    def test_work_queued_after_an_interrupt_still_plays(self, player: RecordingPlayer) -> None:
        listener = _listener(player)
        try:
            listener.handle("queue.cleared", {"cancelled": 1})
            listener.handle("utterance.speaking", _snapshot("after", "the new text"))
            _wait_for(lambda: len(player.played) == 1)
        finally:
            listener.close()

    def test_cancelling_the_current_utterance_stops_playback(self, player: RecordingPlayer) -> None:
        player.hold.set()
        listener = _listener(player)
        try:
            listener.handle("utterance.speaking", _snapshot("a"))
            _wait_for(lambda: len(player.played) == 1)
            listener.handle("utterance.cancelled", _snapshot("a"))
            _wait_for(lambda: player.stops >= 1)
        finally:
            player.hold.clear()
            listener.close()

    def test_cancelling_another_utterance_does_not_stop_this_one(
        self, player: RecordingPlayer
    ) -> None:
        player.hold.set()
        listener = _listener(player)
        try:
            listener.handle("utterance.speaking", _snapshot("a"))
            _wait_for(lambda: len(player.played) == 1)
            listener.handle("utterance.cancelled", _snapshot("somebody-else"))
            time.sleep(0.05)
            assert player.stops == 0
        finally:
            player.hold.clear()
            listener.close()


class TestReconnect:
    def test_reconnects_after_the_stream_drops(self, player: RecordingPlayer) -> None:
        connections = 0
        slept: list[float] = []

        def open_stream():
            nonlocal connections
            connections += 1
            yield "utterance.speaking", _snapshot(f"u{connections}")
            # Let the clip finish before dropping the connection, so the test
            # is about reconnecting rather than about shutdown timing.
            _wait_for(lambda: len(player.played) == connections)
            raise ConnectionResetError("server went away")

        listener = _listener(player, open_stream=open_stream, sleep=slept.append)
        assert listener.run(max_connections=3) == 0
        assert connections == 3
        assert len(player.played) == 3  # every reconnect kept working

    def test_backoff_doubles_while_the_server_stays_down(self, player: RecordingPlayer) -> None:
        slept: list[float] = []

        def dead_stream():
            raise ConnectionRefusedError("nothing listening")
            yield  # pragma: no cover - generator marker

        listener = _listener(player, open_stream=dead_stream, sleep=slept.append)
        listener.run(max_connections=4)
        listener.close()
        assert slept == [1.0, 2.0, 4.0]  # doubling, no busy loop

    def test_the_outage_is_announced_once_not_once_per_retry(self, player: RecordingPlayer) -> None:
        lines: list[str] = []

        def dead_stream():
            raise ConnectionRefusedError("nothing listening")
            yield  # pragma: no cover - generator marker

        listener = _listener(
            player, open_stream=dead_stream, sleep=lambda _: None, announce=lines.append
        )
        listener.run(max_connections=5)
        listener.close()
        assert sum("disconnected" in line for line in lines) == 1

    def test_a_working_connection_resets_the_backoff(self, player: RecordingPlayer) -> None:
        slept: list[float] = []
        attempts = 0

        def flaky():
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise ConnectionRefusedError("down")
            yield "utterance.speaking", _snapshot("a")

        listener = _listener(player, open_stream=flaky, sleep=slept.append)
        listener.run(max_connections=3)
        listener.close()
        assert slept == [1.0, 1.0]  # second attempt worked, so the delay reset


class TestShutdown:
    def test_close_stops_the_player_and_leaves_no_thread_behind(
        self, player: RecordingPlayer
    ) -> None:
        listener = _listener(player)
        listener.close()
        assert player.closed
        assert not listener._worker.is_alive()

    def test_close_is_idempotent(self, player: RecordingPlayer) -> None:
        listener = _listener(player)
        listener.close()
        listener.close()

    def test_ctrl_c_exits_130_and_cleans_up(self, player: RecordingPlayer) -> None:
        def interrupted():
            raise KeyboardInterrupt
            yield  # pragma: no cover - generator marker

        listener = _listener(player, open_stream=interrupted, sleep=lambda _: None)
        assert listener.run(max_connections=1) == 130
        assert player.closed


class TestSseParsing:
    def test_parses_event_and_data(self) -> None:
        lines = [
            ": connected",
            "",
            "event: utterance.speaking",
            'data: {"type":"utterance.speaking","data":{"id":"abc"},"timestamp":1.0}',
            "",
        ]
        assert list(parse_sse(lines)) == [("utterance.speaking", {"id": "abc"})]

    def test_heartbeat_comments_are_skipped(self) -> None:
        assert list(parse_sse([": ping", "", ": ping", ""])) == []

    def test_an_unparseable_frame_does_not_end_the_stream(self) -> None:
        lines = [
            "event: broken",
            "data: {not json",
            "",
            "event: utterance.speaking",
            'data: {"data":{"id":"ok"}}',
            "",
        ]
        assert list(parse_sse(lines)) == [("utterance.speaking", {"id": "ok"})]

    def test_multiline_data_is_joined(self) -> None:
        lines = ["event: e", 'data: {"data":', 'data: {"id":"x"}}', ""]
        assert list(parse_sse(lines)) == [("e", {"id": "x"})]
