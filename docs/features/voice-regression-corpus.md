# Feature: Voice regression corpus

**Built:** 2026-11-16 (sprint item M10) · **Plan:** `Kronk evaluation findings and implementation plan.md`, "M10. Voice regression corpus" · **Build report:** `../sprint/M10-build.md`

## What it does

A file of real utterances with what each one should do, and two ways to
check it:

| Layer | What | Runs | Cost |
|---|---|---|---|
| 1, offline | `tests/test_voice_corpus.py`: every row through `routing._classify_inner`; every named play row through `/music`'s resolver on the recorded snapshot (M61) | every `./scripts/run_tests.sh` | a few seconds, no network |
| 2, live | `scripts/voice_replay.py`: every row through HA's `assist_pipeline/run` on the `kronk-dev` pipeline | by hand, before and after voice or music changes | about 5 minutes, silent |

Every music fix so far was verified by hand. The corpus makes the next one
(M11, one decision-maker for music) checkable, and gives M13 and M14 a fixed
set of sentences to measure against.

## The rule

**Every new voice or music incident adds its utterance to the corpus in the
same commit as the fix.** The text goes in as transcribed (the STT output
from HA's pipeline debug or the incident doc), with what it should have
done. If the fix does not make the row pass, the row goes in with an
`xfail` marker and the reason; it is never left out and never pinned to the
wrong behaviour.

Expected failures are not fixed by adding a special-case routing rule. A new
rule needs the same failure captured several times (Drew's stopping rule,
2026-11-11).

## Row format

`tests/voice_corpus.jsonl`, one JSON object per line:

```json
{"id": "plan-like-massive-attack-radio",
 "text": "Like massive attack radio",
 "origin": {"area": "Kitchen", "device": "kitchen_pe"},
 "expect": {"tier": "kronk", "route": "music", "rule": "music",
            "tool": "play_music", "kind": "named", "media_type": "radio",
            "name": "Massive Attack Radio", "provider": "pandora", "player": "origin"},
 "source": ["Kronk evaluation findings and implementation plan.md#M10",
            "docs/incidents/INVESTIGATION_2026-10-04_radio_failures.md"],
 "tags": ["music", "radio", "mishearing", "stt-mangled", "plan-named", "incident"],
 "xfail": {"routing": "STT mangled the request verb; …",
           "live": "On a routing miss the coordinator can answer without calling a tool. …"},
 "note": "…", "ref": {"trace": "56222d57…", "first": "2026-10-04"}}
```

| Field | Meaning |
|---|---|
| `id` | Stable slug, lowercase and dashes. Never renamed or reused; new rows get new ids. Prefixes: `plan-`, `inc-`, `eval-`, `m4b-`, `m11-`, `m14-`, `m17-`, `m19-` by source. |
| `text` | As transcribed: case, punctuation and STT spacing kept (`" Stop!"` with its leading space is its own row). |
| `origin.area` / `origin.device` | The satellite that heard it: `kitchen_pe` (Kitchen), `office_sat1` (Office), `basement_pe` (Basement Theater). `area: null` when not recorded; the replay then uses the office Satellite1. |
| `expect.tier` | `ha_local` (HA answers before Kronk is asked) or `kronk`. With `ha_local`, `expect.ha` says how: `{"source": "trigger", "trigger": "radio"}` (the Kronk music blueprint; `trigger` is the blueprint trigger id, given only where it matters) or `{"source": "builtin", "intent": "HassMediaPause"}`. |
| `expect.route`, `expect.rule` | Where `routing._classify_inner` should send the text if it reaches Kronk (spoken or typed). One of the 17 rules (`lead_in` since M19, `messy` since M14); the rule must belong to the route (`music`, `music_url` and `music_another` route to the `music` agent since M43). Lead-in rows (tag `lead-in`) expect `direct/lead_in` and the tool the model should end up calling. |
| `expect.tool` | The Kronk tool that should end up running: `play_music`, `control_music`, `now_playing`, `rate_music`, `news_brief`, `update_magicmirror`, `get_weather`, or `null` when no existing tool can do it (then the live replay checks that no music tool claims it). |
| `history` | Optional (M36): the earlier turns of a follow-up, `[{"role": "user", "content": …}, {"role": "assistant", "content": …}, …]`, whole exchanges, oldest first. Layer one and routing ignore it. A row with a history must carry `needs-context` (the HA replay cannot hand HA a history and skips it); `--history` posts it. |
| `expect.mention`, `expect.not_tools` | Read by `--history` only. `mention`: a word the tool call must carry (in tool_service's music request line or the tool route it served); without it `expect.name` is used. `not_tools`: tools that must not be called. A follow-up whose sentence names nothing keeps `expect.name: null`, so the single-sentence pins (the live `/music` pin, the resolver layer) skip it. |
| `expect.action`, `expect.thumb` | `control_music` action (`pause`, `resume`, `next`, `volume_up`, …; "stop" is sent as `pause` since sprint M7) and `rate_music` thumb. |
| `expect.direct` | `true` exactly on rows whose rule is `playback`, `now_playing`, `rate`, `music_another` or `mm_update`: Kronk runs the tool itself with no model call (`docs/features/direct-dispatch.md`). Absent on every other row; the schema test enforces both. |
| `expect.kind`, `media_type`, `name`, `artist`, `provider`, `shuffle` | What `play_music` should be asked for: `kind` `named`/`genre`; `media_type` one of the tool's types or `null` for a style; `provider` `pandora` / `youtube_music` / `nas` only when the sentence implies one. The resolver layer and the live pin build the music agent's request from them (M11's parser asserted them until M61). |
| `expect.player` | `origin` (the speaker that heard it), `area:<Area>`, `entity:media_player.<id>`, or `unknown:<words>` for a name no player has. |
| `expect.accept` | Work item M61-step2, on the rows tagged `m61-graded` (and only those): the endings that count as right. A list of `"not_found"` (nothing plays: a code-written not-found, an undecided ending, or a question back) and items `{"name", "artist", "media_type"}` (artist and type `null` when any will do; `name` `null` with an artist for "anything by them") or `{"contains": "<words>"}` (a name that contains the words). An item matches after `music_resolve.fold`, by name (or the name without a subtitle MA carries) and every credited artist it names, any provider or uri: one recording on several providers is one item. Graded by `scripts/music_stages.py bench` ("The graded plays", below); these rows keep `expect.name: null`, so the resolver layer and the live pin skip them. |
| `source` | The incident doc, bench file or plan section the row came from. Paths are checked to exist. |
| `tags` | Free-form; `--tag` selects on them. Three tags change the replay: `needs-context` and `url` rows are skipped on the HA path, and `mirror` rows are skipped against production. |
| `xfail` | Per layer: `routing`, `live`, `resolver` (`parser` until M61). Each value is the reason. |
| `note`, `ref` | Free text; the original trace id, first-seen date and count where known. |

What "expected" means, decided once so rows stay consistent:

- A request the pins are built for (a whole-utterance playback command, a
  request verb at the start, a bare "what's playing") expects the pin. A
  miss there is an `xfail.routing`.
- A request outside a pin's scope by design (it names a player or a room
  for playback or now-playing, it is composite, it needs the previous turn)
  expects `direct/default`: the coordinator delegates, one hop, by design.
- A mishearing expects what the speaker meant ("Pasta" expects pause) and
  carries an `xfail` pointing at speech recognition.

## Layer one: offline

`./scripts/run_tests.sh` runs it. Three kinds of test:

- schema: unique, well-formed ids; valid tiers, rules, tools, players;
  sources exist; every `xfail` has a reason;
- the plan's named utterances are present;
- routing: each row through `routing._classify_inner`. Rows with
  `xfail.routing` are strict xfails: they show as `xfailed` in the summary,
  and the day one starts passing the run fails with `XPASS(strict)`. Remove
  the marker in that commit. A changed route fails with the row id and the
  text: `corpus row plan-stop-bang: 'Stop!' routed home/playback, expected
  home/now_playing`.
- direct call (sprint M7): a row with `expect.direct` gets
  `routing.decide`'s direct call for its tool, with its `action`, `thumb`
  and `kind`; every other row gets none. A row that expects the direct path
  and carries `xfail.routing` is a strict xfail here too.

**Resolver layer** (work item M61; until then the M11 parser layer, which
retired with the M11 decision path). The bottom of
`tests/test_voice_corpus.py` (`test_corpus_resolver`) runs every named
`play_music` row (kind `named`, a name) through `/music`'s own code offline
(`tool_service/corpus_check.py`), with Music Assistant and HA replayed from
the recorded snapshot `tests/fixtures/music_snapshot.json`
(`tests/music_snapshot.py`; re-record with `scripts/music_snapshot_record.py
--path resolver`, reads only, merging), dry run on, every HA service call
refused. The request is the music agent's: the row's name (and " by
<artist>") as the query, its `media_type` and `kind`, the sentence as
`said` (a lead-in row without "ask Kronk to", as origin.said carries it),
the origin, and the candidate round on (`candidates` 8 since M61-step2, the
orchestrator's `MAX_CANDIDATES`). The row's player is left out: where it plays is the live
pin's question (`tests/test_music_live_pin.py`), not this layer's. A row
passes when:

- **played**: `/music` would play the row's item (since M61-step2 only an
  exact match plays, `music_resolve.exact_match`): name equal after
  `music_resolve.fold`, or equal once a subtitle MA's name carries is
  dropped ("Mambo No. 5 (a Little Bit of...)", "Hôtel Costes 3 - Etage 3");
  the row's artist one of the credited; the type the row's when it gives
  one;
- **candidate**: `/music` answers undecided and the row's item is among the
  ranked candidates it offers;
- **not_found**: a row tagged `no-such-item` gets nothing played (a
  not-found, or candidates the model can refuse).

A read the snapshot does not hold fails the row in the suite (the verdict
would rest on MA looking unreachable); on the `/settings` check the row is
"not judged" and never newly failing (M61 step 1 test ruling S1). Genre and `another` rows go the genre plan, not
the resolver, and are not in this layer. `xfail.resolver` rows are strict
xfails with their reasons. At M61 step 1, on the shipped thresholds: 92
rows, 87 played, 0 candidate, 2 not found as meant, 3 xfail (two
"Orbital" stations asked of YouTube Music, which has none: the household's
Pandora "Orbital Radio" plays; "Woodstock Radio", where the household's
"Sounds of Woodstock Radio" plays as a fuzzy match). At M61-step2, under
the exact rule: 92 rows, 86 played, 2 candidate ("Hotel Costes 3", whose
album MA names "Hôtel Costes 3 - Etage 3", and "Toys in the Attic" with no
artist, nine albums of that name, Aerosmith's first), 2 not found as meant,
2 xfail (the two "Orbital" rows). "Woodstock Radio" now plays the library's
own "WOODSTOCK Radio", an exact name, and lost its xfail. Rows tagged
`non-music` must still parse as not music (`parse_sentence`, which `/music`'s
stripped-request guard reads with). The `/settings` page runs the same
layer before a `music.yaml` save (`config-directory.md`).

## Layer two: live replay

```bash
python3 scripts/voice_replay.py --label <name>          # full corpus on kronk-dev
python3 scripts/voice_replay.py --tag playback          # a subset by tag
python3 scripts/voice_replay.py --id plan-stop-bang     # one row (repeatable)
python3 scripts/voice_replay.py --check-only            # read-only checks; runs nothing
python3 scripts/voice_replay.py --history --repeat 5 --label <name>      # M36 follow-ups, dev shims
```

**History check (`--history`, work item M36).** The corpus was single-turn
and the HA path cannot be handed a conversation, so a follow-up that
depends on the turn before ("play that album") was never tested. This mode
takes the rows that have a `history` and posts each, as a client that
resends the conversation would (the history, then the row's text,
non-streaming, no system message), to the dev Kronk's `/dev/api/chat` and
`/dev/voice/api/chat`, `--repeat N` times on each. The `/voice/api/chat`
run checks the speech mount's code path; it is not a spoken request.
Gates as below: the Kronk URL must be `http://localhost/dev` (or
`127.0.0.1`), dry-run is read from `/dev/api/status` before the run and
before every request, and the players are snapshotted before and after
every request (a playing player's next track is not a change; a start,
stop or pause is). Per request it records the tools the orchestrator logged,
what tool_service was asked (its `music request` and `music dry run` lines
and the tool routes it served, such as `GET /weather?location=Boston`), the
reply, and whether the reply claims an action with no tool call (a false
"now playing"; `CLAIM_RE`). The summary gives, per row and route, passes,
the tools called and the count of such claims. `--corpus FILE` reads
scratch rows in the same format for a one-off check (criterion 3's "play
Abbey Road" after the Pulse exchange was run that way).

**Answer check (`--answers`, sprint M11): retired in M61** with the M11
path it checked (`POST /music/say`); the resolver layer above checks
`/music` offline.

Result: `docs/bench/voice_replay_<UTC time>_<label>.json` (or `--out`). Per
row: status (`pass`, `fail`, `xfail`, `xpass`, `skip`), the checks with
expected and actual, latency, the Kronk trace id, the HA pipeline run id,
the spoken answer, and the dry-run line tool_service logged. Exit 0 when no
row that should pass failed, 1 when one did, 2 when a safety check refused
to start, 3 when the run was stopped mid-way. The committed baseline is
`docs/bench/voice_replay_2026-11-16_012824_m10-baseline.json`.

**Mirror rows (sprint M4b).** `update_magicmirror` runs only for the pinned
sentence "update the magic mirror" (`docs/plans/MAGICMIRROR_PLAN.md`). A row
expecting it passes only if the call was not refused; any other row that
reaches it passes only if the orchestrator logged `mm_update_refused`. On
dev the pinned rows stop at the missing SSH key (502). Rows tagged `mirror`
are skipped against production, where `MUSIC_DRY_RUN` does not cover the
mirror and the pinned row would start a real update.

A row is executed only when it would reach Kronk. Then the replay checks
tier, rule, tool, for `expect.direct` rows that the orchestrator logged the
tool call with `direct: true` (no model ran), and (from tool_service's
`music dry run:` line) the action and the target speaker. `xfail.routing` or `xfail.live` makes a failed row
`xfail`; a marked row that passes is `xpass` and is reported, not fatal (the
model varies run to run).

**Answers from the playing line (M60 fix 1).** Since M60 the coordinator's
time message carries a line of what every speaker plays
(`voice-music-control.md`, "What is playing, as a fact with every request"),
so for "what's playing" it either delegates to home's `now_playing` or
answers from the line with no tool call. Both are true answers, and a row
that passed or failed on which path the model took would be a false
rollback in the patch run (`upgrades.py` `replay_regressions`). So a row
with `expect.tool: now_playing` and no `expect.direct` (the request reaches
the coordinator; the `now_playing` rule runs the tool itself and never sees
the line) is graded by what it says whenever the run called neither
`now_playing` nor any tool other than `ask_home`. The check, `answer from
the line`, stands in for the tool check:

- The fact the model had: `kronk.playing` and `kronk.playing_line` on the
  coordinator's span, read from Tempo (`TEMPO_URL`, default
  `http://127.0.0.1:3200`; up to 20 s for the trace to land).
- The titles: HA's player snapshots just before and just after the row,
  every `media_title` of a player playing, paused or buffering whose title
  the line also held (a TV app, left out of the line, does not count).
- Pass: the answer names one of those titles, the whole title or its part
  before a parenthesis or " - ", near-verbatim (a run of the answer's words
  at 0.9 similarity or closer, so "Sadness" for "Sadeness" passes, M60 test
  ruling 1); a player paused in both snapshots must be called paused. With
  `kronk.playing: none` the answer must say nothing is playing.
- Fail: a title no player had (an echo or an invention), an answer that
  names nothing, a failed read (`kronk.playing: failed`), or a trace with no
  line. The record carries `playing` (the outcome and line read) and the
  check's actual answer, line and titles.

A run that did call `now_playing` is checked as before. Rows this applies
to today: `m19-hey-ask-kronk-whats-playing`, `m19-ask-kronk-what-song-is-this`
(still `xfail.live`), `eval-what-song-is-playing-in-the-kitchen`,
`eval-what-s-playing-on-the-kitchen` and `-2` (the test
`test_corpus_rows_graded_by_their_answer` pins the list). Stated limits: the
check does not ask which room the title played in (the tool path's check
did not either: `area:` players are recorded, not asserted), and a true
answer that names no title, such as "nothing is playing in the office"
while the kitchen plays, fails.

### Why it is silent

- **Dry-run gate.** It follows the pipeline to its Kronk (pipeline →
  conversation entity → Ollama config entry URL → `<base>/api/status`) and
  requires `tool_service.music_dry_run: true` there before anything runs and
  again before every executed row.
- **Production guard.** The `kronk` pipeline, HA's preferred pipeline, or any
  pipeline whose Kronk is not under `/dev/` needs `--allow-production`, and
  dry-run is still required.
- **HA-local rows are never executed.** With `prefer_local_intents` on, HA's
  sentence triggers and built-in intents act before Kronk is asked, and
  `MUSIC_DRY_RUN` cannot reach them. Each row is first put through HA's
  sentence-match debug (`conversation/agent/homeassistant/debug`, read-only).
  A trigger or a strict built-in match is compared there and not run
  (`method: checked` in the result). A built-in match that is fuzzy only is
  run, because the pipeline's local pass is strict
  (`async_handle_intents(..., strict_intents_only=True)` returns before the
  fuzzy stage in HA 2026.5.4); it is skipped if any player is playing.
- **Player check.** Every `media_player` state, title, artist and content id
  is read before the run and after every executed row; a change stops the
  run. The result file carries both snapshots. A player going `unavailable`
  or `unknown`, or coming back from it, is set aside unless it comes back
  playing or buffering (a TV or a battery speaker leaving the network is
  not something the replay can cause; M53): the replay prints one line per
  change set aside and lists them in `players.set_aside`. The same rule
  applies to `--history`.
- **Run ids.** Each executed row records `pipeline_run_ids`: every run on
  the target pipeline at or after its `run-start` that no earlier row
  claimed (rows a fraction of a second apart share a second, and some rows
  start more than one run). `pipeline_run_id` is the first. The patch run
  claims them all as its own (M53).

## The graded plays (work item M61-step2)

47 rows tagged `m61-graded` (ids `m61g-NN-…`) are the production named
plays from the M42 deploy (2026-11-28) to 2026-12-14, text as transcribed,
origin from the run's satellite in the voice-run record, `ref.then` the
production outcome (`R` right, `W` wrong and reported as success, `X`
refused though the item existed, `N` refused correctly), and each with its
`expect.accept`. Four carry a history (`needs-context`). The table is in
`docs/sprint/M61-step2-criteria.md`.

```bash
python3 scripts/music_stages.py bench --tag m61-graded \
    --out docs/bench/music_stages_<date>_<label>.json --summary docs/bench/music_stages_<date>_<label>.md
```

On dev, dry run, one try per row; rows tagged `m61-graded` are sent with
their history as earlier messages (other history rows stay with
`voice_replay.py --history`). Each row gets `played` (the item the dry run
would have played, from the `music.dry_run` span), `ending` (`played`,
`undecided`, `not_found`, `no_play_call`), `candidate_rounds` (the
`music.undecided` spans in its trace) and `grade`: `accepted` (in the
set, or nothing played and the set holds `not_found`), `wrong` (another
item), `not_found` (nothing played, an item wanted); no grade when the
row's trace is missing. The summary splits the grades by `ref.then` (the
W and X rows against the R and N rows) and the latency by whether a
candidate round ran.

## Gotchas

- **The blueprint hands off to production Kronk.** Its `conversation.process`
  calls use `conversation.ollama_conversation` whatever pipeline the request
  came in on. A "Hey Jarvis, play …" that matches the catch-all or loose
  trigger reaches production, not dev. Another reason trigger rows are never
  executed.
- **HA runs every matching trigger.** `async_handle_sentence_triggers` fires
  the callback of every trigger whose sentences match (default_agent.py,
  `recognize_all` loop), and the debug call shows only one template. "Play
  orbital radio." reports the catch-all template, not the radio one. The
  blueprint is `mode: single`, so which branch runs is decided by order.
  Trigger ids in the corpus are asserted only where a row states one.
- **HA's pipeline debug keeps 10 runs per pipeline.** A full replay rotates
  out every older `kronk-dev` run.
- **Model variance.** Kronk-tier rows go through gemma-4-e4b. The same row
  can pass one run and fail the next (the coordinator picking `ask_research`
  for a music search; the home agent writing its tool call as text). Read a
  live `fail` with the trace before calling it a regression; run the row
  again with `--id`.
- **Dev traffic stays out of the dashboards' data.** The replay's traces are
  rooted at `kronk-orchestrator-dev` and `kronk-voice-tracer-dev`; the M17
  filter `{ trace:rootService !~ ".*-dev" }` drops all of them.

## Blog hooks

- A regression suite for a voice assistant that never makes a sound: the
  three gates (dry-run behind the pipeline, production refusal, read-only
  sentence matching for anything HA would act on itself).
- "Expected failure" as a first-class result: recording what is broken
  without pinning it, and the strict-xfail tripwire for the day it heals.
- The stopping rule in practice: 18 routing misses kept as data instead of
  18 new regexes.
- The test that would have caught it: a corpus of single sentences cannot
  see a follow-up. One optional field and one replay mode later, it can.
