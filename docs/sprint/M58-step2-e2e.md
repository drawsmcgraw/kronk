# M58-step2 end-to-end test: the AI-artist guard

Test agent, 2026-12-13 (20:25 to 20:50 local). Build f6c2d50, rulings 9319760.
On the dev pair: `kronk-tool_service-dev-1` with `SETTINGS_INSTANCE=dev`
and `MUSIC_DRY_RUN=1` (read with `printenv` before anything else), dev's
`guard.players` listing the three pucks and the Sonos. Production was not
touched: no request to a production route, no production page, no feed
into the production container.

Nothing was sent to Music Assistant or a player. MA was read only through
dev's `ma_read` (`player_queues/get` on four queues,
`music/radios/library_items` once) and by reading MA's installed source and
log inside its container (`sed`, `grep`, `docker logs`). HA was read only
(`/api/states` for six players). No code, config, `.env` or live config
directory was edited, and `./scripts/run_tests.sh` was not run (the
coordinator's).

End state: the dev guard is off (`"on": false, "loop": false`); the three
artists blocked for the test are unblocked, back to dismissed as they were
before; nothing on dev is blocked. The dev store keeps the test's 15 log rows
and 6 counted actions, so dev's page reads "cap reached" until about 21:32
tonight.

**Verdict: ITEM PASSES.** (No blockers; the coordinator's rulings are in `M58-step2-criteria.md`, "Rulings on the test".)

## How it was run

- **The page.** Headless Firefox through geckodriver on 127.0.0.1:4444
  (stopped afterwards), at 1280 px and at 390 px (the page in a 390 px
  iframe; `innerWidth` 390, `scrollWidth` 390, no Guard element past the
  right edge). The toggle was pressed by clicking `#guardtoggle`.
- **The loop on real data.** None of the four listed speakers was playing
  (HA at 20:28: both Pandora pucks and the basement puck `idle`, the Sonos
  `off`; the Shields `off`). With the guard on, the dev loop made one
  `/api/template` call every 5 s (tool_service-dev's httpx lines) and
  nothing else: no queue read, no guard log line. With nothing playing
  there was nothing to block live, so step 3 carries the loop.
- **Recorded pairs.** Built from the four real `player_queues/get` results
  read at 20:30 (Pandora station on 0ac919: `is_dynamic` true, source
  `library://radio/302` "Groove Armada Radio", `origin` null; autoplay after
  an album on 0ab117: not dynamic, album source, `origin` null; an album on
  the Sonos: origin container equal to the album source), with the item's
  artist, uri and queue item id changed. The blocked artists were Cracker,
  Aerosmith and Bitter:Sweet: three artists already dismissed on dev, so
  Unblock (which sets dismissed) put them back as they were. Dismissed
  artists are not shown on the page, so they were blocked and unblocked
  with the request the page's buttons send (`POST
  /dev/api/ai_artists/block|unblock`). Each pair went through
  `docker exec -i kronk-tool_service-dev-1 python -m ai_guard feed - < pair.json`.

## The pairs

| # | Pair | Decision (feed output) | Page log |
|---|---|---|---|
| 01 | Pandora station "Groove Armada Radio", `pandora://` track by Bitter:Sweet | thumb_skip, station, would_have | would have: thumbs down and skip |
| 02 | Same station, liked track `library://track/990002` mapping to pandora | thumb_skip by the library uri, would_have | would have: thumbs down and skip |
| 03 | Autoplay after album "SEA MONSTER" (0ab117 shape), Aerosmith | skip, autoplay, would_have | would have: skip |
| 04 | The album itself on the Sonos (no `active_queue`), Aerosmith album | nothing, asked | left alone: "asked for: it plays from “Toys in the Attic”, which someone played" |
| 05a/b | A single track, then its autoplay (no sources, no origin) | nothing, cannot_tell (both) | left alone, the stated limit as the why |
| 06 | "Cracker Radio" playing Cracker | nothing, station | left alone: "the station “Cracker Radio” is named for Cracker" |
| 07 | "Cracker Radio" playing Aerosmith (both blocked) | thumb_skip, station, would_have | would have: thumbs down and skip |
| 08 | `media_player.upper_shield`, station track by Bitter:Sweet | nothing, not_listed | left alone: "not on the guard's speaker list" |
| 09 | `radio_playlist://` source "Some Song Endless Mix" | skip, station, would_have | would have: skip |
| 01 again | Same queue item and uri | nothing, "already acted on this track" | left alone |
| 10 | Probe: a track added with Play next into the Sonos's album queue | skip, autoplay, would_have | see finding S1 |
| 11 | Probe: a track added with Play next into a Pandora station queue | nothing, "the cap is reached: 6 actions in the last hour" (would: skip) | cap reached, see S1 |
| 01 again | | still "already acted on this track" (the key is checked before the cap) | |
| 12 | Guard off, a new station track by Bitter:Sweet | nothing, "the guard is off (a Pandora station … picked it)" | left alone |

Every result has `"mode": {"live": false, "why": "instance 'dev'"}`. The
cap: after 01, 02, 03, 07, 09 and 10 the page read "Cap: 6 of 6 this hour,
6 of 30 in 24 hours · the hourly cap is reached: the guard only logs what it
would have done" with a "cap reached" badge, and the seventh action (11) was
refused. The day cap was not driven live (30 feeds); the unit test covers
it. Tempo holds 14 `ai_guard.decision` traces for the feed window, all from
`kronk-tool-service-dev`, all `ai_guard.live = false`, one per log row,
with the case and outcome on each.

## Criteria

1. **The guard, by recorded pairs: PASS.** Every pair the criterion names
   decided as written, on the page and on a span: Pandora station → thumb
   and skip; liked `library://` track → thumb and skip by its library uri;
   `radio_playlist://` → skip; autoplay after an album → skip; the album →
   nothing; single track and its autoplay → nothing; station named for the
   artist → nothing; station named for A playing blocked B → acts on B; a
   Shield → nothing; same track twice → once; the hour cap holds; guard off
   → nothing. The day cap is by unit test only.
2. **Dev never sends: PASS.** The executor on dev is `LogOnly` (startup
   line `ai guard: executor log only (instance 'dev')`, every feed's mode).
   With the guard on, 14 pairs fed; 6 logged as "would have". MA's log
   from 20:29 (the first toggle) to 20:50 has exactly five lines, all
   `WebSocket client authenticated as drew`: four at 20:30:04 and one at
   20:30:43. Telling dev's calls from the household's: Kronk's
   `ma_command` opens and authenticates a new websocket for every command,
   so any call from either tool_service shows as one of these lines; HA's
   MA integration holds one long-lived connection and does not re-auth. The
   four at 20:30:04 are my four `player_queues/get` reads and the one at
   20:30:43 my radio-list read, matched by time and count. The feeds ran
   from 20:31:47 on; no connection to MA was made after 20:30:43. MA logs
   no `set_item`, favorite or next line at INFO for anyone (a grep of ten
   days finds only "Skipping unplayable item" warnings), so the connection
   count is the evidence, not the absence of those lines. The skip would go
   through HA, not MA; the listed players' HA state did not change (all
   idle or off before and after).
3. **Off by default: PASS.** Dev's store before the first toggle: no
   `guard_switch` row; the page and `GET /dev/api/ai_artists` read
   `"on": false, "since": null`. The only SQL writing `guard_switch` is
   `ai_artists.set_guard_on` (`tool_service/ai_artists.py:379`), called
   only from `main.ai_artists_guard` (`tool_service/main.py:3654`), the
   `POST /ai_artists/guard` route. The fresh-store and migrated-store
   tests are the build's (not rerun here).
4. **The page: PASS.** On dev with no passphrase set (`guard_auth`:
   `passphrase: false, unlocked: true`), the page's own button switched on,
   off and on; each time the section, the store and tool_service-dev's log
   (`switched on from the page`, the loop's start line) agreed. The log and
   the cap's state show. Readable at 390 px: everything wraps, no
   horizontal scroll. The passphrase path was not exercised live (no hash
   in dev's environment; the build's tests cover 403/200). Notes N1 to N3.
5. **Off observes nothing: PASS.** Read from tool_service-dev's log: after
   the page's Turn off at 20:33, 0 `/api/template` requests and 0 queue
   reads or guard lines in the next 30 s, against one template call every
   5 s while on. In the code, `guard_startup` starts the loop only when
   `guard_on_readonly()` reads on, and `guard_stop` cancels the task.
6. **Docs: PASS.** `docs/features/ai-artist-review.md` "The guard" has the
   four cases, the station-named rule, the 5 s window, the cap, the
   taste-feedback side effect, and turning it on and off with the
   passphrase. It does not state the hand-added-track case (S1).
7. **Suite: PASS on the build's run** (`9660 passed, 3 skipped, 65 xfailed`
   on f6c2d50, `M58-step2-build.md`). Not rerun here, per the brief; the
   coordinator runs it before the tag.
8. At promotion: the coordinator's.

## Findings

### Blockers

None.

### Should-fix

**S1. A track someone adds by hand with Play next or Add to queue is read
as autoplay or as the station's pick, and skipped.**
MA's queue loader (`music_assistant/controllers/player_queues/queue_loader.py`
in the running image, 2.11.0b11) appends to the sources on an `add` or
`next` enqueue instead of replacing them, never records a track as a wire
source, and gives a track played on its own no origin. So a track added
into a queue playing album A has `origin` null in a non-dynamic queue whose
sources are `[album A]`: the guard's autoplay case. Pair 10 (the Sonos's
real album queue with a hand-added Aerosmith track) decided "skip,
autoplay: autoplay picked it after “1995”". In a station queue the added
track is inserted with no origin and reads as the station's pick (pair 11:
would skip; a liked library track that maps to Pandora would be thumbed
down). Nothing in the queue snapshot tells the two apart: `userid` is null
and `extra_attributes` empty on every current item read, the album's
included.
What a person has to do: with the guard on, use Play next or Add to queue
in MA's web UI or HA's media browser on a track by a blocked artist while
an album, playlist or station plays. Kronk's voice and chat never do this
(`music_resolve.PLAY_ENQUEUE = "replace"`), and how often the household
uses those buttons cannot be read from the logs: MA does not log the
enqueue option. No live evidence of it in use, hence not a blocker. It
breaks the handoff line ("never touches a track someone asked for") for
that path, and the feature doc does not list it beside the single-track
limit. The coordinator's call: state it as a limit in the doc, or narrow
the autoplay case.

