# Installation

## Requirements

- Python **3.10+**
- Linux or macOS (Windows works for serving and `synthesize`; playback uses
  `ffplay`/`mpv` when installed, falling back to the built-in `winsound`
  module for WAV)
- For real speech: the [Piper](https://github.com/OHF-Voice/piper1-gpl) TTS
  engine (optional — the gateway beeps through the `tone` provider until an
  engine is installed)

## Install the gateway

Recommended — an isolated install with [pipx](https://pipx.pypa.io):

```sh
pipx install tts-daemon
```

Or with plain pip (ideally inside a virtualenv):

```sh
pip install tts-daemon
```

From a checkout (for development, see [development.md](development.md)):

```sh
git clone https://github.com/DMGiulioRomano/TTS-Daemon.git
cd TTS-Daemon
pip install .
```

### One-line install script

The `curl | sh` installer does the same pipx/`pip --user` install and then
offers to add the Piper engine and download a voice for your locale. It never
uses `sudo`, is safe to re-run, and can undo itself:

```sh
curl -fsSL https://raw.githubusercontent.com/DMGiulioRomano/TTS-Daemon/main/scripts/install.sh | sh
```

When piped it reads prompts from your terminal; pass flags to run it
unattended (after `--`, since the script's own arguments come after `sh`):

| Flag | Effect |
| ---- | ------ |
| `--with-piper` / `--no-piper` | install (or skip) the `piper-tts` engine |
| `--voice ID` / `--no-voice` | download (or skip) a specific Piper voice |
| `--service` / `--no-service` | set up (or skip) a user service that starts the gateway with your session — systemd on Linux, launchd on macOS (`--systemd`/`--no-systemd` still work) |
| `--from-source` | install from the git repo instead of PyPI |
| `--yes` | accept every prompt (good for scripts/CI) |
| `--uninstall` `[--purge]` | remove the gateway (and, with `--purge`, its data) |

```sh
# a complete, talking setup in one shot:
curl -fsSL https://raw.githubusercontent.com/DMGiulioRomano/TTS-Daemon/main/scripts/install.sh | sh -s -- --with-piper --yes
```

The same flags are available as environment variables for the piped case
(`TTS_DAEMON_INSTALL_PIPER`, `TTS_DAEMON_INSTALL_VOICE`, `TTS_DAEMON_VOICE`,
`TTS_DAEMON_SETUP_SERVICE` — the older `TTS_DAEMON_SETUP_SYSTEMD` is still
read — and `TTS_DAEMON_ASSUME_YES`).

The PyPI distribution is named `tts-daemon` (the `tts-daemon` name was
already taken by an unrelated project); the command it installs is still
`tts-daemon`. Verify:

```sh
tts-daemon serve
# in another terminal:
tts-daemon speak "It works"
curl -s localhost:5111/health
```

Without a TTS engine you will hear beeps — that is the `tone` fallback
provider confirming that the server, queue, and audio output all work.

## Docker

The published image bundles the gateway, the Piper engine, and one default
voice (`en_US-lessac-medium`), so it synthesizes speech immediately:

```sh
docker run --rm -p 5111:5111 ghcr.io/dmgiulioromano/tts-daemon
```

Images are multi-arch (`linux/amd64` and `linux/arm64`, so Raspberry Pi works).
Prefer to build from a checkout?

```sh
docker build -t tts-daemon .
docker run --rm -p 5111:5111 tts-daemon
```

A ready-made [`docker-compose.yml`](../docker-compose.yml) is in the repo root.

### API mode (the default)

A container has no sound device, so the image runs in **API mode**: it
synthesizes audio but plays nothing (`playback.backend` is set to `null`
inside the image). Drive it over HTTP — the OpenAI-compatible and
`/v1/synthesize` endpoints return the audio bytes:

```sh
curl -X POST localhost:5111/v1/synthesize \
     -H 'content-type: application/json' \
     -d '{"text":"hello from a container"}' --output hello.wav
```

`GET /health` reports readiness (the image ships a `HEALTHCHECK` that polls it).

### Keeping it private

The image binds `0.0.0.0` **inside** the container because that is the only
address the published port can reach; it is the host port mapping that decides
exposure. `-p 5111:5111` (or `127.0.0.1:5111:5111`) keeps it on your machine.
Before mapping it to a public interface, set a bearer token so `/v1` requires
`Authorization: Bearer <token>`:

```sh
docker run --rm -p 5111:5111 \
  -e TTS_DAEMON__SERVER__AUTH_TOKEN="$(openssl rand -hex 32)" \
  ghcr.io/dmgiulioromano/tts-daemon
```

### Playback from a container (optional, Linux desktop)

Hearing audio *from* the container is an edge case — it needs the host's audio
stack passed in, and it is host-specific. Turn the backend back on and share a
device:

```sh
# ALSA:
docker run --rm -p 5111:5111 --device /dev/snd \
  -e TTS_DAEMON__PLAYBACK__BACKEND=auto \
  ghcr.io/dmgiulioromano/tts-daemon

# PulseAudio/PipeWire: mount the user socket and point PULSE_SERVER at it, e.g.
#   -v "$XDG_RUNTIME_DIR/pulse/native:/run/pulse/native" \
#   -e PULSE_SERVER=unix:/run/pulse/native
```

(The image contains no audio player by default, so container playback also
needs one installed — the API-mode workflow above avoids all of this.)

## Install Piper

### 1. The engine

```sh
pip install piper-tts
```

This provides the `piper` executable. Alternatives: your distribution's
package, or a prebuilt binary from the Piper releases page — anything that
puts `piper` on your `PATH` (or set `providers.piper.binary` to its
location).

### 2. A voice

Voices are `.onnx` model files with a `.onnx.json` sidecar. The gateway can
fetch them for you into its models directory
(`~/.local/share/tts-daemon/piper` by default), creating it if needed:

```sh
tts-daemon download en_US-lessac-medium
```

Browse the catalog first if you like — filter by language with `--language`:

```sh
tts-daemon download --list                # every voice (id, language, quality, size)
tts-daemon download --list --language it  # just the Italian voices
```

Downloads are verified against their published size, written atomically, and
skipped when already present (`--force` re-fetches). Download as many voices as
you like and select per request with `voice`. If you already keep voices
elsewhere, point the gateway at them:

```yaml
# ~/.config/tts-daemon/config.yaml
providers:
  piper:
    models_dir: /path/to/your/voices
    default_voice: en_US-lessac-medium
```

### 3. Check

```sh
tts-daemon providers
# * piper      available
#   tone       available
tts-daemon voices
tts-daemon speak "A real voice at last"
```

With `default_provider: auto` (the default), Piper is preferred as soon as
it is available — no configuration needed.

## Audio output

The gateway plays audio through the first working system command it finds:

| Platform | Tried in order                                          |
| -------- | ------------------------------------------------------- |
| Linux    | `pw-play`, `paplay`, `aplay`, `ffplay`, `mpv`, `play`   |
| macOS    | `afplay` (preinstalled), then the Linux list            |
| Windows  | `ffplay`, `mpv`, then the built-in `winsound` (WAV)     |

Most desktop Linux systems already have `paplay` (PulseAudio) or `pw-play`
(PipeWire). If none is present, install one (`sudo apt install
pulseaudio-utils` or `ffmpeg`) — or pin your own command:

```yaml
playback:
  command: ["ffplay", "-autoexit", "-nodisp", "-loglevel", "quiet", "{file}"]
```

`GET /v1/status` reports `playback_available`, and unavailable playback
comes with an explanation in the server log.

## Daemon on a server, ears on a laptop

Playback happens on the machine the daemon runs on, which is backwards if the
daemon lives on a headless box and you sit in front of a laptop. `tts-daemon
listen` fixes that: it follows the gateway's event stream and plays each
utterance **locally**, through the same playback commands the server would have
used.

On the server, turn its own playback off — it has no sound device anyway — and
bind somewhere the laptop can reach:

```yaml
# ~/.config/tts-daemon/config.yaml on the server
server:
  host: 0.0.0.0
  auth_token: "…"      # see the security note below; this is exactly the case for it
playback:
  backend: null        # listeners are the output
```

On the laptop:

```console
$ tts-daemon listen --url http://server.lan:5111 --token "…"
listening to http://server.lan:5111 (gateway 0.2.1) — Ctrl-C to stop
▶ [82c28a5f2fb2] Deploy finished on prod
```

Anything that speaks to the server — a script, the Claude Code hook, another
laptop's `tts-daemon speak` — now comes out of your speakers. `stop` and
`interrupt` cross the wire too: they cut off the clip playing locally rather
than waiting for it to drain.

A few properties worth knowing:

- **Listeners are subscribers, not consumers.** Run several and each hears
  everything; nothing is stored server-side about them, which is what makes
  that possible.
- With `playback.backend: null` on the server, `speaking` means "handed to
  listeners". If you leave the server's own playback on instead, that works
  too — the listener is then a best-effort echo, slightly behind it.
- A listener reconnects with backoff when the server restarts, and says so
  once rather than in a loop.
- `--config` points at a config file for the *local* playback settings, if you
  want to pin the player command on the laptop.

**This is the topology that most needs `server.auth_token`.** A gateway on
`0.0.0.0` with no token lets anyone on the network make your laptop talk.

## Running as a service (optional)

The install script sets either of these up for you — `install.sh --service`
(or answering yes to *"Start the gateway automatically when you log in?"*)
writes the unit or the agent, loads it, and `--uninstall` removes it again.
Both are **user** services: no `sudo`, nothing outside your home directory.
The rest of this section is the by-hand equivalent.

### systemd (Linux)

`~/.config/systemd/user/tts-daemon.service`:

```ini
[Unit]
Description=TTS Daemon

[Service]
ExecStart=%h/.local/bin/tts-daemon serve
Restart=on-failure

[Install]
WantedBy=default.target
```

```sh
systemctl --user daemon-reload
systemctl --user enable --now tts-daemon
```

(Adjust `ExecStart` to wherever pip installed the script: `which tts-daemon`.)

### launchd (macOS)

`~/Library/LaunchAgents/io.github.dmgiulioromano.tts-daemon.plist`:

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN"
  "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>io.github.dmgiulioromano.tts-daemon</string>
  <key>ProgramArguments</key>
  <array><string>/usr/local/bin/tts-daemon</string><string>serve</string></array>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>EnvironmentVariables</key>
  <dict><key>PATH</key>
    <string>~/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin</string></dict>
  <key>StandardOutPath</key><string>~/Library/Logs/tts-daemon.log</string>
  <key>StandardErrorPath</key><string>~/Library/Logs/tts-daemon.log</string>
  <key>ProcessType</key><string>Interactive</string>
</dict></plist>
```

Use the absolute path to *your* `tts-daemon` (`which tts-daemon`; pipx, a venv
and `pip --user` each put it somewhere different) and expand `~` — launchd does
not. The explicit `PATH` matters: an agent inherits a minimal one that contains
neither `~/.local/bin` nor Homebrew, so without it the daemon starts but cannot
find `piper`.

```sh
launchctl bootstrap gui/$(id -u) \
  ~/Library/LaunchAgents/io.github.dmgiulioromano.tts-daemon.plist
launchctl print gui/$(id -u)/io.github.dmgiulioromano.tts-daemon   # status
tail -f ~/Library/Logs/tts-daemon.log                              # logs
```

`bootstrap`/`bootout` are the current spelling; `launchctl load` is deprecated.
To stop and remove it:

```sh
launchctl bootout gui/$(id -u)/io.github.dmgiulioromano.tts-daemon
rm ~/Library/LaunchAgents/io.github.dmgiulioromano.tts-daemon.plist
```

Reloading after an edit is the same two steps in order: `bootout`, then
`bootstrap` (bootstrapping a label that is already loaded is an error, not a
reload).

## Security note

By default the gateway has no authentication; anyone who can reach the port
can make your speakers talk (and submit text to your TTS engine). The default
bind of `127.0.0.1` keeps it private to your machine.

Before you change `server.host` to bind beyond localhost, set a bearer token
so `/v1` requires `Authorization: Bearer <token>`:

```sh
TTS_DAEMON__SERVER__AUTH_TOKEN="$(openssl rand -hex 32)" \
  TTS_DAEMON__SERVER__HOST=0.0.0.0 tts-daemon serve
```

See [configuration.md](configuration.md#authentication) for the details
(query-param token for browsers, CLI/client `--token`, the startup warning).
Restrict `server.cors_origins` too when you expose the gateway.

## Uninstall

If you used the install script, let it clean up (it also removes the systemd
unit or launchd agent, and leaves your data untouched unless you add `--purge`,
which additionally deletes `~/Library/Logs/tts-daemon.log` on macOS):

```sh
curl -fsSL https://raw.githubusercontent.com/DMGiulioRomano/TTS-Daemon/main/scripts/install.sh | sh -s -- --uninstall
```

Or by hand:

```sh
pip uninstall tts-daemon     # or: pipx uninstall tts-daemon
rm -rf ~/.config/tts-daemon ~/.local/share/tts-daemon ~/.cache/tts-daemon
```
