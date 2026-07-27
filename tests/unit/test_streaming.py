"""Streaming synthesis: a fake streaming provider and a controllable player.

Covers the three things that decide whether this feature is safe: the first
chunk really does play before synthesis has finished, an interrupt lands
mid-stream, and a provider that dies after emitting audio fails the utterance
without un-playing what was already heard.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from tests.conftest import make_config
from tts_daemon.core.errors import SynthesisError
from tts_daemon.core.events import EventBus
from tts_daemon.core.interfaces import (
    AudioPlayer,
    StreamingTTSProvider,
    TTSProvider,
    supports_streaming,
)
from tts_daemon.core.models import (
    AudioClip,
    AudioFormat,
    AudioStream,
    SynthesisRequest,
    UtteranceState,
    Voice,
)
from tts_daemon.core.service import SpeechService
from tts_daemon.players.null import NullPlayer
from tts_daemon.providers._audio import finalize_wav, streaming_wav_header
from tts_daemon.providers.registry import ProviderRegistry


class StreamingProvider(TTSProvider, StreamingTTSProvider):
    """Emits chunks on demand; the test decides when each one is released."""

    name = "streamer"

    def __init__(self, settings: dict | None = None) -> None:
        super().__init__(settings)
        self.gate = threading.Semaphore(0)  # released once per chunk
        self.chunk_count = 3
        self.fail_after: int | None = None
        self.opened = threading.Event()
        self.exhausted = threading.Event()
        self.closed_early = threading.Event()
        self.gated = False

    def synthesize(self, request: SynthesisRequest) -> AudioClip:
        raise AssertionError("the streaming path must not call synthesize()")

    def synthesize_stream(self, request: SynthesisRequest) -> AudioStream:
        self.opened.set()
        return AudioStream(chunks=self._chunks(), format=AudioFormat.WAV)

    def _chunks(self) -> Iterator[bytes]:
        # Like the real providers, the WAV header rides with the first audio
        # chunk rather than arriving before any sound exists.
        pending_header: bytes | None = streaming_wav_header(22050)
        try:
            for index in range(self.chunk_count):
                if self.gated and not self.gate.acquire(timeout=5.0):
                    raise AssertionError("chunk was never released by the test")
                if self.fail_after is not None and index >= self.fail_after:
                    raise SynthesisError("the engine died mid-stream")
                chunk = bytes([index]) * 64
                if pending_header is not None:
                    chunk = pending_header + chunk
                    pending_header = None
                yield chunk
            self.exhausted.set()
        except GeneratorExit:
            self.closed_early.set()
            raise

    def voices(self) -> list[Voice]:
        return []


class StreamRecordingPlayer(AudioPlayer):
    """Pulls the stream chunk by chunk, and can be stopped mid-pull."""

    def __init__(self) -> None:
        self.chunks: list[bytes] = []
        self.clips: list[AudioClip] = []
        self.first_chunk = threading.Event()
        self.stopped = threading.Event()
        self.pause_between_chunks = 0.0

    def play(self, clip: AudioClip) -> bool:
        self.clips.append(clip)
        return not self.stopped.is_set()

    def play_stream(self, stream: AudioStream) -> bool:
        for chunk in stream.chunks:
            if self.stopped.is_set():
                return False
            self.chunks.append(chunk)
            self.first_chunk.set()
            if self.pause_between_chunks:
                time.sleep(self.pause_between_chunks)
        return not self.stopped.is_set()

    def stop(self) -> None:
        self.stopped.set()


def _service(player: AudioPlayer, provider: TTSProvider, **overrides: Any) -> SpeechService:
    speech = {"default_provider": provider.name, "streaming": {"enabled": True}}
    speech.update(overrides.pop("speech", {}))
    config = make_config(speech=speech, **overrides)
    registry = ProviderRegistry(config)
    registry.register(type(provider))
    # Use the very instance the test holds, rather than one the registry builds.
    registry._instances[provider.name] = provider
    return SpeechService(config, registry, player, EventBus())


def _wait(event: threading.Event, what: str, timeout: float = 5.0) -> None:
    if not event.wait(timeout):
        raise AssertionError(f"timed out waiting for {what}")


class TestCapability:
    def test_streaming_is_opt_in_per_provider(self) -> None:
        from tts_daemon.providers.tone import ToneProvider

        assert not supports_streaming(ToneProvider({}))
        assert supports_streaming(StreamingProvider())

    def test_piper_declares_the_capability(self) -> None:
        from tts_daemon.providers.piper import PiperProvider

        assert supports_streaming(PiperProvider({}))

    def test_a_plain_player_still_plays_a_stream(self) -> None:
        """The default play_stream buffers, so every player works unchanged."""
        player = NullPlayer()
        stream = AudioStream(chunks=iter([b"RIFF" + b"\x00" * 40, b"abc"]), format=AudioFormat.WAV)
        assert player.play_stream(stream) is True
        assert player.played_count == 1


class TestLifecycle:
    def test_first_chunk_plays_before_synthesis_finishes(self) -> None:
        """The whole point: audio starts while the engine is still working."""
        provider = StreamingProvider()
        provider.gated = True
        player = StreamRecordingPlayer()
        service = _service(player, provider)
        try:
            service.speak("a long sentence")
            provider.gate.release()  # release exactly one chunk
            _wait(player.first_chunk, "the first chunk to play")
            assert not provider.exhausted.is_set()  # synthesis is still going
            provider.gate.release()
            provider.gate.release()
            _wait(provider.exhausted, "the stream to finish")
        finally:
            service.close()

    def test_states_and_events_are_unchanged(self) -> None:
        provider = StreamingProvider()
        player = StreamRecordingPlayer()
        service = _service(player, provider)
        seen: list[str] = []
        service.events.subscribe(lambda event: seen.append(event.type))
        try:
            utterance = service.speak("hello")
            assert utterance.wait(timeout=5.0)
            assert utterance.state is UtteranceState.FINISHED
        finally:
            service.close()
        assert [event for event in seen if event.startswith("utterance.")] == [
            "utterance.queued",
            "utterance.synthesizing",
            "utterance.speaking",
            "utterance.finished",
        ]

    def test_speaking_is_published_when_the_first_chunk_plays(self) -> None:
        provider = StreamingProvider()
        provider.gated = True
        player = StreamRecordingPlayer()
        service = _service(player, provider)
        speaking = threading.Event()
        service.events.subscribe(
            lambda event: speaking.set() if event.type == "utterance.speaking" else None
        )
        try:
            service.speak("hello")
            _wait(provider.opened, "the stream to open")
            assert not speaking.is_set()  # opened, but nothing has played yet
            provider.gate.release()
            _wait(speaking, "the speaking event")
        finally:
            provider.gate.release()
            provider.gate.release()
            service.close()

    def test_a_provider_that_cannot_start_fails_the_utterance(self) -> None:
        class RefusingProvider(StreamingProvider):
            name = "refuser"

            def synthesize_stream(self, request: SynthesisRequest) -> AudioStream:
                raise SynthesisError("no model loaded")

        provider = RefusingProvider()
        player = StreamRecordingPlayer()
        service = _service(player, provider)
        try:
            utterance = service.speak("hello")
            assert utterance.wait(timeout=5.0)
            assert utterance.state is UtteranceState.FAILED
            assert utterance.error == "no model loaded"
        finally:
            service.close()

    def test_failure_after_the_first_chunk_fails_without_unplaying_it(self) -> None:
        provider = StreamingProvider()
        provider.fail_after = 1  # one good chunk, then death
        player = StreamRecordingPlayer()
        service = _service(player, provider)
        try:
            utterance = service.speak("hello")
            assert utterance.wait(timeout=5.0)
            assert utterance.state is UtteranceState.FAILED
            assert "died mid-stream" in (utterance.error or "")
            # The first chunk was played; it stays played.
            assert len(player.chunks) == 1
        finally:
            service.close()


class TestInterruption:
    def test_stop_ends_playback_mid_stream(self) -> None:
        provider = StreamingProvider()
        provider.gated = True
        provider.chunk_count = 50
        player = StreamRecordingPlayer()
        service = _service(player, provider)
        try:
            utterance = service.speak("a very long text")
            provider.gate.release()
            _wait(player.first_chunk, "the first chunk")
            assert service.stop() == 1
            provider.gate.release()  # let the generator notice
            assert utterance.wait(timeout=5.0)
            assert utterance.state is UtteranceState.CANCELLED
            assert len(player.chunks) < 50
        finally:
            service.close()

    def test_the_provider_is_told_the_stream_was_abandoned(self) -> None:
        """An interrupt must not leave an engine synthesizing into the void."""
        provider = StreamingProvider()
        provider.gated = True
        provider.chunk_count = 50
        player = StreamRecordingPlayer()
        service = _service(player, provider)
        try:
            service.speak("a very long text")
            provider.gate.release()
            _wait(player.first_chunk, "the first chunk")
            service.stop()
            provider.gate.release()
            _wait(provider.closed_early, "the generator to be closed")
        finally:
            service.close()


class TestChunkingInteraction:
    def test_streaming_wins_over_sentence_chunking(self) -> None:
        """Both overlap synthesis with playback; running both would be silly."""
        provider = StreamingProvider()
        player = StreamRecordingPlayer()
        long_text = "This is a sentence. " * 40  # well past chunking's min_chars
        service = _service(player, provider, speech={"chunking": {"min_chars": 10}})
        try:
            utterance = service.speak(long_text)
            assert utterance.wait(timeout=5.0)
        finally:
            service.close()
        # One stream, not one clip per sentence.
        assert player.clips == []
        assert provider.exhausted.is_set()

    def test_a_non_streaming_provider_is_unaffected_by_the_setting(self) -> None:
        from tts_daemon.providers.tone import ToneProvider

        player = StreamRecordingPlayer()
        service = _service(player, ToneProvider({}))
        try:
            utterance = service.speak("beep")
            assert utterance.wait(timeout=5.0)
            assert utterance.state is UtteranceState.FINISHED
        finally:
            service.close()
        assert len(player.clips) == 1  # the ordinary buffered path
        assert player.chunks == []


class TestCacheInteraction:
    def test_a_completed_stream_populates_the_cache(self, tmp_path: Path) -> None:
        provider = StreamingProvider()
        player = StreamRecordingPlayer()
        service = _service(
            player, provider, cache={"enabled": True, "dir": str(tmp_path), "max_mb": 8}
        )
        try:
            first = service.speak("cache me")
            assert first.wait(timeout=5.0)
            assert service.status()["cache"]["entries"] == 1

            # The second occurrence is served from the cache: the provider is
            # never opened again, and the audio is identical.
            provider.opened.clear()
            second = service.speak("cache me")
            assert second.wait(timeout=5.0)
            assert not provider.opened.is_set()
        finally:
            service.close()
        assert service.status()["cache"]["hits"] == 1

    def test_an_interrupted_stream_is_not_cached(self, tmp_path: Path) -> None:
        """A truncated clip in the cache would poison every later playback."""
        provider = StreamingProvider()
        provider.gated = True
        provider.chunk_count = 50
        player = StreamRecordingPlayer()
        service = _service(
            player, provider, cache={"enabled": True, "dir": str(tmp_path), "max_mb": 8}
        )
        try:
            utterance = service.speak("interrupt me")
            provider.gate.release()
            _wait(player.first_chunk, "the first chunk")
            service.stop()
            provider.gate.release()
            assert utterance.wait(timeout=5.0)
        finally:
            service.close()
        assert service.status()["cache"]["entries"] == 0

    def test_no_cache_option_bypasses_the_cache(self, tmp_path: Path) -> None:
        provider = StreamingProvider()
        player = StreamRecordingPlayer()
        service = _service(
            player, provider, cache={"enabled": True, "dir": str(tmp_path), "max_mb": 8}
        )
        try:
            utterance = service.speak("do not cache", options={"no_cache": True})
            assert utterance.wait(timeout=5.0)
        finally:
            service.close()
        assert service.status()["cache"]["entries"] == 0


class TestWavHeaders:
    def test_streaming_header_is_a_valid_44_byte_wav_header(self) -> None:
        header = streaming_wav_header(22050)
        assert len(header) == 44
        assert header.startswith(b"RIFF")
        assert header[8:12] == b"WAVE"

    def test_finalize_writes_the_real_sizes(self) -> None:
        import io
        import wave

        data = streaming_wav_header(22050) + b"\x00\x01" * 100
        finalized = finalize_wav(data)
        with wave.open(io.BytesIO(finalized)) as wav:
            assert wav.getframerate() == 22050
            assert wav.getnchannels() == 1
            assert wav.getnframes() == 100

    def test_finalize_leaves_non_wav_data_alone(self) -> None:
        assert finalize_wav(b"ID3 not a wav") == b"ID3 not a wav"

    def test_collect_turns_a_stream_into_a_playable_clip(self) -> None:
        stream = AudioStream(
            chunks=iter([streaming_wav_header(16000), b"\x00\x01" * 10]), format=AudioFormat.WAV
        )
        clip = stream.collect()
        assert clip.format is AudioFormat.WAV
        assert clip.duration_seconds == pytest.approx(10 / 16000)
