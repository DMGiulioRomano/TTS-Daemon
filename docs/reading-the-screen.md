# Reading what is on your screen

`tts-daemon read` captures text from your desktop and speaks it through a
running gateway. Bound to a hotkey, it turns the daemon from "something programs
talk to" into "the key I press when I want to hear this".

```sh
tts-daemon read                      # speak whatever is highlighted right now
tts-daemon read --source clipboard   # speak the clipboard (the macOS route)
pbpaste | tts-daemon read --source stdin
tts-daemon read --print              # show what would be spoken, contact nothing
```

It needs a gateway running (`tts-daemon serve`) and reaches it exactly like
`speak` does, so `--url`, `--token`, `--provider`, `--voice`, `--speed` and
`--interrupt` all work the same way.

## Where the text comes from

| `--source`  | What it reads                                                        |
| ----------- | -------------------------------------------------------------------- |
| `auto`      | *(default)* piped stdin, then the primary selection, then the clipboard |
| `selection` | the X11/Wayland **primary selection** — whatever is highlighted right now |
| `clipboard` | the clipboard (what you last copied)                                  |
| `stdin`     | piped text, so the command composes with everything else              |
| `region`    | drag a rectangle, OCR it — see [below](#reading-a-picture-of-text-region) |

`auto` never triggers anything interactive. It will not fall through to a
screenshot overlay because your clipboard happened to be empty — a program that
opens a region selector unasked is an alarming thing to have on a hotkey — so
`region` is only ever reached when you name it.

The **primary selection** is the best capture there is: it is whatever is
highlighted at this instant, so nothing has to be copied first and your
clipboard is never clobbered.

### The helpers each platform needs

| Source      | macOS      | Wayland                | X11                    | Windows              |
| ----------- | ---------- | ---------------------- | ---------------------- | -------------------- |
| `selection` | *(none)*   | `wl-paste --primary`   | `xclip`, `xsel`        | *(none)*             |
| `clipboard` | `pbpaste`  | `wl-paste`             | `xclip`, `xsel`        | `powershell Get-Clipboard` |

Install what is missing with `apt install xclip` (X11), `apt install
wl-clipboard` (Wayland) or your distribution's equivalent; macOS and Windows
ship theirs. A missing helper produces the install line for *your* platform, not
a traceback.

### macOS has no primary selection

That is a fact about the platform, not a gap here: `--source selection` on macOS
fails and tells you the way round it. Bind your hotkey to **send `Cmd+C` first**
and then read the clipboard:

```sh
tts-daemon read --source clipboard --interrupt
```

## Length, and how it sounds

- `--max-chars N` (default 4000, `0` disables) truncates at a word boundary. A
  hotkey aimed at a long article should say something useful, not commit you to
  twenty minutes of speech you then have to stop with `tts-daemon stop`.
- Hard-wrapped lines inside a paragraph are **joined** before speaking.
  Without that, the synthesizer pauses at the end of every visual line as though
  it were a sentence, which sounds broken on any copied prose. Paragraph breaks
  survive, and list items keep their own lines so a bullet list does not become
  one run-on sentence.
- Nothing selected, an empty clipboard, or a cancelled region all print a note
  on stderr and exit **0**. A key you may press by accident should not beep an
  error at you.

## `--interrupt` is what you want on a hotkey

Pressing the key twice almost always means "no, read *this* instead", not "queue
both". It defaults to off to match `speak`, so put it in the binding:

```sh
tts-daemon read --interrupt
```

## Hotkey recipes

A command with no key bound to it is not a feature, so here are the bindings
that matter. In each case the gateway must already be running (see
[installation.md](installation.md#running-as-a-service-optional) for starting it
with your session).

Use the absolute path to the command in every recipe — hotkey daemons run with
a minimal `PATH` that usually lacks `~/.local/bin`. `which tts-daemon` tells you
what to paste.

### macOS — Hammerspoon

macOS needs the copy-then-read dance. Hammerspoon can do both in one binding
(`~/.hammerspoon/init.lua`):

```lua
-- Cmd+Alt+S: copy the selection, then speak it.
hs.hotkey.bind({"cmd", "alt"}, "S", function()
  hs.eventtap.keyStroke({"cmd"}, "c")      -- put the selection on the clipboard
  hs.timer.doAfter(0.15, function()        -- give the app a moment to copy
    hs.task.new("/Users/you/.local/bin/tts-daemon",
                nil,
                {"read", "--source", "clipboard", "--interrupt"}):start()
  end)
end)

-- Cmd+Alt+X: shut up.
hs.hotkey.bind({"cmd", "alt"}, "X", function()
  hs.task.new("/Users/you/.local/bin/tts-daemon", nil, {"stop"}):start()
end)
```

With **Karabiner-Elements** instead, map the key to a shell command that does the
same two steps (`osascript -e 'tell application "System Events" to keystroke "c"
using command down' && sleep 0.15 && tts-daemon read --source clipboard
--interrupt`).

### GNOME (Wayland or X11) — custom shortcut

Settings → Keyboard → *View and Customize Shortcuts* → *Custom Shortcuts* → **+**

| Field   | Value                                                     |
| ------- | --------------------------------------------------------- |
| Name    | Read selection                                            |
| Command | `/home/you/.local/bin/tts-daemon read --interrupt`        |
| Shortcut| `Super+R` (or whatever is free)                           |

Add a second one for `tts-daemon stop`. On Wayland this needs `wl-clipboard`
installed; on X11, `xclip` or `xsel`.

### sway / i3

```
bindsym $mod+r exec /home/you/.local/bin/tts-daemon read --interrupt
bindsym $mod+Shift+r exec /home/you/.local/bin/tts-daemon stop
# drag a region and hear it (needs grim, slurp and tesseract):
bindsym $mod+Shift+o exec /home/you/.local/bin/tts-daemon read --source region --interrupt
```

### KDE Plasma

System Settings → Shortcuts → *Add Command* → same command lines as above.

## Reading a picture of text (`region`)

Everything above is about text you can *select*. `--source region` covers the
rest: a scanned PDF, a screenshot someone sent you, a slide, a subtitle burned
into a video, a native app that will not let you select anything.

```sh
tts-daemon read --source region --interrupt
tts-daemon read --source region --ocr-lang ita     # OCR in Italian
tts-daemon read --source region --ocr-lang eng+ita # both at once
```

You drag a rectangle; the region is OCR'd with [tesseract] and spoken. Pressing
Escape cancels: no speech, no error, exit 0. The screenshot lives in a temporary
directory that is deleted when the command exits, whatever happened — a picture
of your screen is not something to leave lying around in `/tmp`.

What you need installed:

| Platform | Screenshot tool                       | Install                         |
| -------- | ------------------------------------- | ------------------------------- |
| macOS    | `screencapture`                       | ships with macOS                |
| X11      | `maim`, ImageMagick `import`, `scrot` | `apt install maim`              |
| Wayland  | `grim` **and** `slurp`                | `apt install grim slurp`        |
| all      | `tesseract`                           | `brew install tesseract` / `apt install tesseract-ocr` |

`--ocr-lang` takes tesseract's spelling (`eng`, `ita`, `deu`, `eng+ita`), and
each language needs its data installed (`apt install tesseract-ocr-ita`, or
`brew install tesseract-lang`). Without the flag the command uses your locale's
language *if* tesseract has it, and otherwise leaves tesseract on its default —
guessing a language that is not installed would turn working OCR into an error.

### The honest caveat

OCR returns text blocks with **no reliable reading order**. On a dragged region
of a single column of prose it is good. Pointed at a whole screen it would
happily read the menu bar, the clock and the dock alongside what you wanted —
which is exactly why this is scoped to a region you drag, and why full-screen
reading is not offered. That needs layout analysis, which is a different and
much larger problem.

## Not this

Continuous reading of everything that appears on screen, and full accessibility
tree navigation, are a different product. On Linux the honest path to the latter
is a speech-dispatcher output module, so Orca speaks *through* this gateway —
not a screen reader reimplemented here.

[tesseract]: https://github.com/tesseract-ocr/tesseract
