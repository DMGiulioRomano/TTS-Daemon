"""Ports of the gateway: the interfaces that adapters implement.

To add a new TTS engine you implement :class:`TTSProvider` and register it
(see ``tts_daemon.providers.registry``); to add a new audio output you
implement :class:`AudioPlayer`. Nothing else in the gateway needs to change.

Both interfaces are deliberately synchronous. Providers are typically
subprocess or HTTP calls and players block for the duration of a clip; the
gateway runs them on worker threads so the API event loop is never blocked.
A synchronous contract keeps third-party implementations trivial to write
and test.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import ClassVar

from tts_daemon.core.models import (
    AudioClip,
    AudioFormat,
    AudioStream,
    Availability,
    SynthesisRequest,
    Voice,
)


class TTSProvider(ABC):
    """A text-to-speech engine.

    Implementations must be safe to call from a single worker thread at a
    time (the gateway never calls ``synthesize`` concurrently on the same
    instance). Constructors receive a plain ``dict`` of provider settings
    taken from the ``providers.<name>`` section of the configuration, so a
    provider is fully described by its class plus its settings mapping.
    """

    #: Registry key and API identifier for this provider ("piper", "tone"...).
    name: ClassVar[str] = ""

    #: Container format of the clips this provider returns. Declared as class
    #: data so a caller can negotiate a format *before* paying for a synthesis
    #: — the OpenAI-compatible endpoint does exactly that with its
    #: ``response_format`` field. It must match the format of the clips
    #: :meth:`synthesize` actually returns.
    output_format: ClassVar[AudioFormat] = AudioFormat.WAV

    def __init__(self, settings: dict | None = None) -> None:
        self.settings = dict(settings or {})

    @abstractmethod
    def synthesize(self, request: SynthesisRequest) -> AudioClip:
        """Convert ``request.text`` into audio.

        Raise :class:`~tts_daemon.core.errors.SynthesisError` on failure;
        any other exception is treated as a bug in the provider.
        """

    @abstractmethod
    def voices(self) -> list[Voice]:
        """Voices currently usable with this provider (may be empty)."""

    def availability(self) -> Availability:
        """Report whether the provider can synthesize right now.

        Called before selecting a provider (e.g. for ``auto`` resolution) and
        surfaced verbatim through the ``/v1/providers`` endpoint, so the
        ``reason`` should tell a human how to fix the problem ("piper binary
        not found on PATH", "no .onnx model in ~/.local/share/...").
        """
        return Availability.ok()

    def synthesis_fingerprint(self, request: SynthesisRequest) -> str:
        """A token folded into the synthesis-cache key for this request.

        Return anything that changes the audio but is *not* part of the
        request itself — a voice-model file's mtime, an engine version — so
        that a swapped model or upgraded engine invalidates cached clips
        automatically. The default (the provider name) is enough for engines
        whose output depends only on the request. Must never raise; return a
        best-effort value on error.
        """
        return self.name

    def close(self) -> None:  # noqa: B027 - optional hook, a no-op default is the contract
        """Release resources (subprocesses, HTTP sessions). Idempotent."""


class StreamingTTSProvider(ABC):
    """**Optional** capability: emit audio while it is still being generated.

    Sentence pipelining already cuts time-to-first-sound to about one sentence
    of synthesis, but the floor under it is a provider that only returns
    *complete clips*: a single long sentence still waits for all of itself.
    Engines that can do better (Piper writing raw PCM to stdout, a cloud
    streaming endpoint) declare it by also inheriting this class.

    It is deliberately a **separate** interface. The three-method
    :class:`TTSProvider` contract does not become four: a provider that does
    not implement this is unaffected, keeps returning whole clips, and needs
    no change. Use :func:`supports_streaming` to ask.
    """

    @abstractmethod
    def synthesize_stream(self, request: SynthesisRequest) -> AudioStream:
        """Start synthesizing and return the audio as it is produced.

        Returning must be cheap — the point is that the caller receives the
        stream *before* synthesis has finished. Raise
        :class:`~tts_daemon.core.errors.SynthesisError` from the call for a
        failure to start, or from iteration for one that happens mid-stream.
        """


def supports_streaming(provider: TTSProvider) -> bool:
    """Whether ``provider`` implements the optional streaming capability."""
    return isinstance(provider, StreamingTTSProvider)


class AudioPlayer(ABC):
    """An audio output backend.

    ``play`` blocks until the clip has finished or :meth:`stop` was called
    from another thread. This blocking contract is what gives the gateway
    ordered, interruptible playback with no further coordination.
    """

    @abstractmethod
    def play(self, clip: AudioClip) -> bool:
        """Play ``clip`` to completion.

        Returns ``True`` if the clip played fully, ``False`` if it was
        interrupted by :meth:`stop`. Raises
        :class:`~tts_daemon.core.errors.PlaybackError` when playback cannot
        run at all (no output command, unsupported format...).
        """

    def play_stream(self, stream: AudioStream) -> bool:
        """Play audio as it arrives, with the same contract as :meth:`play`.

        The default implementation drains the stream and plays the assembled
        clip, so **every** player supports streaming providers correctly — it
        simply gains nothing. A player that can consume a pipe (see
        ``players/command.py``) overrides this to start on the first chunk.
        """
        return self.play(stream.collect())

    @abstractmethod
    def stop(self) -> None:
        """Interrupt the clip currently playing, if any. Thread-safe."""

    def availability(self) -> Availability:
        """Whether the player can produce sound on this machine."""
        return Availability.ok()

    def close(self) -> None:  # noqa: B027 - optional hook, a no-op default is the contract
        """Release resources. Idempotent."""
