# One music path: the model plans every play — Plan

Status: **agreed 2026-11-28; M42 shipped 2026-11-28 (tag item-M42,
`docs/features/music-measurement.md`); M43 shipped 2026-11-28 (tag item-M43, `docs/sprint/M43-promote.md`; the music agent, `docs/features/voice-music-control.md` "One music path"; blueprint hand-off on for track and album, the other types a second stage); M44 shipped 2026-11-28 (tag item-M44, `docs/sprint/M44-promote.md`; step 2, the play verify's cadence; step 1, reasoning off for the music agent, reverted).** Three work
items: M42 (measure), M43 (one path: a music agent), M44 (speed).
Each item's criteria file is written when it comes up; this file is the
source for all three.

## Problem

Spoken "play …" requests have two paths. The HA blueprint fork
(`ha/blueprints/mass_assist_kronk.yaml`) matches strict trigger sentences
and plays through Music Assistant itself in about 1.4 s (HA intent stage
p50, 15 production runs since 2026-11-17); everything else goes to Kronk's
home agent (intent stage p50 7.3 s, p90 13.2 s, 28 runs). The blueprint's
grammar keeps producing wrong successes: on 2026-11-28 "Play the song
Spirit on the Water by Bob Dylan." matched the track sentence as
`media_name: "Spirit"`, `area_or_player_name: "Water by Bob Dylan"`, fell
to the satellite's own player when that target matched nothing, and MA's
search played "12 Door of Holy Spirits.mp3"
(`docs/incidents/INVESTIGATION_2026-11-28_spirit_on_the_water.md`). Any
title holding " on ", " in " or " using " splits the same way. Fixing the
blueprint one sentence at a time does not end.

## Drew's decisions (2026-11-28)

- "having one path makes sense - the model. the model should use tools to
  craft the request for the play."
- "i accept the time penalty but we need lots of measurement so we can find
  bottlenecks so we can work on making it faster."
- On the shape: yes to a dedicated music agent (short prompt, one play tool
  that searches; a second round only when the search cannot decide).
- On the latency target: decisions come from the per-stage breakdown, not
  the number. "let's be sure to measure along the way like we've already
  decided. a sort of 'go in with eyes open' situation".
- HA restarts: "restart HA when you need to" (still named in the plan
  before execution, nothing playing, per CLAUDE.md).
- The M11 parser: "keep the parser but i plan to retire it. I don't want
  us rebuilding an NLP system". It stays in shadow and gets no new work;
  it retires when the model path matches or beats it on accuracy.
- Order: M39 and M40 first. Test only what is relevant; use the `/clear`
  handoff between items.

## Baseline (read 2026-11-28, before any change)

"Play the album Modern Times by Bob Dylan." (blueprint → Kronk), voice
run 11.1 s; Kronk trace `4191b3a4fa0da66bf873556db58c61f0`, 6.25 s:

| Stage | ms | Note |
|---|---|---|
| routing + weather context | 17 | |
| LLM round 1, home agent | 4,533 | 4,033 input tokens, 0 cached, 209 output tokens |
| `music.resolve` | 591 | 8 MA searches in parallel |
| `music.play_verified` | 1,055 | poll for `playing` |

Measurement gaps found:

1. 0 of 28 `blueprint_then_kronk` voice runs since 2026-11-17 carry a
   `kronk_trace_id`: the voice-run → Kronk trace join misses every
   blueprint hand-off.
2. No record of end of speech → player `playing`, the latency a person
   hears. The player's state change is in HA's history and joined to
   nothing.
3. LLM spans carry `ttft_ms` and `kronk.cached_tokens` but no report reads
   prompt-eval against decode.
4. No count of wrong successes (played item ≠ asked item).

## The items

**M42 — measure (tier 2).** Close gaps 1–4: the join for blueprint
hand-offs; a per-run music stage record (listen, STT, HA before hand-off,
lock wait, each LLM round's prompt/cached/output tokens and times, each
tool, MA searches, play call, verify, end of speech → `playing`); a
report script (p50/p90 per stage, any date range); a Grafana panel; a
played-vs-asked check logged per run; a dev bench over the corpus music
rows. Baseline once: production since 2026-11-17 plus one dev bench run.

**M43 — one path (tier 3).** A `music` agent on `gemma-4-e4b` with a
short prompt in the live config. Its play tool takes the model's reading
(type, title, artist, target), searches with the existing resolver, plays
a strong match, and returns a short candidate list when the search cannot
decide, for the model to pick by URI in a second round. The tool verifies
the effect and its result is spoken verbatim (terminal tool). The `music`
routing rule pins to it. The blueprint's play triggers hand the sentence
to Kronk, one trigger type at a time behind a blueprint input (rollback is
the input); pause, skip, volume stay local. The M11 parser stays in
shadow. Corpus rows for titles holding "on"/"in" ("Spirit on the Water",
"Thunder on the Mountain", "Dancing in the Dark"). M42's tools measure
before and after.

**M44 — speed (tier by change).** Read M42's breakdown, take the largest
slice Kronk controls, one change, bench before and after, keep or revert,
repeat. Stop when what is left is outside Kronk's control (speech, STT,
HA) or the next change costs more than it saves. Visible candidates: the
prompt cache (open decisions #107, #110), output tokens per tool call, the
verify poll, the MA searches, HA's time before the hand-off. A change that
grows (a llama.cpp build) becomes its own item. The end-to-end figure is a
sanity check and a regression alarm, not the goal.

## Out of scope

Rebuilding a parser; new blueprint sentences; playback control (pause,
skip, volume, now playing); Pandora station creation rules (ROADMAP "Music
selection refinement").
