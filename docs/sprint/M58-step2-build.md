# M58-step2 build: the AI-artist guard

Build agent, 2026-12-13. Criteria: `docs/sprint/M58-step2-criteria.md`
(rulings B1-B3, the cap, A5, A8; re-read R1-R8). Nothing in this build sent
a command to Music Assistant or a player; dry run stayed on on dev
(`MUSIC_DRY_RUN=1` in `.env.dev`, read before the rebuild); the dev guard
was not turned on; `kronk-config/dev` and `kronk-config/prod` were not
edited; production was not touched.

## What was built

| Piece | Where |
|---|---|
| `guard_decision`, `Recent`, `Action`, the executors (`LogOnly`, `Live`, `choose_executor`), the template, the loop (`Guard`), `page_state`, the feed command | `tool_service/ai_guard.py` (new; added to the Dockerfile's COPY line) |
| `thumb_down_and_skip`, `rate_music` calling it; the executor chosen at startup; the loop's start and stop; `POST /ai_artists/guard`; the guard on `GET /ai_artists` | `tool_service/main.py` |
| Tables `guard_switch`, `guard_actions`, `guard_log` in `_SCHEMA`; `guard_on`, `guard_on_readonly`, `set_guard_on`, counts, seen key, log | `tool_service/ai_artists.py` |
| `guard.players` (the `Guard` model on `Music`) | `tool_service/config_loader.py` |
| `telemetry.root_span` | `tool_service/telemetry.py` |
| `POST /api/ai_artists/guard` (behind the `/settings` session when a hash is set), `guard_auth` on `GET /api/ai_artists` | `orchestrator/ai_artists_api.py` |
| The Guard section | `orchestrator/static/ai_artists.html` |
| `SETTINGS_INSTANCE=production` on `tool_service`, `SETTINGS_INSTANCE=dev` on `tool_service-dev` | `docker-compose.yml` |
| The guard | `docs/features/ai-artist-review.md` ("The guard"), `docs/features/config-directory.md` (the key) |
| Tests | `tests/test_m58_step2_guard.py` (60) |

## Per criterion

**1. The guard, by recorded pairs.** `guard_decision` is pure. Pairs are
built from the shapes in M58-review B1 and one read of `player_queues/get`
this build made through the dev tool_service (`ma_read`, three queues:
field names `current_item.queue_item_id`, `.origin.container.uri`,
`.media_item.uri/.artists[].name/.uri/.provider_mappings[].provider_domain`,
`sources[].uri/.media_type/.name`, `is_dynamic`), and one read-only
`/api/template` call for the template's output (the Sonos: `source` none
while off, `active_queue` and device key `RINCON_F0F6C157FD4801400`).
Tests, all passing:

