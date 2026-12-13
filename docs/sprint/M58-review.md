# M58 design review

Reviewer: Opus 5.5, fresh session, 2026-12-13. Read: `CLAUDE.md`,
`docs/sprint/WORKFLOW.md` (steps, tiers, "What a test is for", "Measure
once"), `docs/sprint/M58-criteria.md`, `tool_service/main.py` (MA client,
`MA_READ_COMMANDS`, `rate_music`, `MUSIC_DRY_RUN`, the pick watcher, M60's
`playing_listed` / `queue_station` / `describe_playing`), `tool_service/taste.py`
(love / never, genre picks), `orchestrator/agents.py` (`AgentConfig`,
`AGENTS`, `agent_tool_defs`, `run_stream`), `orchestrator/routing.py`,
`orchestrator/model_lock.py`, `orchestrator/config_loader.py` (`MaxRounds`),
`orchestrator/pages_api.py` and `docs/features/pages-hub.md` (M57),
`docker-compose.yml` (both pairs' environment), `nginx/nginx.conf`,
`scripts/config_reload.sh`, `systemd/kronk-music-canary.*`,
`systemd/kronk-stt-prompt.service`, `docs/plans/PANDORA_STATIONS_AND_THUMBS_PLAN.md`,
`docs/plans/MA_UPSTREAM_LESSONS.md`, `docs/plans/MA_FORK_STATUS.md`,
`docs/plans/PANDORA_CREATE_STATION_PLAN.md`, `docs/sprint/M60-review.md`.

Music Assistant source: the running image (`ghcr.io/music-assistant/server:2.11.0b11`),
copied out of the container with `docker cp` into scratch:
`music_assistant_models/queue_item.py`, `music_assistant_models/player_queue.py`,
`music_assistant/controllers/player_queues/` and `providers/pandora/`.
The local checkout `../musicassistant-server` is at a different commit
(2.11.0.dev2026101603-32) and was not used.

## Live reads and their side effects

All from this host's loopback, read-only.

- **Music Assistant websocket** (`ws://127.0.0.1:8095/ws`; token read from
  `tool_service-dev`'s environment into a process variable, never printed).
  One connection: `auth`, `player_queues/all`, then `player_queues/items`
  (limit 500) for each of the 9 queues. No player or queue command. Side
  effect: one INFO line in MA's log ("WebSocket client authenticated as …").
- **Music Assistant container, files only.** `docker exec music-assistant-server
  python3 -c "import music_assistant, music_assistant_models"` (prints the
  package paths), then `docker cp` of the files named above. Checked after:
  no `.pyc` under site-packages was written today (`find -newermt` gives 0),
  so the import left nothing behind. No restart, no config read or write.
- **Home Assistant REST** (token from `tool_service-dev`'s environment, never
  printed): `POST /api/template` (the list of `integration_entities('music_assistant')`
  media players), `GET /api/history/period/…` for those 9 entities, 24 h with
  and without `significant_changes_only=0`, and 11 days with it. Only counts,
  states, `source` / `app_id` values and separator counts were read out; no
  artist or title list was printed or kept beyond scratch.
- **Tempo** (`http://127.0.0.1:3200/api/search`): `llm.gemma-4-e4b` spans of
  the last 7 days with `llama.prompt_n > 1500`, for generation timings.
- `docker ps`, `docker inspect` (MA's start time), `systemctl --user
  list-timers`, the llama unit file, `python3 scripts/work.py resume`
  (read-only report).

No chat route, dev or production, was called. No suite, bench or replay
was run. No request left the house (no MusicBrainz, no SearXNG).

## Block the build on these

### B1. "A station or radio chose this track": the queue can say, per item, in all but one case. The criterion must name the rule.

This is the question the guard rests on. M60's finding (`queue.sources`,
M60-review Q1) is not enough by itself: `sources` says what the queue was
started from, not who chose the item playing now. The item-level field is
`QueueItem.origin` (`music_assistant_models/queue_item.py`,
`QueueItemOrigin`: `container`, the album, playlist, artist, genre or
station the item was played from). It is on the wire: `player_queues/get`
returns `current_item.origin`, and `current_item.media_item.artists` as a
list (live read: both present on the kitchen and 0ab117 queues).

Where MA sets it (2.11.0b11, `controllers/player_queues/`):

| how the item got there | `origin` | evidence |
|---|---|---|
| played from an album, playlist, artist, genre | that container | `media_resolver.py:933-1060` (`_played_from`) |
| a single track played on its own | **none** | `media_resolver.py:939-940` ("a single track or radio played on its own has no origin") |
| dynamic station refill (Pandora, `radio_playlist://`) from the managed pool | **none** | `queue_loader.py:711` (`build_queue_item(queue_id, x)`) |
| dynamic station refill at the queue's end | the station | `playback_tracker.py:667` (`origin_for(dynamic_source, x)`) |
| autoplay / "don't stop the music" music fill | **none** | `queue_loader.py:860` |
| autoplay, similar-artist mode | the similar **artist** (not a source) | `queue_loader.py:905` |

And what `sources` shows (`controller.py:150-158`, `store_sources`
`controller.py:2673-2703`): artists, albums, playlists, podcasts,
audiobooks, dynamic sources and finite radios. **A single track is never
in `sources`.** M60-review Q1 guessed a track played alone would show
`sources: [<track>]`; the code says `[]`. `queue.is_dynamic` is true when
a dynamic source is present (`models/player_queue.py:84`).

Live, the three queues with items:

| queue | `sources` | `is_dynamic` | items by (scheme, origin container type) |
|---|---|---|---|
| kitchen puck `up20f83b0ac919` | Groove Armada Radio, `library://radio/302`, radio | true | pandora/none 117, pandora/radio 12, **library/none 4** |
| Satellite1 `up14c19fd8d1bc` | Justin Johnson Radio, radio | true | pandora/none 16 |
| 0ab117 `up20f83b0ab117` | SEA MONSTER, album | false | ytmusic/album 4 (positions 0-3), ytmusic/none 25 (positions 4-28, the autoplay fill) |

The four `library://track/…` items on the kitchen station are Pandora
tracks the house liked (each maps only to `pandora`, `favorite: true`).
They came from the station too.

The rule that follows, for the item playing (`current_item`):

1. **Station.** `is_dynamic` and the item's origin is none or a dynamic
   source. Pandora when the item's `media_item` maps to the `pandora`
   provider (uri `pandora://track/…`, or a `library://` uri whose
   `provider_mappings` include `pandora`). Any other dynamic source
   (`radio_playlist://`, a dynamic playlist): skip only.
2. **Autoplay** (what the criteria call "radio mode"; MA 2.11 deprecates
   `radio_mode` into a `radio_playlist://` source, `queue_loader.py:961-976`,
   which is case 1). Not dynamic, `sources` non-empty, and the item's origin
   is none or a container whose uri is not in `sources` (the similar-artist
   case). Skip only.
3. **Asked for.** The item's origin container's uri is in `sources`. Nothing.
4. **Cannot tell.** Not dynamic and `sources` is empty: a single track
   played on its own and the autoplay fill after it both read origin none,
   sources none. The guard does nothing (Drew: a specific ask always
   plays). Stated limit: autoplay after a single-track play is never
   guarded. Kronk's own plays use `enqueue: replace`
   (`music_resolve.py:41`, `main.py:2039`), so Kronk never mixes a hand-added
   track into a queue; the MA app's "play next" into a station queue would
   be read as case 1 only if the track is a Pandora track, which a hand
   pick cannot be.

**A station named for a blocked artist.** The source's `name` with a
trailing " Radio" removed, folded, equals the artist's key: the same rule
taste already uses to tie a station to its artist
(`taste.py:1073`, `re.sub(r"(?i)\s+radio$", "", …)` then `music_resolve.fold`).
For a `radio_playlist://playlist/<seed uri>` source, the seed uri names
the artist directly. Undecided in the scope: on "Groove Armada Radio",
is a *different* blocked artist guarded? Drew's rule protects what was
asked for, which is the station's own artist; recommend: on a station
named for artist A, the guard leaves A's tracks alone and acts on other
blocked artists.

Recommended criteria changes:

- Scope 6, first bullet: replace "The build determines the source from
  MA's queue" with the four cases above, by name.
- Criterion 5: the recorded states must be **pairs**: HA's state change
  and the `player_queues/get` result read at that moment. An HA state alone
  cannot tell an album track from an autoplay track (both `ytmusic://`).
  Add a case for 4 (single track, then autoplay: nothing), for a liked
  Pandora track (`library://` uri: thumbs down and skip), and for a station
  named for A playing blocked artist B (acts).
- The decision is a pure function, `guard_decision(ha_state, queue,
  blocked, guard_on, recent) -> action`, so criterion 5 calls it directly
  with no sockets.

### B2. The dev guard can reach the send path today; the instance check the criteria name does not exist in tool_service

The guard belongs in tool_service (B3). There:

- `SETTINGS_INSTANCE` is set only on the two orchestrators
  (`docker-compose.yml:250` production, `:451` dev). Neither tool_service
  has it.
- The orchestrator's reading of it defaults to `"production"` when unset
  (`orchestrator/settings_view.py:87`, `settings_auth.py:153`). Copying that
  pattern would make a dev tool_service with the variable missing send.
- `tool_service-dev` holds the same `HA_TOKEN` and `MA_TOKEN` as production
  (`docker-compose.yml:383-385`); dry run is `MUSIC_DRY_RUN=1` in `.env.dev`
  (read today), and the compose header documents turning it off for a test
  (`docker-compose.yml:334-336`).
- `rate_music` checks dry run inside the route (`main.py:3295`), after it
  has resolved a player from spoken words. The guard has an entity, not
  words; it needs the thumbs-down-and-skip half as a function.

Recommended:

- Add the variable to both tool_services in compose (`production` /
  `dev`), with the opposite default: **unset or anything but the literal
  `production` means log only.**
- Choose the guard's executor once, at startup: the live one only when the
  instance is `production` and `MUSIC_DRY_RUN` is off; otherwise one whose
  methods only log. The dev guard then holds no object that can send.
- Extract `thumb_down_and_skip(entity, state, uri)` from `rate_music`
  (`main.py:3299-3332`), keep `MUSIC_DRY_RUN`'s early return in it, and
  have both `rate_music` and the live executor call it. The uri comes from
  the queue's `current_item` (B1), not from HA: `rate_music` refuses
  anything but `pandora://track/` (`main.py:3287`), and liked Pandora
  tracks report `library://track/N` (MA_FORK_STATUS.md, "Found, not fixed";
  251 of 3 533 MA rows in the last 10 days). MA accepts the dislike by
  `library://` uri (MA_FORK_STATUS.md: "clear by `library://` URI — all
  pass").
- Note: the shared function also records taste feedback
  (`_taste_feedback`, `main.py:3299`). A guard thumb then lowers the
  artist's learned score too. Harmless for a blocked artist; say it.
- Tests (criterion "Testing never sends"): instance `dev` with
  `MUSIC_DRY_RUN=0`, and instance unset with `MUSIC_DRY_RUN=0`: a firing
  guard makes zero `ma_command` and zero `ha_call_service` calls (both
  patched).

**Off by default, and nothing flips it.** Store the switch in the guard's
own SQLite store, a missing row meaning off; the page's toggle is its only
writer. Keep it out of the live config directory: `/settings` copies config
between instances ("apply to dev first", "bring over from dev",
`docker-compose.yml:245-252`), so a switch in `tuning.yaml` could reach
production by a config copy. Give it no environment variable either.
Dev's store is under `data/dev` (`tool_service-dev` mounts `./data/dev` at
`/data`, production's data read-only at `/shared`), so a dev toggle never
reaches production. Criterion: a test that a fresh store, and a store
migrated from the previous schema, both read off.

### B3. Where the guard lives and how it watches

**tool_service.** It already holds the MA client (`ma_command`,
`main.py:2999`), the HA client, the dry-run flag, `rate_music`'s path,
taste's never-list matching, and a per-player watcher pattern
(`_watch_pick_loop`, `main.py:2521`). The orchestrator has none of the MA
side.

**Watch by polling HA, read MA only on a track change.** Every 5 s, M56's
template (`_fetch_players`, 1.5 ms median, M60-review Q2) for the pucks and
the Sonos; when a listed player's `media_title` or `media_artist` changes
while playing, one `player_queues/get` (already in `MA_READ_COMMANDS`,
`main.py:3020`; 1-4 ms measured in M60). That is boring, tests by feeding
states (B1), and costs ~10 ms per tick. A blocked track plays up to 5 s
before the skip; say so in the criteria. An HA websocket subscription is
faster but adds a long-lived connection and reconnect handling; MA's event
stream would put an auth line per reconnect in MA's log (M60-review A6).
Neither is needed at this scale (tenet 4). When the guard is off, no loop
runs (tenet 13: an off guard observes nothing).

**Which players.** Scope says the pucks and the Sonos. The Sonos does not
look like the pucks when it plays through MA: in 10 days of history its
`playing` rows carry `source: "Music Assistant"`, **no `active_queue`**, and
`media_content_id` `mass:RINCON_…` (3 rows), where the pucks carry
`source: "Music Assistant Queue"` and an `active_queue`. M60's
`playing_listed` (`main.py:3348-3352`) would skip the Sonos. Recommend: an
allow-list of entities in config (the four pucks and the Sonos), its MA
queue taken from `active_queue` when present, else the MA player id (the
Sonos's queue id is its player id, `RINCON_F0F6C157FD4801400`, read today).
A Shield, the Bravia and the MacBooks are not on the list, so criterion 5's
"a Shield or the TV → nothing" is the list, not a filter. The upper Shield's
MA entity reported Crunchyroll with a `media_artist` 46 times in 10 days;
it must never reach the guard.

### B4. The nightly read misses most of the day's artists with HA's default history call

`GET /api/history/period` defaults to `significant_changes_only`, which for
a media player drops attribute-only changes. A track change on a player that
stays `playing` is attribute-only. Last 24 h, the 9 MA entities:

| call | rows | rows from MA's queue | distinct artists |
|---|---|---|---|
| default | 136 | 64 | 14 |
| `significant_changes_only=0` | 727 | 611 | 79 |

Recommend the criteria name the call: `GET /api/history/period/<start>?filter_entity_id=<the MA media players>&end_time=<now>&significant_changes_only=0`.
Ten days of it took 0.08 s and returned 3.7 MB.

**What tells an MA play from the rest:** the row's `attributes.app_id ==
"music_assistant"`, per row, not the entity list
(`integration_entities('music_assistant')` includes the Shields and the
Bravia, `main.py:1297`) and not `source` (the Sonos says "Music
Assistant", B3). Counted over 10 days that rule keeps every puck and Sonos
play and drops all 46 Crunchyroll rows.

**Which instance.** Production's orchestrator, which holds production's
store and the page Drew reads. The orchestrator has no loopback port; it
is reached only through nginx on port 80 on every interface
(`docker-compose.yml` publishes only tool_service's 8003 and 8103 on
127.0.0.1). Recommend the timer use `scripts/config_reload.sh`'s pattern
(`docker exec` into the orchestrator to its own localhost, lines 12-28) and
nginx return 404 for the endpoint, as it does for `/config/`
(`nginx/nginx.conf:40-41`). Otherwise any device on the LAN can start an
hours-long model job.

### B5. Run time: the first run takes hours, and the daily run is not 60 artists

**Artist counts** (10 days, `app_id` rule, recorder holds 2026-12-03 on):
351 distinct artist strings. New artists per day, 2026-12-04 to 12-13:
77, 66, 31, 13, 25, 38, 41, 8, 6, 26 (median 28; Pandora stations bring
most). After the first run the nightly load is the day's new artists
(about 6-77), not the day's distinct ones (16-79).

**Model time**, from Tempo (217 `llm.gemma-4-e4b` generations with more
than 1 500 prompt tokens, last 7 days): duration p50 2.3 s, p90 3.7 s,
max 5.6 s; prompt p50 2 352 tokens at ~3 400 tokens/s; output p50 160
tokens at ~114 tokens/s. A `fetch_url` result adds up to 4 000 tokens
(`FETCH_TOKEN_LIMIT`, `main.py:204`), about 1.2 s more prompt per later
round.

**Estimate per artist** (the build measures the real figure, criterion 2):
facts by code 4-6 s (MusicBrainz 3-5 requests at 1/s: artist search,
release groups filtered to album and EP, 100 per page, more pages for a
prolific act, url relations for Wikipedia and label; one SearXNG query),
then 4 rounds at ~3 s each plus up to 3 tool calls at 1-5 s. About 25 s
typical, 45-60 s worst.

| run | artists | at 25 s | at 50 s |
|---|---|---|---|
| a typical night | ~28 | 12 min | 23 min |
| the busiest day seen | 77 | 32 min | 64 min |
| the first run (10 days) | 351 | 2.4 h | 4.9 h |

From 04:00 the first run ends between 06:30 and 09:00, into the morning.

**Daytime cost.** The lock is per generation, per model server
(`model_lock.py:1-14`). A batch run has no voice origin, so it queues as
`DISPLAY` (`model_lock.py:179`): a household chat request waits behind it
in arrival order, and a voice request overtakes waiters but not the
generation in progress, so it waits up to one batch generation (p90 3.7 s,
max 5.6 s), against a ~2 s local voice budget (tenet 12). Batch prompts
also displace the household's cached prompt prefix on the server.

Recommended:

- A run deadline in `tuning.yaml` (for example stop starting new artists
  at 06:30 local); the rest wait for the next night, and the last-run line
  says "N left for tomorrow". The first run then spreads over two or three
  nights with no special case.
- A third lock class, `batch`, that every waiting household request
  overtakes (`model_lock.acquire`, `model_lock.py:88`). One generation in
  progress still delays a request; say that in the feature doc with the
  p90 figure.
- Criterion 2's dev run of 10 days is 2.4-4.9 h on the model server the
  household uses (dev and production share it). Name its wall-clock cost and
  run it at night, or cap it (for example 40 artists) and scale the
  figure; WORKFLOW "Measure once" point 3.
- SearXNG: 351 queries in a night, then ~28 a night. Its upstream engines
  suspend themselves on captchas and rate limits, and the household's day
  searches go through the same instance. Pace the queries (the build
  measures what SearXNG tolerates; a few seconds apart costs ~15 min over
  351) and name a SearXNG failure on the last-run line (criterion 7
  already asks for that).
- 04:00 also follows taste's nightly rebuild (03:30, its model genre tags
  included) and coincides with `kronk-stt-prompt.timer` (04:00); the
  monthly patch run starts at 03:33 on the 1st and can restart the stack.
  The run must survive an orchestrator restart mid-run: per-artist commits
  to the store, so a restart loses at most one artist.

### B6. The verdict check, as worded, is not checkable in code

"Every figure in the reasons is on the fact sheet or a tool result" needs a
definition of "figure" and of "on". Prose reasons say "three albums",
"since March", "nine releases in two months". A string search fails both
ways: "3" is somewhere in any 4 000-token page, and "March 2025" is not
the "2025-03-14" on the fact sheet.

Checkable form:

1. `record_verdict(verdict: likely_ai | unsure | human, reasons: list[str],
   sources: list[str])`, enums and lists validated in code
   (`tools_required=True` on the agent, as the music agent has,
   `agents.py:486`).
2. **Sources:** every URL in `sources` and every URL in `reasons` must have
   appeared, exactly, in the fact sheet or a tool result of this run.
   This is the check that matters: an invented link is the likely
   fabrication.
3. **Numbers:** number words one to twenty are turned into digits; every
   digit run in `reasons` (`\d+`, a date split into its year, month and
   day parts) must appear as a number in the fact sheet or a tool result
   of this run. The fact sheet writes its dates both as ISO and as
   "Month YYYY", and its windows ("60 days", "90 days") as numbers, so a
   reason that quotes the sheet passes.
4. A `likely_ai` verdict needs at least one source, or one fact-sheet
   figure in its reasons; none: discarded.
5. Discarded: logged with the offending token, counted on the last-run
   line, the artist retried the next night. A run that ends without
   `record_verdict` (budget spent) is the same.

Stated limit: small numbers can pass by coincidence; the check stops
invented figures that appear nowhere, not misread ones. Criterion 3 then
has four unit cases: a passing verdict, an invented number, an invented
URL, a number word.

### B7. "Not reachable from chat": the mechanism exists; name it

Routing cannot reach an agent no rule names: `classify` returns a rule's
route or "direct" (`routing.py:466-497`), and the pipeline runs a
specialist only when that route is in `AGENTS` (`main.py:493-494`). The
leak is elsewhere: **every agent in `AGENTS` becomes an `ask_<name>` tool
on the coordinator** (`agent_tool_defs`, `agents.py:582-603`), except the
names in `_AGENT_TOOL_EXCLUDE` (`agents.py:579`, today `{"talkie"}`).
Putting `artist_check` in `AGENTS` without excluding it lets the
coordinator call it from chat.

Recommend: add `artist_check` to `_AGENT_TOOL_EXCLUDE` (no new mechanism,
no routing rule), and a test that the coordinator's tool list has no
`ask_artist_check` and no rule in `rules_table()` routes to it. Being in
`AGENTS` is what loads its prompt from the live config and lists it on
`/settings` (`agents.py:690-695`, `settings_view.py:103`), which the
criteria want. Two pieces of plumbing the build will need:
`MaxRounds` is a strict model with one field per agent
(`config_loader.py:146-154`, checked by `tests/test_config_loader.py`), so
`artist_check: 4` needs a field there and a line in both live config
directories' `tuning.yaml`; and the agent also shows in `/api/agents`'s
roster (`agents.py:1462-1471`), which is harmless.

`run_stream` reads request context (origin, voice style, the request
span). Called from a batch endpoint there is none; the build checks it runs
cleanly with no origin and makes the nightly run's root span itself
(criterion 7, one trace).

## Undecided cases (decide in the criteria)

### A1. Multi-artist strings

In 10 days, 21 of 353 artist strings join names: " & " 21 (17 Pandora, 3
YouTube Music, 1 Sonos), "," 2, " and " 1. No "feat." appeared. " & " is
also part of real names. Recommend: the nightly looks the whole string up
first; only when MusicBrainz has no artist by that exact name does it split
on " & ", ",", " feat.", " ft.", " x ", "/" and review each part. The guard
matches blocked keys against each entry of `current_item.media_item.artists`
(MA's own list, B1) and against HA's whole string, never by splitting.

### A2. MA versus HA spelling

Both come from MA's metadata; HA's `media_artist` is MA's artist names
joined. All 353 strings were distinct even case-folded. Use
`music_resolve.fold` keys (as `taste.matches_any` does, `taste.py:255-257`)
everywhere: store, skip lists, picks, guard.

### A3. Several MusicBrainz artists with one name

Common for short names. The fact sheet must say how many exact matches
there were and which MBID it used; with more than one, it gives the
candidates' disambiguation lines and the agent may look one up. Otherwise a
human namesake's catalogue decides an AI act's verdict, or the reverse.

### A4. Loved and flagged; blocked and loved later

Scope 1 skips loved artists, so a loved artist is never flagged. If Drew
loves an artist after blocking it, `local_genre_picks` adds `LOVE_BONUS`
(`taste.py:1082-1083`) only after the never-filter, so block must be applied in
that same filter. Recommend: block wins in picks and in the guard; the
page marks a blocked artist that is also loved.

### A5. A block while the artist plays

The guard acts on a track change only. Recommend: a block takes effect at
the next track start; nothing acts on the track already playing. Say it.

### A6. Unblock and Dismiss

Scope 5 makes Dismiss permanent. Unblock is undecided: back to "For
review", or treated as dismissed? Recommend dismissed (Drew has already
judged it twice), with a "review again" action only if Drew asks.

### A7. Picks and stations named for a blocked artist

`local_genre_picks` filters stations by exact name against `never`
(`taste.py:1095`), and `provider_genre_picks` the same (`taste.py:1146`):
a station named "<blocked> Radio" passes, because "X Radio" does not fold
to "X". Kronk could then pick it, and the guard (B1) would leave its
artist alone as "asked for by name" when nobody asked. Apply the block to
stations with the trailing " Radio" stripped, as `taste.py:1073` does.
Add it to criterion 6.

### A8. Who can press the buttons

`/ai-artists` is served through nginx to the whole LAN. Block, Dismiss and
especially the guard toggle (which sends to Pandora) need a stated answer:
open like the household's other pages, or behind the `/settings`
passphrase when `SETTINGS_PASSPHRASE_HASH` is set. Coordinator's call;
recommend the passphrase for the toggle only.

### A9. MusicBrainz client identity

Drew's decision: a generic client name and no contact details.
MusicBrainz asks API clients for a meaningful User-Agent with contact
information and may throttle those without it. The review made no request
to check. The build's first request must record what MusicBrainz does with
a generic agent (status, any 503); if it refuses, a project URL with no
personal details is the option to put to Drew. Not a contradiction yet;
the build reports it.

### A10. Calibration, criterion 1

The labelled set needs its sources: "widely reported AI acts" each with the
report's link, so the label is not the agent's own opinion. One verdict per
artist is a sanity check, not a rate; say so. An AI act missing from
MusicBrainz (likely for many) is decided on the absences and the web
results alone; the set should hold at least two of those.

## The thumbs-an-hour cap

The evidence on Pandora's bot protection:

- MA_UPSTREAM_LESSONS.md, which the criteria cite, does not mention it.
  The evidence is in `docs/plans/MA_FORK_STATUS.md` (around line 141) and
  `docs/plans/PANDORA_CREATE_STATION_PLAN.md:206`: HTTP 403, error 1215
  `s2s_high_score` (PerimeterX), from **logins**. A hand-built login was
  refused; ~12 fresh script logins in an hour tripped it even with the
  provider's own headers (2026-10-20).
- Nothing on record ties the block to feedback volume. The guard sends no
  login: `music/favorites/set_item` goes through MA's existing Pandora
  session (`providers/pandora/provider.py`, `set_favorite`).
- Household thumbs are by voice, a few a day.

Proposal: **6 actions an hour, 30 a day, across all players**, where an
action is a thumb or a skip. Past the cap the guard only logs "would have"
and the page says the cap was reached. Six is the hourly skip allowance a
Pandora free listener gets per station, so it never looks like more than a
person could do; the account's tier is unknown here and the build should
not depend on it. On today's figures (most new artists are not AI) a
blocked artist on a station is a few tracks a day at most, so the cap
should never bind in use. The same track at most once: key on the
queue item id plus the track uri.

## A simpler design

Two changes cut most of the cost without dropping anything Drew asked for:

1. **Code facts for every artist, the agent only where there is a
   signal.** Facts cost ~5 s an artist without the model. Run the agent
   only when the fact sheet shows a signal (a burst: at least N album or EP
   release groups in any 60 days, a first appearance under a year ago,
   no MusicBrainz entry, or a search snippet naming AI); record the rest
   as `human` "no signal" by code, reviewed again in 90 days. The first run
   becomes ~30 min of facts plus a model run for the flagged few; nightly
   runs, minutes. Drew asked that Kronk do the research, and the facts are
   Kronk's; whether an artist with no signal needs a model's word is the
   coordinator's call against "a dedicated agent decides". Tenet 5 favours
   it. The thresholds go in `tuning.yaml` and calibration (criterion 1)
   sets them.
2. **The guard polls, and only when on** (B3).

## Summary

| id | finding | block |
|---|---|---|
| B1 | Per item, `current_item.origin` plus `sources` and `is_dynamic` tell station, autoplay and asked-for apart; a single track then autoplay cannot be told (do nothing). `sources` never lists a track (M60's guess corrected). Recorded states must include the queue. | yes |
| B2 | tool_service has no instance variable; the orchestrator's defaults to production. Add one to both tool_services with a log-only default, pick the executor at startup, extract `thumb_down_and_skip` from `rate_music`, take the uri from MA (liked Pandora tracks are `library://`). Switch in the store, not config, not env. | yes |
| B3 | Guard in tool_service, polling HA every 5 s, MA read on a track change. The Sonos plays with `source: "Music Assistant"` and no `active_queue`; use an entity allow-list. | yes |
| B4 | HA's default history call drops track changes: 14 artists against 79 in 24 h. Name `significant_changes_only=0` and the `app_id` row filter. Timer via `docker exec`, endpoint 404 in nginx. | yes |
| B5 | 351 artists in 10 days, ~28 new a night. First run 2.4-4.9 h. Run deadline, a batch lock class, pace SearXNG, name the dev run's cost. | yes |
| B6 | Verdict check: structured `record_verdict`, sources must be seen URLs, digit runs must be seen numbers, number words converted. | yes |
| B7 | `_AGENT_TOOL_EXCLUDE` keeps it off the coordinator; no rule routes to it. `MaxRounds` needs a field. | yes |
| A1-A10 | Multi-artist strings, spelling, MusicBrainz namesakes, loved vs blocked, block mid-track, Unblock, station-name picks gap, page auth, MusicBrainz identity, calibration sources. | no |
| cap | Bot block evidence is about logins, not feedback. 6 actions an hour, 30 a day. | — |
