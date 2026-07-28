# Pre-drafted answers

Read these before launching so they come out as yours, not as a script. Every
answer follows the same shape: concede what's true, then say what you did
instead. Nothing here oversells — a caught exaggeration on HN costs more than
the feature was worth.

---

### "Why not just use speech-dispatcher?"

The one that will come up first, from someone who knows Linux audio well.
Don't dismiss it.

> speech-dispatcher is good at what it does and I'm not trying to replace it on
> a Linux desktop. Two things pushed me elsewhere. It talks over a local socket
> with no network API, so a browser userscript, a remote script, or a tool on
> another machine can't reach it — that was my actual use case. And it's Linux
> only, while I wanted the same setup on macOS.
>
> What I kept from it is the idea that queueing and interrupting belong in a
> daemon rather than in every client. If you're on Linux only and speaking from
> local processes, speech-dispatcher is probably the better fit and I'd say so.

---

### "Does my text leave my machine?"

> With a local engine — Piper, Kokoro, or the built-in beep provider — no.
> Nothing is sent anywhere and it works with the network off.
>
> Three of the six providers are cloud: edge-tts (Microsoft), OpenAI, and
> ElevenLabs. Those send your text to that vendor, which is documented on every
> page that mentions them. None of them is ever selected automatically — the
> `auto` default resolves to a local engine only, so you have to explicitly ask
> for a cloud provider to reach one.
>
> The server binds to `127.0.0.1` by default.

---

### "Why a daemon instead of a library I can import?"

> Because the state that matters is shared. Speech is serial — one thing plays
> at a time — so "what's speaking now", "what's queued", and "stop everything"
> have to live somewhere that every client can see. Three tools importing a
> library each get their own queue and shout over each other.
>
> There is a library in there: a zero-dependency Python client. But the queue
> lives in one process on purpose.

---

### "Windows?"

> CI runs the suite on Windows and there's a `winsound` playback fallback, so
> it should work. But I develop on macOS and Linux and I don't have a Windows
> machine to dogfood on, so I'd call it supported-but-not-battle-tested. Bug
> reports from Windows users are the fastest way to change that.

Do not claim more than this. If it breaks for someone and you'd promised
first-class support, that's the comment everyone remembers.

---

### "Streaming? Time-to-first-audio?"

> Two layers. By default there's sentence-level pipelining: a long text is
> split into sentences and the first one starts playing while the second
> synthesizes, so a paragraph starts speaking in about the time one sentence
> takes rather than the whole thing. For short notifications, Piper is fast
> enough that it doesn't matter, and repeated phrases come back from the cache
> instantly.
>
> Under that there's real provider-level streaming (`speech.streaming.enabled`,
> opt-in for now): Piper writes raw PCM to stdout as it generates, and the
> gateway pipes it straight into the player, so even a single long sentence
> starts playing early. It's an optional provider capability — engines that
> can't stream keep returning complete clips and are unaffected.

---

### "How does the audio quality compare to ElevenLabs / OpenAI?"

> Piper is worse and it's not close — it's a small offline model and it sounds
> like one. Kokoro is noticeably better while still running locally on CPU.
> If you want the cloud quality, ElevenLabs and OpenAI are both supported and
> you can switch per request; the point of the project is that the choice stays
> yours instead of being baked in.
>
> There are samples for the local voices here so you can judge for yourself:
> https://dmgiulioromano.github.io/TTS-Daemon/samples/

---

### "Isn't this just a wrapper around Piper?"

> The synthesis is Piper's, yes. What's mine is everything around it: the
> queue with interruption, one API that outlives the engine choice, the
> event stream, the cache, and the integrations. If you only ever want to
> synthesize one file from one engine, `piper` on its own is the right tool
> and this adds nothing.

---

### "Can it read a webpage / my ebooks / my terminal output?"

> A webpage, yes — there's a browser userscript included: select text, Alt+S,
> and it speaks. It can also auto-read new chat replies on ChatGPT, Claude and
> Gemini as they arrive. Terminal output, yes — pipe it to `tts-daemon speak`.
> Ebooks, not out of the box; you'd extract the text yourself and POST it, and
> the sentence pipelining is what makes long text tolerable.

---

### "Security — you're telling people to bind this to 0.0.0.0?"

> The default is loopback and the docs push you to keep it there. If you do
> bind wider there's optional bearer-token auth (`server.auth_token`) covering
> every `/v1` route including the WebSocket and SSE streams, with constant-time
> comparison, and the server logs a warning at startup if you're on a
> non-loopback interface with no token set.
>
> `/health` stays open on purpose so a container healthcheck works.

---

### "How do I add my own engine?"

> Implement three methods — `synthesize`, `voices`, `availability` — and
> register the class under the `tts_daemon.providers` entry-point group. It can
> live entirely in your own package; the server discovers it and never needs a
> change. `docs/providers.md` walks through it, and the `tone` provider is
> about a hundred readable lines if you'd rather read one than a guide.

---

### "Is this AI-generated slop?"

Increasingly common and worth answering plainly rather than indignantly.

> I used Claude Code heavily on it — which is on-brand, since the whole thing
> exists so Claude Code could talk to me. The architecture, the API design, and
> what to refuse to build were mine, and I reviewed every line that landed.
> Judge the result: 406 hermetic tests, five runtime dependencies, and
> documented threading rules are the parts I'd point at.

---

### "License? Can I use this commercially?"

> MIT, yes. Note that the engines have their own licenses — Piper's models in
> particular have per-voice licenses worth checking if you're shipping
> something commercial.

---

## Two questions you should not answer

- **"Roadmap for feature X?"** — if it isn't in the issue tracker, don't
  promise it in a comment. "Not planned, but open an issue and let's see if
  anyone else wants it" is a complete answer.
- **Anything about a competitor's quality or motives.** Compare on facts you
  can point at in your own repo, and stop there.
