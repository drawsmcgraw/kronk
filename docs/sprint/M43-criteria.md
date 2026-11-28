# M43 pass criteria: one music path, a music agent plans every play

Source: `docs/plans/MUSIC_ONE_PATH_PLAN.md` (agreed 2026-11-28), item M43.
Drew, 2026-11-28: "having one path makes sense - the model. the model
should use tools to craft the request for the play"; "i accept the time
penalty but we need lots of measurement so we can find bottlenecks"; on
the shape, yes to a dedicated music agent (short prompt, one play tool
that searches; a second round only when the search cannot decide); "keep
the parser but i plan to retire it. I don't want us rebuilding an NLP
system"; "restart HA when you need to" (named in the plan before
execution, nothing playing). Incident:
`docs/incidents/INVESTIGATION_2026-11-28_spirit_on_the_water.md`.

Handoff line: a music agent plans every spoken play with tools, and the
HA blueprint hands play requests to Kronk by trigger type behind one
input.

Plan doc: this file. **Tier 3** (routing, the agent loop, voice). Large by
WORKFLOW.md step 3 (routing, the agent loop, an HA change), so a design
review before the build, a test agent, and a fresh narrow test after a
fix round. One fix round by default.

## What the investigation found (coordinator, 2026-11-28)

Checked against the running system at about 16:45 UTC: production `kronk`
containers on tag item-M42 (deployed 16:38), dev pair from the working
tree (HEAD), `llama-gemma4-e4b` shared by both, HA up 10 days, one blueprint
automation (`automation.kronk_music_assistant_voice_device_first`, on).

- **The two paths are as the plan says.** The blueprint
  (`ha/blueprints/mass_assist_kronk.yaml`, version `20250404-kronk15`)
  plays album, track, artist, audiobook, radio and playlist sentences
  itself; loose, catch-all, an unowned playlist and a failed play go to
  Kronk through `conversation.process` on `conversation.ollama_conversation`
  (production Kronk, also for runs on the `kronk-dev` pipeline). The text
  handed over is the sentence plus "in the <room>" or "on the <player>"
  (change 14). The only corrected voice run in the last day is "Play the
  song Spirit on the Water by Bob Dylan." (07:25 local, blueprint,
  `near_repeat`), the incident.
