"""Capture text from the desktop so the gateway can read it aloud.

This is the *eyes* half of "read what is on my screen": the gateway has always
been able to speak text a program POSTs to it, but nothing here could pick up
what the user is actually looking at. ``tts-daemon read`` (see
:func:`tts_daemon.cli.cmd_read`) binds to a hotkey and speaks the current
selection or clipboard; this module is where that text comes from.

The shape is deliberately the same as ``players/command.py``: an ordered,
per-platform table of helper programs, detected with :func:`shutil.which` and
run with :mod:`subprocess`. No new runtime dependency, and a missing helper
produces the install line for *this* platform rather than a traceback.

The module is standard-library only and imports nothing from the server, so
``tts-daemon read`` stays usable in environments where FastAPI is not even
installed.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass

#: Sources ``--source`` accepts. ``auto`` tries the non-interactive ones in
#: order; ``region`` is only ever reached when asked for by name (it opens a
#: screenshot overlay, which nothing should do unprompted).
SOURCES = ("auto", "selection", "clipboard", "stdin", "region")

#: Platform keys for the tool tables below.
DARWIN = "darwin"
WAYLAND = "wayland"
X11 = "x11"
WINDOWS = "windows"

#: A capture helper is a small, fast program; a hotkey that hangs for a minute
#: because a clipboard manager wedged is worse than one that reports an error.
DEFAULT_TIMEOUT = 5.0

#: Truncation default for ``--max-chars``: enough for a long paragraph or a
#: short article, not enough to commit you to twenty minutes of speech.
DEFAULT_MAX_CHARS = 4000


class CaptureError(Exception):
    """Text could not be captured. The message names the fix."""


@dataclass(frozen=True)
class Tool:
    """A capture helper: the executable to look for, and how to call it."""

    executable: str
    argv: tuple[str, ...]
    #: Package that provides it, used to build the "install X" hint.
    package: str


# The primary selection ("what is highlighted right now") is the best possible
# capture: nothing to synthesize, no clipboard to clobber. It only exists on
# X11 and Wayland — macOS and Windows have no equivalent, which is a platform
# fact and not something this module can paper over.
_SELECTION_TOOLS: dict[str, tuple[Tool, ...]] = {
    WAYLAND: (Tool("wl-paste", ("wl-paste", "--primary", "--no-newline"), "wl-clipboard"),),
    X11: (
        Tool("xclip", ("xclip", "-o", "-selection", "primary"), "xclip"),
        Tool("xsel", ("xsel", "--primary", "--output"), "xsel"),
    ),
    DARWIN: (),
    WINDOWS: (),
}

_CLIPBOARD_TOOLS: dict[str, tuple[Tool, ...]] = {
    DARWIN: (Tool("pbpaste", ("pbpaste",), "macOS (built in)"),),
    WAYLAND: (Tool("wl-paste", ("wl-paste", "--no-newline"), "wl-clipboard"),),
    X11: (
        Tool("xclip", ("xclip", "-o", "-selection", "clipboard"), "xclip"),
        Tool("xsel", ("xsel", "--clipboard", "--output"), "xsel"),
    ),
    WINDOWS: (
        Tool(
            "powershell",
            ("powershell", "-NoProfile", "-Command", "Get-Clipboard"),
            "Windows (built in)",
        ),
    ),
}

#: How to say "install one of these" on each platform.
_INSTALL_HINTS = {
    WAYLAND: "install wl-clipboard (provides wl-paste)",
    X11: "install xclip or xsel",
    DARWIN: "pbpaste ships with macOS; check that /usr/bin is on your PATH",
    WINDOWS: "powershell.exe should be on PATH; check your PATH",
}


def detect_platform() -> str:
    """Which tool table applies here.

    Wayland is detected by ``WAYLAND_DISPLAY`` being set, which is what the
    session actually exports; ``XDG_SESSION_TYPE`` lies under XWayland.
    """
    if sys.platform == "darwin":
        return DARWIN
    if sys.platform == "win32":
        return WINDOWS
    if os.environ.get("WAYLAND_DISPLAY"):
        return WAYLAND
    return X11


# ------------------------------------------------------------------ capture


def capture(
    source: str,
    *,
    platform: str | None = None,
    ocr_lang: str | None = None,
    timeout: float = DEFAULT_TIMEOUT,
) -> str:
    """Capture text from ``source``.

    Returns the captured text, or ``""`` when there is nothing to read (an
    empty selection, an empty clipboard, a cancelled region). Raises
    :class:`CaptureError` when the capture could not be attempted at all.
    """
    platform = platform or detect_platform()
    if source == "stdin":
        return read_stdin()
    if source == "selection":
        return capture_selection(platform=platform, timeout=timeout)
    if source == "clipboard":
        return capture_clipboard(platform=platform, timeout=timeout)
    if source == "region":
        # Imported here so the OCR machinery (and its own tool tables) stays
        # out of the way of the common, non-interactive sources.
        from tts_daemon.ocr import capture_region

        return capture_region(platform=platform, lang=ocr_lang)
    if source == "auto":
        return _capture_auto(platform=platform, timeout=timeout)
    raise CaptureError(f"Unknown capture source {source!r} (expected one of: {', '.join(SOURCES)})")


def _capture_auto(*, platform: str, timeout: float) -> str:
    """stdin when piped, then the selection, then the clipboard.

    Never anything interactive: falling through to a screenshot overlay
    because a clipboard happened to be empty would be an alarming thing for a
    program to do unasked, so ``region`` is deliberately not in this chain.
    """
    if not sys.stdin.isatty():
        piped = read_stdin()
        if piped.strip():
            return piped
    if _tools_for(_SELECTION_TOOLS, platform):
        selected = capture_selection(platform=platform, timeout=timeout)
        if selected.strip():
            return selected
    if _tools_for(_CLIPBOARD_TOOLS, platform):
        return capture_clipboard(platform=platform, timeout=timeout)
    raise CaptureError(
        "No way to capture text on this system: "
        f"{_INSTALL_HINTS.get(platform, 'install a clipboard tool')}. "
        "You can also pipe text in (tts-daemon read --source stdin)."
    )


def read_stdin() -> str:
    """Read piped text, so ``read`` composes with everything else."""
    if sys.stdin.isatty():
        raise CaptureError(
            "--source stdin was given but nothing is piped in "
            "(try: pbpaste | tts-daemon read --source stdin)"
        )
    return sys.stdin.read()


def capture_selection(*, platform: str | None = None, timeout: float = DEFAULT_TIMEOUT) -> str:
    """The primary selection: whatever is highlighted right now."""
    platform = platform or detect_platform()
    tools = _tools_for(_SELECTION_TOOLS, platform)
    if not tools:
        if platform == DARWIN:
            raise CaptureError(
                "macOS has no primary selection, so --source selection cannot work there. "
                "Bind your hotkey to send Cmd+C first, then read the clipboard: "
                "tts-daemon read --source clipboard"
            )
        if platform == WINDOWS:
            raise CaptureError(
                "Windows has no primary selection, so --source selection cannot work there. "
                "Copy first (Ctrl+C), then read the clipboard: "
                "tts-daemon read --source clipboard"
            )
        raise CaptureError(
            f"No selection tool found: {_INSTALL_HINTS.get(platform, 'install xclip or xsel')}."
        )
    return _run_first(tools, what="selection", platform=platform, timeout=timeout)


def capture_clipboard(*, platform: str | None = None, timeout: float = DEFAULT_TIMEOUT) -> str:
    """The clipboard — the mechanism macOS and Windows need."""
    platform = platform or detect_platform()
    tools = _tools_for(_CLIPBOARD_TOOLS, platform)
    if not tools:
        raise CaptureError(
            f"No clipboard tool found: {_INSTALL_HINTS.get(platform, 'install a clipboard tool')}."
        )
    return _run_first(tools, what="clipboard", platform=platform, timeout=timeout)


def _tools_for(table: dict[str, tuple[Tool, ...]], platform: str) -> list[Tool]:
    """The installed helpers for ``platform``, best first."""
    return [tool for tool in table.get(platform, ()) if shutil.which(tool.executable) is not None]


def _run_first(tools: list[Tool], *, what: str, platform: str, timeout: float) -> str:
    """Run the best installed helper and return its output."""
    tool = tools[0]
    try:
        completed = subprocess.run(
            list(tool.argv),
            capture_output=True,
            timeout=timeout,
        )
    except FileNotFoundError as exc:  # vanished between which() and run()
        raise CaptureError(
            f"{tool.executable!r} disappeared while reading the {what}: {exc}"
        ) from exc
    except OSError as exc:
        raise CaptureError(f"Could not run {tool.executable!r}: {exc}") from exc
    except subprocess.TimeoutExpired as exc:
        raise CaptureError(
            f"{tool.executable!r} did not answer within {timeout:.0f}s while reading "
            f"the {what} (a wedged clipboard manager?)"
        ) from exc

    text = completed.stdout.decode("utf-8", "replace")
    if completed.returncode != 0:
        if not text:
            # An empty primary selection makes xclip exit non-zero. That is
            # "nothing selected", not a failure, and must not surface as one.
            return ""
        return text
    return text


# --------------------------------------------------------------- text shaping

#: A line that starts a list item; joining it onto the previous line would
#: turn a bullet list into one run-on sentence.
_LIST_ITEM = re.compile(r"^\s*([-*•‣·]|\(?\d{1,3}[.)]|[a-zA-Z][.)])\s+")

#: Blank-line paragraph separator (tolerating trailing spaces on blank lines).
_PARAGRAPH_BREAK = re.compile(r"\n[ \t]*\n[ \t\n]*")


def normalize_for_speech(text: str) -> str:
    """Join hard-wrapped lines so a synthesizer does not pause at every one.

    Copied prose is usually wrapped at some visual width, and a synthesizer
    treats each of those line ends as a sentence boundary — which sounds
    broken. Paragraph breaks are kept (they are real pauses), and list items
    keep their own lines so a bullet list does not become one run-on sentence.
    """
    paragraphs = []
    for block in _PARAGRAPH_BREAK.split(text.replace("\r\n", "\n").replace("\r", "\n")):
        lines = [line.strip() for line in block.split("\n")]
        lines = [line for line in lines if line]
        if not lines:
            continue
        joined = lines[0]
        for line in lines[1:]:
            if _LIST_ITEM.match(line):
                joined += "\n" + line
            else:
                joined += " " + line
        paragraphs.append(joined)
    return "\n\n".join(paragraphs)


def truncate_at_word(text: str, max_chars: int = DEFAULT_MAX_CHARS) -> tuple[str, bool]:
    """Cut ``text`` to ``max_chars`` at a word boundary.

    Returns ``(text, truncated)``. ``max_chars <= 0`` disables truncation. A
    hotkey aimed at a long article should say something useful rather than
    commit you to twenty minutes of speech you then have to stop.
    """
    if max_chars <= 0 or len(text) <= max_chars:
        return text, False
    head = text[:max_chars]
    cut = head.rfind(" ")
    newline = head.rfind("\n")
    boundary = max(cut, newline)
    # Only honour the boundary when it keeps most of the budget; a single
    # enormous "word" (a URL, a base64 blob) is hard-cut instead of dropped.
    if boundary > max_chars // 2:
        head = head[:boundary]
    return head.rstrip(), True


def prepare(text: str, *, max_chars: int = DEFAULT_MAX_CHARS) -> tuple[str, bool]:
    """Normalize then truncate captured text. Returns ``(text, truncated)``."""
    return truncate_at_word(normalize_for_speech(text), max_chars)
