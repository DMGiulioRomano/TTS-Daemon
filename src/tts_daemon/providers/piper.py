"""Piper TTS provider.

`Piper <https://github.com/OHF-Voice/piper1-gpl>`_ is a fast, local neural
text-to-speech engine. This provider shells out to the ``piper`` executable,
which keeps the gateway free of heavyweight ML dependencies and works with
both the classic C++ binary and the Python package's CLI.

Settings (``providers.piper`` in the config file):

``binary``
    Executable name or path (default ``piper``).
``models_dir``
    Directory scanned for ``*.onnx`` voice models. Defaults to
    ``$XDG_DATA_HOME/tts-daemon/piper`` (usually
    ``~/.local/share/tts-daemon/piper``).
``default_voice``
    Voice used when a request names none: a model file stem
    (``en_US-lessac-medium``) or a path to an ``.onnx`` file. Defaults to the
    first model in ``models_dir`` (alphabetically).
``speed_flag``
    CLI flag used to pass the length scale. The classic binary spells it
    ``--length_scale`` (default); the Python CLI accepts ``--length-scale``.
``raw_flag``
    CLI flag that makes piper write raw PCM to stdout, used by streaming
    synthesis (default ``--output_raw``; the Python CLI spells it
    ``--output-raw``).
``timeout_seconds``
    Maximum wall time for one synthesis (default 120).
``extra_args``
    List of arguments appended verbatim to every invocation.

Per-request ``options`` understood by this provider:

``speaker``
    Speaker id for multi-speaker models (integer).
"""

from __future__ import annotations

import contextlib
import logging
import os
import shutil
import subprocess
import tempfile
import threading
from collections.abc import Iterator
from json import JSONDecodeError
from json import loads as json_loads
from pathlib import Path
from typing import IO

from tts_daemon.core.errors import SynthesisError
from tts_daemon.core.interfaces import StreamingTTSProvider, TTSProvider
from tts_daemon.core.models import (
    AudioClip,
    AudioFormat,
    AudioStream,
    Availability,
    SynthesisRequest,
    Voice,
)
from tts_daemon.providers._audio import streaming_wav_header

logger = logging.getLogger(__name__)

_STDERR_TAIL_CHARS = 500  # how much of piper's stderr to include in errors

#: Read size while streaming. Small enough that the first sound comes out
#: promptly, large enough not to spin on syscalls.
_STREAM_CHUNK_BYTES = 4096

#: Sample rate assumed when a voice's .onnx.json does not say (piper's own
#: default for the medium models).
_DEFAULT_SAMPLE_RATE = 22050


def default_models_dir() -> Path:
    """``$XDG_DATA_HOME/tts-daemon/piper`` with the ``~/.local/share`` fallback."""
    xdg = os.environ.get("XDG_DATA_HOME", "").strip()
    base = Path(xdg) if xdg else Path.home() / ".local" / "share"
    return base / "tts-daemon" / "piper"


