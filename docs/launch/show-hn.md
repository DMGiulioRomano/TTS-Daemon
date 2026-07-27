# Show HN

Post Tue–Thu, ~14:00–16:00 UTC. Submit the **repository URL**, not the docs
site. Then post the first comment yourself, immediately.

## Title

```
Show HN: TTS Daemon – local text-to-speech server with swappable engines
```

80 characters, within HN's limit. Rules it respects: starts with `Show HN:`,
no marketing adjectives, no exclamation mark, says what it is rather than how
good it is. Alternatives if you want a different emphasis:

```
Show HN: A local TTS server with a speech queue and interchangeable engines
Show HN: Give your terminal, browser and editor one local voice
```

Avoid anything shaped like "the best" or "finally". HN's title editors strip
those and the crowd punishes them.

## First comment (post immediately, from your own account)

> Author here.
>
> This started because I wanted Claude Code to talk to me while it worked, and
> every option was a dead end: `say` is macOS-only, `speech-dispatcher` has no
> network API so a browser or a remote script can't reach it, and wiring a
> TTS engine directly into each tool means redoing the work for every tool and
> being locked to that engine forever.
>
> So the engine became a plugin and the speech became a service. One daemon on
> `127.0.0.1`, one API, and everything that wants to talk — a shell script, a
> browser userscript, a Claude Code hook, an editor — sends it text.
>
> The architecture, briefly:
>
> - A framework-free core: an utterance model, a playback queue on a single
>   worker thread, and a service that ties them together. No FastAPI import
>   anywhere in it.
> - Engines are providers behind a three-method interface (`synthesize`,
>   `voices`, `availability`), discovered through a Python entry-point group —
>   so a provider can live in your own package and the server never learns
>   about it. Six ship: Piper and Kokoro (local), edge-tts (free cloud),
>   OpenAI and ElevenLabs (paid cloud), and a dependency-free `tone` provider
>   that beeps the text so a fresh install audibly works before you install
>   any engine at all.
> - Players are adapters too (`paplay`/`ffplay`/`afplay`/`winsound`), picked by
>   audio format.
> - FastAPI sits at the edge: REST, a WebSocket, and an SSE stream you can
>   watch with `curl -N localhost:5111/v1/events`.
>
> The part I use most is the queue. Utterances play in order, `interrupt: true`
> cancels whatever is speaking and jumps the line, and `POST /v1/stop` shuts
> the room up — which turns out to be the thing you actually want when a build
> finishes while a long paragraph is being read to you.
>
> There's also an OpenAI-compatible `POST /v1/audio/speech`, so anything
> already speaking to OpenAI's TTS works by changing `base_url`, locally and
> for free.
>
> ```
> pip install tts-daemon && tts-daemon serve
> # or: docker run --rm -p 5111:5111 ghcr.io/dmgiulioromano/tts-daemon
> ```
>
> Five runtime dependencies, MIT, Python 3.10+, Linux/macOS/Windows.
>
> Honest limits: playback is server-side, so it speaks on the machine the
> daemon runs on (in a container there's no sound device — it runs in API mode
> and hands you a WAV). There's no streaming synthesis yet; long texts are
> pipelined sentence by sentence so they start fast, but a provider still
> returns whole clips. And Piper's voice quality is what it is — good, not
> ElevenLabs.
>
> Happy to answer anything about the provider interface, the threading, or why
> I didn't just use speech-dispatcher.

Trim it if it feels long on the day — the architecture bullets are the part
that earns HN's attention, the origin story is the part you can cut.

## While the thread is live

- Refresh every few minutes for the first hour, then every 15 for three more.
- Answer the technical questions first; they set the tone of the thread.
- Link the audio recording (not the GIF) the first time someone asks how it
  sounds. Have the URL in your clipboard before you post.
- If someone reports a bug, file it during the thread and reply with the issue
  link. It is the single most credibility-earning move available to you.
- Do not reply to a hostile comment within the first minute of reading it.

## What will get pushed back on

Keep [`faq.md`](faq.md) open in a tab. The four that will certainly come:
why not speech-dispatcher, does my text leave the machine, why a daemon
instead of a library, and Windows support.
