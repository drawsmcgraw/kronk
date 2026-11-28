# M43 build report: one music path, a music agent plans every play

Build agent, 2026-11-28. Criteria and rulings: `docs/sprint/M43-criteria.md`
(the rulings at its end win). Review: `docs/sprint/M43-review.md`.

Commits, in order:

| Commit | What |
|---|---|
| `22bf7af` | `music_stages.py bench --no-area-room` (scope 9) and its tests |
| `39a5ac5` | Before-measurement on the old code: bench and voice replay |
| `3b72627` | tool_service `/music`: opt-in candidates and pick (ruling 4) |
| `c01c63a` | The music agent, loop fields, play_music, routing, home, config, corpus, test deltas |
| `2097118` | Blueprint change 16 and rung 1; harness extended |
| `f202d80` | `music_stages.py` bp_trigger and the planned/other split (ruling 9) |
| `0cca20a` | Docs (criterion 10) |
| this file | Build report |

## Before-measurement (criterion 1), on the old code

The bench option was committed first; the dev pair was then rebuilt from
that tree (compose found the images current: only `scripts/` and `tests/`
had changed) and measured before any other change.

**Room for rows with no area: `Basement Theater`**, read from HA with
`{{ area_name('media_player.home_assistant_voice_0ab117') }}` through
`/api/template` (read-only); the player was `idle`.

**Bench** (`docs/bench/music_stages_2026-11-28_m43-pre.{json,md}`,
`--no-area-room "Basement Theater"`, 17:05 to 17:16 UTC, commit `22bf7af`):
100 rows sent, 3 skipped (history or tag), 0 overlapped production, not
stopped, every row HTTP 200. Latency p50 2.89 s, p90 6.26 s. Rules:
`home/music` 74, `direct/default` 15, `direct/messy` 6, `direct/lead_in` 5.

| stage | n | p50 | p90 |
|---|---|---|---|
| routing | 100 | 0 | 0 |
| llm_coordinator_round_1 | 26 | 2330 | 3616 |
| llm_round_any | 125 | 2586 | 4748 |
| tool.ask_home | 25 | 3051 | 5331 |
| llm_home_round_1 | 99 | 2620 | 4896 |
| tool.play_music | 99 | 47 | 704 |
| music.pandora_station | 26 | 10 | 155 |
| ma_searches | 79 | 18 | 725 |
| music.resolve | 52 | 39 | 747 |
| music.genre_plan | 38 | 10 | 64 |
| llama.cpp prompt_ms | 125 | 44 | 2287 |
| llama.cpp predicted_ms | 125 | 2339 | 2673 |
| llama.cpp prompt_n | 125 | 18 | 3844 |
| llama.cpp cache_n | 125 | 3830 | 4019 |

`llm_home_round_1` input tokens: p50 4,033, p90 4,040 (99 rounds).

Verdicts: `{"radio": 19, "none: no music.dry_run span (POST /music
answered 503)": 18, "none: no music.dry_run span (POST /music answered
502)": 11, "artist_only": 14, "title_or_album": 10, "playlist": 10,
"genre": 14, "none": 2, "none: no music.dry_run span (no play_music
call)": 1, "none: no music.dry_run span (POST /music answered 400)": 1}`.

