# M61 design review

Reviewer: design review agent, 2026-12-14. Read only: no code, config or
test changed; no write to Music Assistant or any player. Reads used: the
repo at `178a8c5`, MA 2.11.0b11's code inside `music-assistant-server`
(`docker exec … cat`/`grep`), HA `/api/states`, `/api/services` and the
voice automation's config (GET), dev tool_service `GET /music/playing` and
`GET /music/players`, and `scripts/music_stages.py report --since
2026-12-01 --service prod` (Tempo, read only; 123 voice runs, 59 music
runs). `music/recently_played_items` and `providers` were **not** read
live: neither is in `MA_READ_COMMANDS`, and the brief allows MA only
through `ma_read`.

Verdict: the direction holds. Six things must change in the criteria
before a build starts: the latency criterion's premise, the exact-match
rule for duplicates and stations, the hidden fuzzy plays the scope does
not name, the refresh's provider list, home's `play_music` (keep it,
change it), and the M11 retirement's two live dependencies (the
`/settings` corpus check and the live `music.yaml` files).

## 1. Criteria that cannot be checked as written, or contradict

1. **Latency premise is wrong; criterion 7 contradicts scope A.** "Exact
   asks: unchanged or faster (no shadow)". The shadow is off the request
   path: `music_shadow.schedule` starts an `asyncio` task after the live
   answer exists (`tool_service/music_shadow.py:170-178`). Removing it
   frees background MA reads, nothing on the clock. Scope A adds work to
   every exact ask: the fact reads before round 1 and about 900 more
   prompt tokens (section 5). Measured rate: round 1 evaluates 1,298
   tokens (p50) in 383 ms uncached, 3,380 tokens/s; 12 of 52 production
   round-1 calls since 12-01 had any cache hit. So +900 tokens is about
   +270 ms uncached, and the reads add their parallel maximum (one
   `ma_read` with its own websocket connect and auth is about 140 ms:
   `music.pandora_station` p50 138 ms). Expect exact asks **+0.3 to
   0.6 s**, not unchanged. Criterion 7 needs a stated tolerance (say
   +0.6 s p50 on the exact rows), or it fails on the design itself.
