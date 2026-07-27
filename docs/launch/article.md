# Article draft — "Giving my terminal a voice"

For dev.to (canonical), cross-postable to Hashnode and a personal blog. Publish
a few days **after** the launch threads, so it has something to link back to.

Tutorial-shaped on purpose: the reader should have something speaking on their
machine by the third code block. The project link earns its place by being the
thing they just used, not by being asked for.

**Tags:** `python`, `showdev`, `opensource`, `tutorial` (dev.to allows four).

**Cover image:** the playground screenshot (`assets/playground.png`), or a
still from the demo GIF.

---

## Giving my terminal a voice

I spend a lot of time watching a coding agent work. It compiles, it edits, it
asks whether it may run a command, and every so often it finishes and waits for
me — while I'm across the room making coffee, learning nothing about any of it.

The fix is obvious and old: have the computer say it out loud. Getting there
was not.

### Three dead ends

**`say`** works beautifully and only on macOS. Half my machines are Linux.

**`espeak` / `piper` on the command line** synthesize a file and play it. Fine
for one message. Not fine when two arrive at once — they talk over each other,
because a CLI has no idea another instance is speaking. And there's no way to
stop one mid-sentence when something more important comes in.

**`speech-dispatcher`** actually solves the queueing, and is the right answer if
you're on a Linux desktop speaking from local processes. But it talks over a
local socket with no network API, so the browser tab where I wanted a
userscript to read things aloud can't reach it, and neither can a script on
another machine.

There was a fourth option I kept almost taking: wire Piper directly into the
agent hook and move on. I'd have finished that evening. I'd also have been
locked into Piper in that one tool, and I'd have done it again the next time
something else needed to talk.

So: what if the speaking were a service?

### One daemon, many mouths

The shape that fell out is a small local server. It owns the audio device and
the queue; everything else just sends it text.

```sh
pip install tts-daemon
tts-daemon serve
```

That's the whole setup. It starts on `127.0.0.1:5111` and it already speaks —
with no TTS engine installed, a built-in dependency-free provider beeps the
text instead of pronouncing it. It sounds ridiculous, and it means you find out
your audio stack works before you spend twenty minutes downloading a voice
model. Every "just install this first" step you make someone take before they
hear *anything* is a step some of them don't come back from.

From another terminal:

```sh
tts-daemon speak "It works"
```

You should hear something. Now give it a real voice:

```sh
pip install piper-tts
tts-daemon download en_US-lessac-medium
tts-daemon speak "Now with an actual voice"
```

The daemon notices the engine appeared and starts using it — the default
provider is `auto`, which resolves to whatever local engine is actually
available and falls back to beeping.

### The part I didn't know I needed

Here's the API:

```sh
curl -X POST localhost:5111/v1/speak \
  -H 'content-type: application/json' \
  -d '{"text": "Tests passed"}'
```

Queue two of those and they play in order, one after another, instead of
overlapping into noise. That much I expected.

What I didn't expect was how much I'd use this:

```sh
curl -X POST localhost:5111/v1/speak \
  -H 'content-type: application/json' \
  -d '{"text": "Build failed", "interrupt": true}'
```

`interrupt` cancels whatever is speaking — mid-word — and says this instead.
When a long paragraph is being read to you and the build breaks, you want to
know *now*, not in ninety seconds. After a week with it, text-to-speech without
a queue and an interrupt felt broken to me, the way a shell without job control
would.

And because it's a server, you can watch it work:

```sh
curl -N localhost:5111/v1/events
```

```
: connected
event: utterance.queued
event: utterance.synthesizing
event: utterance.speaking
event: utterance.finished
```

That's Server-Sent Events — no client library, no WebSocket handshake, just a
socket you can leave open in a spare terminal. (There's a WebSocket too, which
is what the built-in web playground at `http://127.0.0.1:5111/` uses to show
the queue filling and draining live.)

### Making the agent talk

The original goal. Claude Code fires hooks on events, so the hook posts to the
daemon:

```json
{
  "hooks": {
    "Stop": [{ "hooks": [{ "type": "command",
      "command": "python3 ~/.claude/hooks/claude_code_speak.py" }] }],
    "Notification": [{ "hooks": [{ "type": "command",
      "command": "python3 ~/.claude/hooks/claude_code_speak.py" }] }]
  }
}
```

