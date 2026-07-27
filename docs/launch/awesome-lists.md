# Awesome-list submissions

Do these **last**, after the launch week. Most of these lists want a project
with some evidence of life — a release, recent commits, some stars — and a
rejected PR is hard to re-open. Read each list's `CONTRIBUTING.md` on the day;
the rules below drift.

Universal rules across all of them:

- One project per PR, alphabetical order within the section, match the
  surrounding entry format character for character.
- Description in the imperative or as a noun phrase, no first person, no
  marketing adjectives ("blazing fast", "the best"), no trailing period unless
  the list uses them.
- Disclose that you are the author in the PR description.
- Never open the same PR on two lists in the same hour from the same account.

---

## awesome-selfhosted

The highest-value one and the strictest. Requirements, all of which
tts-daemon meets at `v0.2.1` — verify before submitting:

- [x] Open-source with a clear license (MIT)
- [x] Actively maintained (commits within the last months)
- [x] A tagged release, not just a `main` branch
- [x] Documentation covering installation
- [x] A demo or screenshots — `assets/demo.gif`, the playground screenshot, and
      the samples page
- [ ] **Not brand new.** The list generally rejects projects less than a few
      months old or with very few stars. If it's rejected on age, that's not a
      quality judgement — wait and resubmit.

Section: `Software / Communication - Custom Communication Systems`, or
`Automation`. Read the list first and pick where a reader would actually look.

**Entry** (their format: name, description, demo/source links, license,
language):

```markdown
- [tts-daemon](https://github.com/DMGiulioRomano/TTS-Daemon) - Local text-to-speech server with a speech queue and interchangeable engines (Piper, Kokoro, edge-tts, cloud), exposing HTTP, WebSocket and OpenAI-compatible APIs. ([Demo](https://dmgiulioromano.github.io/TTS-Daemon/samples/), [Source Code](https://github.com/DMGiulioRomano/TTS-Daemon)) `MIT` `Python`
```

They also require an entry in `awesome-selfhosted-data` (the list is generated
from YAML now, not edited directly) — check which repo is authoritative when
you submit.

---

## awesome-tts / awesome-speech

Several lists compete under these names and the quality varies; submit to the
one that is actually maintained (check the last commit date, not the star
count). Section: servers/tools rather than models.

```markdown
- [tts-daemon](https://github.com/DMGiulioRomano/TTS-Daemon) - Self-hosted TTS server with pluggable engines, a speech queue with interruption, and an OpenAI-compatible endpoint.
```

---

## awesome-fastapi

Section: `Open Source Projects / Full-stack` or `Utilities`. This list cares
that the project is a *good example of FastAPI usage*, so the description
should say something about the code, not the product.

```markdown
- [tts-daemon](https://github.com/DMGiulioRomano/TTS-Daemon) - Text-to-speech server keeping FastAPI at the edge: a framework-free core with a threaded playback queue, plus REST, WebSocket and SSE transports.
```

---

## awesome-python

A long shot — it is enormous, selective, and slow. Submit only if the project
has real traction after launch week. Section: `Audio`.

```markdown
* [tts-daemon](https://github.com/DMGiulioRomano/TTS-Daemon) - Local text-to-speech server with pluggable engines and a speech queue.
```

Note the `*` bullet: awesome-python uses asterisks, not hyphens. Getting this
wrong is an instant close.

---

## Piper / Home Assistant community

Not lists — communities with a large existing Piper user base, so the fit is
better than the reach suggests.

- **Piper ecosystem discussions**: a comment describing tts-daemon as a
  *consumer* of Piper, not a competitor. Say plainly that Piper does the
  synthesis and this adds a queue and an API around it.
- **Home Assistant forum**: many Piper users are there for TTS notifications.
  The angle is the HTTP API and the queue, and the honest caveat is that
  there's no HA integration yet — if someone wants one, that's a great first
  contribution and worth saying so.

Do not post to either until you've answered comments on the main launch
threads; these communities check whether you're present before adopting
anything.
