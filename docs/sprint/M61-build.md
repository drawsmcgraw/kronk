# M61 build report: step 1, retire the M11 decision path

Build agent, 2026-12-14. Criteria: `M61-criteria.md`, step plan item 1 and
the rulings on the design review; review `M61-review.md` sections 2.5 and
4. No change to what `/music` plays or says: the live pin
(`tests/test_music_live_pin.py`, 112 rows, fixture unchanged) passes, and
the three dev dry-run plays answer byte for byte as before. Steps 2 to 4
were not touched. No live config directory, `.env` or `.env.dev` was
edited; nothing was written to Music Assistant or HA; nothing played.

## Job 1: `/music/voice` has no caller (checked again)

- Repo: no reference outside `ha/rest_command.yaml`, tests and docs
  (`orchestrator/`, `scripts/`, `ha/` grepped for `music/voice` and
  `kronk_music`).
- HA, read only: `docker exec homeassistant grep -rn kronk_music /config
  --include=*.yaml` finds only `/config/rest_command.yaml` (lines 10, 15:
  the definition). `rest_command.` and `music/voice` appear in no other
  YAML. In `.storage`, `kronk_music` appears only inside the automation
  entity id `automation.kronk_music_assistant_voice_device_first`
  (`core.entity_registry`, `core.restore_state`, `trace.saved_traces`);
  `rest_command.kronk_music` and `music/voice` appear in no `.storage`
  file.
- HA's `rest_command.kronk_music` entry was left alone (dead config now,
  pointing at a 404).

## What was removed

**Files**
- `tool_service/music_decide.py`, `tool_service/music_shadow.py`
- `scripts/music_shadow_report.py`
- `tests/test_music_decide.py` (40 tests), `tests/test_music_say.py` (13),
  `tests/test_music_shadow.py` (15)

**Routes**
- `POST /music/say`, `POST /music/voice` (both 404 on dev, below).

**`tool_service/main.py`**
- The imports of `music_decide` and `music_shadow`; the startup warning.
- The shadow wrapper: `_play_music` and its `combine_artist` switch
  (`/music` calls `_play_music_live` with the artist combined, as it did),
  `_shadow_decide`, `_LIVE_SENT` and its write in `_play_verified`.
- The M11 block: `_LIBRARY_COMMAND`, `_RESULT_KEY`, `EXACT_LOOKUP_LIMIT`,
  `MUSIC_MODEL_URL`, `_MODEL_SYSTEM`, `_MODEL_SCHEMA`,
  `ask_style_or_named`, `ReadOnlyMusic`, `Decided`, `decide_sentence`,
  `MusicSayRequest`, `_say_not_found`, `music_say`.
- `/music/voice`'s `_VOICE_ANOTHER`, `voice_sentence`,
  `play_music_voice`.
- `_play_named`'s `dry_run` parameter (only `/music/say` set it).
- Unused imports (`ContextVar`, `dataclass`).
- `GET /config/effective`'s code text no longer lists the music model
  question.

**`tool_service/music_resolve.py`**: `prefer_provider`; `resolve_named`'s
`types`, `provider_order`, `strong_min`, `prefer_min` (the body is what the
no-argument path did). `parse_sentence` and its helpers stay (live
`_stripped_request` calls it).

**`tool_service/config_loader.py`**: `DECISION_STEPS`, `ProviderDomain`,
`ProviderOrder`, `ModelStep`, `Decision`, `Music.decision`. `Parser`
stays.

**`tool_service/settings_info.py`**: the env rows `MUSIC_SHADOW`,
`MUSIC_SHADOW_TIMEOUT_S`, `MUSIC_MODEL_URL`; `code_text` takes no argument.

**`tool_service/Dockerfile`**: `music_decide.py music_shadow.py` off the
COPY line.

**Env (`docker-compose.yml`)**: `MUSIC_SHADOW=1` and its comment on
`tool_service` (production) and `tool_service-dev`; `MUSIC_MODEL_URL` on
`tool_service-dev` (only the M11 question read it). The loopback port's
comment no longer names `/music/voice`; the port stays (scripts use it).
Reaches production only with the tag's deploy.

