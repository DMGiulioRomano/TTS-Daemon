"""OpenAI-compatible endpoint: POST /v1/audio/speech."""

from __future__ import annotations

from typing import ClassVar

import pytest
from fastapi.testclient import TestClient

from tests.conftest import make_clip, make_config
from tts_daemon.api.app import create_app
from tts_daemon.api.openai_compat import format_mismatch, resolve_model, resolve_voice
from tts_daemon.core.interfaces import TTSProvider
from tts_daemon.core.models import AudioClip, AudioFormat, SynthesisRequest, Voice
from tts_daemon.core.service import SpeechService


class Mp3Provider(TTSProvider):
    """A stand-in for the cloud engines: declares and returns MP3."""

    name = "fake-mp3"
    output_format = AudioFormat.MP3

    def synthesize(self, request: SynthesisRequest) -> AudioClip:
        return AudioClip(data=b"ID3fake-mp3-bytes", format=AudioFormat.MP3)

    def voices(self) -> list[Voice]:
        return []


class LyingProvider(TTSProvider):
    """Declares MP3 but returns WAV — a provider bug the endpoint must catch."""

    name = "fake-liar"
    output_format = AudioFormat.MP3

    def synthesize(self, request: SynthesisRequest) -> AudioClip:
        return make_clip("liar")

    def voices(self) -> list[Voice]:
        return []


@pytest.fixture()
def client() -> TestClient:
    app = create_app(make_config(openai_compat={"voice_aliases": {"alloy": "high"}}))
    app.state.service.registry.register(Mp3Provider)
    app.state.service.registry.register(LyingProvider)
    with TestClient(app) as test_client:
        yield test_client


def _wav_ok(response) -> None:
    assert response.status_code == 200
    assert response.headers["content-type"] == "audio/wav"
    assert response.content[:4] == b"RIFF"


class TestAudioSpeechEndpoint:
    def test_basic_synthesis_returns_wav_bytes(self, client: TestClient) -> None:
        response = client.post(
            "/v1/audio/speech",
            json={"model": "tts-1", "input": "hello openai", "voice": "alloy"},
        )
        _wav_ok(response)

    def test_authorization_header_is_accepted_and_ignored(self, client: TestClient) -> None:
        response = client.post(
            "/v1/audio/speech",
            headers={"Authorization": "Bearer whatever"},
            json={"model": "tts-1", "input": "hi", "voice": "nova"},
        )
        _wav_ok(response)

    def test_explicit_provider_via_model(self, client: TestClient) -> None:
        response = client.post(
            "/v1/audio/speech",
            json={"model": "tone", "input": "beep", "voice": "mid"},
        )
        _wav_ok(response)

    def test_mp3_from_a_wav_provider_is_422_naming_the_alternatives(
        self, client: TestClient
    ) -> None:
        response = client.post(
            "/v1/audio/speech",
            json={
                "model": "tone",
                "input": "hi",
                "voice": "alloy",
                "response_format": "mp3",
            },
        )
        assert response.status_code == 422
        detail = response.json()["detail"]
        assert "'tone' produces 'wav'" in detail
        assert "model='fake-mp3'" in detail  # the way out is named

    def test_mp3_from_an_mp3_provider_is_served_as_mpeg(self, client: TestClient) -> None:
        response = client.post(
            "/v1/audio/speech",
            json={
                "model": "fake-mp3",
                "input": "hi",
                "voice": "alloy",
                "response_format": "mp3",
            },
        )
        assert response.status_code == 200
        assert response.headers["content-type"] == "audio/mpeg"
        assert response.content == b"ID3fake-mp3-bytes"

    def test_mp3_provider_without_response_format_returns_its_native_format(
        self, client: TestClient
    ) -> None:
        response = client.post(
            "/v1/audio/speech",
            json={"model": "fake-mp3", "input": "hi", "voice": "alloy"},
        )
        assert response.status_code == 200
        assert response.headers["content-type"] == "audio/mpeg"

    def test_wav_from_an_mp3_provider_is_422(self, client: TestClient) -> None:
        response = client.post(
            "/v1/audio/speech",
            json={
                "model": "fake-mp3",
                "input": "hi",
                "voice": "alloy",
                "response_format": "wav",
            },
        )
        assert response.status_code == 422
        detail = response.json()["detail"]
        assert "'fake-mp3' produces 'mp3'" in detail
        assert "model='tone'" in detail

    @pytest.mark.parametrize("unsupported", ["opus", "aac", "flac", "pcm"])
    def test_formats_no_provider_emits_are_422(self, client: TestClient, unsupported: str) -> None:
        response = client.post(
            "/v1/audio/speech",
            json={
                "model": "tone",
                "input": "hi",
                "voice": "alloy",
                "response_format": unsupported,
            },
        )
        assert response.status_code == 422
        detail = response.json()["detail"]
        assert f"no registered provider produces {unsupported!r}" in detail
        assert "available formats: mp3, wav" in detail

    def test_provider_that_lies_about_its_format_is_502(self, client: TestClient) -> None:
        response = client.post(
            "/v1/audio/speech",
            json={
                "model": "fake-liar",
                "input": "hi",
                "voice": "alloy",
                "response_format": "mp3",
            },
        )
        assert response.status_code == 502
        assert "bug in the provider" in response.json()["detail"]

    def test_wav_response_format_is_accepted(self, client: TestClient) -> None:
        response = client.post(
            "/v1/audio/speech",
            json={
                "model": "tts-1",
                "input": "hi",
                "voice": "alloy",
                "response_format": "wav",
            },
        )
        _wav_ok(response)

    def test_empty_input_is_422(self, client: TestClient) -> None:
        response = client.post(
            "/v1/audio/speech",
            json={"model": "tts-1", "input": "", "voice": "alloy"},
        )
        assert response.status_code == 422

    def test_out_of_range_speed_is_422(self, client: TestClient) -> None:
        response = client.post(
            "/v1/audio/speech",
            json={"model": "tts-1", "input": "hi", "voice": "alloy", "speed": 9.0},
        )
        assert response.status_code == 422

    def test_unknown_field_is_rejected(self, client: TestClient) -> None:
        response = client.post(
            "/v1/audio/speech",
            json={"model": "tts-1", "input": "hi", "voice": "alloy", "bogus": 1},
        )
        assert response.status_code == 422