- **Kronk side.** The `music`, `music_url` and `music_another` routing
  rules pin to the `home` agent, which carries 15 tools and a 668-word
  prompt; the Modern Times hand-off spent 4,533 ms in home's first LLM round
  on 4,033 input tokens (M42 baseline). `play_music` is a terminal tool by
  name: every result is spoken and ends the turn, so a candidate list
  cannot go back to the model today. `/music` already resolves by search
  and score (`music_resolve.resolve_named`); with candidates and no winner
  it answers 502 with the closest name. `MusicRequest` already has an
  `artist` field (the blueprint's `/music/voice` uses it); the tool does
  not pass one. `llm.py` sends `tool_choice: "auto"` on every call.
- **A new agent needs a prompt file the live directories do not have.**
  `config_loader.load` makes a missing `prompts/<agent>.md` an error, and a
  deploy never writes a live file, so a new agent's deploy is refused on
  production's `kronk-config/prod` as it stands. An old tag's loader calls
  an unknown `prompts/*.md` an error, so writing the file by hand would
  block a rollback to item-M42.
- **Installing the blueprint needs no HA restart**: `docker cp` into
  `homeassistant:/config/blueprints/automation/kronk/` and
  `automation.reload` (`docs/features/voice-music-control.md`). An
  automation's inputs change through HA's automation config API (the UI's
  own path), which reloads that automation.
- **Dev testing.** HA has `conversation.kronk_dev`, but the blueprint is
  one automation shared by both pipelines and hands to production. The
  dev side of a hand-off is tested by posting the hand-off text to
  `/dev/voice/api/chat`, as M42's bench does. Dev's `MUSIC_DEFAULT_PLAYER`
  is `media_player.satellite1_d8d1bc`, unavailable since before M42
  (leftover #112: 51 of 100 M42 bench rows ended at 503).
- **Leftover #114** (M42's first live music run after the deploy): none
  yet at 16:41 UTC, no voice run at all since the deploy. The coordinator
  re-checks before the before-bench and at promotion.

## Scope

1. **A `music` agent** in `orchestrator/agents.py` `AGENTS`: model
   inherited like home's (`COORDINATOR_MODEL`, gemma-4-e4b on production
   and dev), tools `play_music` only, `play_music` terminal. Short prompt:
   `config/prompts/music.md` and `orchestrator/prompt_defaults.py`
   `PROMPTS["music"]`, the same text; round budget
   `tuning.yaml agent_loop.max_rounds.music`, default 2. The coordinator
   gets `ask_music` the way it gets every specialist. A pinned music run
   gets the last two exchanges as chat turns, as home does (M36).
2. **`play_music` carries the model's reading**: new properties `artist`
   (passed to `/music` as `artist`) and `uri` (a pick from a candidate list,
   below). `query` stays the title or name. `said` and origin are passed as
   today. The M11 shadow stays as it is.
3. **Candidates instead of a guess.** When `/music` searched, found
   candidates and none reaches `resolver.play_min_score`, the first
   `play_music` call of a turn returns up to 5 ranked candidates (name,
   artist, media type, provider, URI) and the turn goes back to the model
   for one more round; the result is not spoken. A `play_music` call with a
   `uri` plays that URI if, and only if, it was one of the candidates
   returned earlier in this turn; any other `uri` is refused. A second
   undecided search in the same turn is terminal: "I couldn't tell which
   one you meant. The closest were A by X and B by Y." No candidates, or
   MA unreachable, behaves as today. Everything that plays or fails stays
   terminal and verified (tenet 6).
4. **The loop.** A terminal tool's result can say "not terminal this
   time" (a field on `tools.ToolResult`); only `play_music`'s candidate
   result uses it. Generic, small, named in the code comment.
5. **Round 1 of a music turn must call a tool.** The music agent's first
   LLM round is sent with `tool_choice: "required"`. A first round that
   still ends with no tool call is answered with the fixed sentence "I
   didn't catch what to play." and logged with the model's text (decision
   #40's false "Playing…" with no tool call becomes impossible on this
   path). The review checks that LiteLLM v1.88.1 and llama.cpp b9611 pass
   and honour `required`; if not, the fixed-sentence guard stands alone and
   the build says so.
6. **Routing.** `music`, `music_url` and `music_another` route to
   `music`. `playback`, `now_playing`, `rate` and `taste` stay on home.
   Home loses `play_music` from its tools and "playing music" from its
   description and routing hint (it keeps playback control). Home's
   shipped prompt (`config/prompts/home.md`, `prompt_defaults`) drops its
   `play_music` instructions. The live home prompts are not edited by
   anyone in the build or test (decision below).
7. **A prompt file missing from a live directory takes its built-in
   default** (`prompt_defaults.PROMPTS`) with a warning naming the file,
   in `config_loader`, `scripts/config_check.py` / `deploy_tag.sh plan`
   output and `/settings` (source "code default"), the way a key the code
   adds does. A prompt file present and invalid stays an error. `/settings`
   can save the music prompt when the file is absent (it creates it).
8. **The blueprint** (`ha/blueprints/mass_assist_kronk.yaml`, change 16,
   version `20250404-kronk16`): a new input `kronk_plans_types`, a
   multi-select of `album`, `track`, `artist`, `audiobook`, `radio`,
   `playlist`, default empty. A trigger whose id is in it goes straight to
   Kronk with `kronk_text` (no `play_media`, no playlist library lookup).
   Empty is today's behaviour. Pause, skip, volume and every HA built-in
   intent are untouched. `tests/test_blueprint_handoff.py` covers the new
   branch for each type and the empty default.
9. **The bench gets a room for rows with no area**:
   `music_stages.py bench --no-area-room <room>` appends " in the <room>"
   to a row with no `origin.area` that names no player or room. Default
   unset, which is M42's behaviour. M43's before and after benches both
   pass the HA area name of the basement puck's MA player
   (`media_player.home_assistant_voice_0ab117`), which is available; the
   build reads the name from HA and records it. Office rows keep their
   area (satellite1, 503) in both runs and are reported apart.
10. **Corpus rows** in `tests/voice_corpus.jsonl`: "Play the song Spirit
    on the Water by Bob Dylan." (the incident's transcription, kitchen
    puck), "Play the song Thunder on the Mountain by Bob Dylan.", "Play the
    song Dancing in the Dark by Bruce Springsteen.", each `play_music` with
    the title and artist read whole. Rows that expect route `home` for a
    play now expect `music`.