class PiperProvider(TTSProvider, StreamingTTSProvider):
    """Synthesize speech by invoking the ``piper`` executable.

    Implements the optional streaming capability: piper can write raw PCM to
    stdout while it generates, so ``speech.streaming.enabled`` starts playback
    once the first sentence is ready instead of after the whole text. Piper's
    granularity is the sentence, not the word, so a single long sentence gains
    nothing from it.
    """

    name = "piper"

    def __init__(self, settings: dict | None = None) -> None:
        super().__init__(settings)
        self._binary: str = str(self.settings.get("binary") or "piper")
        models_dir = self.settings.get("models_dir")
        self._models_dir: Path = (
            Path(models_dir).expanduser() if models_dir else default_models_dir()
        )
        self._default_voice = self.settings.get("default_voice")
        self._speed_flag: str = str(self.settings.get("speed_flag") or "--length_scale")
        self._raw_flag: str = str(self.settings.get("raw_flag") or "--output_raw")
        self._timeout: float = float(self.settings.get("timeout_seconds") or 120)
        extra_args = self.settings.get("extra_args") or []
        self._extra_args: list[str] = [str(arg) for arg in extra_args]

    # ------------------------------------------------------------------ api

    def _build_command(self, request: SynthesisRequest) -> list[str]:
        """The piper invocation for ``request``, minus the output destination."""
        if request.speed <= 0:
            raise SynthesisError(f"speed must be positive, got {request.speed}")
        model_path = self._resolve_model(request.voice)
        command = [self._binary, "--model", str(model_path)]

        if request.speed != 1.0:
            # Piper's length scale stretches phoneme durations, so it is the
            # inverse of a rate multiplier: speed 2.0 -> length scale 0.5.
            command += [self._speed_flag, f"{1.0 / request.speed:.4f}"]

        options = dict(request.options)
        speaker = options.pop("speaker", None)
        if speaker is not None:
            command += ["--speaker", str(int(speaker))]
        if options:
            unknown = ", ".join(sorted(options))
            raise SynthesisError(f"Unknown piper options: {unknown} (supported: speaker)")

        return command + self._extra_args

    def synthesize(self, request: SynthesisRequest) -> AudioClip:
        command = self._build_command(request)

        with tempfile.TemporaryDirectory(prefix="tts-daemon-piper-") as tmp:
            output_path = Path(tmp) / "out.wav"
            command += ["--output_file", str(output_path)]
            logger.debug("Running piper: %s", " ".join(command))
            try:
                completed = subprocess.run(
                    command,
                    input=request.text.encode("utf-8"),
                    capture_output=True,
                    timeout=self._timeout,
                )
            except FileNotFoundError as exc:
                raise SynthesisError(
                    f"piper binary not found: {self._binary!r}. "
                    "Install piper and/or set providers.piper.binary in the config."
                ) from exc
            except subprocess.TimeoutExpired as exc:
                raise SynthesisError(
                    f"piper timed out after {self._timeout:.0f}s for a "
                    f"{len(request.text)}-character text"
                ) from exc

            if completed.returncode != 0:
                raise SynthesisError(
                    f"piper exited with status {completed.returncode}: "
                    f"{_stderr_tail(completed.stderr)}"
                )
            try:
                data = output_path.read_bytes()
            except OSError as exc:
                raise SynthesisError(
                    f"piper reported success but wrote no output file: {exc}"
                ) from exc

        if not data:
            raise SynthesisError("piper produced an empty audio file")
        return AudioClip(data=data, format=AudioFormat.WAV)

    def synthesize_stream(self, request: SynthesisRequest) -> AudioStream:
        """Stream raw PCM out of piper and wrap it as a live WAV.

        Piper can write samples to stdout as it generates them, so playback
        starts one sentence in rather than after the whole text — one
        *sentence*, not one fragment: piper emits per sentence, so a text with
        no sentence breaks still arrives in a single burst. The raw PCM gets a
        WAV header whose length fields are
        placeholders (see ``_audio.streaming_wav_header``), which is what lets
        an ordinary WAV player consume it from a pipe.
        """
        command = [*self._build_command(request), self._raw_flag]
        sample_rate = _read_sample_rate(self._resolve_model(request.voice))
        logger.debug("Streaming piper: %s", " ".join(command))
        try:
            process = subprocess.Popen(
                command,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
        except FileNotFoundError as exc:
            raise SynthesisError(
                f"piper binary not found: {self._binary!r}. "
                "Install piper and/or set providers.piper.binary in the config."
            ) from exc
        except OSError as exc:
            raise SynthesisError(f"Could not start piper: {exc}") from exc

        stderr_chunks: list[bytes] = []
        threading.Thread(target=_drain, args=(process.stderr, stderr_chunks), daemon=True).start()
        # Feed the text on a thread: piper synthesizes line by line, so a long
        # text could fill the pipe buffer and block us before we ever read the
        # first sample — which would defeat the point of streaming.
        threading.Thread(
            target=_feed, args=(process, request.text.encode("utf-8")), daemon=True
        ).start()

        header = streaming_wav_header(sample_rate)
        return AudioStream(
            chunks=self._stream_chunks(process, header, stderr_chunks), format=AudioFormat.WAV
        )

    def _stream_chunks(
        self,
        process: subprocess.Popen[bytes],
        header: bytes,
        stderr_chunks: list[bytes],
    ) -> Iterator[bytes]:
        assert process.stdout is not None
        # The header rides along with the first *audio* chunk rather than being
        # yielded on its own, so a consumer that treats "first chunk" as "sound
        # is on its way" (the queue publishes `speaking` there) is not fooled by
        # 44 bytes of metadata arriving before piper has synthesized anything.
        pending_header: bytes | None = header
        produced = False
        try:
            while True:
                # read1 returns as soon as *some* bytes are available, which is
                # the difference between streaming and buffering.
                chunk = process.stdout.read1(_STREAM_CHUNK_BYTES)
                if not chunk:
                    break
                if pending_header is not None:
                    chunk = pending_header + chunk
                    pending_header = None
                produced = True
                yield chunk
        finally:
            if process.poll() is None:
                # The consumer stopped early (an interrupt): piper is still
                # synthesizing text nobody will hear, so end it.
                process.kill()
                process.wait(timeout=5)
            with contextlib.suppress(OSError):
                process.stdout.close()

        returncode = process.wait(timeout=self._timeout)
        if returncode != 0:
            detail = _stderr_tail(b"".join(stderr_chunks))
            hint = ""
            if not produced and self._raw_flag in detail:
                hint = " (does your piper spell it differently? set providers.piper.raw_flag)"
            raise SynthesisError(f"piper exited with status {returncode}: {detail}{hint}")
        if not produced:
            raise SynthesisError("piper produced no audio")

    def voices(self) -> list[Voice]:
        voices = []
        for model_path in self._model_files():
            metadata = _read_model_metadata(model_path)
            voices.append(
                Voice(
                    id=model_path.stem,
                    name=metadata.get("name") or model_path.stem,
                    language=metadata.get("language"),
                    description=metadata.get("description"),
                )
            )
        return voices

    def synthesis_fingerprint(self, request: SynthesisRequest) -> str:
        """Fold the resolved model file's mtime into the cache key.

        Swapping a voice model in place (same name, new file) must invalidate
        any cached clips synthesized from the old one. Best-effort: if the
        model cannot be resolved yet, fall back to the provider name so
        caching still works with a coarser key.
        """
        try:
            model_path = self._resolve_model(request.voice)
            return f"piper:{model_path}:{model_path.stat().st_mtime_ns}"
        except (SynthesisError, OSError):
            return self.name

    def availability(self) -> Availability:
        if shutil.which(self._binary) is None:
            return Availability.unavailable(
                f"piper binary {self._binary!r} not found on PATH "
                "(install piper, or set providers.piper.binary)"
            )
        if self._explicit_default_voice_path() is None and not self._model_files():
            return Availability.unavailable(
                f"no voice models (*.onnx) found in {self._models_dir} "
                "(run 'tts-daemon download <voice>', or set "
                "providers.piper.models_dir / default_voice)"
            )
        return Availability.ok()

    # ------------------------------------------------------------- internals

    def _model_files(self) -> list[Path]:
        if not self._models_dir.is_dir():
            return []
        return sorted(path for path in self._models_dir.glob("*.onnx") if path.is_file())

    def _explicit_default_voice_path(self) -> Path | None:
        """``default_voice`` interpreted as a direct path, if it is one."""
        if not self._default_voice:
            return None
        candidate = Path(str(self._default_voice)).expanduser()
        if candidate.suffix == ".onnx" and candidate.is_file():
            return candidate
        return None

    def _resolve_model(self, voice: str | None) -> Path:
        """Map a requested voice (or the configured/first default) to a model file."""
        requested = voice or self._default_voice
        if requested:
            candidate = Path(str(requested)).expanduser()
            if candidate.suffix == ".onnx":
                if candidate.is_file():
                    return candidate
                raise SynthesisError(f"Voice model file not found: {candidate}")
            named = self._models_dir / f"{requested}.onnx"
            if named.is_file():
                return named
            available = ", ".join(path.stem for path in self._model_files()) or "none"
            raise SynthesisError(
                f"Voice {requested!r} not found in {self._models_dir} (available: {available})"
            )
        models = self._model_files()
        if not models:
            raise SynthesisError(
                f"No piper voice models (*.onnx) found in {self._models_dir}. "
                "Run 'tts-daemon download <voice>' or set providers.piper.default_voice."
            )
        return models[0]


def _drain(pipe: IO[bytes] | None, into: list[bytes]) -> None:
    """Read a pipe to EOF so a chatty child can never deadlock on a full buffer."""
    if pipe is None:  # pragma: no cover - always a PIPE here
        return
    with contextlib.suppress(ValueError, OSError):
        into.append(pipe.read())


def _feed(process: subprocess.Popen[bytes], text: bytes) -> None:
    """Write the text to piper's stdin and close it, ignoring an early exit."""
    if process.stdin is None:  # pragma: no cover - always a PIPE here
        return
    with contextlib.suppress(BrokenPipeError, ValueError, OSError):
        process.stdin.write(text)
        process.stdin.close()


def _read_sample_rate(model_path: Path) -> int:
    """The voice's sample rate from its ``.onnx.json`` (needed for a WAV header)."""
    config_path = model_path.parent / (model_path.name + ".json")
    try:
        raw = json_loads(config_path.read_text(encoding="utf-8"))
        rate = int(raw["audio"]["sample_rate"])
    except (OSError, JSONDecodeError, UnicodeDecodeError, KeyError, TypeError, ValueError):
        return _DEFAULT_SAMPLE_RATE
    return rate if rate > 0 else _DEFAULT_SAMPLE_RATE


def _stderr_tail(stderr: bytes | None) -> str:
    """The last part of a stderr capture, cleaned up for an error message."""
    text = (stderr or b"").decode("utf-8", "replace").strip()
    if not text:
        return "(no stderr output)"
    return text[-_STDERR_TAIL_CHARS:]


def _read_model_metadata(model_path: Path) -> dict[str, str | None]:
    """Extract display metadata from the ``.onnx.json`` file piper ships with models."""
    config_path = model_path.parent / (model_path.name + ".json")
    if not config_path.is_file():
        return {}
    try:
        raw = json_loads(config_path.read_text(encoding="utf-8"))
    except (OSError, JSONDecodeError, UnicodeDecodeError):
        return {}
    if not isinstance(raw, dict):
        return {}
    language = None
    language_block = raw.get("language")
    if isinstance(language_block, dict):
        language = language_block.get("code") or language_block.get("family")
    elif isinstance(language_block, str):
        language = language_block
    dataset = raw.get("dataset")
    audio_block = raw.get("audio")
    quality = audio_block.get("quality") if isinstance(audio_block, dict) else None
    description = None
    if dataset or quality:
        description = " ".join(str(part) for part in (dataset, quality) if part)
    return {"name": dataset or None, "language": language, "description": description}
