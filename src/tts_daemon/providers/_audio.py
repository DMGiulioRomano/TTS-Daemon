"""Small audio helpers shared by providers that emit raw float samples.

Kept dependency-free (standard-library ``wave`` only): a provider that already
holds decoded samples in memory — the tone beeper, or a neural engine like
kokoro that returns numpy floats — packs them into a playable clip without the
gateway growing an audio dependency.
"""

from __future__ import annotations

import io
import struct
import wave
from collections.abc import Iterable

_INT16_MAX = 32767

#: Size fields of a WAV whose length is not known yet. A stream cannot say how
#: many bytes are coming, so the header claims "as much as possible" and
#: players read until the pipe closes — the conventional trick, and what makes
#: raw PCM from an engine playable through an ordinary WAV player.
_UNKNOWN_SIZE = 0xFFFFFFFF

_RIFF_SIZE_OFFSET = 4  # bytes 4:8   — total file size minus 8
_DATA_SIZE_OFFSET = 40  # bytes 40:44 — sample data size
_HEADER_BYTES = 44


def floats_to_wav(samples: Iterable[float], sample_rate: int) -> bytes:
    """Pack mono float samples in ``[-1, 1]`` into a 16-bit PCM WAV file.

    ``samples`` may be any iterable of numbers (a Python list, or a numpy
    array via ``.tolist()``); values are clamped before conversion so a hot
    engine that overshoots slightly cannot produce clipping artefacts that
    wrap around. ``sample_rate`` is written into the WAV header verbatim.
    """
    if sample_rate <= 0:
        raise ValueError(f"sample_rate must be positive, got {sample_rate}")
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        frames = bytearray()
        for sample in samples:
            clamped = max(-1.0, min(1.0, float(sample)))
            frames += struct.pack("<h", int(clamped * _INT16_MAX))
        wav.writeframes(bytes(frames))
    return buffer.getvalue()


def streaming_wav_header(sample_rate: int, *, channels: int = 1, sample_width: int = 2) -> bytes:
    """A 44-byte WAV header for PCM of unknown length.

    Prepending this to raw PCM turns an engine's live sample output into
    something any WAV-capable player can start playing immediately, which is
    the whole point of streaming: no container to finalize, no length to know
    in advance.
    """
    if sample_rate <= 0:
        raise ValueError(f"sample_rate must be positive, got {sample_rate}")
    byte_rate = sample_rate * channels * sample_width
    return b"".join(
        (
            b"RIFF",
            struct.pack("<I", _UNKNOWN_SIZE),
            b"WAVEfmt ",
            struct.pack("<IHH", 16, 1, channels),  # PCM, channel count
            struct.pack("<II", sample_rate, byte_rate),
            struct.pack("<HH", channels * sample_width, sample_width * 8),
            b"data",
            struct.pack("<I", _UNKNOWN_SIZE),
        )
    )


def finalize_wav(data: bytes) -> bytes:
    """Rewrite a streaming WAV's placeholder sizes with the real ones.

    A stream that ran to completion can be stored (in the synthesis cache, or
    a file) as an ordinary WAV; players are forgiving about the placeholder,
    but a clip on disk should not carry a lie about its own length.
    """
    if len(data) < _HEADER_BYTES or not data.startswith(b"RIFF"):
        return data
    patched = bytearray(data)
    patched[_RIFF_SIZE_OFFSET : _RIFF_SIZE_OFFSET + 4] = struct.pack("<I", len(data) - 8)
    patched[_DATA_SIZE_OFFSET : _DATA_SIZE_OFFSET + 4] = struct.pack(
        "<I", len(data) - _HEADER_BYTES
    )
    return bytes(patched)