2. **Criterion 1's grading is not fixed in advance.** Three of the 11
   have no single "item meant": bare "Weapon of Choice" ("likely the wrong
   recording", #155: which recording is right?), "Nujibus song music from
   YouTube Music" (which Nujabes track? any?), "Play the album. What am I
   doing in New Jersey?" (the album meant must be named). Each row needs
   its accept set (one URI, any of a set, or "honest not-found") written
   into the corpus row before the first run, and the number of tries per
   row stated (one each, or best of three). Otherwise "10 of 11" is graded
   after seeing the answers.
3. **"Code checks a pick is one it was offered or one on the facts'
   lists" has no mechanism.** Picks today are numbers into
   `tools.Turn.candidates`; a station in the system text has no number.
   See section 2.3 for the rule that makes this checkable (a fact-list
   pick is an exact-match query, checked by the exact rule).
4. **Scope C3 / criterion 5 versus F3.** Section 3: as written it
   reopens F3's failure. Criterion 5 should say "reaches the music agent,
   or ends on a code-written sentence with no play".
5. **Criterion 6 cannot hold as written.** "The M11 path is gone and
   nothing else breaks": the M11 layer is the only offline music check in
   the corpus, and it is what `/settings` runs before saving `music.yaml`
   (M21 step 2, criterion 12; `orchestrator/settings_corpus.py`,
   `tool_service/corpus_check.py`). Retiring it removes that guard. And
   the live `music.yaml` files carry a `decision:` block that the strict
   loader will reject once the schema drops it (section 4). The criterion
   needs both named: what replaces or retires the `/settings` check, and
   the live-config edit in the deploy.
6. **Two candidate caps.** B1 says `search_music` returns up to 8; C1 says
   play_music offers at most 8; `tools.MAX_CANDIDATES` is 5. Pick one
   number. Each candidate line is about 15 tokens, so 8 costs nothing;
   the model's choice among 8 near-noise names (the 0.45 band) is the
   risk, and criterion 1's 35 rows are its check.
7. **Round budget.** `tuning.yaml agent_loop.max_rounds.music` is 3 (play,
   pick, player refusal). With refresh and search the worst path is
   refresh → search → play → pick → refusal, 5 rounds. The criteria do
   not raise the budget or say which path gives up. At about 1.6 s a
   round (decode-bound: 179 output tokens p50 at 7.2 ms each) 5 rounds is
   8 s of LLM, inside the 15 to 25 s worst case but worth stating.
8. **A4 may read the wrong user.** `music/recently_played_items` filters
   by the calling user unless `userid` is passed (MA
   `controllers/music/controller.py:1232-1347`, `get_current_user()`).
   Kronk reads with `MA_TOKEN`; plays go through HA's Music Assistant
   integration, which logs under its own MA user. Kronk's token may see
   none of the house's plays. Also `fully_played_only` defaults true, and
   a radio queue logs every Pandora track, so "the last 10" without
   `user_initiated_only=True` is 10 tracks of one station. The build must
   read it once on dev before designing around it; the command must be
   added to `MA_READ_COMMANDS` first (it is a read, scope LIBRARY_READ).
9. **A6's command and scope.** MA's `providers` command needs
   PROVIDERS_READ; `music/sync` needs LIBRARY_MANAGE; waiting on a sync
   by task id needs `tasks/get`, SYSTEM_READ. Whether `MA_TOKEN`'s user
   has those scopes is unchecked (not readable without `auth.db`). Note:
   `providers/invoke_menu_action` is also PROVIDERS_READ and is an
   action; add commands to `MA_READ_COMMANDS` by exact name only.
10. **Placement as written defeats the cache it aims at.** "Fixed facts
    go in the system text after the speaker list": the speaker block ends
    on `origin.heard_line` (`agents.speaker_context`), which changes with
    the satellite that heard the request. Facts after it are re-evaluated
    whenever the room differs. Section 5.

## 2. Cases the scope leaves undecided

### 2.1 What "exact match" means, per type

The rule "name equal after folding, artist and type equal when given" is
right in spirit; it is silent on **several exact matches**, which is the
common case for tracks and short album names. Proposed rule, for the
criteria:

- A request is exact when, after folding (`music_resolve.fold`) and
  merging the same item across providers (same name, same artist, same
  type: the provider order then picks the copy), **exactly one item**
  matches the name, and the artist and the type when the call carries
  them. Two or more distinct items: candidates, not a play.
- **Track, no artist given.** "Weapon of Choice" matches Fatboy Slim's
  and every cover or live cut with that title. Under the rule above it
  goes to the model with the candidates and the taste facts; today it
  plays the top score. That is the #155 case, and the model with the
  household's top artists is the better judge.
- **Album with a common-word name** ("Pulse", "The Album", "Music").
  `fold` drops a leading "the", so "The Album" is "album". With
  `media_type` album and one library album of that name, exact; with
  several, candidates. With no type given, "Pulse" also matches an artist
  or a track of that name: candidates. Do not let the library bonus
  break an exact tie silently; offer both.
- **Station said as "X station" or "X" for "X Radio".** Pandora names
  owned stations "<seed> Radio"; the model sends `query` "Nugivus",
  `media_type` radio (incident, request 1). Folding does not equate
  "X", "X station" and "X Radio". For radio, compare with one trailing
  "radio" or "station" (and "radio station") removed from both sides.
  Without this, the station-list fact cannot make the model's pick exact.
- **Playlists**: name only (playlists have owners, not artists); the
  provider when the sentence named one.
- **Artist**: name only; an artist play is rarely ambiguous, but
  "Journey" or "Portishead" also name albums: with no type given,
  candidates unless the M43 F7 rule (artist equal to query, no type →
  artist) is kept. Keep F7's rule; it is a reading of the call, not a
  threshold.
- **`said` versus the model's query.** `/music` reads the station name
  from the user's sentence (`music_resolve.radio_name(req.said)`) and
  searches both. With a fact list, the model will write "Nujabes Radio"
  while `said` holds "Nugida's radio". The exact check must run on the
  model's query; `said` may add candidates, never veto an exact match.

### 2.2 Hidden fuzzy plays the scope does not name

C2 retires "play above a threshold without the model". Three plays of
that kind are not the resolver's threshold and must be in the scope by
name:

1. **`_pandora_station`** (`tool_service/main.py:3071`) asks MA's
   `music/item_by_name` first for every radio request and, when it
   returns a Pandora item, plays it with **no resolver at all**. MA's
   `_get_item_by_name` (`controller.py:4522-4600`) returns a library
   exact name match, else **the first global search hit**, "because
   search is already sorted by best match". That is a fuzzy auto-play
   with no score. Keep the library-exact branch (the returned name folds
   equal to the query), drop the fallback hit.
2. **The literal play** (`main.py` `_play_music_live`: "No candidates at
   all, or MA unreachable, keeps the old literal play"): HA's
   `play_media` by name runs MA's own search and plays its top hit. Under
   C2 this should be links and URIs only; a name with no candidates is
   an honest not-found.
3. **`/music/voice`** shares `_play_music` and has no model. See 2.5.

### 2.3 How a pick "from the facts' lists" is checked

Make it a query, not a new kind of pick: the model copies a listed name
into `query` with its type, and the exact rule (2.1) plays it. A listed
name is by construction an exact match, so the check is the exact rule
itself, with no second list in code. The "fails loud" case then reduces
to what M43 already enforces: a numbered pick outside the turn's list,
or a second undecided search, ends on the code sentence
(`music_pick_refused`). If `search_music` stays, its results must be
written to the same `Turn.candidates`, so `pick: N` names them by
number; a URI the model writes itself must never play.

### 2.4 Library does not have it, a provider does

The resolver already searches every provider (`_search_each`, MA's
global `music/search`), so a YouTube Music album outside the library is
a candidate today. Under the exact rule it plays at once when it is the
only exact match; otherwise it is offered. The undecided part is
Pandora: stock 2.11.0b11 has no station creation (dropped 2026-11-27), so
"play X station" for a station the account lacks has no provider answer.
`refresh_music_library` cannot create one either; it only picks up a
station created elsewhere (the Pandora app). The criteria should state
the expected answer: refresh at most once, then "I couldn't find a
station called X …".

### 2.5 `/music/voice` and typed plays

- **`/music/voice`** is the `rest_command.kronk_music` endpoint. HA has
  the service installed (`/api/services`: `kronk_music`, `reload`), but
  the live blueprint hands off with `conversation.process`
  (`ha/blueprints/mass_assist_kronk.yaml`, no `kronk_music` call;
  `kronk_plans_types` is `["track", "album"]` on
  `automation.kronk_music_assistant_voice_device_first`). Its tests call
  it "the unused rest_command path". Production's log covers only the
  container's 10 h uptime (0 calls). Decide: retire it with M11 (and the
  `rest_command`, an HA reload, no restart), or leave it on today's
  thresholds and say so. It cannot follow C2: it has no model to offer
  candidates to.
- **Typed plays** (chat `/message`, `/v1/chat/completions`, `/api/chat`)
  route through the same rules to the same music agent, so they get the
  facts and the exact rule unchanged. With no `origin` there is no heard
  line. Nothing breaks; both shims still need the live check (CLAUDE.md
  definition of done).

### 2.6 The time message with many speakers playing

`GET /music/playing` on dev now: 1 player playing, 114 characters. The
house lists 9 players; all 9 playing is about 1,050 characters, about 260
tokens, plus recent plays (10 × about 60 characters, about 150 tokens).
At 3,380 tokens/s that is about 120 ms, always uncached (it is the last
thing before the request). No cap needed; the M60 read's 1 s bound stays.

### 2.7 What the coordinator does with a play once home loses `play_music`

Home's description still offers "playing music" (`agents.py`
`AGENTS["home"].description`, shown in the coordinator's `ask_home`
menu), and production's live `home.md` still mentions `play_music`. A
play the coordinator hands to `ask_home` then meets a tool the loop
rejects (`TOOL_REJECTED_TEXT`) and an agent whose text is spoken: F3's
false "Playing …" or its timeout. Playback control (`control_music`,
`now_playing`, `rate_music`, `remember_music_preference`) stays with
home and is unaffected; the `playback`, `now_playing`, `rate` and
`taste` rules pin to home and never touch `play_music`. Section 3 for
the fix.

