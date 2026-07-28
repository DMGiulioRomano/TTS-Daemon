"""Region capture + OCR (``tts-daemon read --source region``), hermetically.

No test here takes a real screenshot or runs a real OCR: ``shutil.which`` and
``subprocess.run`` are monkeypatched, and the fake screenshot tools "write" a
file by touching the path they were handed — which is exactly the signal the
cancellation logic reads.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import pytest

from tts_daemon import ocr
from tts_daemon.capture import DARWIN, WAYLAND, WINDOWS, X11, CaptureError


class FakeScreen:
    """Fake screenshot/OCR tools, recording argv and driving each outcome."""

    def __init__(self, installed: set[str]) -> None:
        self.installed = installed
        self.calls: list[list[str]] = []
        self.shot_writes_file = True
        self.shot_returncode = 0
        self.geometry = b"100,100 640x480\n"
        self.geometry_returncode = 0
        self.ocr_text = b"the text in the picture"
        self.ocr_returncode = 0
        self.ocr_stderr = b""
        self.languages = b"List of available languages (2):\neng\nita\n"
        self.captured_image: Path | None = None

    def which(self, name: str) -> str | None:
        return f"/usr/bin/{name}" if name in self.installed else None

    def run(self, argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        self.calls.append(list(argv))
        program = argv[0]
        if program == "slurp":
            return subprocess.CompletedProcess(argv, self.geometry_returncode, self.geometry, b"")
        if program == ocr.TESSERACT:
            if "--list-langs" in argv:
                return subprocess.CompletedProcess(argv, 0, self.languages, b"")
            return subprocess.CompletedProcess(
                argv, self.ocr_returncode, self.ocr_text, self.ocr_stderr
            )
        # A screenshot tool: the destination is the last argument.
        destination = Path(argv[-1])
        self.captured_image = destination
        if self.shot_writes_file:
            destination.write_bytes(b"\x89PNG fake image")
        return subprocess.CompletedProcess(argv, self.shot_returncode, b"", b"boom")

    def argv_for(self, program: str) -> list[str] | None:
        for call in self.calls:
            if call[0] == program:
                return call
        return None


@pytest.fixture()
def screen(monkeypatch: pytest.MonkeyPatch) -> FakeScreen:
    fake = FakeScreen(installed={"screencapture", "maim", "grim", "slurp", "tesseract"})
    monkeypatch.setattr(ocr.shutil, "which", fake.which)
    monkeypatch.setattr(ocr.subprocess, "run", fake.run)
    monkeypatch.delenv("LC_ALL", raising=False)
    monkeypatch.setenv("LANG", "C")
    return fake


class TestPlatformDispatch:
    def test_macos_uses_interactive_silent_screencapture(self, screen: FakeScreen) -> None:
        assert ocr.capture_region(platform=DARWIN) == "the text in the picture"
        argv = screen.argv_for("screencapture")
        assert argv is not None
        assert argv[:3] == ["screencapture", "-i", "-x"]  # interactive, no shutter sound

    def test_x11_prefers_maim(self, screen: FakeScreen) -> None:
        ocr.capture_region(platform=X11)
        assert screen.argv_for("maim")[:2] == ["maim", "--select"]

    def test_x11_falls_back_through_the_table(self, screen: FakeScreen) -> None:
        screen.installed = {"scrot", "tesseract"}
        ocr.capture_region(platform=X11)
        assert screen.argv_for("scrot")[:2] == ["scrot", "--select"]

    def test_wayland_is_a_two_step_slurp_then_grim(self, screen: FakeScreen) -> None:
        ocr.capture_region(platform=WAYLAND)
        assert screen.calls[0] == ["slurp"]
        grim = screen.argv_for("grim")
        assert grim[:3] == ["grim", "-g", "100,100 640x480"]

    def test_wayland_without_slurp_says_it_needs_both(self, screen: FakeScreen) -> None:
        screen.installed = {"grim", "tesseract"}
        with pytest.raises(CaptureError, match="grim and slurp"):
            ocr.capture_region(platform=WAYLAND)

    def test_no_tool_at_all_is_actionable(self, screen: FakeScreen) -> None:
        screen.installed = {"tesseract"}
        with pytest.raises(CaptureError, match="install one of: maim"):
            ocr.capture_region(platform=X11)

    def test_windows_is_not_supported_yet(self, screen: FakeScreen) -> None:
        with pytest.raises(CaptureError, match="not supported on Windows"):
            ocr.capture_region(platform=WINDOWS)


class TestCancellation:
    """Escape is a decision, not a failure: no speech, no error."""

    def test_macos_cancel_exits_zero_and_writes_no_file(self, screen: FakeScreen) -> None:
        # screencapture really does exit 0 and simply write nothing on Escape,
        # so the exit status alone cannot detect cancellation.
        screen.shot_writes_file = False
        screen.shot_returncode = 0
        assert ocr.capture_region(platform=DARWIN) == ""
        assert screen.argv_for(ocr.TESSERACT) is None  # no OCR was attempted

    def test_x11_cancel_exits_nonzero(self, screen: FakeScreen) -> None:
        screen.shot_writes_file = False
        screen.shot_returncode = 1
        assert ocr.capture_region(platform=X11) == ""

    def test_wayland_cancel_is_an_empty_geometry(self, screen: FakeScreen) -> None:
        screen.geometry = b"\n"
        screen.geometry_returncode = 1
        assert ocr.capture_region(platform=WAYLAND) == ""
        assert screen.argv_for("grim") is None  # never even took the shot

    def test_an_empty_file_counts_as_cancelled(self, screen: FakeScreen) -> None:
        def run(argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
            if argv[0] == "maim":
                Path(argv[-1]).write_bytes(b"")
                return subprocess.CompletedProcess(argv, 0, b"", b"")
            return screen.run(argv, **kwargs)

        screen_run = run
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(ocr.subprocess, "run", screen_run)
            assert ocr.capture_region(platform=X11) == ""


class TestFailures:
    def test_missing_tesseract_is_reported_before_the_user_drags_anything(
        self, screen: FakeScreen
    ) -> None:
        screen.installed = {"maim"}
        with pytest.raises(CaptureError, match="tesseract"):
            ocr.capture_region(platform=X11)
        assert screen.argv_for("maim") is None  # nothing was captured first

    def test_screenshot_tool_failure_is_an_error_not_a_cancel(self, screen: FakeScreen) -> None:
        """A tool that wrote a file *and* failed is broken, not cancelled."""
        screen.shot_returncode = 2
        with pytest.raises(CaptureError, match="exited with status 2"):
            ocr.capture_region(platform=X11)

    def test_ocr_failure_surfaces(self, screen: FakeScreen) -> None:
        screen.ocr_returncode = 1
        screen.ocr_stderr = b"Image too small to scale"
        with pytest.raises(CaptureError, match="tesseract failed: Image too small"):
            ocr.capture_region(platform=X11)

    def test_missing_language_data_names_the_package(self, screen: FakeScreen) -> None:
        screen.ocr_returncode = 1
        screen.ocr_stderr = b"Error opening data file ... Failed loading language 'ita'"
        with pytest.raises(CaptureError, match="tesseract-ocr-ita"):
            ocr.capture_region(platform=X11, lang="ita")

    def test_a_missing_tool_at_run_time_is_not_a_traceback(
        self, screen: FakeScreen, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def vanished(argv: list[str], **kwargs: Any) -> None:
            raise FileNotFoundError(2, "No such file or directory")

        monkeypatch.setattr(ocr.subprocess, "run", vanished)
        with pytest.raises(CaptureError, match="not found while running"):
            ocr.capture_region(platform=X11)


class TestTemporaryFile:
    def test_the_screenshot_is_deleted_when_the_command_exits(self, screen: FakeScreen) -> None:
        ocr.capture_region(platform=X11)
        assert screen.captured_image is not None
        assert not screen.captured_image.exists()
        assert not screen.captured_image.parent.exists()

    def test_the_screenshot_is_deleted_even_when_ocr_fails(self, screen: FakeScreen) -> None:
        screen.ocr_returncode = 1
        with pytest.raises(CaptureError):
            ocr.capture_region(platform=X11)
        assert screen.captured_image is not None
        assert not screen.captured_image.exists()


class TestLanguage:
    def test_explicit_language_is_passed_through(self, screen: FakeScreen) -> None:
        ocr.capture_region(platform=X11, lang="eng+ita")
        argv = screen.argv_for(ocr.TESSERACT)
        assert argv[-2:] == ["-l", "eng+ita"]

    def test_explicit_language_is_not_second_guessed(self, screen: FakeScreen) -> None:
        """Even one tesseract does not list: the user asked, so the error is theirs to see."""
        screen.languages = b"List of available languages (1):\neng\n"
        assert ocr.resolve_language("nld") == "nld"

    def test_locale_language_is_used_when_installed(
        self, screen: FakeScreen, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("LANG", "it_IT.UTF-8")
        assert ocr.resolve_language(None) == "ita"

    def test_locale_language_is_ignored_when_not_installed(
        self, screen: FakeScreen, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Guessing a language without its data would break working OCR."""
        monkeypatch.setenv("LANG", "fr_FR.UTF-8")
        assert ocr.resolve_language(None) is None

    def test_unmapped_locale_leaves_tesseract_on_its_default(
        self, screen: FakeScreen, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("LANG", "xx_YY.UTF-8")
        assert ocr.resolve_language(None) is None
        ocr.capture_region(platform=X11)
        assert "-l" not in screen.argv_for(ocr.TESSERACT)