### Notes

- **N1. Off, the section does not say what turning it on does.** It reads
  "Off · Turn on · Speakers … · Cap … · This instance only logs (instance
  'dev'): nothing is sent." The "acts on stations and autoplay" badge shows
  only when on, and the intro says only that the guard "when on" sends.
  A sentence such as "Turned on, it thumbs down and skips a blocked
  artist's track when a Pandora station or autoplay picked it; it never
  touches a track someone asked for" would answer step 1's question.
- **N2. Speakers are listed as entity ids**
  (`media_player.home_assistant_voice_0ac919_pe_01`, …), not the names the
  household knows. Readable, not friendly.
- **N3. Small page wording.** The "cap reached" badge shows while the
  guard is off. A refused action's log line leads with the action it would
  have taken, "left alone: thumbs down and skip", which reads as if it did
  something; the why line under it explains.
- **N4. A pause and resume after a mid-track block acts on that track.**
  A paused or idle tick clears the speaker's last title, so on resume the
  guard reads the queue again and decides with the block now in place. A5
  says a block made mid-track never acts on that track. To reach it:
  block an artist while its station or autoplay track plays, then pause and
  resume. The four cases still gate, so an asked-for track is still left
  alone. Read from `Guard.tick`; not run.
- **N5. Song-seeded Pandora stations do not protect the seed's artist.** 4
  of the 50 stations in MA's library are named for a song: "Bottom Of The
  River Radio", "Handcuffed To A Fence In Mississippi Radio", "Honey, I'm
  Good Radio", "Drip Fed Fred Radio". The station-named rule matches artist
  names only, so a blocked seed artist's tracks on that station are thumbed
  down. Same class as the ruled `radio_playlist` track-seed limit; the
  blocked list holds AI artists, so unlikely.
- **N6. A feed run in the production container with the instance
  overridden writes production's store.** `docker exec -e
  SETTINGS_INSTANCE=dev kronk-tool_service-1 python -m ai_guard feed …`
  passes the production refusal, holds `LogOnly` and sends nothing, but
  counts a "would have" against production's cap and same-track key and
  adds a log row. It takes a deliberate override; not run.
- **N7. Log volume when on.** Each 5 s template call is an httpx INFO line
  in tool_service's log: 17,280 lines a day per instance with the guard on.
- **N8. The race before a live skip.** The skip is `media_next_track` on
  the entity, sent after the queue read and (for a thumb) after MA's
  dislike call. If someone starts something else in that interval, the
  skip lands on it. The interval is milliseconds unless MA is slow to
  answer the dislike. Read from `thumb_down_and_skip`; not reachable on dev.

Verdict: PASSES