## Out of scope

Rebuilding a parser or any new sentence grammar; new blueprint sentences;
playback control; Pandora station creation rules; speed work (M44),
including home's prompt size and the prompt cache (#107, #110); editing
any live config directory; HA or MA restarts (none is needed); the
satellite1 outage; the music agent choosing among strong candidates (the
resolver's winner plays, as today).

## Decisions (coordinator, 2026-11-28)

- **Home keeps no `play_music`.** One path in Kronk too: a messy
  transcript the coordinator handles reaches play through `ask_music`.
- **Live home prompts stay as they are** during build and test, so dev
  tests what production will run: production's live `home.md` still
  mentions `play_music`, a tool home no longer has (the loop refuses an
  unoffered tool, M4). Bringing the live home prompt in line, and its
  token saving, is recorded as a leftover at promotion, not done here.
- **Missing prompt file = default + warning** (scope 7) is how a new
  agent reaches production without a hand edit and keeps the rollback to
  item-M42 clean while the file is absent.
- **Rollout, "one trigger type at a time"** (the plan): each type is its
  own entry in the input, so one type rolls back alone. At promotion the
  coordinator turns on `track` and `album` (the types whose titles split
  on " on " / " in "; the incident). The rest (`artist`, `radio`,
  `playlist`, `audiobook`) follow together once three real handed-off
  track or album runs read `played == asked` in `music_stages.py report`
  with none wrong; recorded as a leftover with that rule.
- **Before-measurement is the build agent's first job**, after the bench
  option (scope 9) and before any other change, because the dev pair runs
  from the shared tree: the before can only be measured on the old code.
  The after-measurement is the test agent's. This is the one place two
  agents measure live (WORKFLOW.md "Measure once", point 1), and why.

## Expected latency (tenet 12)

Blueprint path today, end of speech to `playing`: p50 1,752 / p90
5,020 ms (13 runs); hand-off p50 8,365 / p90 13,498 ms (18 runs). The
music agent's prompt plus one tool should be under about 1,200 input
tokens against home's 4,033; at M42's measured rate (2,112 tokens in
1,250 ms, 65 output tokens in 539 ms) its first round should be about
1.2 to 1.6 s uncached. Expected for a handed-off track or album: p50
about 4 to 5 s end of speech to `playing`, a penalty of 2 to 3 s over the
blueprint, accepted by Drew. A candidate round adds one more LLM round
(about 1 s) and a second search. No criterion passes or fails on the
end-to-end number; it is measured and reported.

## Wall-clock waits

- Before-bench and after-bench: about 12 minutes each (about 103 rows at
  6 to 8 s), quiet house only.
- `voice_replay.py` before and after: about 5 minutes each.
- Design review: no live measurement (WORKFLOW.md "Measure once", point 4).

## Pass criteria

1. **Before, on the old code.** Dev bench with `--no-area-room`
   (`docs/bench/music_stages_<date>_m43-pre.{json,md}`) and
   `voice_replay.py --label m43-pre`, both on dev before the music agent
   exists. The bench option has its test.
2. **The incident plays right on the Kronk path.** On dev, the hand-off
   text "Play the song Spirit on the Water by Bob Dylan. in the <kitchen
   room>" and the two other new corpus sentences each reach the music
   agent and its dry-run `/music` request carries the title and artist
   whole (`music.dry_run` span and the tool_service request line), three
   tries each. Typed on `/dev/` chat, the same.
3. **Ordinary plays.** The after-bench
   (`docs/bench/music_stages_<date>_m43-post.{json,md}`, same options as
   the before) has no row whose verdict got worse than the before-bench's
   for the same row, or each such row is named with its cause and graded.
   The report shows the music agent's round-1 input tokens below home's on
   the same rows, and states the per-stage p50/p90 before and after.
4. **Candidates.** A request whose search finds candidates and no winner
   (the test agent picks a real one from the dev library; a misheard
   title is the ordinary case) returns candidates to the model, the model
   picks by URI in round 2, and the dry run names the picked URI; a URI
   not offered is refused; a second undecided search ends with the "I
   couldn't tell" sentence. Unit tests for each, and one live case on
   dev.
5. **Round 1 always calls a tool.** Unit test for the fixed sentence;
   the build's report states whether `tool_choice: "required"` reaches
   llama.cpp and is honoured (the request as llama.cpp logs it, or its
   behaviour on one try).
6. **Nothing else moved.** `voice_replay.py --label m43-post` against
   m43-pre: no row that passed fails, or each is named with cause and
   graded. Playback, now playing, rate, taste and "play something else"
   still run with no model, on the routes in scope 6.
7. **Follow-up.** Typed on `/dev/` chat: "play the album Pulse by Pink
   Floyd" then "play that album in the basement" plays Pulse (dry run),
   as M36 made it.
8. **Config.** With `prompts/music.md` absent, `scripts/config_check.py`
   on a copy of production's live directory passes with the warning;
   `/dev/settings` shows the music prompt as the code default; an invalid
   present file is still an error (unit tests). `deploy_tag.sh plan`
   for the tag shows the warning and refuses nothing.
9. **Blueprint.** `tests/test_blueprint_handoff.py` passes for each type
   in and out of `kronk_plans_types` and for the empty default; the file
   parses as HA reads it (the existing test's loader). Not installed in HA
   by the build or test agent: the coordinator installs it at promotion.
10. **Docs.** `docs/features/voice-music-control.md` describes the one
    path, the music agent, candidates, the input and its rollback;
    `docs/features/music-measurement.md` names the bench option;
    `README.md`'s agent table gains the music agent. The plan's status
    header names M43.
11. The suite passes (`./scripts/run_tests.sh`).

## At promotion (the coordinator's, named here)

- Deploy the tag; both shims; one handed-off sentence on production's
  `/voice/api/chat` is **not** sent (it would play). One sample of
  criterion 2 on dev instead.
- With nothing playing and no puck busy: `docker cp` the blueprint into
  HA, `automation.reload`, then set `kronk_plans_types` to `track`,
  `album` on `automation.kronk_music_assistant_voice_device_first` through
  HA's automation config API. **No HA or MA restart.** Rollback: the input
  back to empty (seconds), then the old blueprint file.
- Drew's spoken test (owed, listed last in the report): "Okay Nabu, play
  the song Spirit on the Water by Bob Dylan" in the kitchen.
- Leftovers: the live home prompt; the second rollout stage with its rule;
  #114 if still unseen.

## Rulings on the design review (coordinator, 2026-11-28)

`docs/sprint/M43-review.md`, verdict "build with named changes". The
coordinator checked the citations it rests on (`agents.py` duplicate-call
and forced-synthesis branches, `settings_save.py` base-blob compare,
`tests/fixtures/m21/README.md` "Do not regenerate", the corpus rule table,
the blueprint's rung 1, the request log line) and they hold. These rulings
amend the scope and criteria above; where they differ, these win.

1. **Blueprint rung 1** (review change 1, accepted). In `kronk_text`,
   rung 1 applies only when the named target resolved
   (`player_entity_id_by_player_name or player_entity_id_by_area_name` not
   empty); otherwise rungs 2 to 5. `tests/test_blueprint_handoff.py` gets
   the incident sentence from the kitchen satellite and asserts the text
   ends "in the Kitchen" (the kitchen room's name as HA has it). The input
   is read through a variable (`plans: !input kronk_plans_types`); the
   harness is extended to render the two `if` conditions it changes.
2. **Every music round is `tool_choice: "required"`, and the music agent
   has a code-written answer in place of forced synthesis** (review
   change 2 and its simpler design, accepted; replaces scope 5). Two
   `AgentConfig` fields, `tools_required` and `no_answer`, default off, set
   only on `music`. No round of the music agent speaks model text: every
   exit is a terminal `play_music` result, `escalate` on a pinned run, or
   the code-written sentence. A round with no tool call, a duplicate call
   or an exhausted budget ends on "I didn't catch what to play." before
   any candidate list, and on the "I couldn't tell which one you meant.
   The closest were …" sentence (built from the turn's state) after one. A
   distinct event, `music_no_tool_call`, carries the cause and the model's
   text through `telemetry.text`.
3. **Turn state** (change 3, accepted). The loop creates one small per-run
   object and passes it to `tools.execute`; only `play_music`'s handler
   reads or writes it. The `ToolResult` field (`continue_turn`, default
   False) keeps every existing result terminal; the loop keeps the
   `ToolResult` rather than unpacking it before the terminal check.
4. **`/music` interface** (change 4, accepted). An opt-in request field
   asks for candidates: below `play_min_score` with candidates at or above
   `hint_min_score`, `/music` answers 200 with `status: "undecided"` and
   the ranked list (up to 5). Below `hint_min_score`, today's not-found. A
   pick field plays a given URI and media type with resolve skipped and
   verify kept. Neither is set by `/music/voice`, direct dispatch or the
   shadow, which see today's behaviour byte for byte. The M11 shadow skips
   a pick request (one shadow record per utterance); say so in
   `music-measurement.md`.
5. **Pick by number, not URI** (change 5, accepted). Candidates are
   numbered 1 to 5; `play_music` takes `pick` (integer); the handler maps
   it through the turn's state. A pick with no candidate list in the turn,
   or out of range, is terminal with the "I couldn't tell" sentence. The
   plan's "by URI" was the coordinator's wording, not Drew's; his
   condition (a second round only when the search cannot decide) holds.
   Scope 2's `uri` property is replaced by `pick`.
6. **Small rules** (change 6, accepted): a refused pick is terminal (as
   5); candidates only at or above `hint_min_score`; a trailing
   " by <artist>" is stripped from `query` when it equals `artist` (unit
   test), and the tool description says `query` is the title or name,
   never the artist; the `/music` request log line gains `artist=`. Two
   `play_music` calls in one round (parallel tool calls) are covered by
   the same per-turn rules, in the unit tests.
7. **Missing prompt file** (change 7, accepted). `Config` records which
   prompts were defaulted, and `/settings` shows those as the code
   default per file; `settings_save` treats absent-and-absent as no
   conflict; the editor for an absent prompt starts from the release's
   shipped `config/prompts/<name>.md`, header included. Nobody saves the
   music prompt on `/dev/settings` during build and test (dev measures the
   code default). The stronger reason for scope 7, recorded: a load with
   any problem makes the whole config fall back to code defaults at
   startup, so a new agent's missing prompt would otherwise drop every live
   edit if it got past the plan check.
8. **`tests/test_m21_pins.py`** (change 8, not as recommended). The
   fixtures' README says "Do not regenerate", a standing rule from M21;
   M36 and M37 kept the fixtures and taught the test their delta. M43 does
   the same: the fixtures stay, the test states M43's delta explicitly
   (the new `music` agent, the changed `home*` and coordinator keys, by
   name), and the build report lists every key whose expected value M43
   changed. If that cannot be done without rewriting the test's structure,
   the build stops and says so; changing the rule is Drew's.
9. **`music_stages.py`** (change 9, accepted): the row carries
   `bp_trigger` (from `bp.trigger_id`), and `summarize` splits
   `blueprint_then_kronk` into planned and other. Unit test.
10. **`audiobook` is not an option of `kronk_plans_types`** (change 10,
    accepted): the input offers `album`, `track`, `artist`, `radio`,
    `playlist`. `radio_mode` ("artist … using radio mode") has no tool
    argument; named in the second-stage leftover.
11. **Criterion fixes** (change 11, accepted). Criterion 2 reads the
    `tool.play_music` span input and the `artist=` request line.
    Criterion 5 becomes: two direct LiteLLM calls on dev's LiteLLM route
    with the music agent's tool menu and "hello there", `required` returns
    a tool call and `auto` returns text; no tool executed, nothing plays.
    Criterion 6: taste still pins home (it has no direct call); and three
    messy play sentences (rule `messy`) on dev reach `ask_music`, not
    `ask_home`, with `tool_rejected agent=home tool=play_music` counted
    across the after-runs. Criterion 8's `deploy_tag.sh plan` moves to the
    promotion; the build runs `scripts/config_check.py` against a copy of
    production's live directory.
12. **Rollback note** (change 12, accepted). The promotion's checks name
    the two things that block a rollback to item-M42 once they exist live,
    `prompts/music.md` and a `music:` line in `tuning.yaml`, and their undo
    (a revert commit in `kronk-config/prod`).

## Rulings on the build (coordinator, 2026-11-28)

`docs/sprint/M43-build.md`, "Not settled":

- **Criterion 5's `auto` half** reads "auto returns no tool call" (it
  returned empty content, finish `stop`). The check separates the two
  choices; criterion 5 passes on the build's two calls.
- **Round 1 at 1,260 input tokens and 240 output tokens** (reasoning under
  `--reasoning-budget 256`) is measured, not graded; M44's to weigh.
- **A spurious `pick` on round 1** is counted by the test agent across the
  after-bench and its live tries; it is a blocker only if it happens.

## Rulings on test round 1 (coordinator, 2026-11-28)

`docs/sprint/M43-e2e.md`, verdict FAIL. Graded by WORKFLOW.md "a blocker is
something that happens"; the report gives the counts and every case is a
corpus row from a household request or a live try of one.

- **F1, blocker, fixed in fix round 1.** A candidate round always picks;
  5 of 8 picks were wrong, and before M43 each was an honest "couldn't
  find … the closest I found was …". The fix: the model can answer "none
  of these" (a pick value that means none, named in the tool text as the
  right answer when no candidate is what the user named), and "none" ends
  on today's not-found sentence with the closest name. In addition, if the
  scores of the 10 observed candidate rounds separate the right picks from
  the wrong ones, a candidate floor above `hint_min_score` in `music.yaml`
  (shipped default; production takes the field default) offers candidates
  only above it, the rest staying today's 502. The fix report gives the
  scores either way. A floor is set only on that evidence.
- **F2, blocker, fixed in fix round 1.** With `artist` passed separately
  the combined "title by artist" text is no longer searched, and a wrong
  title wins (3 of 17 "by" rows, all right before). The fix: a request
  that carries `artist` is searched as it was when the artist came in the
  query (the combined text and the bare title), on the music agent's path;
  `/music/voice` keeps its behaviour byte for byte unless the fix shows the
  same change is right there and says so. Checked on Destiny Waving
  (inc-1019, both rows), "top songs by Weird Al Yankovic" and "Lunch Lady
  Lane by Adam Sandler".
- **F3, blocker, fixed in fix round 1.** The coordinator still sends some
  plays to `ask_home` (2 of 27 coordinator-handled plays): one false
  "Playing …" with no play call, one 25 s timeout. Editing the live home
  prompt would not stop the delegation. **The decision "Home keeps no
  `play_music`" is reversed:** home gets `play_music` back, terminal and
  verified as before M43, without the candidate mode (home's loop speaks
  model text, so a candidate round on home could lie; its `/music` posts
  keep today's 502). Routing still pins every play the table catches to
  `music`; only the coordinator's delegations can reach home's copy. The
  home description and shipped prompt carry the play line again. The
  M21-pins and routing deltas shrink to match.
- **F4, pick-round part, fixed in fix round 1** (the report's should-fix,
  raised: on production a hand-off's room lives only in the words, so a
  pick that drops the player plays in the wrong room; 4 of 10 second-round
  calls). A pick inherits round 1's `player` (and `shuffle`) from the turn
  when it carries none. The coordinator-rewrite and in-the-query parts
  (1 of 27, 1 of 77) are left over.
- **F5, F6:** notes. F5 is left over; F6 needs nothing.
- **The bench's radio verdict** scores any played station as `radio`, so
  F1's wrong stations read as improvements. Left over (M42's tool, for
  M44's measurements).

The fix agent checks on dev only what it cannot build without: the F1 and
F2 rows above, one try each. Then a fresh narrow test (tier 3): the diff,
the criteria it touches (3, 4, 6), and the after-bench again, since F2
changes search for every row that names an artist.

## Rulings on fix round 1 (coordinator, 2026-11-28)

`docs/sprint/M43-fix1.md`. Read against the rulings on test round 1.

- **F1, F2, F3, F4 (pick part)** done as ruled. The candidate floor,
  `candidate_min_score` 0.70, stands on the evidence the ruling asked for:
  the eleven logged rounds separate, every right or fair pick at 0.74,
  every wrong one at 0.50 to 0.66. Nine picks is a small count; the
  narrow retest's bench is its check.
- **`/music/voice` keeps the bare-title search** (F2 not applied there).
  It goes with the second rollout stage's leftover: blueprint hand-offs
  measured first.
- **Two commits outside the rulings, accepted.** `f588073` adds the
  `Verdict: FAILS` line the work export reads to `M43-e2e.md` (a test
  report the suite checks; no finding changed). `d49c29e` makes
  tool_service's config loader refuse a tab inside `[ ]` or `{ }`, as the
  orchestrator's PyYAML does: a pre-existing split between the two loaders
  that the suite's generated texts reached once `music.yaml` grew. Neither
  live `music.yaml` has a tab. Code, so the narrow retest reads its diff.
- **Left over:** the second loader difference (`a: [pandora:]`), and the
  "putting on that one..." narration for pick 0 (web UI status line only).

## Rulings on the narrow retest (coordinator, 2026-11-28)

`docs/sprint/M43-e2e2.md`, verdict FAILS. F1 to F4 hold as fixed (all four
wrong picks gone, Destiny Waving and Weird Al right, no `ask_home` failure,
every pick in the room said); the replay has no new fail; `d49c29e` loads
every live file.

- **F7, blocker, fix round 2.** Fix 1's combine reads a bare artist as
  "X by X": with `artist` equal to `query` and no `media_type`, an album by
  the band beats the artist, 4 of 4 in these runs ("Play Pink Floyd",
  "Play Portishead", "Play some Aerosmith"); and "Justin Johnson Radio" with
  artist "Justin Johnson" drops to 0.74. This happens in the plainest play
  there is, so it passes WORKFLOW.md's bar for a second round. The fix:
  the combine is skipped when the folded artist is already in the folded
  query; the Destiny Waving shape still combines. The tests: "Pink Floyd"
  + "Pink Floyd" untyped resolves the artist, "Justin Johnson Radio" +
  "Justin Johnson" resolves the station at its pre-fix score, Destiny
  Waving still combines, and the 22 pinned live-music rows still agree.
  Then a fresh narrow test: the diff, the bare-artist and artist-named
  cases by hand, and the after-bench once more.
- **F8, should-fix, left over** with F4's coordinator-rewrite part
  (leftover #115): the coordinator's `ask_music` query drops words, and
  "Radio on Pandora" plays an owned station (2 of 4 on one sentence).
- **F9:** the expected cost of pick 0; the answer is the honest
  before-M43 one. No work.
- **F10, left over:** a music round 1 generating for 25 s with no tool
  call, 1 of 103 rows; with the no-query call (1 of 15, "didn't get enough
  detail"), for M44.
