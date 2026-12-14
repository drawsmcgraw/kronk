# Investigation 2026-12-14: "Nujabes Radio" fails by voice

Status: cause found; no fix yet (a decision for Drew, below).

## Symptom

Drew, 2026-12-14 morning, kitchen puck: asked for Nujabes Radio twice;
both failed. The owned Pandora station "Nujabes Radio"
(`library://radio/277`) exists and plays when named correctly.

## Timeline (production logs; times UTC)

- 11:11:00 `rid a8219933`, trace `e94fc51e448a442f348bd9c1c5f9cd95`.
  Transcribed: `" playing Nugivus Radio."`. Not a blueprint hand-off
  (origin `handoff: False`); routed `direct/default`; coordinator →
  `ask_home` → home called `play_music(query='Nugivus', media_type='radio')`.
  tool_service: `music resolve 'Nugivus' [radio] stage 1, 50 candidates ->
  radio 'Nujabes Radio' by None library://radio/277 (0.42) BELOW
  THRESHOLD`; `POST /music` 502. 5.0 s.
- 11:11:16 `rid 0ed9acff`, trace `8cbfb5878e881d27d2df6ed387933652`.
  Transcribed: `"Play Nugida's radio from Pandora."`, handed off by the
  blueprint with `" in the Kitchen"`; `route_shortcut music`; the music
  agent called `play_music(query='Nugida', media_type='radio',
  player='Kitchen')`. Resolve 0.45 below threshold; the decision:
  `not_found`, `reason "no strong match"`, closest `Nujabes Radio` at
  **0.74** against `decision.strong_min_score` 0.75; `model` step
  `skipped: "not unclear"`. `POST /music` 502. 3.6 s.

The same station in the voice-run record, last five days:

| local time | heard | result |
|---|---|---|
| 2026-12-10 06:03 | "Play Nujibus Radio from Pandora." | played Nujabes Radio |
| 2026-12-12 07:30 | "Play Nutrivis Radio." | not found, "closest … Nujabes Radio" |
| 2026-12-14 06:11 | " playing Nugivus Radio." | not found |
| 2026-12-14 06:11 | "Play Nugida's radio from Pandora." | not found, closest 0.74 |

One of four.

## Hypotheses

1. **Kronk or the guard broke it (M58-step2, deployed the night
   before).** No: the guard is off (`guard_switch` 0 rows), and both
   requests failed in the resolver before any play.
2. **The station is gone from MA.** No: the resolver found it as the
   closest candidate both times.
3. **Speech-to-text cannot spell "Nujabes"; the resolver then refuses a
   name that far off.** Yes. Production Whisper (`wyoming-whisper`,
   :10300, the `kronk` pipeline) runs with no vocabulary prompt (Drew's
   decision pending since M13, `docs/features/voice-pipeline.md`, "The
   dev Whisper instance"). The dev instance's nightly prompt does carry
   "Nujabes" (`~/services/wyoming-whisper/dev-prompt.env`).
4. **Kronk gave the model no chance to pick.** Yes, a second cause. The
   M43 path that answers "undecided" with ranked candidates, so the music
   agent can pick from what exists, covers track and album only; radio
   is not in it yet (leftover #122, rollout stage 2). The 0.74 candidate
   was refused by code with no model step. Leftover #140 is the same
   shape (Lo-Fi Chill Radio at 0.74).

## Root cause

A Japanese artist name that production Whisper, with no vocabulary
prompt, transcribes differently every time; and a radio path where only a
fixed score threshold decides, with no step that offers the household's
own stations to the model.

## Options (Drew's decision, recorded as a decision in work.py)

1. **Radio candidates for the music agent** (#122's radio stage, M43's
   mechanism): on a station name below threshold, the music agent gets
   the closest owned stations and picks, code checks the pick is one of
   them. Fixes any misheard station name, not just this one; tenet 5.
   Tier 3 (music path).
2. **The vocabulary prompt on production Whisper.** Fixes the hearing at
   the source, for every name in the prompt. Its known costs on synthetic
   speech (M13): sentences joined with commas, a player name replacing a
   verb 2 of 714 clips, "Kronk" on 2 of 40 non-speech clips. Needs the
   M12 real-clip check first, and a Whisper restart.
3. **Lower `strong_min_score`.** Not recommended: 0.74 would have played
   here, but the threshold guards every radio play against the wrong
   station.

## What would have caught it sooner

#140 (2026-11-29) and the 12-12 "Nutrivis" run were the same failure.
Each was recorded as a one-off. Counting not-found station plays whose
closest candidate is an owned station, in the session-start sweep, would
have shown a pattern.

## Corpus

The two transcripts go into `tests/voice_corpus.jsonl` with the fix's
commit (expected: `Nujabes Radio`, radio, pandora, origin; `xfail`
pointing at speech recognition if the fix does not make them pass).
