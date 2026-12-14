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
4. **Kronk gave the model no chance to pick.** First written as "radio
   has no M43 candidate step"; **wrong** (corrected the same morning, on
   Drew's question "I thought we were passing music requests to the music
   agent"). Radio is not excluded: `orchestrator/tools.py` asks for
   candidates on every music-agent play, and `tool_service/main.py`
   `/music` offers them for radio too. What happened per request:
   - **Request 1 never reached the music agent.** The music rule's
     pattern is `(?:play|start)\b…radio` (`orchestrator/routing.py`);
     "playing" fails the `\b`, so it fell to `direct/default`, and the
     coordinator picked `ask_home`. Home keeps `play_music` without the
     candidate round by design (M43 fix round 1, F3), so the resolver's
     502 was the answer.
   - **Request 2 reached the music agent** (`route_shortcut music`), which
     asked for candidates. The live resolver scored Nujabes Radio **0.45**
     against "Nugida"; the candidate floor is `max(hint_min_score 0.5,
     candidate_min_score 0.70)`, so nothing was offered and the 502 went
     back. The **0.74** in the log is the M11 decision order running in
     shadow (`music_decide`, `music shadow … both fail`), which plays
     nothing. The near miss was the shadow's, not the live path's.

## Root cause

A Japanese artist name that production Whisper, with no vocabulary
prompt, transcribes differently every time, so far from the name that
the live resolver scores it 0.42 to 0.45: under the floor at which the
music agent is shown candidates. And a mangled verb ("playing") that
misses the music rule, so the coordinator sends the play to home, which
has no candidate round.

## Options (Drew's decision #196, recorded in work.py)

1. **The vocabulary prompt on production Whisper.** The only option that
   reaches the cause: "Nujabes" is in the dev prompt. Known costs on
   synthetic speech (M13): sentences joined with commas, a player name
   replacing a verb 2 of 714 clips, "Kronk" on 2 of 40 non-speech clips.
   Needs the M12 real-clip check first, and a Whisper restart.
2. **Give the music agent the owned station list** with a radio play
   (M56's pattern: facts with the request, the model picks, code checks
   the pick is on the list), so a mangled name the resolver scores at
   0.45 can still be matched by the model. Tier 3.
3. **Lower `candidate_min_score` for radio.** Not recommended: at 0.45
   the candidates are near noise (Anime Pop Radio scored 0.65 against
   "Nugida's" in the shadow).
4. Separately, the music rule missing "playing …" is a small routing
   question; one capture, so no new rule (Drew's stopping rule).

## What would have caught it sooner

#140 (2026-11-29) and the 12-12 "Nutrivis" run were the same failure.
Each was recorded as a one-off. Counting not-found station plays whose
closest candidate is an owned station, in the session-start sweep, would
have shown a pattern.

## Corpus

The two transcripts go into `tests/voice_corpus.jsonl` with the fix's
commit (expected: `Nujabes Radio`, radio, pandora, origin; `xfail`
pointing at speech recognition if the fix does not make them pass).