The script ships with the project. It strips markdown — nobody wants to hear
"backtick def main backtick" — and speaks the reply when Claude stops, and the
notification when Claude wants permission. That second one is the one that
changed my day: I can walk away, and the room tells me when I'm needed.

The same idea in a browser: there's a userscript that speaks any selected text
with Alt+S, and can auto-read new replies on ChatGPT, Claude and Gemini as they
stream in.

### Keeping the engine swappable

The design decision I'd defend hardest: an engine is a plugin, not a branch in
the code.

A provider implements three methods:

```python
class MyProvider(TTSProvider):
    name = "myengine"

    def synthesize(self, request: SynthesisRequest) -> AudioClip: ...
    def voices(self) -> list[Voice]: ...
    def availability(self) -> Availability: ...
```

…and registers itself under a Python entry-point group:

```toml
[project.entry-points."tts_daemon.providers"]
myengine = "my_package.provider:MyProvider"
```

Install your package and the daemon finds it. The server has no idea your
engine exists and doesn't need a line of change to use it.

Six engines ship this way: Piper and Kokoro run fully offline, edge-tts gives
you hundreds of Microsoft neural voices without an API key, OpenAI and
ElevenLabs are there if you want to pay for quality, and the beep provider
keeps the whole thing testable and honest. Picking one is a config line, or a
field in a single request:

```sh
curl -X POST localhost:5111/v1/speak \
  -H 'content-type: application/json' \
  -d '{"text": "Read by a different engine", "provider": "edge"}'
```

The third method, `availability()`, is the one I'd steal for other projects. It
doesn't return a boolean — it returns a *reason*:

```console
$ tts-daemon providers
  edge       unavailable (edge-tts is not installed; install it with: pip install 'tts-daemon[edge]')
  kokoro     unavailable (kokoro-onnx is not installed; install it with: pip install 'tts-daemon[kokoro]')
  piper      unavailable (piper binary 'piper' not found on PATH (install piper, or set providers.piper.binary))
* tone       available
```

Every "why isn't this working" turns into a sentence with the fix in it. It
costs nothing and it eliminated an entire category of issue.

### What it cost

Five runtime dependencies: FastAPI, uvicorn, pydantic, PyYAML, websockets.
That's a constraint I enforced, not an accident. The OpenAI and ElevenLabs
providers speak HTTP with the standard library rather than pulling in two
vendor SDKs. The heavy local engine is an optional extra with a lazy import, so
installing the server never installs ONNX Runtime on a machine that won't use
it.

The core — the utterance model, the queue, the service — has no web framework
import in it at all. FastAPI is an adapter at the edge. The payoff showed up in
the tests: the concurrency tests drive the queue directly with a fake player
and a deliberately slow provider, no ASGI client involved, and they're fast and
boring. 406 of them, none touching the network, your sound device, your real
config, or your cache.

Enforcing that hermeticity caught a real bug, too: the edge-tts provider was
quietly calling Microsoft during test runs on machines where the optional extra
happened to be installed.

And my favourite failure, the one worth the whole post: WebSockets passed every
test and failed for every real user. Starlette's `TestClient` speaks WebSocket
in-process, while plain `uvicorn` ships no WebSocket implementation at all — so
the suite could never observe the handshake production was rejecting. There is
now a test that asserts the dependency is installed. It looks like a silly
test. It is not a silly test.

### Try it

```sh
pip install tts-daemon && tts-daemon serve
# or
docker run --rm -p 5111:5111 ghcr.io/dmgiulioromano/tts-daemon
```

Then open `http://127.0.0.1:5111/` and type something.

The code is MIT: **https://github.com/DMGiulioRomano/TTS-Daemon**

You can hear the local voices before installing anything —
[audio samples](https://dmgiulioromano.github.io/TTS-Daemon/samples/) — because
GitHub still can't play audio in a README, which for a text-to-speech project
is its own small joke.

If you write a provider for an engine I haven't covered, I'd like to see it.

---

## Notes for publishing

- **Do not** paste the Show HN comment in here; the overlap is fine but the
  register is different. The article teaches, the HN comment explains.
- Verify every command in a clean venv the morning you publish. A tutorial
  whose second command fails is worse than no tutorial.
- If the article does well, the follow-up that writes itself is a deep dive on
  the threading model and the pipelining — r/Python responded to that angle.