class TestMappingHelpers:
    def test_resolve_model_prefers_registered_provider(self) -> None:
        service = _service()
        try:
            assert resolve_model("tone", service) == "tone"
            assert resolve_model("tts-1", service) is None
            assert resolve_model("tts-1-hd", service) is None
            assert resolve_model("nonexistent-model", service) is None
        finally:
            service.close()

    def test_resolve_voice_alias_wins(self) -> None:
        assert resolve_voice("alloy", {"alloy": "high"}) == "high"

    def test_resolve_voice_openai_name_falls_back_to_default(self) -> None:
        assert resolve_voice("nova", {}) is None

    def test_resolve_voice_passes_through_provider_id(self) -> None:
        assert resolve_voice("en_US-lessac-medium", {}) == "en_US-lessac-medium"


class TestFormatNegotiation:
    """`format_mismatch` is the whole of the response_format policy."""

    _CLASSES: ClassVar[dict[str, type[TTSProvider]]] = {
        "tone": type("_Tone", (Mp3Provider,), {"output_format": AudioFormat.WAV})
    }

    def test_no_requested_format_always_matches(self) -> None:
        assert format_mismatch(None, Mp3Provider(), self._CLASSES) is None

    def test_native_format_matches(self) -> None:
        assert format_mismatch("mp3", Mp3Provider(), self._CLASSES) is None

    def test_mismatch_names_a_provider_that_can(self) -> None:
        detail = format_mismatch("wav", Mp3Provider(), self._CLASSES)
        assert detail is not None
        assert "model='tone'" in detail
        assert "never transcodes" in detail

    def test_mismatch_without_any_candidate_lists_available_formats(self) -> None:
        detail = format_mismatch("opus", Mp3Provider(), self._CLASSES)
        assert detail is not None
        assert "no registered provider produces 'opus'" in detail
        assert "available formats: wav" in detail

    def test_every_builtin_provider_declares_the_format_it_returns(self) -> None:
        """The declaration is a promise the endpoint negotiates on; keep it true."""
        from tts_daemon.providers.edge import EdgeProvider
        from tts_daemon.providers.elevenlabs import ElevenLabsProvider
        from tts_daemon.providers.kokoro import KokoroProvider
        from tts_daemon.providers.openai_tts import OpenAITTSProvider
        from tts_daemon.providers.piper import PiperProvider
        from tts_daemon.providers.tone import ToneProvider

        assert PiperProvider.output_format is AudioFormat.WAV
        assert KokoroProvider.output_format is AudioFormat.WAV
        assert ToneProvider.output_format is AudioFormat.WAV
        assert EdgeProvider.output_format is AudioFormat.MP3
        assert OpenAITTSProvider.output_format is AudioFormat.MP3
        assert ElevenLabsProvider.output_format is AudioFormat.MP3


def _service() -> SpeechService:
    from tts_daemon.core.events import EventBus
    from tts_daemon.players.null import NullPlayer
    from tts_daemon.providers.registry import create_default_registry

    config = make_config()
    return SpeechService(config, create_default_registry(config), NullPlayer(), EventBus())