## 3. "Every play reaches the music agent": against F3

F3's reason (`M43-criteria.md` "F3, blocker"; `M43-fix1.md`): the
coordinator still sent 2 of 27 plays to `ask_home` after home lost
`play_music`; one ended on a false "Playing …" with no play call, one on
a 25 s timeout. Editing the prompt would not stop the delegation.
Home's loop speaks model text, so a home without the tool can lie.

That reason still holds. Production since 2026-12-01: 8 plays reached
the coordinator; 7 went to `ask_music`, 1 to `ask_home` (the Nugivus
request). Remove home's tool and that 1 in 8 becomes a possible lie,
which tenet 6 forbids and F3 already measured.

The criteria's goal (no play outside the model's judgement) is right;
the means is wrong. Recommended instead, both structural:

1. **Take "playing music" out of home's `description` and
   `routing_hint`** (the coordinator's menu text), leaving playback
   control. The coordinator picks `ask_home` for a play because the menu
   offers it there. Not a prompt edit to the live files; a code field.
2. **Home keeps `play_music`, under the exact rule and nothing else.**
   An exact match plays and is verified, as now. Anything else ends,
   terminal, on the not-found sentence naming the top candidates ("I
   couldn't find … The closest were Nujabes Radio and …"). No fuzzy play,
   no candidate round, no model text spoken. The rare misroute is honest,
   and the user's retry ("play Nujabes Radio") is exact.

Criterion 5 then checks that "playing Nugivus Radio." reaches
`ask_music` (menu change) and that a play forced to `ask_home` ends with
no play and no "Playing" claim. Changing home's description changes the
coordinator's prompt bytes: M21 pins (`tests/test_m21_pins.py`) move.

## 4. Retiring the M11 path

Everything that depends on it (grep of `music_decide`, `music_shadow`,
`ReadOnlyMusic`, `MUSIC_SHADOW`, `decide_sentence`, `/music/say`,
`parse_sentence`):

**Code that goes**
- `tool_service/music_decide.py`, `tool_service/music_shadow.py`.
- `tool_service/main.py`: the imports (35-51), the startup warning
  (149-151), the shadow wrapper in `_play_music`, `_LIVE_SENT` and its
  write in `_play_verified`, `_shadow_decide`, `ReadOnlyMusic`,
  `_LIBRARY_COMMAND`, `_RESULT_KEY`, `EXACT_LOOKUP_LIMIT`,
  `MUSIC_MODEL_URL`, `ask_style_or_named`, `Decided`, `decide_sentence`,
  `_say_not_found`, `POST /music/say` and `MusicSayRequest`.
- `tool_service/music_resolve.py`: `prefer_provider` and
  `resolve_named`'s `types`, `provider_order`, `strong_min`,
  `prefer_min` parameters (M11 only). **Keep `parse_sentence`**: the
  live `_stripped_request` calls it (`main.py:2021`; reached only with
  `stripped_request.refuse` on, off today), and so does
  `test_corpus_parser_says_not_music`.
- `tool_service/config_loader.py`: `Decision`, `ModelStep`,
  `ProviderOrder`, `DECISION_STEPS`; `Parser` stays with
  `parse_sentence`.
- `tool_service/corpus_check.py` (the parser-and-decision layer, whole),
  `tool_service/settings_info.py` (`MUSIC_SHADOW`,
  `MUSIC_SHADOW_TIMEOUT_S` rows; `corpus_run`),
  `orchestrator/settings_corpus.py` (its tool_service half, `POST
  /config/corpus`), `settings_save.py` (corpus overrides in the commit
  message), `tool_service/Dockerfile` (COPY line names both files).
- `docker-compose.yml`: `MUSIC_SHADOW=1` on production (line 112) and dev
  (line 401), with their comments. A compose change: it reaches
  production only with the tag's deploy.
- `config/music.yaml`: the `decision:` block and its comment.
- Scripts: `scripts/music_shadow_report.py`;
  `scripts/music_snapshot_record.py --path new`; `scripts/voice_replay.py`
  M11 answer-check mode (`/music/say`, the option at line 1266).

**Tests**: `test_music_decide.py`, `test_music_shadow.py`,
`test_music_say.py`, `test_music_reads.py` (ReadOnlyMusic and the model
question); the shadow monkeypatch in `test_m43_music_agent.py:470`;
`test_m12_text_capture.py:161-168` (shadow's logger);
`test_m21s2_view.py:119` (`MUSIC_SHADOW` in the env list);
`test_voice_corpus.py`'s "M11 parser assertions" (`test_corpus_parser`;
keep `test_corpus_parser_says_not_music` and
`test_parser_rows_carry_the_m11_fields` if the rows keep their fields);
`tests/music_snapshot.py` (`decide_row`); `test_music_parse.py` stays
with `parse_sentence`; `test_music_live_pin.py` pins the live path C2
changes, so its expectations change in the C2 step, not this one.

**Docs**: `voice-music-control.md` (shadow, `/music/say`, "The M11 parser
stays in shadow"), `voice-regression-corpus.md` (the parser layer),
`voice-capture.md`, `ROADMAP.md` line 64.

**What changes live**
1. **The live `music.yaml` files.** `kronk-config/prod/music.yaml` and
   `kronk-config/dev/music.yaml` both carry `decision:` (line 82). The
   loader is strict (`extra="forbid"`); with `Decision` gone that is an
   unknown key, and `config_loader.start()` then runs tool_service **on
   all built-in defaults**, dropping every live `music.yaml` edit
   (`config_loader.py:467-484`). `deploy_tag.sh plan` would catch it.
   The coordinator removes `decision:` from both live files (a
   `kronk-config` commit) in the deploy step, dev first. The same applies
   to any `resolver` key C2 retires (`candidate_min_score`).
2. **The `/settings` corpus check for `music.yaml`** loses its music
   half; the lead-in half (routing) stays. Either replace it with a
   resolver layer (each corpus play row through `/music`'s resolver
   offline on the snapshot: exact plays the expected item, or the
   expected item is among the candidates), or state that `music.yaml`
   saves are checked by routing only. The replacement is the better
   test of C1/C2 anyway; it is also the corpus's only offline music check
   once M11 goes.
3. The background MA reads per `/music` request stop; `data/music_shadow.jsonl`
   and `data/dev/music_shadow.jsonl` stop growing (keep the files; no
   deletion was ordered).
4. `/music/say` disappears. No live caller found (blueprint, rest
   command, orchestrator); `voice_replay.py`'s M11 mode is the only one.

## 5. Prompt size and the prefix cache

**What decides it: round 1 is decode-bound and mostly uncached.**
Production music round 1 since 12-01 (52 calls): prompt 1,298 tokens
p50, 383 ms uncached (3,380 tokens/s); output 179 tokens p50, 1,320 ms
(7.2 ms a token); a cache hit on 12 of 52. Round 2 hits the cache every
time (9 of 9: 166 tokens new, 1,270 cached). So prompt evaluation is
under a quarter of round 1, and the cache, when it misses, costs about
0.4 s on today's prompt.

**Expected round-1 cost of scope A and B**, uncached:

| Block | Size (measured or counted) | Tokens, about |
|---|---|---|
| Stations, sorted, name and provider | 908 chars of names (50) | 260 |
| Playlists, sorted | 561 chars (21) | 170 |
| Taste: rules, lists, top 15 artists | yaml lists empty today | 80 |
| Services line | one line | 20 |
| `search_music` and refresh tool definitions | two definitions | 250 |
| Recent plays (time message) | 10 × about 60 chars | 150 |
| What plays (time message) | 114 chars now, about 1,050 at 9 players | 30 to 260 |

About +900 to +1,100 tokens, **+0.3 s** uncached. The criteria's "+700"
is low by the tool definitions.

**Where each block goes** (llama.cpp b12844 caches the longest equal
prefix; Gemma's template renders the system content, then the tool
block, then the messages, per M45 review 2.1):

1. System text, in order of how rarely it changes: prompt, `kronk_facts`
   (changes daily), speaker lists, stations, playlists, taste. All sorted,
   same bytes from one request to the next.
2. **Move the heard-room line** (`origin.heard_line`, appended to the
   speaker block today) out of the system text, into the time message.
   Otherwise every fact after it is re-evaluated when the room changes,
   and so is the tool block.
3. Tool block (template).
4. History.
5. Time message: the time, what plays, recent plays, the heard room,
   the services line (a provider going down should not invalidate the
   tool block).
6. The request.

**#129 / #131** (open): `litellm/hooks.py` merges consecutive same-role
messages when no tool message is present, so a request with no history
sends `[system + time]` as one system message, and the minute's text
lands before the tool block. For the music agent that re-evaluates the
tool block (about 650 tokens after M61, about 0.2 s) on every
no-history request. Fixing it (merge only user/assistant runs, or never
merge a system message) is a separate single-variable change. Do not
fold it into M61; note it as a leftover with that figure.

Do not contort the design further for the cache. The low hit rate comes
mostly from the coordinator, home and music sharing one model, which
placement cannot fix, and the saving it guards is about 0.3 to 0.6 s on
a 6 s p50.

**Reads.** Five fact reads plus the speaker read plus the M60 read, each
an `ma_read` or HA call opening its own connection. Run them together
under one bound (1 s, as M56/M60), and read stations and playlists in
one tool_service call (`GET /music/library_lists`, one websocket, both
`library_items` commands), the same lists the resolver already scores
for radio and playlist requests.

## 6. `refresh_music_library`

From MA 2.11.0b11's code (no sync run):

- `music/sync(media_types, providers)` (`controller.py:624-674`) starts
  one background task per provider and media type whose
  `library_sync_<type>s` config is on, and returns the tasks. Waiting
  means polling `tasks/get` (SYSTEM_READ scope) or re-reading the
  library lists until they settle.
- **Pandora radios**: `get_library_radios` → `_get_stations` → **one**
  `POST station/getStations` (`pageSize` 250) through the provider's own
  `_api_request`, throttled at 4/s. **No login** unless the token has
  expired: a 401 triggers one re-login through the provider's own
  `create_auth_headers`, the path that passes Pandora's bot check
  (`MA_FORK_STATUS.md`: hand-built logins drew 403 `s2s_high_score`;
  the provider's own did not). Then one library upsert per station (50).
  Comparable Pandora REST calls measured 0.33 to 0.96 s
  (`PANDORA_CREATE_STATION_PLAN.md` step 3). Expect about 1 to 2 s.
- **Playlists**: YouTube Music and Spotify list their library playlists
  (a few API pages each); track lists sync only for playlists named in
  `library_sync_playlist_tracks`. Expect a few seconds.
- **`filesystem_local` must be excluded.** Its `sync_library` ignores
  the media type and walks the whole NAS library on every call
  (`providers/filesystem_local/__init__.py:625-627`: "we always run a
  scan of the entire library"). "All providers" in scope B2 would start
  a full library scan per refresh. Name the providers: `pandora` for
  radio; `ytmusic` and `spotify` for playlists. `builtin` playlists are
  MA's own and need no sync.
- **Cap**: once per request; at most once per 10 minutes across
  requests (a station created in the app is picked up by the first ask;
  a second refresh within minutes finds nothing new); skip when a sync
  for that provider is already running. Refusal names the time of the
  last refresh. Wait bound: 10 s, then answer from the lists as they
  are, and say the refresh is still running.
- Under `MUSIC_DRY_RUN=1` it logs the command it would send and sends
  nothing (as the criteria say). The one live sync at promotion is the
  coordinator's, with the providers named.

## 7. Split into steps

Yes. Four build sessions, one goal each, in this order:

1. **Retire M11** (C4). Pure removal, no behaviour change on `/music`;
   decide the `/settings` corpus check (section 4, item 2) and write the
   resolver layer if it is kept. First, because C2 changes the resolver
   the M11 layer also runs through: left in place, every C2 change fails
   M11 corpus rows that no longer matter. Coordinator: live `music.yaml`
   `decision:` removed in the deploy. Suite only; no bench.
2. **Code ranks, the model judges** (C1, C2, C3 as amended in section 3).
   The exact rule (2.1), no floor, the three hidden fuzzy plays (2.2),
   home's exact-or-terminal `play_music`, home's menu text, two undecided
   rounds per turn. The 47 rows go into the corpus here, accept sets
   first. Bench before and after: this is the accuracy change, measured
   alone (tenet 9).
3. **The facts** (scope A), with spans, fail-soft, the placement in
   section 5, the prompt (shipped default only: neither live config
   directory has `music.md`). The 47-row bench again: does the station
   list move the misheard radio rows.
4. **`refresh_music_library`** (B2), dry-run tested with MA mocked; the
   live sync at promotion.

Step 2 alone should fix most of the 11: in the incident the resolver's
top radio for "Nugida" was Nujabes Radio, at 0.45; with no floor the
model sees it. Step 3 then shows what the facts add on top, so their
cost is paid for evidence.

## 8. A simpler design

1. **Drop `search_music`.** With no score floor, `play_music` already
   is the search: an exact match plays, anything else returns the ranked
   candidates, and the model can call again with a better spelling or a
   name from the facts. The only thing `search_music` adds is looking
   without risking an exact play, and exactly-one-match is the case where
   a play is wanted. One less tool definition (about 120 tokens), one
   less path to test, and the round budget stays near 3 (plus one for
   refresh). Drew's "at least one tool" is met by the refresh.
2. **Fact-list picks are exact queries** (2.3): no second pick mechanism.
3. **Home keeps an exact-only `play_music`** (section 3) instead of losing
   it.
4. **Gate A4 and A6 on one dev read.** If `recently_played_items` with
   Kronk's token returns the house's plays (`user_initiated_only`, the
   HA user's id), keep it; if not, use Kronk's own play record or drop
   it. If no provider was unavailable in the last month of logs, the
   services line is a failure Kronk already reports specifically at play
   time; it can wait.

Each of these keeps Drew's handoff line: the model decides with the
house's music in front of it, can refresh MA's lists, and code plays only
exact matches.
