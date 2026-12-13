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
