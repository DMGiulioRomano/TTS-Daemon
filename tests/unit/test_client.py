"""GatewayClient plumbing: the bearer token header, and the response's type."""

from __future__ import annotations

import email.message
import io
import json
from typing import Any

import pytest

from tts_daemon.client import GatewayClient


class _FakeResponse(io.BytesIO):
    """Minimal context-manager stand-in for urlopen's return value."""

    def __init__(self, payload: bytes, content_type: str = "application/json") -> None:
        super().__init__(payload)
        # urllib exposes headers as an email.message.Message; mirror that so
        # header lookups behave the same (case-insensitive, .get with default).
        self.headers = email.message.Message()
        self.headers["Content-Type"] = content_type

    def __enter__(self) -> _FakeResponse:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


def _capture(
    monkeypatch: pytest.MonkeyPatch,
    payload: bytes | None = None,
    content_type: str = "application/json",
) -> list[Any]:
    """Patch urlopen to record the Request and return a canned response."""
    captured: list[Any] = []

    def fake_urlopen(request: Any, timeout: float | None = None) -> _FakeResponse:
        captured.append(request)
        return _FakeResponse(
            json.dumps({}).encode("utf-8") if payload is None else payload, content_type
        )

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    return captured


def test_no_token_sends_no_authorization_header(monkeypatch: pytest.MonkeyPatch) -> None:
    captured = _capture(monkeypatch)
    GatewayClient("http://gateway.test").status()
    assert not captured[0].has_header("Authorization")


def test_token_is_sent_as_bearer_header(monkeypatch: pytest.MonkeyPatch) -> None:
    captured = _capture(monkeypatch)
    GatewayClient("http://gateway.test", token="abc123").status()
    # urllib capitalizes header keys internally ("Authorization").
    assert captured[0].get_header("Authorization") == "Bearer abc123"


def test_empty_token_is_treated_as_none(monkeypatch: pytest.MonkeyPatch) -> None:
    captured = _capture(monkeypatch)
    GatewayClient("http://gateway.test", token="").status()
    assert not captured[0].has_header("Authorization")


def test_synthesize_audio_returns_the_content_type(monkeypatch: pytest.MonkeyPatch) -> None:
    """`listen` has to *play* these bytes, so it needs to know the format."""
    _capture(monkeypatch, payload=b"ID3fake", content_type="audio/mpeg")
    audio, content_type = GatewayClient("http://gateway.test").synthesize_audio("hi")
    assert audio == b"ID3fake"
    assert content_type == "audio/mpeg"


def test_synthesize_still_returns_bare_bytes(monkeypatch: pytest.MonkeyPatch) -> None:
    _capture(monkeypatch, payload=b"RIFFfake", content_type="audio/wav")
    assert GatewayClient("http://gateway.test").synthesize("hi") == b"RIFFfake"
