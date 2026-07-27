"""Drag a region, OCR it, hear it — the capture path for pictures of text.

:mod:`tts_daemon.capture` covers text you can *select*. This module covers
everything that is a picture of text and therefore cannot be: a scanned PDF, a
screenshot someone sent you, an image in a slide deck, a subtitle burned into a
video, a native app that refuses to let you select anything. It is the literal
reading of "read what is on my screen".

Same shape as the rest of the capture code — ordered per-platform tool tables
and :mod:`subprocess`, no new runtime dependency — with ``tesseract`` as the
OCR engine.

**Scope, deliberately:** the user drags a rectangle. OCR returns text blocks
with no reliable reading order, so a whole-screen capture happily reads the
menu bar, the clock and the dock alongside what you wanted. On a dragged region
of a single column of prose it is good; that is why this is scoped to a region
and why ``--source region`` must always be asked for by name.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

from tts_daemon.capture import DARWIN, WAYLAND, WINDOWS, X11, CaptureError

#: The interactive capture waits for a *human* to drag a rectangle, so it gets
#: a much longer timeout than the clipboard helpers, which wait for a program.
SCREENSHOT_TIMEOUT = 300.0

#: OCR itself is a program again; a page-sized region takes a few seconds.
OCR_TIMEOUT = 60.0

TESSERACT = "tesseract"


@dataclass(frozen=True)
class ShotTool:
    """A region-screenshot command. ``{file}`` is the destination path."""

    executable: str
    argv: tuple[str, ...]
    package: str
    #: Wayland needs a separate geometry picker before the screenshot itself.
    geometry_from: str | None = None


FILE_PLACEHOLDER = "{file}"
GEOMETRY_PLACEHOLDER = "{geometry}"

_SHOT_TOOLS: dict[str, tuple[ShotTool, ...]] = {
    # -i is interactive (drag a region), -x silences the shutter sound: a
    # camera click immediately before the machine starts talking is jarring.
    DARWIN: (ShotTool("screencapture", ("screencapture", "-i", "-x", FILE_PLACEHOLDER), "macOS"),),
    X11: (
        ShotTool("maim", ("maim", "--select", FILE_PLACEHOLDER), "maim"),
        ShotTool("import", ("import", FILE_PLACEHOLDER), "ImageMagick"),
        ShotTool("scrot", ("scrot", "--select", FILE_PLACEHOLDER), "scrot"),
    ),
    # Two steps: slurp prints the geometry, grim takes the shot.
    WAYLAND: (
        ShotTool(
            "grim",
            ("grim", "-g", GEOMETRY_PLACEHOLDER, FILE_PLACEHOLDER),
            "grim and slurp",
            geometry_from="slurp",
        ),
    ),
    WINDOWS: (),
}

_INSTALL_HINTS = {
    DARWIN: "screencapture ships with macOS; check that /usr/sbin is on your PATH",
    X11: "install one of: maim, ImageMagick (import), scrot",
    WAYLAND: "install grim and slurp",
    WINDOWS: "region capture is not supported on Windows yet",
}


def capture_region(*, platform: str, lang: str | None = None) -> str:
    """Let the user drag a rectangle, OCR it, and return the text.

    Returns ``""`` when the user cancels — a dismissed screenshot is a
    decision, not a failure, so the caller exits quietly with a zero status.
    Raises :class:`CaptureError` when a required tool is missing or the OCR
    engine fails.
    """
    tool = _pick_shot_tool(platform)
    require_tesseract()
    language = resolve_language(lang)
    # A screenshot of someone's screen must not be left behind in /tmp,
    # whatever happens; the TemporaryDirectory guarantees that on every path.
    with tempfile.TemporaryDirectory(prefix="tts-daemon-region-") as tmp:
        image = Path(tmp) / "region.png"
        if not _take_screenshot(tool, image):
            return ""  # cancelled
        return run_tesseract(image, lang=language)


def _pick_shot_tool(platform: str) -> ShotTool:
    for tool in _SHOT_TOOLS.get(platform, ()):
        if shutil.which(tool.executable) is None:
            continue
        if tool.geometry_from and shutil.which(tool.geometry_from) is None:
            raise CaptureError(
                f"{tool.executable!r} is installed but {tool.geometry_from!r} is not, "
                f"and selecting a region on Wayland needs both: {_INSTALL_HINTS[WAYLAND]}."
            )
        return tool
    raise CaptureError(
        f"No region-screenshot tool found: {_INSTALL_HINTS.get(platform, 'no tool available')}."
    )


def _take_screenshot(tool: ShotTool, destination: Path) -> bool:
    """Run the capture. Returns ``False`` when the user cancelled."""
    argv = list(tool.argv)
    if tool.geometry_from is not None:
        geometry = _select_geometry(tool.geometry_from)
        if geometry is None:
            return False
        argv = [arg.replace(GEOMETRY_PLACEHOLDER, geometry) for arg in argv]
    argv = [arg.replace(FILE_PLACEHOLDER, str(destination)) for arg in argv]

    completed = _run(argv, timeout=SCREENSHOT_TIMEOUT, what="the screen capture")
    # Cancellation looks different on every platform, so the check has to cover
    # both: `screencapture` exits 0 and simply writes no file when the user
    # presses Escape, while the X11 tools exit non-zero. "No file, or an empty
    # one" is the reliable signal on all of them.
    if not destination.exists() or destination.stat().st_size == 0:
        return False
    if completed.returncode != 0:
        raise CaptureError(
            f"{argv[0]!r} exited with status {completed.returncode}: "
            f"{_stderr_tail(completed.stderr)}"
        )
    return True


def _select_geometry(picker: str) -> str | None:
    """Wayland step one: ``slurp`` prints ``x,y WxH`` (or nothing if cancelled)."""
    completed = _run([picker], timeout=SCREENSHOT_TIMEOUT, what="the region selection")
    geometry = completed.stdout.decode("utf-8", "replace").strip()
    if completed.returncode != 0 or not geometry:
        return None  # Escape / right-click: cancelled, not an error
    return geometry


def require_tesseract() -> None:
    """Fail early — before the user drags anything — if OCR is not installed."""
    if shutil.which(TESSERACT) is not None:
        return
    raise CaptureError(
        f"The OCR engine {TESSERACT!r} is not installed, so a screen region cannot be "
        f"turned into text. Install it with: {_tesseract_install_hint()}"
    )


def _tesseract_install_hint() -> str:
    if sys.platform == "darwin":
        return "brew install tesseract"
    if sys.platform == "win32":
        return "winget install UB-Mannheim.TesseractOCR"
    return "apt install tesseract-ocr  (or your distribution's equivalent)"


def run_tesseract(image: Path, *, lang: str | None = None) -> str:
    """OCR ``image`` to text on stdout."""
    argv = [TESSERACT, str(image), "-"]
    if lang:
        argv += ["-l", lang]
    completed = _run(argv, timeout=OCR_TIMEOUT, what="the OCR")
    if completed.returncode != 0:
        detail = _stderr_tail(completed.stderr)
        if lang and "Failed loading language" in detail:
            raise CaptureError(
                f"tesseract has no data for language {lang!r}. Install it "
                f"(e.g. apt install tesseract-ocr-{lang.split('+')[0]}, or "
                f"brew install tesseract-lang) or drop --ocr-lang."
            )
        raise CaptureError(f"tesseract failed: {detail}")
    return completed.stdout.decode("utf-8", "replace")


def _run(argv: list[str], *, timeout: float, what: str) -> subprocess.CompletedProcess[bytes]:
    try:
        return subprocess.run(argv, capture_output=True, timeout=timeout)
    except FileNotFoundError as exc:
        raise CaptureError(f"{argv[0]!r} not found while running {what}: {exc}") from exc
    except OSError as exc:
        raise CaptureError(f"Could not run {argv[0]!r}: {exc}") from exc
    except subprocess.TimeoutExpired as exc:
        raise CaptureError(f"{argv[0]!r} timed out after {timeout:.0f}s during {what}") from exc


def _stderr_tail(stderr: bytes | None) -> str:
    text = (stderr or b"").decode("utf-8", "replace").strip()
    return text[-400:] if text else "(no error output)"


def resolve_language(explicit: str | None) -> str | None:
    """The ``-l`` to pass tesseract: ``--ocr-lang`` if given, else the locale's.

    An explicit request is passed through untouched (a missing language pack
    then produces an actionable error, which is what the user asked for). The
    locale guess is only used when tesseract actually has that language
    installed — guessing ``ita`` on a machine without ``tesseract-ocr-ita``
    would turn working English OCR into a failure.
    """
    if explicit:
        return explicit
    guess = ocr_language_default()
    if guess is None:
        return None
    return guess if guess in installed_languages() else None


def installed_languages() -> frozenset[str]:
    """Languages this tesseract can load (empty when it cannot be asked)."""
    completed = _run([TESSERACT, "--list-langs"], timeout=OCR_TIMEOUT, what="the OCR language list")
    if completed.returncode != 0:
        return frozenset()
    text = completed.stdout.decode("utf-8", "replace")
    # The first line is a header ("List of available languages (4):").
    return frozenset(
        line.strip() for line in text.splitlines()[1:] if line.strip() and " " not in line.strip()
    )


def ocr_language_default() -> str | None:
    """A best-effort ``-l`` from the locale, so non-English users are not stuck.

    tesseract defaults to English, which is wrong for most of the world; the
    locale is the cheapest available hint. Returns ``None`` when the locale
    says nothing useful, leaving tesseract's own default in place.
    """
    locale = os.environ.get("LC_ALL") or os.environ.get("LANG") or ""
    language = locale.split(".")[0].split("_")[0].strip().lower()
    return _TESSERACT_LANGUAGES.get(language)


#: ISO 639-1 (what locales use) to ISO 639-2 (what tesseract uses), for the
#: languages a locale is likely to name. Unmapped languages fall back to
#: tesseract's default rather than guessing a code that is not installed.
_TESSERACT_LANGUAGES = {
    "en": "eng",
    "it": "ita",
    "fr": "fra",
    "de": "deu",
    "es": "spa",
    "pt": "por",
    "nl": "nld",
    "pl": "pol",
    "ru": "rus",
    "sv": "swe",
    "da": "dan",
    "fi": "fin",
    "no": "nor",
    "cs": "ces",
    "el": "ell",
    "tr": "tur",
    "ja": "jpn",
    "ko": "kor",
}
