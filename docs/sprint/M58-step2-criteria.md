# M58-step2 pass criteria: an opt-in guard thumbs down and skips a blocked artist's track when a station or radio picked it

Source: Drew, 2026-12-13, with M58 (`docs/sprint/M58-criteria.md`, the
order and Drew's decisions quoted there). The decisions this step rests on:

- the guard, with an on/off toggle on the page, **default off**: "I want to
  be able to turn it on when I'm ready";
- "specific name requests should go through. A specific ask from a user
  should always override something like this";
- "Make certain that the testing phase never sends any actual thumbs down
  messages to music assistant."

Split from M58 after its design review (`docs/sprint/M58-review.md`,
e3c95d5). Starts after M58 is promoted: it acts on M58's blocked list and
adds to M58's page. Before writing the brief, the coordinator re-reads
this file against M58 as built.

Handoff line: a guard, off until Drew turns it on at `/ai-artists`,
thumbs down and skips a blocked artist's track when a Pandora station or
autoplay picked it, and never touches a track someone asked for.

**Tier 3**: a watcher that acts on players. Design review done (M58's).

## Rulings on the design review (coordinator, 2026-12-13)

- **B1 accepted.** The source of the item playing is read from MA's queue
  (`player_queues/get`: `current_item.origin`, `sources`, `is_dynamic`,
  `current_item.media_item` and its provider mappings), by the four cases
  below. On a station named for artist A, A's tracks are left alone and
  other blocked artists are acted on.
- **B2 accepted.** tool_service gains `SETTINGS_INSTANCE` in compose
  (`production` / `dev`); unset or anything but the literal `production`
  means log only. The executor is chosen once at startup: the live one
  only when the instance is `production` and `MUSIC_DRY_RUN` is off;
  otherwise one whose methods only log, so the dev guard holds no object
  that can send. `thumb_down_and_skip(entity, state, uri)` is extracted from
  `rate_music`, keeps `MUSIC_DRY_RUN`'s early return, and both `rate_music`
  and the live executor call it. The uri comes from the queue's
  `current_item` (liked Pandora tracks report `library://track/N`; MA
  accepts the dislike by that uri). A guard thumb also records taste
  feedback, as a spoken thumb does; harmless for a blocked artist, and the
  feature doc says so. The on/off switch lives in `ai_artists.db`, a missing
  row meaning off; the page's toggle is its only writer. Not in
  `tuning.yaml` (`/settings` copies config between instances), not an
  environment variable.
- **B3 accepted.** The guard runs in tool_service. When on, every 5 s it
  reads the listed players through M56's template; when a listed player's
  title or artist changes while playing, one `player_queues/get`. When off,
  no loop runs (tenet 13). A blocked track plays up to about 5 s before the
  skip; the feature doc says so. Players: an allow-list of entities in the
  live music config (the four pucks and the Sonos); the queue id from
  `active_queue` when present, else the MA player id (the Sonos plays with
  `source: "Music Assistant"` and no `active_queue`). A Shield, the TV or a
  MacBook is not on the list.
- **The cap accepted:** 6 actions an hour and 30 a day across all players,
  an action being a thumb or a skip. Past the cap the guard logs what it
  would have done and the page says the cap was reached. The same track at
  most once, keyed on the queue item id and the track uri. The evidence on
  Pandora's bot block is about logins, not feedback; the guard sends no
  login.
- **A5 accepted.** A block takes effect at the next track start; nothing
  acts on the track already playing.
- **A8, the toggle:** behind the `/settings` passphrase when
  `SETTINGS_PASSPHRASE_HASH` is set (it sends to Pandora); Block, Dismiss
  and Unblock stay open like the household's other pages.

## Re-read against M58 as built (coordinator, 2026-12-13)

Checked against `item-M58` (3c316a6) and the running system. Each line is
a decision the build follows.

- **R1. The poll is the guard's own template.** M56's `_fetch_players`
  (`tool_service/main.py`, `_PLAYERS_TEMPLATE`) returns entity, name,
  area, state, type and device key; no title, artist, content id,
  `source` or `active_queue`. The guard makes one `/api/template` call a
  tick over the allow-listed entities, returning for each: `state`,
  `media_title`, `media_artist`, `media_content_id`, `source`,
  `active_queue`, and the MA device key the way `_PLAYERS_TEMPLATE` reads
  it (the queue id when `active_queue` is absent). One
  `player_queues/get` (through `ma_read`, already allowed) when a listed
  player is playing and its title or artist differs from the last tick,
  including the first tick it is seen playing. Nothing else is read.
- **R2. The allow-list** is a new key in `music.yaml`, `guard.players`
  (a list of `media_player.*` entity ids), accepted by every schema that
  validates `music.yaml` (tool_service's loader, and whatever the
  orchestrator's `/settings` save checks it against, so a save keeps
  working). Code default: empty. An empty list means the guard acts on
  nothing and the page says "no speakers listed". The coordinator sets
  dev's list before the test (`kronk-config/dev`, `config_reload.sh dev`)
  and production's at promotion. Live MA players today: three pucks
  (`home_assistant_voice_0ac919_pe_01`, `home_assistant_voice_0ab117`,
  `satellite1_d8d1bc`) and the Sonos (`sonos_move_derp_2`, queue
  `RINCON_F0F6C157FD4801400`): three pucks, not four. The Shields, the
  Bravia and the MacBooks are never listed.
- **R3. One gate for both actions.** `thumb_down_and_skip(entity, state,
  uri, thumb=True)`: `MUSIC_DRY_RUN` returns first, before any call. With
  `thumb`: taste feedback, `music/favorites/set_item` on `uri`, then the
  skip. Without (`thumb=False`, the skip-only cases): no MA call, no
  taste feedback, only `media_next_track`. Both verify the title changed,
  as `rate_music` does (tenet 6); a skip that does not take is logged as
  such and not retried. `rate_music`'s checks, replies and existing tests
  stay as they are.
- **R4. The store.** The switch, the action log and the cap's counts are
  new tables in `ai_artists.db`, added by `CREATE TABLE IF NOT EXISTS` in
  the existing `_SCHEMA` (the store has no other migration). "Migrated
  from M58's schema" is an M58 store file with its four tables and none
  of the guard's. Every attempted action counts against the cap, a
  failed one too.
- **R5. The toggle** is `POST /api/ai_artists/guard` on the orchestrator,
  forwarded to tool_service as Block is. When `SETTINGS_PASSPHRASE_HASH`
  is set it needs the `/settings` session (`settings_auth.session_of` and
  the `X-Settings-Token` the settings saves use); unset, it is open, as
  Block is. Production's `.env` has no hash today, so on production the
  toggle is open; the feature doc says so.
- **R6. The loop's life.** tool_service runs one uvicorn process
  (`tool_service/Dockerfile` CMD, no workers flag), so one loop per
  instance. At startup it starts the loop only when the switch reads on;
  the toggle starts or cancels it. Production and dev each run their own
  loop on their own store (`data/` and `data/dev/`).
- **R7. Feeding a recorded pair on dev** (criterion 2) needs no route: a
  command in the module, run in the dev container (`docker exec`), that
  takes a recorded pair from a file and runs one tick through the same
  executor choice and store the loop uses. It refuses, writing nothing,
  when the instance is `production`. No HTTP route can feed a pair.
- **R8. `SETTINGS_INSTANCE`** is added to `tool_service` (`production`)
  and `tool_service-dev` (`dev`) in `docker-compose.yml`. The deploy
  rebuilds tool_service; nothing else in compose changes.

No wall-clock waits: no soak, no playback. The suite is the only long run.

## Scope

1. **The guard decision is a pure function**,
   `guard_decision(ha_state, queue, blocked, guard_on, recent) -> action`,
   called by the loop and by the tests with no sockets. For the item
   playing:
   1. **Station.** `is_dynamic`, and the item's origin is none or a
      dynamic source. Pandora when the item's `media_item` maps to the
      `pandora` provider (`pandora://track/…`, or a `library://` uri whose
      `provider_mappings` include `pandora`): thumbs down and skip. Any
      other dynamic source (`radio_playlist://`, a dynamic playlist): skip
      only.
   2. **Autoplay.** Not dynamic, `sources` non-empty, and the item's origin
      is none or a container whose uri is not in `sources`: skip only.
   3. **Asked for.** The item's origin container's uri is in `sources`:
      nothing.
   4. **Cannot tell.** Not dynamic and `sources` empty (a single track
      played on its own, and the autoplay after it): nothing. Stated
      limit: autoplay after a single-track play is never guarded.
   A blocked artist matches when its fold key equals the fold key of any
   entry of `current_item.media_item.artists`, or of HA's whole
   `media_artist`; never by splitting HA's string.
2. **Never on a specific ask** (Drew): cases 3 and 4, and a station named
   for the blocked artist (the source's name with a trailing " Radio"
   removed, folded, equal to the artist's key; for a `radio_playlist://`
   source, the seed uri's artist).
3. **The page** (`/ai-artists`) gains: **Guard**, the on/off toggle, the
   cap's state, and the log of every guard action (time, speaker, track,
   artist, case, what it did or would have done, and why not when it did
   nothing on a blocked artist).
4. **Off by default.** A fresh store and a store migrated from M58's schema
   both read off. No restart, deploy or migration turns it on.
5. Every action is logged in the store and on a span.

## Testing never sends a thumbs down (Drew)

Every one of these is a pass criterion and a guard rail in every brief:

- The guard acts only through `thumb_down_and_skip`, which under
  `MUSIC_DRY_RUN=1` returns before any MA call.
- On any instance but `production` the guard holds only the logging
  executor, whatever `MUSIC_DRY_RUN` says. Tests: instance `dev` with
  `MUSIC_DRY_RUN=0`, and instance unset with `MUSIC_DRY_RUN=0`: a firing
  guard makes zero `ma_command` and zero `ha_call_service` calls (both
  patched).
- No test plays a blocked artist on a speaker. The guard is exercised by
  feeding it recorded pairs: HA's state and the `player_queues/get` result
  read at that moment. Unit tests mock MA and HA and open no sockets.
- No agent sends any command to MA or to any player, for any reason. A
  test agent may turn the dev guard on: it holds only the logging executor.
- After the production deploy the coordinator checks the guard reads off
  and its log is empty, and records both in the promotion.

## Out of scope

- Thumbs for a track not playing, or an artist-wide Pandora ban (Pandora
  has none).
- Acting on a track already playing when the block is made.
- Any MA code change.

## Pass criteria

1. **The guard, by recorded pairs** (no playback), through
   `guard_decision`: a Pandora station track by a blocked artist → thumb
   down and skip; a liked Pandora track (`library://`) on a station → thumb
   down and skip; a `radio_playlist://` track → skip; an autoplay track
   after an album → skip; a directly queued album or track by the same
   artist → nothing; a single track then its autoplay → nothing; a station
   named for the artist → nothing; a station named for A playing blocked
   B → acts on B; a player not on the allow-list (a Shield, the TV) →
   nothing; the same track twice → once; the cap holds (hour and day);
   guard off → nothing. Each logged on the page and on a span.
2. **Dev never sends** (section above): the zero-call tests pass; on the
   dev pair, with the guard on, one recorded pair fed through the loop is
   logged as "would have" and MA's log shows no `set_item` and no
   `next` from dev.
3. **Off by default**: fresh and migrated stores read off; a test that no
   code path but the toggle route writes the switch.
4. **The page.** The toggle works on dev (behind the passphrase when set);
   the log and the cap's state show; readable at phone width.
5. **Off observes nothing.** With the guard off, no poll runs (no
   template call, no MA read).
6. **Docs.** `docs/features/ai-artist-review.md` gains the guard: the four
   cases, the 5 s window, the cap, the taste-feedback side effect, how to
   turn it on and off.
7. **Suite.** `./scripts/run_tests.sh` passes.
8. **At promotion** (coordinator): production's guard reads off, its log
   is empty, and `SETTINGS_INSTANCE=production` is on production's
   tool_service only.

## Rulings on the build (coordinator, 2026-12-13)

From `M58-step2-build.md`, "Not settled":

- **Switching on (or a restart with the guard on) acts on the track
  playing:** accepted as built. The four cases still decide, so a track
  someone asked for is never touched; A5 is about a block made mid-track,
  which changes no title and never acts. The feature doc states it.
- **A `radio_playlist` seeded on a track or album by blocked artist A
  skips A's other tracks:** a stated limit, recorded as a leftover. Not
  in use: 0 of 293 recorded voice runs ask for radio mode or an Endless
  Mix, and MA's log has no `radio_playlist` line in 10 days. An artist
  seed is protected.
- **The verify poll holds the loop up to 8 s per action:** accepted at
  six actions an hour.
- **Phone width:** the test agent's, in a browser at phone width.

## Rulings on the test (coordinator, 2026-12-13)

`M58-step2-e2e.md`: PASSES, no blockers. No fix round.

- **S1 (a hand-added track via MA's Play next / Add to queue reads as
  autoplay or the station's pick):** should-fix by WORKFLOW point 2, not
  a round. Nothing in the queue snapshot separates it from the fill
  (`origin` null, `userid` null, not a source); Kronk never enqueues this
  way; MA does not log the enqueue option, so there is no evidence of the
  house using it. It contradicts Drew's "a specific ask should always
  override" on that path, so it is stated in the feature doc (coordinator,
  docs) and put to Drew in the promotion report before he turns the guard
  on. The narrower half (a non-Pandora track inside a Pandora-only station
  queue cannot be the station's pick) is a leftover.
- **N4, N5:** stated in the feature doc beside S1.
- **N1, N2, N3, N6, N7, N8:** leftovers.
