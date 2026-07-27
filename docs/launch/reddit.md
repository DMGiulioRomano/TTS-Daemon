# Reddit

Three subreddits, three genuinely different angles — do not cross-post one
text. Space them out (see the schedule in [`README.md`](README.md)). Read each
sub's rules the morning you post; self-promotion policies change.

Every post discloses authorship in the first line. Flair as **Self-hosted** /
**Project** / **Show-off** where the sub offers it.

---

## r/selfhosted

**Angle:** one speech service for the whole homelab. Docker front and center.

**Title**

```
tts-daemon: one local text-to-speech server for all your boxes, scripts and dashboards
```

**Body**

> I built this because my homelab had no voice. Notifications went to my phone,
> alerts went to a dashboard nobody was looking at, and the one thing that
> would have actually reached me across the room — saying it out loud — meant
> gluing a TTS engine into every script separately.
>
> tts-daemon is a small self-hosted server that speaks text you POST to it. One
> daemon, one API, and everything else just sends it a sentence.
>
> ```
> docker run --rm -p 5111:5111 ghcr.io/dmgiulioromano/tts-daemon
> curl -X POST localhost:5111/v1/speak -H 'content-type: application/json' \
>   -d '{"text": "Backup finished"}'
> ```
>
> The image is multi-arch, so a Raspberry Pi works. It bakes in the Piper
> engine and a voice, so it synthesizes on the first request with nothing else
> installed.
>
> What makes it more than a `curl` wrapper around an engine:
>
> - **A real speech queue.** Messages play in order instead of talking over
>   each other, and `"interrupt": true` cuts in when something is urgent.
>   `POST /v1/stop` silences everything.
> - **Six interchangeable engines.** Piper and Kokoro run fully offline;
>   edge-tts gives you hundreds of Microsoft neural voices with no API key;
>   OpenAI and ElevenLabs are there if you want to pay for them. Same API for
>   all of them, chosen per request or per config line.
> - **Nothing leaves the box** with a local engine. It binds to `127.0.0.1` by
>   default, and there's optional bearer-token auth for when you inevitably
>   bind it to `0.0.0.0` for the LAN.
> - Repeated phrases are cached on disk, so "Backup finished" is instant after
>   the first time.
>
> A container has no sound device, so in Docker it runs in API mode and returns
> the audio; the docs cover passing your host's audio through if you want the
> container itself to speak. Running it directly with pipx is the simpler path
> for a desktop.
>
> MIT, Python, five runtime dependencies. Repo and docs:
> https://github.com/DMGiulioRomano/TTS-Daemon
>
> Audio samples (GitHub can't play audio in a README):
> https://dmgiulioromano.github.io/TTS-Daemon/samples/
>
> Happy to answer questions — I'm the author.

---

## r/LocalLLaMA

**Angle:** give your local AI stack a voice; the OpenAI-compatible endpoint
means it drops into what you already run.

**Title**

```
tts-daemon: a local speech server with an OpenAI-compatible /v1/audio/speech endpoint
```

**Body**

> Author here. I kept wiring TTS into local LLM setups by hand and getting
> locked into whichever engine I'd picked that month, so I split the engine out
> from the plumbing.
>
> tts-daemon is a local daemon that owns the speaking. The part relevant here:
> it implements OpenAI's speech endpoint, so anything already calling OpenAI
> for TTS works against it by changing one line.
>
> ```python
> from openai import OpenAI
> client = OpenAI(base_url="http://127.0.0.1:5111/v1", api_key="unused")
> client.audio.speech.create(model="tts-1", input="Hello", voice="alloy")
> # → synthesized locally by Piper, or Kokoro, or whatever you configured
> ```
>
> Engines are plugins behind a three-method interface, discovered via entry
> points, so adding one doesn't touch the server. Shipping now: **Piper** and
> **Kokoro** (fully local, offline), **edge-tts** (free Microsoft neural voices,
> no key), **OpenAI** and **ElevenLabs** (if you want cloud), plus a
> dependency-free beep provider so a fresh install audibly works before you
> download a single model. `tts-daemon download kokoro` fetches the Kokoro
> model and voices for you.
>
> Beyond synthesis it does the things a chat UI actually needs: a speech queue
> so replies don't talk over each other, `interrupt` so a new generation cuts
> off the last one mid-sentence, sentence-level pipelining so a long answer
> starts speaking at the first sentence instead of after the whole thing
> synthesizes, and a WebSocket/SSE event stream so a UI can follow what's being
> spoken.
>
> With a local engine nothing leaves the machine. The cloud providers are
> opt-in, never selected automatically, and documented as sending your text to
> a third party.
>
> https://github.com/DMGiulioRomano/TTS-Daemon — MIT, `pip install tts-daemon`,
> five runtime dependencies. There's a browser userscript included that reads
> ChatGPT/Claude/Gemini replies aloud as they arrive, which is the setup I use
> daily.

---

## r/Python

**Angle:** the code. This crowd stars for architecture, tests, and restraint
with dependencies — lead with those, not with features.

**Title**

```
A local TTS server where the engines are plugins: what I learned keeping FastAPI out of the core
```

**Body**

> I wrote tts-daemon to give my terminal and browser a voice, but the part
> worth posting to r/Python is how it's put together — I tried to keep the
> discipline I usually only manage at work.
>
> **The core doesn't know the web exists.** `core/` has the utterance model,
> the playback queue and the service. No FastAPI import reaches it; the HTTP
> and WebSocket layers are adapters at the edge. The practical payoff was
> testability: the queue's concurrency tests drive a fake player and a blocking
> provider directly, with no ASGI client anywhere.
>
> **Engines are entry points, not `if` branches.** A provider implements three
> methods — `synthesize`, `voices`, `availability` — and registers under the
> `tts_daemon.providers` group. Six ship in-tree, but a provider in your own
> package is discovered identically and the server never learns its name.
> `availability()` returning a *reason* rather than a bool turned out to be the
> best small decision in the project: every "why isn't this working" becomes a
> sentence the user can act on ("piper binary not found — pip install
> piper-tts") instead of a missing entry in a list.
>
> **Five runtime dependencies** (FastAPI, uvicorn, pydantic, PyYAML,
> websockets) and it stays that way. The OpenAI and ElevenLabs providers speak
> HTTP with stdlib `urllib` rather than pulling in two SDKs; the heavy local
> engine is an optional extra with a lazy import, so installing the server
> never installs ONNX Runtime.
>
> **One worker thread, and the locking rules are written down.** Speech is
> inherently serial, so the queue is a single worker; `docs/architecture.md`
> states which lock is held across which call, because I've been the person
> who added a feature to someone else's threaded code without knowing that.
> Sentence pipelining — synthesizing the next sentence while the current one
> plays — was added inside those rules, with a one-slot executor owned by the
> worker rather than a second thread.
>
> **406 tests, all hermetic**: no network, no sound device, no reading your
> real config or cache. Enforcing that caught a genuine bug — the edge-tts
> provider was reaching Microsoft during test runs on machines where the extra
> happened to be installed.
>
> The bug I'm least proud of and most glad I hit: WebSockets worked in every
> test and failed for every real user. `TestClient` speaks WebSocket in-process,
> while plain `uvicorn` ships no WebSocket implementation — so the test suite
> could never see the handshake it was rejecting in production. There's now a
> test that asserts the dependency is installed, which feels silly and isn't.
>
> Code: https://github.com/DMGiulioRomano/TTS-Daemon (MIT). Criticism of the
> architecture is genuinely welcome — that's why I'm posting it here.

---

## r/commandline (optional, low effort, decent fit)

If the week goes well, the CLI angle plays there: `tts-daemon speak "..."`,
the shell aliases in `examples/`, and the `curl -N /v1/events` stream. Reuse
the r/selfhosted body, cut the Docker section, lead with the terminal.
