"""Desktop text capture (``tts-daemon read``), with no real clipboard in sight.

``shutil.which`` and ``subprocess.run`` are monkeypatched, so these tests
exercise the per-platform tool tables, the source-resolution order, and the
text shaping without touching the machine's clipboard, selection or screen.
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from typing import Any

import pytest

from tts_daemon import capture
from tts_daemon.capture import DARWIN, WAYLAND, WINDOWS, X11, CaptureError


@dataclass
class FakeDesktop:
    """Records what would have been run, and answers with canned output."""

    installed: set[str]
    outputs: dict[str, tuple[int, bytes]]
    calls: list[list[str]]

    def result_for(self, argv: list[str]) -> subprocess.CompletedProcess[bytes]:
        code, out = self.outputs.get(argv[0], (0, b""))
        return subprocess.CompletedProcess(argv, code, stdout=out, stderr=b"")


@pytest.fixture()
def desktop(monkeypatch: pytest.MonkeyPatch) -> FakeDesktop:
    fake = FakeDesktop(installed=set(), outputs={}, calls=[])

    def which(name: str) -> str | None:
        return f"/usr/bin/{name}" if name in fake.installed else None

    def run(argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        fake.calls.append(list(argv))
        return fake.result_for(list(argv))

    monkeypatch.setattr(capture.shutil, "which", which)
    monkeypatch.setattr(capture.subprocess, "run", run)
    return fake


def _not_a_tty(monkeypatch: pytest.MonkeyPatch, *, piped: str | None) -> None:
    """Pretend stdin is (or is not) a pipe carrying ``piped``."""

    class FakeStdin:
        @staticmethod
        def isatty() -> bool:
            return piped is None

        @staticmethod
        def read() -> str:
            assert piped is not None
            return piped

    monkeypatch.setattr(capture.sys, "stdin", FakeStdin)


class TestPlatformDetection:
    def test_wayland_display_wins_over_x11(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(capture.sys, "platform", "linux")
        monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-0")
        assert capture.detect_platform() == WAYLAND

    def test_linux_without_wayland_display_is_x11(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(capture.sys, "platform", "linux")
        monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
        assert capture.detect_platform() == X11

    def test_macos_and_windows(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(capture.sys, "platform", "darwin")
        assert capture.detect_platform() == DARWIN
        monkeypatch.setattr(capture.sys, "platform", "win32")
        assert capture.detect_platform() == WINDOWS


class TestSelection:
    def test_x11_prefers_xclip(self, desktop: FakeDesktop) -> None:
        desktop.installed = {"xclip", "xsel"}
        desktop.outputs["xclip"] = (0, b"highlighted text")
        assert capture.capture_selection(platform=X11) == "highlighted text"
        assert desktop.calls == [["xclip", "-o", "-selection", "primary"]]

    def test_x11_falls_back_to_xsel(self, desktop: FakeDesktop) -> None:
        desktop.installed = {"xsel"}
        desktop.outputs["xsel"] = (0, b"via xsel")
        assert capture.capture_selection(platform=X11) == "via xsel"
        assert desktop.calls == [["xsel", "--primary", "--output"]]

    def test_wayland_uses_wl_paste_primary(self, desktop: FakeDesktop) -> None:
        desktop.installed = {"wl-paste"}
        desktop.outputs["wl-paste"] = (0, b"wayland selection")
        assert capture.capture_selection(platform=WAYLAND) == "wayland selection"
        assert desktop.calls == [["wl-paste", "--primary", "--no-newline"]]

    def test_empty_selection_exits_nonzero_and_is_not_an_error(self, desktop: FakeDesktop) -> None:
        """xclip exits 1 on an empty primary selection: nothing selected, not a failure."""
        desktop.installed = {"xclip"}
        desktop.outputs["xclip"] = (1, b"")
        assert capture.capture_selection(platform=X11) == ""

    def test_macos_refusal_names_the_workaround(self, desktop: FakeDesktop) -> None:
        with pytest.raises(CaptureError, match="--source clipboard"):
            capture.capture_selection(platform=DARWIN)

    def test_windows_refusal_names_the_workaround(self, desktop: FakeDesktop) -> None:
        with pytest.raises(CaptureError, match="--source clipboard"):
            capture.capture_selection(platform=WINDOWS)

    def test_missing_tool_names_the_packages(self, desktop: FakeDesktop) -> None:
        desktop.installed = set()
        with pytest.raises(CaptureError, match="install xclip or xsel"):
            capture.capture_selection(platform=X11)

    def test_wayland_missing_tool_names_wl_clipboard(self, desktop: FakeDesktop) -> None:
        with pytest.raises(CaptureError, match="wl-clipboard"):
            capture.capture_selection(platform=WAYLAND)


class TestClipboard:
    def test_macos_uses_pbpaste(self, desktop: FakeDesktop) -> None:
        desktop.installed = {"pbpaste"}
        desktop.outputs["pbpaste"] = (0, b"copied on a mac")
        assert capture.capture_clipboard(platform=DARWIN) == "copied on a mac"
        assert desktop.calls == [["pbpaste"]]

    def test_windows_uses_powershell(self, desktop: FakeDesktop) -> None:
        desktop.installed = {"powershell"}
        desktop.outputs["powershell"] = (0, b"copied on windows")
        assert capture.capture_clipboard(platform=WINDOWS) == "copied on windows"
        assert desktop.calls == [["powershell", "-NoProfile", "-Command", "Get-Clipboard"]]

    def test_x11_clipboard_selection_flag(self, desktop: FakeDesktop) -> None:
        desktop.installed = {"xclip"}
        desktop.outputs["xclip"] = (0, b"clip")
        assert capture.capture_clipboard(platform=X11) == "clip"
        assert desktop.calls == [["xclip", "-o", "-selection", "clipboard"]]

    def test_timeout_is_actionable(
        self, desktop: FakeDesktop, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        desktop.installed = {"xclip"}

        def hang(argv: list[str], **kwargs: Any) -> None:
            raise subprocess.TimeoutExpired(argv, 5.0)

        monkeypatch.setattr(capture.subprocess, "run", hang)
        with pytest.raises(CaptureError, match="did not answer within"):
            capture.capture_clipboard(platform=X11)


class TestAutoSource:
    def test_piped_stdin_wins(self, desktop: FakeDesktop, monkeypatch: pytest.MonkeyPatch) -> None:
        _not_a_tty(monkeypatch, piped="from a pipe")
        desktop.installed = {"xclip"}
        desktop.outputs["xclip"] = (0, b"not this")
        assert capture.capture("auto", platform=X11) == "from a pipe"
        assert desktop.calls == []  # nothing was shelled out to

    def test_selection_before_clipboard(
        self, desktop: FakeDesktop, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _not_a_tty(monkeypatch, piped=None)
        desktop.installed = {"xclip"}
        desktop.outputs["xclip"] = (0, b"selected")
        assert capture.capture("auto", platform=X11) == "selected"
        assert desktop.calls == [["xclip", "-o", "-selection", "primary"]]

    def test_falls_through_to_clipboard_when_nothing_is_selected(
        self, desktop: FakeDesktop, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _not_a_tty(monkeypatch, piped=None)
        desktop.installed = {"xclip"}
        calls: list[list[str]] = []

        def run(argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
            calls.append(list(argv))
            if "primary" in argv:
                return subprocess.CompletedProcess(argv, 1, stdout=b"", stderr=b"")
            return subprocess.CompletedProcess(argv, 0, stdout=b"from the clipboard", stderr=b"")

        monkeypatch.setattr(capture.subprocess, "run", run)
        assert capture.capture("auto", platform=X11) == "from the clipboard"
        assert len(calls) == 2

    def test_macos_auto_skips_selection_and_uses_the_clipboard(
        self, desktop: FakeDesktop, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """No primary selection on macOS: auto must not raise, just move on."""
        _not_a_tty(monkeypatch, piped=None)
        desktop.installed = {"pbpaste"}
        desktop.outputs["pbpaste"] = (0, b"mac clipboard")
        assert capture.capture("auto", platform=DARWIN) == "mac clipboard"

    def test_auto_never_triggers_the_interactive_region(
        self, desktop: FakeDesktop, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A screenshot overlay opening unasked would be alarming; it must not."""
        _not_a_tty(monkeypatch, piped=None)
        desktop.installed = {"xclip", "maim", "tesseract", "screencapture", "grim", "slurp"}
        desktop.outputs["xclip"] = (1, b"")  # nothing selected, empty clipboard
        assert capture.capture("auto", platform=X11) == ""
        assert all(call[0] == "xclip" for call in desktop.calls)

    def test_no_tools_at_all_is_actionable(
        self, desktop: FakeDesktop, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _not_a_tty(monkeypatch, piped=None)
        with pytest.raises(CaptureError, match="install xclip or xsel"):
            capture.capture("auto", platform=X11)

    def test_unknown_source_is_rejected(self, desktop: FakeDesktop) -> None:
        with pytest.raises(CaptureError, match="Unknown capture source"):
            capture.capture("telepathy", platform=X11)


class TestStdinSource:
    def test_reads_the_pipe(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _not_a_tty(monkeypatch, piped="piped text")
        assert capture.capture("stdin") == "piped text"

    def test_a_terminal_is_an_actionable_error(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _not_a_tty(monkeypatch, piped=None)
        with pytest.raises(CaptureError, match="nothing is piped in"):
            capture.capture("stdin")


class TestNormalizeForSpeech:
    def test_joins_hard_wrapped_lines(self) -> None:
        text = "The quick brown fox\njumps over the lazy\ndog."
        assert capture.normalize_for_speech(text) == "The quick brown fox jumps over the lazy dog."

    def test_keeps_paragraph_breaks(self) -> None:
        text = "First paragraph\nwrapped.\n\nSecond one."
        assert capture.normalize_for_speech(text) == "First paragraph wrapped.\n\nSecond one."

    def test_collapses_runs_of_blank_lines(self) -> None:
        assert capture.normalize_for_speech("a\n\n\n\nb") == "a\n\nb"

    def test_list_items_keep_their_own_lines(self) -> None:
        text = "Shopping:\n- milk\n- bread\n2. eggs"
        assert capture.normalize_for_speech(text) == "Shopping:\n- milk\n- bread\n2. eggs"

    def test_windows_line_endings(self) -> None:
        assert capture.normalize_for_speech("one\r\ntwo\r\n\r\nthree") == "one two\n\nthree"

    def test_empty_input_stays_empty(self) -> None:
        assert capture.normalize_for_speech("   \n\n  ") == ""


class TestTruncation:
    def test_short_text_is_untouched(self) -> None:
        assert capture.truncate_at_word("short", 100) == ("short", False)

    def test_cuts_at_a_word_boundary(self) -> None:
        text = "one two three four five six seven eight nine ten"
        cut, truncated = capture.truncate_at_word(text, 20)
        assert truncated
        assert cut == "one two three four"
        assert not cut.endswith(" ")

    def test_zero_disables_truncation(self) -> None:
        text = "x" * 10_000
        assert capture.truncate_at_word(text, 0) == (text, False)

    def test_one_enormous_word_is_hard_cut(self) -> None:
        cut, truncated = capture.truncate_at_word("x" * 100, 10)
        assert truncated
        assert cut == "x" * 10

    def test_prepare_normalizes_then_truncates(self) -> None:
        text = "wrapped line\none more line\n\nand a second paragraph"
        prepared, truncated = capture.prepare(text, max_chars=20)
        assert truncated
        assert "\n" not in prepared  # the first paragraph was joined before cutting
        assert prepared == "wrapped line one"