**Config keys (`config/music.yaml`, shipped)**: the `decision:` block and
its comment (`order`, `strong_min_score`, `title_min_score`,
`provider_min_score`, `provider_order.{artist,album,track,playlist,radio}`,
`model.{enabled,model,thinking,timeout_s}`). The `parser:` comment now
says what still reads it.

**Scripts**: `scripts/voice_replay.py --answers` (the M11 answer check:
`answers`, `answer_of`, `compare_answer`, `agree_with_live`,
`dev_players`, `expected_targets`, `lead_in_stripped`, `DEV_TOOL_SERVICE`,
`--tool-service-url`); `fold` and `post_json` stay (other modes use them).
`scripts/music_snapshot_record.py --path new` replaced by `--path
resolver` (records the resolver layer's reads).

**Tests changed**: `test_music_reads.py` keeps its live-path checks
(`ma_read` refuses writes, the read set equals the snapshot's, the
resolver's reads go through `ma_read`, `db_readonly`), drops
`ReadOnlyMusic` and the model question; `test_m43_music_agent.py` loses
`test_the_shadow_skips_a_pick` and `test_the_voice_route_reads_the_artist_as_before`;
`test_music_resolve.py`'s three `/music/voice` tests and
`test_voice_sentence_shapes` become one test that both routes are 404;
`test_music_dry_run.py` and `test_music_stripped.py` lose their
`/music/voice` tests; `test_m46_genre_match.py` loses two `voice_sentence`
asserts (the `pick.miss` asserts beside them stay);
`test_m12_text_capture.py` logs through `main`'s logger, not the shadow's;
`test_m21s2_view.py` no longer expects `MUSIC_SHADOW` or the model
question; `test_voice_replay.py` loses the `--answers` tests;
`test_voice_corpus.py`'s M11 parser assertions become the resolver layer.
New: `tests/test_m61_resolver_layer.py` (17 tests).

**Corpus rows**: `xfail.parser` removed from all 35 rows that carried it;
the `xfail` layers are `routing`, `live`, `resolver`.

## What replaced the corpus check

`tool_service/corpus_check.py` keeps its offline machinery (snapshot
replay, `offline_env`, the child process with every socket blocked) and
swaps the M11 layer for the **resolver layer**:

- Rows: every `play_music` row with kind `named` and a name (92). Genre
  (20) and the 3 nameless named rows are not resolver rows: the genre plan
  answers them, not the resolver.
- Request (`resolver_args`): the music agent's: `live_args` (the row's
  name, " by <artist>", type, kind, shuffle, origin) with `said` the
  sentence the orchestrator hands on (lead-in removed), `candidates` 5
  (`orchestrator/tools.py` `MAX_CANDIDATES`; a test pins the two equal),
  and no `player` (where it plays is the live pin's question; a row with
  an unknown speaker would otherwise never reach the resolver).
- Run: `main.play_music` itself, in the offline env, dry run on.
- Verdict (`judge`), recorded per row as `result`: **played** (`/music`
  would play the row's item), **candidate** (undecided, the item among the
  ranked candidates; the answer names its rank), **not_found** (a
  `no-such-item` row where nothing plays), else **fail** with the reason.
  The item comparison (`is_expected`): name equal after
  `music_resolve.fold`, or equal once a subtitle MA's name carries is
  dropped ("Mambo No. 5 (a Little Bit of...)", "Hôtel Costes 3 - Etage
  3"); the row's artist one of the credited; the type the row's when given.
- A row whose reads the snapshot lacks fails in the `/settings` check with
  that reason; the suite asserts no misses.
- `/settings` (`orchestrator/settings_corpus.py`): layer `"resolver"`,
  before/after shown as `<result>: <outcome>`, the answer key
  `resolver_rows` (was `parser_rows`); a music.yaml save and a lead-in
  save that changes a row's sentence run it as they ran the M11 layer;
  newly failing rows block the save unless overridden, overrides in the
  commit message, unchanged. The page text says "routing and the music
  resolver".
- Suite: `tests/test_voice_corpus.py::test_corpus_resolver`, strict xfails
  on `xfail.resolver`. `test_corpus_parser_says_not_music` stays
  (`parse_sentence`), and so does `test_parser_rows_carry_the_m11_fields`.

**Per-row results, shipped thresholds (suite and dev, identical):**

| result | rows |
|---|---|
| played | 87 |
| among candidates | 0 |
| not found, as meant (`no-such-item`) | 2 (`eval-put-on-the-radio-station-zorblax-fnordwave`, `eval-start-a-zzqx-florbent-radio-station-on`) |
| xfail (`xfail.resolver`) | 3 |

The 3 xfails, reasons on the rows:
- `plan-orbital-station-youtube`, `inc-1004-tell-kronk-orbital`: the row
  asks for a YouTube Music station "Orbital"; YouTube Music offers no
  stations in MA, so the Pandora "Orbital Radio" plays.
- `inc-1021-woodstock-from-pandora`: the household's only Woodstock
  station is "Sounds of Woodstock Radio"; it plays as a fuzzy match of
  "Woodstock Radio". Whether that is right is step 2's question.

No row reaches the candidate round on today's thresholds; the candidate
branch is covered by unit tests, and by the `/settings` test's edit.

**Snapshot**: one read added, nothing older changed.
`inc-1101-ask-kronk-groove-armada-radio` with the lead-in removed reads
`radio_name` as "Groove Armada" and asks `music/item_by_name` for it,
which the snapshot (recorded with the full sentence) lacked. Recorded
from the real MA with `scripts/music_snapshot_record.py --path resolver
--id inc-1101-ask-kronk-groove-armada-radio` (read commands only; merge
mode: "1 reads asked, 0 reused, 390 in snapshot"); MA answered "Groove
Armada Radio" (`library://radio/302`). Players, genres and taste in the
snapshot unchanged; meta now lists paths `live`, `resolver`.

**The `/settings` blocking test** now edits `play_min_score: 1.0` and
`candidate_min_score: 1.0`: exactly `inc-1017-pay-the-album-hotel-costes-3`
and `m14-lookalike-mambo-no-5` newly fail (their items score under 1.0 and
nothing below 1.0 is played or offered). With `play_min_score: 1.0` alone,
no row newly fails: Orbital moves to "candidate", the rest still play.

## Live keys the coordinator must remove

Both `kronk-config/prod/music.yaml` and `kronk-config/dev/music.yaml`:
the whole `decision:` block, line 82 to the line before `guard:` (its
comment header starting "# The decision order (sprint M11: POST /music/say
and its shadow," goes with it). Keys: `decision.order`,
`decision.strong_min_score`, `decision.title_min_score`,
`decision.provider_min_score`, `decision.provider_order` (`artist`,
`album`, `track`, `playlist`, `radio`), `decision.model` (`enabled`,
`model`, `thinking`, `timeout_s`). No other key retires in this step
(`resolver.candidate_min_score` stays until step 2). The live `parser:`
comment still names `/music/say`; harmless, optional to update.

## Dev checks

Dev pair rebuilt: `docker compose --profile dev up -d --build
tool_service-dev orchestrator-dev`. Dry run checked before each request
set (`GET :8103/health` → `{"status":"ok","music_dry_run":true}`; `.env.dev`
`MUSIC_DRY_RUN=1`).

**Dev's tool_service now runs on built-in defaults**, as expected with the
strict loader: `GET :8103/config/status` → `"source": "defaults", "ok":
false, "errors": [{"file": "config/music.yaml", "line": 82, "message":
"decision: unknown key"}]`. The live file was not edited. What that drops
on dev until the coordinator removes the block: dev's
`guard.players` (four speakers; the AI-artist guard only logs on dev).
The resolver thresholds in the live file equal the defaults.

**Three dry-run plays** (`POST :8103/music`, the music agent's arguments,
Office origin, `candidates` 5), before the rebuild and after:
`diff before.txt after.txt` → identical.

```
== Play the album Pulse by Pink Floyd
{"status":"dry_run",...,"detail":"Dry run: would play the album Pulse by Pink Floyd on the Office speaker. Nothing was sent to the speaker.","would_play":{"media_id":"library://album/1153","media_type":"album","enqueue":"replace"},...,"resolved":{"name":"Pulse","artist":"Pink Floyd","media_type":"album"}}
HTTP 200
== play Cracker Radio
{"status":"dry_run",...,"detail":"Dry run: would play the Pandora station Cracker Radio on the Office speaker. Nothing was sent to the speaker.","would_play":{"media_id":"library://radio/298","media_type":"radio","enqueue":"replace"},...,"station":{"name":"Cracker Radio","created":false}}
HTTP 200
== play some acid jazz
{"status":"dry_run",...,"detail":"Dry run: would play Kruder & Dorfmeister Radio, for acid jazz, on the Office speaker. Nothing was sent to the speaker.","would_play":{"media_id":"library://radio/306","media_type":"radio","enqueue":"replace"},"pick":{"label":"Kruder & Dorfmeister Radio","phrase":"acid jazz","kind":"station","provider":"pandora","source":"taste","terms":["acid jazz"],"named":null}}
HTTP 200
```

**Retired routes**: `POST :8103/music/say` → 404; `POST :8103/music/voice`
→ 404. In the dev image: no `MUSIC_SHADOW` or `MUSIC_MODEL_URL` in the env,
no `/app/music_decide.py` or `/app/music_shadow.py`.

**Dev's `/settings` corpus check runs.** `settings_corpus.check` called
inside `kronk-orchestrator-dev-1` (it writes nothing; no session needed
that way) with the shipped `config/music.yaml` as the candidate:
`{"error": null, "rows_checked": 178, "resolver_rows": 92,
"corpus_digest": "894c9ca17a09", "note": ""}`, `changed 0 newly_failing
[]`, 2.5 s. tool_service's half directly (`POST :8103/config/corpus`,
policy in effect): baseline and candidate each 92 rows, `{'played': 87,
'fail': 3, 'not_found': 2}`, the 3 fails the xfail rows above, 1.5 s.
With dev's own live file as the candidate the check refuses it:
`{"error": "the candidate does not validate", "errors": [{"file":
"config/music.yaml", "line": 82, "message": "decision: unknown key"}]}`.
So a `/settings` save of music.yaml on either instance is refused until
the live `decision:` block goes.

## Suite

`./scripts/run_tests.sh`, last line:

```
9472 passed, 3 skipped, 33 xfailed, 6 warnings in 234.25s (0:03:54)
```

Run after every code change in this build; only this report was written after it.

## Docs

`docs/features/voice-music-control.md` (the M11 section replaced by "The
M11 decision path: retired", `/music/voice` gone, HA's entry dead config,
what replaced the `/settings` check; three passages that named
`/music/voice` or the shadow), `voice-regression-corpus.md` (the resolver
layer, `xfail.resolver`, `--answers` retired), `config-directory.md`,
`voice-capture.md` (the shadow log stops growing, kept), `music-taste.md`,
`music-measurement.md`, `ROADMAP.md` line 64.

## Unsettled

- HA's `rest_command.kronk_music` (`/config/rest_command.yaml`, and
  `ha/rest_command.yaml` in the repo) is dead config pointing at a 404.
  Left as ordered; its removal is an HA-side step (a reload).
- `MA_READ_COMMANDS` still allows `music/{albums,artists,tracks}/library_items`,
  which only `ReadOnlyMusic` sent through `ma_read`. Left in: they are
  reads, and step 3 edits this set.
- `_genre_plan`'s and `_genre_plan_inner`'s `readonly` parameter: only
  `ReadOnlyMusic` passed it live; two tests still use the inner one to read
  without writing. Left in, comment updated.
- `scripts/music_stages.py` still excludes `music.decide` / `music.shadow`
  spans: needed for traces recorded before the deploy.
- `data/music_shadow.jsonl`, `data/dev/music_shadow.jsonl` kept (no
  deletion ordered); they stop growing at the deploy.
- The resolver layer judges an item by name, artist and type, not provider
  or URI. The two Orbital rows would pass on name alone if the comparison
  folded a trailing "Radio"; it does not, so they stay xfail. Accept sets
  per row are step 2's (ruling 1.2).
- `inc-1021-woodstock-from-pandora` still plays with `play_min_score` at
  1.0: MA's `music/item_by_name` answered the fuzzy lookup (`_pandora_station`),
  the hidden fuzzy play ruling 2.2 names. Step 2.
