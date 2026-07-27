# lobste.rs and X

## lobste.rs

Smaller than HN and stricter. You need an invite to post, and self-promotion is
tolerated only with the `show` tag and an authored-by disclosure. If you have
no account, skip it rather than asking strangers for an invite the week you
launch.

**URL:** the repository.

**Tags:** `show`, `python`, `audio` (pick at most three; `show` is mandatory
for your own work).

**Comment (required for `show` posts):**

> I wanted my terminal and my browser to speak, and every route was either
> platform-locked (`say`), unreachable over the network (`speech-dispatcher`),
> or a commitment to one TTS engine forever. So the engine became a plugin
> behind a three-method interface and the speech became a daemon with a queue.
>
> The design constraint I enjoyed most was keeping the framework out of the
> core: the utterance model, the queue and the service have no FastAPI import,
> which is why the concurrency tests can drive the queue directly with a fake
> player instead of going through an ASGI client. The other one was refusing
> dependencies — the two cloud providers talk HTTP with stdlib `urllib` rather
> than pulling in vendor SDKs, so the server still installs with five runtime
> dependencies.
>
> Written in Python, MIT. Six engines ship, local and cloud; a beep provider
> with no dependencies means a fresh install makes a sound before you've set
> anything up.

lobsters rewards the engineering angle and punishes anything that reads like a
product announcement. Do not paste the Reddit body here.

---

## X / Twitter thread

Post when the audio recording exists — a thread about a speech project with no
audio in it is wasted. Video in tweet 1; it autoplays, links don't.

**1/**

> My terminal talks to me now.
>
> tts-daemon: a local text-to-speech server with a real speech queue and
> interchangeable engines. Nothing leaves your machine.
>
> `pip install tts-daemon`
>
> [60-second video with audio]

**2/**

> The problem it solves: every tool that wants to speak has to pick a TTS
> engine and wire it in, then you're locked to that engine everywhere.
>
> Here the engine is a plugin. Six ship — Piper and Kokoro run offline,
> edge-tts is free with no API key, OpenAI and ElevenLabs if you want to pay.
>
> Switching is one line.

**3/**

> The feature I didn't expect to care about: interrupt.
>
> A build finishes while a long paragraph is being read to you, and
> `"interrupt": true` cuts it off mid-word and speaks the important thing.
>
> Once you have it, TTS without a queue feels broken.
>
> [short clip of an interrupt]

**4/**

> It also implements OpenAI's speech endpoint.
>
> Point any OpenAI TTS client at `http://127.0.0.1:5111/v1` and it synthesizes
> locally, for free, with no code change.
>
> ```python
> client = OpenAI(base_url="http://127.0.0.1:5111/v1", api_key="unused")
> client.audio.speech.create(model="tts-1", input="Hello", voice="alloy")
> ```

**5/**

> Included: a browser userscript that reads any selected text — and auto-reads
> new ChatGPT/Claude/Gemini replies as they arrive — plus a Claude Code hook so
> your coding agent speaks.
>
> [playground screenshot or hook GIF]

**6/**

> MIT, Python 3.10+, five runtime dependencies, 406 hermetic tests.
> Linux, macOS, Windows.
>
> https://github.com/DMGiulioRomano/TTS-Daemon
>
> Hear the voices before installing anything:
> https://dmgiulioromano.github.io/TTS-Daemon/samples/

Reply to your own thread with the Show HN link once that's up — it sends people
to the discussion instead of splitting it.

**Hashtags:** at most two, at the end of the last tweet only. `#opensource`
plus `#selfhosted` or `#Python`. More than that reads as spam.