| Pair | Test | Result |
|---|---|---|
| Pandora station track, blocked artist → thumb_skip | `test_a_pandora_station_track_by_a_blocked_artist_is_thumbed_down_and_skipped` | pass |
| Liked Pandora track (`library://track/5420`, maps to pandora) → thumb_skip by its library uri | `test_a_liked_pandora_track_on_a_station_is_thumbed_down_by_its_library_uri` | pass |
| `radio_playlist://` track → skip | `test_a_radio_playlist_track_is_skipped_only` | pass |
| Autoplay after an album (0ab117's fill; similar-artist origin too) → skip | `test_an_autoplay_track_after_an_album_is_skipped_only` | pass |
| Album or playlist played on purpose, same artist → nothing (asked) | `test_a_directly_queued_album_or_playlist_by_the_same_artist_is_left_alone` | pass |
| Single track, and its autoplay → nothing (cannot tell) | `test_a_single_track_and_its_autoplay_are_left_alone` | pass |
| Station named for the artist → nothing | `test_a_station_named_for_the_blocked_artist_is_left_alone`; radio_playlist seeds: `test_a_radio_playlist_seeded_on_the_blocked_artist_is_left_alone` | pass |
| Station named for A playing blocked B → acts on B; A's own track left | `test_a_station_named_for_a_acts_on_blocked_b` | pass |
| Not on the list (a Shield, the TV) → nothing; empty list → nothing | `test_a_player_not_on_the_list_is_left_alone`, `test_an_empty_list_acts_on_nothing` | pass |
| Same track twice → once (pure, and through the store) | `test_the_same_track_is_acted_on_once`, `test_the_same_track_twice_through_the_store_is_acted_on_once` | pass |
| Cap, hour and day (pure, and 8 tracks through the store: 6 then 2 refused; page shows "reached") | `test_the_cap_holds_for_the_hour_and_the_day`, `test_the_cap_through_the_store_counts_every_attempt_and_reads_on_the_page` | pass |
| Guard off → nothing, says what it would have done | `test_guard_off_does_nothing_and_says_what_it_would_have_done` | pass |
| Artist match: any `media_item.artists` entry, or HA's whole string, never a split; folded | `test_the_artist_matches_by_media_item_entries_or_has_whole_string_never_a_split` | pass |
| The Sonos (no `active_queue`) | `test_the_sonos_with_no_active_queue_is_read_by_its_player_id`, and in the tick test | pass |
| Each logged in the store and on a span | `test_every_decision_on_a_blocked_artist_is_logged_in_the_store_and_on_a_span` (4 rows, 4 `ai_guard.decision` spans, the unblocked artist neither) | pass |

**2. Dev never sends.** The executor is chosen once
(`main.guard_executor`, called from the lifespan): `ai_guard.Live` only
for `SETTINGS_INSTANCE == "production"` and `MUSIC_DRY_RUN` off, else
`LogOnly`, whose only attribute is a reason string.
- `test_any_instance_but_production_never_sends_even_with_dry_run_off`
  (instances `dev`, unset, `Production`, `"production "`; `MUSIC_DRY_RUN`
  off; `ma_command` and `ha_call_service` patched): three firing pairs
  (thumb_skip, autoplay skip, radio_playlist skip), each "would_have";
  zero MA calls, zero HA calls. Pass.
- `test_the_log_only_executor_holds_nothing_that_can_send`,
  `test_the_live_factory_is_never_called_off_production`,
  `test_production_with_dry_run_on_logs_only`,
  `test_thumb_down_and_skip_returns_first_under_dry_run` (both thumb
  values), `test_the_executor_is_chosen_once`. Pass.
- Positive control, so the zero counts mean something:
  `test_production_with_dry_run_off_sends_through_thumb_down_and_skip_only`
  (everything patched): taste feedback, `set_item` on
  `library://track/5420` with favorite False, `media_next_track` on the
  kitchen; skip-only makes no MA call. Pass.
- On the dev pair: rebuilt, `SETTINGS_INSTANCE=dev`, `MUSIC_DRY_RUN=1`;
  log line `ai guard: executor log only (instance 'dev')`.
  `python -m ai_guard` runs in the container's flat layout (usage line),
  and with `-e SETTINGS_INSTANCE=production` it answers
  `refused: SETTINGS_INSTANCE is production; feed a recorded pair on dev`.
  The live part of criterion 2 (guard on, one pair fed, MA's log checked)
  is the test agent's; not run here.

**3. Off by default.**
- `test_a_fresh_store_reads_off` (and reading a missing file creates
  nothing), `test_a_store_from_m58s_schema_reads_off_before_and_after_the_new_tables`
  (M58's four tables with a blocked row: off read-only; off after `db()`
  adds the guard's tables; the block untouched). Pass.
- `test_only_the_toggle_route_writes_the_switch`: an AST scan of
  `tool_service/`, `orchestrator/` and `scripts/`: the only SQL writing
  `guard_switch` is in `ai_artists.set_guard_on`, whose only caller is
  `main.ai_artists_guard`, the only route on that function is
  `POST /ai_artists/guard`. Pass. `test_startup_turns_nothing_on`. Pass.
- Live on dev: `GET /dev/api/ai_artists` after the rebuild (dev's M58
  store migrated by the first read): `"on": false, "since": null,
  "loop": false, "players": [], "log": []`.

**4. The page.** Guard section: On/Off, the toggle (or "unlock on
settings to switch" when a passphrase is set and the browser is locked),
the speakers or "no speakers listed", the cap ("N of 6 this hour, M of 30
in 24 hours", "cap reached" badge and sentence), "This instance only logs
(…): nothing is sent" on a log-only instance, a warning if the switch is
on but the loop is not running, and the log (outcome: did / would have /
left alone / failed / skip did not take, the action, track, artist,
speaker, case, time, and the why). Flex rows that wrap; log lines are
text: readable at phone width (not checked in a phone browser; the
test agent's).
- `test_the_tool_service_toggle_writes_the_switch_and_starts_and_stops_the_loop`,
  `test_the_page_data_carries_the_guard`,
  `test_the_orchestrator_toggle_is_open_without_a_passphrase`,
  `test_the_orchestrator_toggle_needs_the_settings_session_when_a_passphrase_is_set`
  (403 locked; 403 with cookie and no token; 200 with both; the page's
  data read hands back the token and leaves the idle clock alone),
  `test_the_page_has_the_guard_section`. Pass.
- Live on dev: `/dev/ai-artists` serves the Guard section;
  `guard_auth` reads `{"passphrase": false, "unlocked": true}` (no hash
  in `.env`). The toggle was not pressed on dev.

**5. Off observes nothing.** `guard_startup()` starts the loop only when
`guard_on_readonly()` reads on. `test_guard_off_starts_no_poll` (no
template call, no MA read, no task), `test_toggled_off_the_loop_stops_reading`,
`test_an_empty_list_makes_no_call`. The tick:
`test_a_tick_is_one_template_call_and_a_queue_read_only_on_a_new_track`
(one template call per tick over the listed entities; a queue read on the
first tick seen playing, on a title change, and after a pause; none on the
same title; the Sonos read by its device key),
`test_a_failed_queue_read_is_read_again_next_tick`,
`test_the_template_reads_only_listed_entities_and_the_fields_r1_names`.
Pass.

**6. Docs.** `docs/features/ai-artist-review.md` "The guard": the four
cases, the station-named rule, the artist match, the 5 s window and A5,
the cap, what it sends and the taste-feedback side effect, who can send,
turning it on and off and the passphrase (open on production today), the
telemetry, the feed command. `config-directory.md` names the key.

**7. Suite.** `./scripts/run_tests.sh` on the committed build (f6c2d50),
last line:

```
9660 passed, 3 skipped, 65 xfailed, 6 warnings in 243.24s (0:04:03)
```

The run before the commit had one failure, verbatim:
`FAILED tests/test_m34_work_db.py::test_criterion_2_every_difference_from_the_old_reader_has_a_class`
(`AssertionError: {'GONE': ['items[M58-step2].steps[M58-step2-build.md]']}`).
That test imports the work state at HEAD and compares it with the working
tree, so an uncommitted step file fails it; with this report held aside
it passed (32 passed), and the run above was made with the build
committed and this report not yet in the tree. Committed, the report is
in both.

**8. At promotion**: the coordinator's.

**R2, the key.** `guard.players`, default `[]`, each a
`media_player.<lowercase>` id, no duplicates, at most 20.
`test_guard_players_defaults_empty_and_validates`,
`test_tool_services_validate_route_accepts_the_key` (the orchestrator's
`/settings` save validates `music.yaml` through tool_service's
`/config/validate`; no orchestrator schema holds `music.yaml`). Pass. The
shipped `config/music.yaml` is unchanged (it equals the built-in defaults,
`test_shipped_music_yaml_loads_and_equals_the_builtin_defaults`).

**R3, rate_music unchanged.** Its 22 tests in `tests/test_music_rate.py`
pass unedited; `test_rate_music_thumbs_down_goes_through_thumb_down_and_skip`
pins that the dislike and the skip are sent only from
`thumb_down_and_skip`.

## Plumbing choices the criteria left open

1. **`guard_decision`'s signature** gains a keyword-only `players` (the
   allow-list; it was not in the five named arguments). `recent` is
   `Recent(hour, day, seen)`: the cap's counts and the same-track keys.
2. **An action is one track**: thumb-and-skip counts once, skip-only
   once. Every action includes exactly one skip, which is what the
   six-an-hour figure is about.
3. **A log-only "would have" counts against the cap and sets the
   same-track key**, as a live action does, so dev behaves as production
   would and the cap can be seen on dev. A decision the cap or the key
   refused does not count.
4. **The store**: `guard_switch` (one row, `id = 1`, `on_`, `at`);
   `guard_actions` (one row per counted action: time, entity, queue item
   id, uri, action; the cap's counts and the same-track key read from it;
   rows over 7 days pruned); `guard_log` (the page's log; last 500 rows
   kept, 50 shown). Every attempt is written to `guard_actions` before the
   executor is called.
5. **Startup reads the switch read-only** (`guard_on_readonly`): a
   missing file, table or row is off, and nothing is created.
6. **Telemetry**: tool_service's sampler keeps only traces rooted at a
   SERVER span, so a span opened in the loop would be dropped. Added
   `telemetry.root_span`: each decision on a blocked artist is the root of
   its own trace (`ai_guard.decision`), with the dislike's `ma.command`
   and the skip's `ha.call_service` under it. The 5 s reads are not traced.
7. **Dynamic source**: a source with `is_dynamic`, `media_type: radio`, or
   a `radio_playlist://` uri. A dynamic queue whose item's origin is a
   non-dynamic container that is not a source is "cannot tell": nothing.
8. **radio_playlist named for the artist**: MA names it `"<seed> Endless
   Mix"` (`providers/radio_playlist/__init__.py:84`) and its uri is
   `radio_playlist://playlist/<seed uri>`. Left alone: an artist seed whose
   uri is one of the item's artists' uris; the seed track or album itself
   playing; the name before " Endless Mix" folding to the artist's key.
9. **"Playing"** is HA state `playing` only. Paused, buffering or idle
   clears the speaker's last title, so a resume reads the queue once more
   (the same-track key stops a second action). A failed queue read clears
   it too, so the next tick reads again. A tick that fails (HA down) is
   logged once per distinct error and the loop goes on.
10. **`thumb_down_and_skip(entity, state, uri, thumb=True)`** returns
    `{"dry_run", "skipped", "next", "skip_error"}`; a refused dislike
    raises `MAError` (rate_music answers 502 as before; the guard logs
    "failed"). It opens its own HA client for the verify poll. The
    guard's thumb records taste feedback with the reason `thumb_down`,
    as the spoken one does.
11. **The toggle's auth on the page**: `GET /api/ai_artists` carries
    `guard_auth` (`passphrase`, `unlocked`, the session's token when
    unlocked). It reads the session with `settings_auth.session_of`, not
    `session_view`, so the page's one-minute refresh does not keep a
    `/settings` session alive past its idle limit. Locked: a link to
    `settings`, no unlock form on this page. A confirm dialog only when
    the executor is live.
12. **The feed command**: `python -m ai_guard feed <file | ->`; the file
    is a path inside the container (`data/dev` is `/data` there) or stdin
    (`docker exec -i … - < pair.json`). The pair's `ha_state` may be the
    template row or HA's `/api/states` shape. It refuses on production
    before reading the file or opening the store, and passes a factory
    that raises to the executor choice, so it can never hold `Live`.
13. **Compose**: `SETTINGS_INSTANCE=production` on `tool_service`,
    `SETTINGS_INSTANCE=dev` on `tool_service-dev` (in `environment:`, which
    overrides `.env.dev`). A test pins both and that no other service but
    the production orchestrator carries `production`.
14. The page's intro no longer says "Nothing here sends anything": it
    says Block, Dismiss and Unblock send nothing, and only the guard,
    when on, does.

## Not settled (for the coordinator)

- **Switching on acts on the track already playing.** R1 has the first
  tick read every listed speaker it sees playing, so turning the guard on
  while a station plays a blocked artist thumbs that track down at once.
  A5 is about a block made mid-track (that never acts: a block changes no
  title). If the switch should wait for the next track too, the loop
  would record each speaker's current title on its first tick without
  deciding. Built as R1 reads; the feature doc states it.
- **A radio_playlist seeded on a track or album by blocked artist A**
  plays A's other tracks; the seed's artist is unknown without a read R1
  does not allow, so those are skipped. An artist seed is protected.
- **The verify poll holds the loop** for up to `verify.timeout_s` (8 s)
  per action; other speakers' ticks wait that long. At six actions an
  hour, accepted.
- **"Readable at phone width"** is by construction (flex-wrap, text log
  lines, the viewport tag); not checked in a phone browser.
- Live criterion 2 on dev (guard on, a recorded pair through `feed`,
  MA's log for `set_item`/`next` from dev) is left to the test agent; dev's
  `guard.players` is empty until the coordinator sets it.