By origin area (reported apart, scope 9): no area (sent "in the Basement
Theater") 58 rows, p50 2.88 s, nine 502s, one 503, one 400; Basement
Theater 6; Kitchen 19 (three 503s); **Office 17, of which 14 ended at 503**
(satellite1 unavailable, leftover #112).

**Voice replay** (`voice_replay.py --label m43-pre`): the run stopped
itself (exit 3) after row 138 of 166, `m14-thumbs-up-missed-best-part`:

```
voice_replay: STOPPED: media_player state changed after m14-thumbs-up-missed-best-part: [{'entity_id': 'media_player.shield', 'before': {'state': 'idle', 'media_title': "I'm addicted to Crimson Desert", 'media_artist': 'Asmongold TV  ', 'media_content_id': ''}, 'after': {'state': 'off', 'media_title': None, 'media_artist': None, 'media_content_id': None}}]
```

No tool ran on that row (the coordinator answered in words; HA matched
nothing locally): the downstairs Shield, a TV, went from idle to off on
its own. The upstairs Shield was playing TV (WBAL 11) throughout, so the
script skipped fuzzy-local rows "while a player is active". The 28 rows
not reached were replayed separately, by id, as
`docs/bench/voice_replay_2026-11-28_172030_m43-pre-rest.json`.

| file | pass | xfail | skip | fail | xpass |
|---|---|---|---|---|---|
| `voice_replay_2026-11-28_171647_m43-pre.json` (138 rows) | 94 | 18 | 25 | 0 | 1 (`m19-what-happens-if-i-ask-kronk-to-pause`) |
| `voice_replay_2026-11-28_172030_m43-pre-rest.json` (28 rows) | 21 | 0 | 5 | 1 | 1 (`inc-1121-fatboy-slim-heard-as-two-sentences`) |

The one fail, on the old code: `inc-1119-get-a-grit-aerosmith-basement`,
`ha.trigger` expected `album`, actual `catchall` (HA's sentence match).
The after-replay should be compared against both files. A quiet TV is
part of the before; the skips depend on it.

## What was built, file by file

**tool_service**
- `tool_service/main.py`: `MusicPick` and two `MusicRequest` fields,
  `candidates` (0 to 10, default 0) and `pick`. With candidates, an
  undecided search answers 200 `{"status": "undecided", "player",
  "candidates": [...]}` (`_candidates`: score ≥ `hint_min_score`, best
  first; `_undecided` opens a `music.undecided` span); below the floor,
  today's 502. `_play_pick` plays the given URI and type through
  `_play_named` (verify and dry run kept; a Pandora radio pick becomes the
  station). `_resolve_named` fills an optional `ranked` list. The shadow is
  skipped for a pick. The request log line has `artist=` (and `pick=`).

**orchestrator**
- `agents.py`: `AgentConfig.tools_required` and `no_answer`; the `music`
  agent (after home in `AGENTS`, so `ask_music` sits after `ask_home`);
  home without `play_music` and with a description that ends "Playing
  music is ask_music"; in `run_stream` a `tools.Turn` per run, held tokens
  and no retract for a `no_answer` agent, the three code-written endings
  through `_no_answer` (event `<agent>_no_tool_call`), `continue_turn`
  read at the terminal check, no forced synthesis for `no_answer`;
  `_terminal_speech` maps `Music undecided:`; a pick's narration.
- `tools.py`: `ToolResult.continue_turn`; `Turn`; `play_music`'s `artist`
  and `pick` properties and its query description; `strip_artist`;
  `undecided_sentence`; candidate handling; `execute(..., turn=None)` with
  `TAKES_TURN = {"play_music"}`.
- `llm.py`: `tool_choice` argument on `stream` and `_stream_body`, sent
  only when not `"auto"`.
- `routing.py`: `music_url`, `music_another`, `music` route to `music`.
- `prompt_defaults.py`: `PROMPTS["music"]`; home's text without the
  `play_music` line; `FILE_HEADERS` and `file_text` (the shipped file, for
  the editor).
- `config_loader.py`: `MaxRounds.music` (2); a missing prompt file takes
  its default with the warning `file is missing; the built-in default
  prompt is in effect (save it on /settings to write the file)`;
  `Config.defaulted_prompts`.
- `settings_view.py`, `settings_api.py`, `settings_save.py`,
  `static/settings.html`: source per file ("code default"), an absent
  prompt is no error and shows a "no file" badge, the editor opens on the
  shipped file, absent-and-absent is no conflict.

**config (shipped defaults only; no live directory edited)**
- `config/prompts/music.md` (new): header plus the prompt. **290 tokens**
  (llama.cpp `/tokenize`, 201 words).
- `config/prompts/home.md`: first line "… and control of music that is
  playing."; the `play_music` line removed (shipped home prompt 638 tokens).
- `config/tuning.yaml`: `max_rounds.music: 2`.

**blueprint**
- `ha/blueprints/mass_assist_kronk.yaml`: change 16, `kronk16`,
  `kronk_plans_types` (album, track, artist, radio, playlist; default
  `[]`), `plans: !input kronk_plans_types`, the two conditions, rung 1.
- `tests/ha_template_env.py`: `input_defaults` (HA's fill from defaults,
  sections included), `run_variables` uses it, `action_condition` renders an
  `if` template.

**scripts**
- `scripts/music_stages.py`: `--no-area-room`, `by_origin_area` in the
  bench summary; `bp_trigger` and `handoff` on the row, `handoff_kind`,
  `SUMMARY_BUCKETS` with `blueprint_then_kronk:planned` / `:other`;
  `voice_tracer/` appended to `sys.path` (see below).

**tests**
- New `tests/test_m43_music_agent.py` (51 tests): the agent's shape,
  prompt and menu; `required` on every music round and on no other agent;
  `tool_choice` through `llm.stream` and into the payload; each
  code-written ending and its event; candidates then pick; refused picks
  (0, 4, 9, -1, 1.5, True, "2"); pick with no list; second undecided
  search; repeated call; budget exhausted with no forced synthesis;
  parallel calls (search+pick, two undecided); `strip_artist`; direct
  dispatch unchanged; `/music` candidates, floor, unchanged 502, pick,
  dry run of a pick, shadow skip, `artist=` line; config_check on a
  directory without the prompt; `/settings` view and editor; a real save
  that creates the file (both base forms) and a conflict when it exists.
- `tests/test_m42_music_measurement.py`: `--no-area-room`,
  `by_origin_area`, `handoff_kind`, the split, `bp_trigger` on the Modern
  Times fixture (`catchall`, `other`).
- `tests/test_blueprint_handoff.py`: kronk16; the incident sentence from
  the kitchen ends "in the Kitchen" and resolves to the kitchen player; a
  resolved named target still goes bare; the input's default, options and
  variable; each type in and out of the input and the empty default
  (lookup and hand-off conditions), loose and catch-all, unowned playlist.
- `tests/voice_corpus.jsonl`: rows `inc-1128-spirit-on-the-water-kitchen`
  (kitchen), `m43-thunder-on-the-mountain`, `m43-dancing-in-the-dark`; 90
  rows' `expect.route` home → music (rules `music`, `music_url`).
- Deltas taught to existing tests (below): `test_m21_pins.py`,
  `test_routing_pin.py` (+ `fixtures/routing_pin.jsonl`),
  `test_m9_interleave.py`, and fakes in 17 other files.

**docs**: `voice-music-control.md` ("One music path"), `music-measurement.md`,
`config-directory.md`, `voice-regression-corpus.md`, `README.md` agent and
model tables, the plan's status header, the incident's Fix section.

## Decisions the criteria did not make

1. **The candidate list the model reads carries no URI.** Numbered lines,
   `1. track Spirit on the Water by Bob Dylan (ytmusic)`; the URI stays in
   the Turn. Ruling 5 picks by number, so a URI in the text could only be
   copied wrong.
2. **A pick request carries the candidate's name, artist and providers**
   back to `/music`, so the dry run and the bench verdict name the item
   (`music.resolved_name`). tool_service takes them as given: they are its
   own answer from the same turn, relayed by the orchestrator.
3. **No candidates for `kind: another`.** It resolves no name; leaving the
   field off keeps the direct call and the agent path posting the same
   request (`test_direct_dispatch` compares them).
4. **The "couldn't tell" sentence rides on the Turn** (`Turn.closing`, set
   with the candidates), and the loop says `turn.closing or
   agent.no_answer`. The loop holds no music words.
5. **One event name for all three causes**, `music_no_tool_call` with
   `cause` and `after_candidates`, as ruling 2 names it.
6. **The Turn reaches only `TAKES_TURN` tools.** Every other handler, and
   every test fake of `tools.execute`, keeps its `(name, args)` signature.
7. **A delegated music run's code-written ending is terminal**
   (`done.terminal = "no_answer"`): the coordinator relays it verbatim
   instead of rephrasing it.
8. **Refused pick values:** anything not an integer in 1..n (bool, a
   non-integral float, a string, 0, negative, past the list).
9. **Shipped `tuning.yaml` carries `music: 2`** with a comment, as research
   carries 8. Live files are untouched; production takes the field default.
10. **The editor's starting text for an absent prompt is built in code**
    (`prompt_defaults.FILE_HEADERS["music"]` + the default) and pinned
    byte-equal to `config/prompts/music.md`. The orchestrator image has no
    `config/`, and a build context on a release's `config/` would be the
    live directory once deployed.
11. **An absent prompts/ directory** defaults every prompt, each with its
    warning (the read reports each file missing). Not a case seen; noted.
12. **Fixtures that changed.**
    - `fixtures/routing_pin.jsonl`: 1,531 rows of the three rules changed
      route home → music in place (music 345, music_url 7, music_another
      1,179). The test's docstring requires that a deliberate routing
      change update the fixture in the same commit; M14 did the same.
      `ROUTES` in the test changed with it.
    - `fixtures/m9/replies.json` unchanged; `test_m9_interleave` states
      the one delta (the web UI stream of "play some jazz" names the music
      agent in its labels); `fixtures/m9/replies.py`'s stand-in model takes
      `**kw`.
    - `fixtures/music_live_pin.json` and `music_snapshot.json`: three rows
      added, nothing else. The snapshot reads were recorded with
      `scripts/music_snapshot_record.py --path both --id …` (MA read
      commands only; 9 reads asked, 12 reused); all 357 earlier MA entries,
      players, genres and taste compare equal.
13. **`strip_artist` uses string work, not a regex**:
    `test_mm_update_pin.py` forbids `re.compile` in `tools.py`.
14. **`music_stages.py` appends `voice_tracer/` to `sys.path`.** Prepended,
    its `main.py` shadowed the orchestrator's `main` for every test imported
    after it; on HEAD before this build, `test_m42_music_measurement.py`
    then `test_m21s2_save.py` failed 32 tests. Pre-existing, found here.
15. **Voice-stream retract tests** (`test_voice_stream.py`) used home's
    `play_music` round to exercise a streamed preamble. The music agent
    streams nothing, so those use home's `control_music` on a
    weather-pinned request; a new test checks the music agent's preamble
    is never streamed.
16. The bench summary reports **rows by origin area**, so office rows are
    "reported apart" (scope 9).

## Ruling 8, the M21 pins

Done without restructuring: the fixtures stay; `tests/test_m21_pins.py`
leaves `M43_NEW_AGENTS = {"music"}` out of the pinned set and takes M43's
delta back out before hashing (`_pre_m43` for home's text, `_pre_m43_tools`
for home's and the coordinator's menus, `_pre_m43_values`), as M36 and M37
did. The music agent's prompt, menu and values are tested in
`test_m43_music_agent.py`.

Keys whose expected value M43 changed (rendered with the delta off,
against the fixtures):

- `prompts.json` variants: 496 of 3,390. All 480 `home|…` variants; and
  16 pipeline keys: `pipeline|home_ok|call=0`, `|call=0|tools`;
  `pipeline|home_ok_voice_origin|call=0`, `|call=0|tools`;
  `pipeline|home_escalated|call=0`, `|call=0|tools`, `|call=1|tools`;
  `pipeline|home_failed_debug|call=0`, `|call=0|tools`, `|call=1|tools`;
  `pipeline|home_failed_friendly_voice|call=0`, `|call=0|tools`,
  `|call=1|tools`; `pipeline|direct|call=0|tools`,
  `pipeline|direct_voice_origin|call=0|tools`,
  `pipeline|direct_webui_local|call=0|tools`. No coordinator system text
  changed (every `coordinator|…` variant and every coordinator call's text
  key is equal).
- `prompts.json` base text: `home`.
- `menus.json`: `home|esc=0`, `home|esc=1`, `coordinator|esc=0`,
  `coordinator|esc=1`.
- `values.json`: `agent.home.tool_names`, `agent.home.terminal_tools`,
  `agent.coordinator.tool_names`.

## Live checks on dev (job 4)

Dev pair rebuilt from `f202d80`; `music_dry_run: true`; dev's live
directory loads with the music prompt defaulted:

```
config at startup: config/prompts/music.md: file is missing; the built-in default prompt is in effect (save it on /settings to write the file)
```

`/dev/api/settings` shows `prompts/music.md` as `prompt_source: "code
default"`, `absent: true`, no error. Nothing was saved there.

**Criterion 5 (ruling 11)**: two direct calls to LiteLLM from inside
`kronk-orchestrator-dev-1` (`LLM_SERVICE_URL`), the music agent's tool menu
(`play_music` only), its system text, and the user message "hello there",
non-streaming. No tool executed. Verbatim:

```
{"tool_choice": "required", "http": 200, "finish_reason": "tool_calls", "content": "", "tool_calls": [{"name": "play_music", "arguments": "{\"kind\":\"genre\",\"query\":\"music\"}"}], "usage": {"completion_tokens": 280, "prompt_tokens": 1044, "total_tokens": 1324, "prompt_tokens_details": {"cached_tokens": 0}}}
{"tool_choice": "auto", "http": 200, "finish_reason": "stop", "content": "", "tool_calls": [], "usage": {"completion_tokens": 32, "prompt_tokens": 1044, "total_tokens": 1076, "prompt_tokens_details": {"cached_tokens": 1043}}}
```

`required` reaches llama.cpp b9611 and is honoured: a tool call where
`auto` made none. `auto` returned **empty content**, not text (32 tokens,
finish `stop`; no reasoning field was printed), so the criterion's "auto
returns text" half reads "auto returns no tool call". One try each.

**The incident hand-off, one try** on `/dev/voice/api/chat`, gates open
(dry run on, no satellite busy, no MA queue playing, no production
pipeline span in five minutes), text "Play the song Spirit on the Water by
Bob Dylan. in the Kitchen":

- reply: `Dry run: would play the track Spirit On The Water by Bob Dylan on the Kitchen speaker. Nothing was sent to the speaker.`
- route `music/music`; one round, `agent_round` 2.25 s, 1,260 prompt
  tokens (418 cached), 240 completion tokens; one `play_music` call.
- `tool.play_music` span input: `{"artist": "Bob Dylan", "media_type": "track", "player": "the Kitchen", "query": "Spirit on the Water"}`
- tool_service: `music request query='Spirit on the Water' artist='Bob Dylan' media_type='track' player='the Kitchen' shuffle=False -> ['media_player.home_assistant_voice_0ac919_pe_01']`
- `music.dry_run`: `library://track/4105`, resolved "Spirit On The Water"
  by Bob Dylan, track. Trace `e98f8016c46acba2fd3c6a83c31bcb24`.

**Config check on a copy of production's live directory**
(`kronk-config/prod` copied to scratch without `.git`, deleted after):

```
orchestrator: warning: config/prompts/music.md: file is missing; the built-in default prompt is in effect (save it on /settings to write the file)
valid
```

exit 0.

Not run here (the test agent's): the after-bench, the after-replay,
criteria 2, 3, 4, 6, 7 live.

## Suite

`./scripts/run_tests.sh` on the committed tree (this report included),
last line:

```
8843 passed, 3 skipped, 62 xfailed, 6 warnings in 230.38s (0:03:50)
```

A run with this file present but not yet committed failed one test,
`test_m34_work_db.py::test_criterion_2_every_difference_from_the_old_reader_has_a_class`
(`{'GONE': ['items[M43].steps[M43-build.md]']}`): it imports the work
state at HEAD and reads the working tree, so an uncommitted step file
differs. Committed, it passes.

## Not settled

- **Criterion 5's `auto` half** returned empty content, not text (above).
  The check still separates the two choices; the coordinator may want the
  wording amended.
- **Round 1 on a pinned run is 1,260 input tokens**, over the criteria's
  "under about 1,200": the pinned run adds `escalate` and
  `ESCALATION_GUIDANCE`; without them 1,044. And 240 output tokens on the
  one live try (280 on the `required` check), most of it reasoning under
  `--reasoning-budget 256`: the round took 2.25 s against the expected
  1.2 to 1.6 s. M44's to weigh.
- **A spurious `pick` on round 1** ends the turn on "I couldn't tell which
  one you meant." (ruling 5: no list in the turn). The prompt and the tool
  description say to omit it; the live try did not send one. Worth a count
  in the after-bench.
- **The live home prompt still mentions `play_music`** (the criteria's
  decision). A coordinator delegation of a play to `ask_home` would be
  rejected by the loop and could end in free text; criterion 6's count of
  `tool_rejected agent=home tool=play_music` is the test agent's.
- **The before-replay ran with a TV playing upstairs**, so 25 + 5 rows were
  skipped as fuzzy-local while a player was active; the after-replay
  skips will move with the TV, not the code.
- Pre-existing, not M43's: `inc-1119-get-a-grit-aerosmith-basement` fails
  live (`catchall` for `album`); leftover #112 (satellite1) still makes the
  office rows end at 503.

No question for Drew.
