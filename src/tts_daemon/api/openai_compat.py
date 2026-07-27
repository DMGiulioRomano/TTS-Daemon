"""OpenAI-compatible speech endpoint: ``POST /v1/audio/speech``.

OpenAI API compatibility is what let Ollama plug into every existing client by
just changing ``base_url``. The TTS equivalent: any app built against OpenAI's
speech endpoint gets free, private, local voices by pointing at this gateway::

    from openai import OpenAI
    client = OpenAI(base_url="http://127.0.0.1:5111/v1", api_key="unused")
    client.audio.speech.create(model="tts-1", input="Hello", voice="alloy")

The route is a thin translation layer over ``SpeechService.synthesize`` — no
core changes. It lives under ``/v1``, so when ``server.auth_token`` is set the
OpenAI client's ``api_key`` must equal that token (it is sent as
``Authorization: Bearer``); when auth is disabled the key is ignored.

``response_format`` selects among the formats providers produce **natively**:
the WAV engines (piper, kokoro, tone) serve ``wav`` and the MP3 ones (edge,
openai, elevenlabs) serve ``mp3``. The gateway never transcodes — that would
make this endpoint quietly depend on an ffmpeg binary that nothing else here
needs — so a combination no provider can satisfy is a 422 that names the
providers which can.
"""

from __future__ import annotations

import logging

import anyio.to_thread
from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse

from tts_daemon.api.schemas import ErrorResponse, OpenAISpeechRequest
from tts_daemon.config import GatewayConfig
from tts_daemon.core.interfaces import TTSProvider
from tts_daemon.core.service import SpeechService

logger = logging.getLogger(__name__)

router = APIRouter()

#: The standard OpenAI voice names. An unaliased one falls back to the
#: provider's default voice; any other string is treated as a provider voice id.
_OPENAI_VOICES = frozenset(
    {"alloy", "ash", "ballad", "coral", "echo", "fable", "onyx", "nova", "sage", "shimmer", "verse"}
)

#: OpenAI "model" names that mean "just use the gateway default provider".
_GENERIC_MODELS = frozenset({"tts-1", "tts-1-hd", "gpt-4o-mini-tts"})


@router.post(
    "/audio/speech",
    summary="OpenAI-compatible speech synthesis (returns audio bytes)",
    tags=["speech"],
    responses={
        200: {
            "content": {"audio/wav": {}, "audio/mpeg": {}},
            "description": "Synthesized audio bytes, in the provider's native format",
        },
        404: {"model": ErrorResponse, "description": "Unknown provider"},
        422: {"model": ErrorResponse, "description": "Invalid request / unsupported format"},
        502: {"model": ErrorResponse, "description": "Synthesis failed"},
        503: {"model": ErrorResponse, "description": "Provider unavailable"},
    },
)
async def audio_speech(body: OpenAISpeechRequest, request: Request) -> Response:
    """Translate an OpenAI ``audio.speech`` request and return audio bytes."""
    service: SpeechService = request.app.state.service
    config: GatewayConfig = request.app.state.config

    name = resolve_model(body.model, service)
    voice = resolve_voice(body.voice, config.openai_compat.voice_aliases)
    # Resolve the provider before synthesizing so an impossible format costs
    # nothing: unknown/unavailable providers raise here exactly as they would
    # inside ``synthesize`` (404 / 503 via the app-level handlers).
    provider = await anyio.to_thread.run_sync(lambda: service.resolve_provider(name))

    mismatch = format_mismatch(body.response_format, provider, service.registry.classes())
    if mismatch is not None:
        return JSONResponse(status_code=422, content={"detail": mismatch})

    clip = await anyio.to_thread.run_sync(
        lambda: service.synthesize(
            body.input,
            provider=provider.name,
            voice=voice,
            speed=body.speed,
        )
    )

    if body.response_format is not None and clip.format.value != body.response_format:
        # Only reachable when a provider's declared ``output_format`` lies
        # about what it returns; serving it would break the client's decoder.
        logger.error(
            "Provider %r declares %s output but produced %s",
            provider.name,
            provider.output_format.value,
            clip.format.value,
        )
        return JSONResponse(
            status_code=502,
            content={
                "detail": f"provider {provider.name!r} declares "
                f"{provider.output_format.value!r} audio but produced "
                f"{clip.format.value!r}; this is a bug in the provider"
            },
        )
    return Response(content=clip.data, media_type=clip.media_type)


def format_mismatch(
    requested: str | None,
    provider: TTSProvider,
    classes: dict[str, type[TTSProvider]],
) -> str | None:
    """Why ``provider`` cannot serve ``requested``, or ``None`` when it can.

    ``response_format`` is a choice among the formats providers emit natively;
    nothing is transcoded. The message therefore always ends with a way
    forward: the format this provider *does* produce, and the providers (if
    any) that produce the requested one.
    """
    if requested is None:
        return None
    native = provider.output_format.value
    if requested == native:
        return None

    alternatives = sorted(
        name for name, cls in classes.items() if cls.output_format.value == requested
    )
    detail = (
        f"provider {provider.name!r} produces {native!r} audio and this endpoint "
        f"never transcodes, so response_format {requested!r} cannot be served by it. "
        f"Use response_format={native!r}"
    )
    if alternatives:
        models = " or ".join(f"model={name!r}" for name in alternatives)
        return f"{detail}, or ask for {requested!r} from a provider that produces it: {models}."
    producible = sorted({cls.output_format.value for cls in classes.values()})
    return (
        f"{detail}; no registered provider produces {requested!r} audio "
        f"(available formats: {', '.join(producible)})."
    )


def resolve_model(model: str, service: SpeechService) -> str | None:
    """Map the OpenAI ``model`` field onto a gateway provider.

    A registered provider name selects it explicitly; the generic OpenAI model
    names (and anything unrecognized) resolve to the gateway default provider.
    """
    if model in service.registry:
        return model
    if model in _GENERIC_MODELS:
        return None
    # Unknown model: be lenient like OpenAI clients expect and use the default.
    return None


def resolve_voice(voice: str, aliases: dict[str, str]) -> str | None:
    """Map the OpenAI ``voice`` field onto a provider voice id.

    A configured alias wins; an unaliased standard OpenAI voice falls back to
    the provider default (``None``); anything else is passed through as a
    provider voice id.
    """
    if voice in aliases:
        return aliases[voice]
    if voice in _OPENAI_VOICES:
        return None
    return voice
