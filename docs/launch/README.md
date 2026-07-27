# Launch kit

Everything for the coordinated launch described in
[issue #8](https://github.com/DMGiulioRomano/TTS-Daemon/issues/8), written out
so launch day is copy, paste, and answer comments — not drafting under time
pressure.

| File | What it is |
| --- | --- |
| [`show-hn.md`](show-hn.md) | Show HN title, the author's first comment, and the HN-specific rules |
| [`reddit.md`](reddit.md) | Per-subreddit posts: r/selfhosted, r/LocalLLaMA, r/Python |
| [`lobsters-and-x.md`](lobsters-and-x.md) | lobste.rs submission and the X/Twitter thread |
| [`article.md`](article.md) | Draft of the dev.to article, "Giving my terminal a voice" |
| [`awesome-lists.md`](awesome-lists.md) | Submission entries + each list's rules |
| [`faq.md`](faq.md) | Pre-drafted answers to the questions that will be asked |

Every claim in these drafts is checked against the code at `v0.2.1`. If you
change what the project does, the copy is wrong until you fix it here too.

## The gate

Issue #8 says: do not launch before the README revamp, the demo GIF, PyPI,
Docker, and the web playground are done. Status as of `v0.2.1`:

| Gate | Status |
| --- | --- |
| README as a conversion funnel (#2) | ✅ hero, badges, install-first, comparison table |
| Demo GIF + samples page (#3) | ✅ `assets/demo.gif`, `assets/hook.gif`, `docs/samples/` |
| PyPI (#4) | ✅ `pip install tts-daemon` → 0.2.1 |
| Docker (#5) | ✅ `ghcr.io/dmgiulioromano/tts-daemon`, amd64 + arm64 |
| Web playground (#9) | ✅ served at `/` |

The gate is open. What is **not** done, and should be before you post:

- [ ] **Verify GitHub Pages is live** at
      <https://dmgiulioromano.github.io/TTS-Daemon/samples/>. The README links
      it as "🔊 Hear it" — the most clicked link on the page for a TTS project,
      and the only way an HN reader hears anything. A 404 here wastes the launch.
- [ ] **The 60–90 s screen recording with audio.** GIFs are mute; the single
      most convincing artifact for a speech project is audio. Record: `serve` →
      `speak` → an `interrupt` cutting a sentence mid-word → the playground →
      switching provider mid-session. Upload unlisted to YouTube or asciinema
      with an audio track, and link it in the first comment everywhere.
- [ ] **Repo settings** left over from #7: description, topics, social-preview
      image (1280×640), Discussions enabled, roadmap issue pinned. The social
      preview is what every shared link renders as — do this one first.
- [ ] **Confirm the enforcement contact** in `CODE_OF_CONDUCT.md` is an address
      you actually read.
- [ ] Skim [`faq.md`](faq.md) once so the answers are yours, not a script.

## Order and timing

Do **not** fire everything at once. Show HN first, alone: it is the highest
variance and the one that most rewards being answered attentively for hours.
Reddit the next day, staggered — cross-posting the same text to four subreddits
within an hour reads as spam and gets filtered.

1. **Day 1, Tue–Thu, ~14:00–16:00 UTC** — Show HN. Nothing else that day.
   Block the following 4 hours: you answer every comment.
2. **Day 2** — r/selfhosted (morning UTC), r/LocalLLaMA (afternoon).
3. **Day 3** — r/Python, lobste.rs.
4. **Day 4+** — the article, then the awesome-list PRs (they want a project
   with some traction and a release; do them last).
5. The X thread whenever the demo video is up — it is the one that ages best.

The next Tue–Thu window after this kit was written: **28–30 July 2026**.

## Rules of engagement

- **Answer every top comment for the first four hours.** This matters more than
  the copy. A launch is a conversation; the post is just the opening line.
- **Never argue with criticism.** "Fair — that's not built yet, tracked in
  #NN" converts skeptics; defensiveness converts nobody. If someone finds a
  real bug, file it while the thread is live and say you filed it.
- **Do not ask for stars, upvotes, or shares anywhere.** It violates HN and
  most subreddit rules and it reads as desperate.
- **Do not vote-brigade your own post** across accounts. HN detects it and
  penalizes the submission permanently.
- Disclose that you are the author every time. All these drafts already do.
- If a post flops, do not repost it the same week. Fix what the comments told
  you and let the next release be the reason to come back.

## After

Expect issues from people whose setup you never imagined — that is the point.
Triage same-day for the first week, even if triage is only a label and "thanks,
I'll get to this". The post-launch provider cadence in #20 (a release note per
new engine) is what keeps a spike from decaying to nothing.
