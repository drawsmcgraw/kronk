# Feature: the nightly AI-artist review, /ai-artists

**Shipped:** work item M58 (2026-12-13 build). **Origin:** Drew, 2026-12-13:
"We should have a nightly batch job that reviews all of them and for each
of the artists looks for indications that that artist that we played was
an AI-generated artist. … The end result should only be a list of artists
that we should not play. The batch job should not actually downvote or
otherwise post any negative feedback." Criteria, rulings and plumbing:
`docs/sprint/M58-criteria.md`; design review: `M58-review.md`; build and
calibration: `M58-build.md`. The guard that thumbs down and skips a
blocked artist on a station or autoplay is M58-step2 (2026-12-13 build;
`docs/sprint/M58-step2-criteria.md`, `M58-step2-build.md`): "The guard"
below.

## What it does

Each night at 04:20 Kronk reads which artists the house's speakers played,
gathers facts on each one, and asks its `artist_check` agent about the ones
whose facts look like AI-generated music. Suspects go on `/ai-artists`
(and `/dev/ai-artists`), each with its reasons, release dates and source
links. Drew blocks or dismisses each:

- **Block** keeps the artist out of Kronk's own picks: genre picks from the
  household's taste (an artist's own tracks, and a station seeded on it),
  genre playlists and stations found by search, and any station named
  "<artist> Radio". Block wins over love. Asking for the artist by name
  still plays it.
- **Dismiss** keeps it off future lists.
- **Unblock** moves a blocked artist to dismissed.

None of the three sends anything anywhere, and none edits
`music_taste.yaml`: taste reads the block list from the review's store.
The page also shows the last run in plain words: when, artists read,
skipped, looked at, no signal, reviewed by the agent, flagged, discarded,
left for tomorrow, and each failure by name.

**The review sends nothing to Music Assistant or any player.** No thumbs,
no skip, no favourite. The only requests that leave the house carry an
artist name: MusicBrainz lookups (client name `kronk-music-check/1.0`, no
contact or personal details) and the SearXNG query (Drew, 2026-12-13). The
guard, below, is the one part that sends, and only when switched on.

## How a night runs

```
kronk-ai-artist-review.timer (04:20)
  → scripts/ai_artist_review.sh prod  (docker exec into kronk-orchestrator-1)
  → POST /internal/ai_artists/run     → 202; the run is a background task
      → tool_service POST /ai_artists/candidates
          HA history of the MA players, skip rules, the queue
      → per artist, until 06:30 or the cap:
          tool_service GET /ai_artists/facts   (MusicBrainz + one SearXNG query)
          signal test (code)
          no signal → verdict no_signal, written, no model call
          signal    → artist_check agent → record_verdict → verdict check
                      pass → verdict written; fail → discarded, retried next night
      → last-run line written after every artist
```

**Candidates.** `GET /api/history/period/<start>?filter_entity_id=<the MA
media players>&end_time=<now>&significant_changes_only=0`, keeping a row
only when `attributes.app_id == "music_assistant"` (drops the Shields'
Crunchyroll rows). Without `significant_changes_only=0` HA drops track
changes on a player that stays `playing`: 14 artists against 79 in the same
day (review B4). The first run reads all the recorder holds (10 days, about
340 artists); later runs read from where the last read ended, at least 24
hours. Skipped: loved artists, blocked or dismissed ones, and any reviewed
within its interval (90 days; unsure 30). Everything else joins a queue
(`queue` table); an artist the run could not decide (a failed source, a
discarded verdict, no verdict) stays queued with its attempt count and is
tried again the next night, fewest attempts first. Keys everywhere are
`music_resolve.fold` of the name.

**Joined names.** The whole string is looked up first; only when MusicBrainz
has no artist by that exact name and the string joins names (" & ", ",",
" feat. ", " ft. ", " x ", "/") is it recorded as `split` and each part
queued and reviewed (ruling A1).

**Facts, by code** (`tool_service/ai_artists.py`, `gather_facts`):
MusicBrainz exact matches by name or alias (the count, the MBID used, the
other candidates' disambiguation lines), the artist's album and EP release
groups (singles, compilations and live albums left out) with first release
dates, labels on its releases, its links and tags; then the figures: total,
released in the last 90 days, the most in any 60 days (with the window's
dates), and the first appearance. Dates are written both as ISO and as
"Month YYYY". One SearXNG query (`"<artist>" AI generated music`) with its
snippets and links; a result is marked when it names the artist and calls
it AI (phrases like "AI band", "is an AI", "fake artist", "made with
Suno"). It names the artist when the title or the snippet holds the folded
name as whole words at least once not running straight on into a
capitalised word: "Bitter Sweet Symphony" is a song, not the duo
Bitter:Sweet (M58 fix round 1). Absences: no MusicBrainz entry, no label, no Wikipedia or Wikidata
link, no album or EP. A failed source is named on the sheet and the artist
is left for the next night, never decided on half a sheet.

**MusicBrainz.** One client and one limiter (1.1 s between requests) shared
by the fact gatherer and the agent's lookup tool. MusicBrainz answers
"busy" (HTTP 503, rate-limit zone `global`) often; the client waits its
Retry-After (at most 5 s) and tries again, four tries in all. About four
requests per artist plus waits: 5 to 15 s of facts per artist.

**The signal test** (`orchestrator/ai_artist_review.py`, `signals`): a burst
(at least `burst_releases` albums or EPs in any 60 days), a first album or
EP under `new_artist_months` ago, no MusicBrainz entry, a MusicBrainz tag
`ai` or `ai-generated` on the matched artist (exact names, case-folded;
kept on the sheet's tag list even when outside the top eight), or a
search result naming the artist as AI. Thresholds in `tuning.yaml` `ai_artist_review`;
the build's calibration set them (`docs/sprint/M58-build.md`).

**The agent.** `artist_check` in `AGENTS` (prompt
`config/prompts/artist_check.md`, 4 rounds). Its first message is the fact
sheet and the signals. Tools: `musicbrainz_lookup` (by MBID or name, on the
shared limiter), `web_search`, `fetch_url`, and the terminal
`record_verdict(verdict: likely_ai | unsure | human, reasons, sources)`.
Every round must call a tool (`tools_required`); nothing it writes is
shown. It is in `_AGENT_TOOL_EXCLUDE` and no routing rule names it, so no
chat request reaches it; it shows on `/settings` and `/agents`.

**During the run** `record_verdict` refuses, and hands back to the model
for another round, a source that is not one http(s) URL, and a `likely_ai`
verdict with no positive evidence: a source URL the sheet marks as an
AI-naming search result, a URL from one of the agent's own tool results, a
MusicBrainz AI tag (the signal), or the burst figure in its reasons. An
absence alone (no MusicBrainz entry, no label, no Wikipedia) is not
evidence. The run installs that rule for the artist in hand
(`tools.verdict_rule`, a ContextVar), since only the run holds the sheet.

**The verdict check** (`check_verdict`): every source is one http(s) URL;
every URL in `sources` and in `reasons` must appear in the fact sheet or a
tool result of this artist's run, exactly or equal once scheme, a leading
`www.` and a trailing slash are set aside; number words one to twenty
become digits, and every number in the reasons (a date split into its
parts) must appear as a number there too; a `likely_ai` verdict rests on
positive evidence as above. A failing verdict is discarded, logged with the offending token
(`ai_artist_verdict_discarded`), counted on the last-run line, and the
artist retried the next night. When a discard (or a run with no verdict)
brings the artist's attempts to `max_attempts` (5; the count includes
nights its facts failed), it is written `unsure` with the reason "no
checked verdict after 5 tries", so it reaches the page for Drew instead of
a model call every night. A failed source alone never writes a verdict. Stated limit: a small number can pass by
coincidence; the check stops invented figures and links, not misread ones.

**Limits on a night.** No new artist after `run_deadline` (06:30 local) or
past `max_artists` (100); the rest wait, and the last-run line says how
many. SearXNG queries at least `searxng_spacing_s` (3 s) apart. Three
artists in a row with a failed source stop the run. Every verdict is
committed when it is decided, so an orchestrator restart mid-run loses at
most the artist in hand; the run row is then marked `interrupted` at the
next start.

**The household goes first.** The run's model calls queue in the `batch`
lock class (`model_lock.py`): a waiting voice or display request is always
served before a waiting batch generation. One batch generation already
running still delays a household request by up to its own length: p90
3.7 s, max 5.6 s for generations over 1 500 prompt tokens (review B5,
Tempo, 7 days), against the ~2 s local voice budget. At 04:20 that is
rarely felt.

## The guard

Drew, 2026-12-13: the guard, with an on/off toggle on the page, "default
off: I want to be able to turn it on when I'm ready"; "a specific ask from
a user should always override something like this".

**What it does.** While on, it watches the speakers listed in the live
`music.yaml` under `guard.players` (Music Assistant `media_player`
entities; empty by default, and then it acts on nothing and the page says
"no speakers listed"). When a listed speaker starts a track by a blocked
artist, it reads where the track came from in Music Assistant's queue and
acts by four cases:

1. **Station.** The queue is dynamic and the item has no origin or came
   from the dynamic source. A Pandora track (`pandora://track/…`, or a
   liked one, `library://track/N` mapping only to `pandora`): **thumbs down
   and skip**. Any other dynamic source (a `radio_playlist://` "endless
   mix", a dynamic playlist): **skip** only.
2. **Autoplay.** Not dynamic, the queue has sources, and the item has no
   origin or one that is not a source (the fill after an album, playlist
   or artist; similar-artist autoplay): **skip** only.
3. **Asked for.** The item's origin is one of the queue's sources (a
   track of the album or playlist someone played): **nothing**.
4. **Cannot tell.** Not dynamic and no sources: a single track played on
   its own, and the autoplay after it, read the same. **Nothing.** Stated
   limit: autoplay after a single-track play is never guarded.

A station named for the blocked artist is an ask for that artist: the
station's name with a trailing " Radio" removed, folded, equal to the
artist's key (taste's rule, `taste.py`), or for a `radio_playlist://`
source its seed (an artist seed whose uri is one of the track's artists,
or the seed track or album itself playing, or the name before " Endless
Mix"). On "A Radio", A's tracks play; another blocked artist B on that
station is acted on.

**Stated limits: asks the queue cannot show** (`M58-step2-e2e.md` S1, N5;
ruled 2026-12-13).

- A track added by hand with Music Assistant's "Play next" or "Add to
  queue" (MA's web UI, HA's media browser) has no origin, and MA does not
  record it as a source: into an album or playlist it reads as autoplay
  (skipped); into a station it reads as the station's pick (skipped, or
  thumbed down if it is a Pandora track). Nothing in the queue tells it
  from the fill. Kronk's own plays replace the queue and never add this
  way. If the house uses those buttons for a blocked artist, the guard
  overrides that ask.
- A Pandora station seeded on a song ("Honey, I'm Good Radio") or an
  endless mix seeded on a track or album does not protect the seed's
  artist: the station-named rule matches artist names only.
- A block made mid-track does not act on that track, but a pause and
  resume of it reads the queue again and can.

The artist matches when its key (`music_resolve.fold`) equals the key of
any entry of the queue item's `media_item.artists`, or of HA's whole
`media_artist`; HA's string is never split.

**How it watches.** One loop in tool_service, running only while the
switch is on (an off guard observes nothing: no template call, no MA
read). Every 5 s, one HA template call over the listed speakers (state,
title, artist, content id, source, `active_queue`, MA device key). When a
listed speaker is playing and its title or artist differs from the last
tick (the first tick it is seen playing included), one
`player_queues/get` for its queue: `active_queue`, or the MA player id
when there is none (the Sonos). Nothing else is read. A blocked track can
play up to about 5 s before the skip. A block takes effect at the next
track start; nothing acts on the track already playing when the block is
made. Switching the guard on does act on a blocked track playing at that
moment (the first tick reads it).

**The cap.** 6 actions in any hour and 30 in any 24 hours, across all
speakers; an action is one track thumbed down and skipped, or skipped.
Every attempt counts, a failed one too. Past the cap the guard logs what
it would have done and the page says the cap is reached. The same track
is acted on at most once, keyed on the queue item id and the track uri.
The cap is not about Pandora's bot block: that block is on logins
(`docs/plans/MA_FORK_STATUS.md`), and the guard sends no login; six is a
free listener's hourly skips, so it never looks like more than a person.

**What it sends**, only through `thumb_down_and_skip` in
`tool_service/main.py`, which `rate_music` (the spoken thumbs down) uses
too: `MUSIC_DRY_RUN` returns first; a thumbs down records taste feedback,
sends Music Assistant's dislike (`music/favorites/set_item`, favorite
false) on the queue item's uri, then `media_player.media_next_track`;
a skip only sends `media_next_track`. The skip is verified by the title
changing within `music.yaml` `verify.timeout_s`; a skip that does not
take, or a refused dislike, is logged and never retried. **Side effect:**
a guard thumb also lowers the artist's learned taste score, as a spoken
thumbs down does. For a blocked artist that is harmless.

**Who can send.** The executor is chosen once, at startup. The live one
only when `SETTINGS_INSTANCE` is the literal `production` (set on
production's tool_service in `docker-compose.yml`, and nowhere else) and
`MUSIC_DRY_RUN` is off. Every other instance, dev included, and an unset
variable, holds a log-only executor with no path to Music Assistant or a
player: the page then shows "would have" and says this instance only
logs.

**Turning it on and off.** The **Guard** section of `/ai-artists`: the
switch, the listed speakers, the cap's state, and the log (time, speaker,
track, artist, case, what it did or would have done, and why not when it
left a blocked artist alone). The toggle (`POST /api/ai_artists/guard`,
forwarded to tool_service's `POST /ai_artists/guard`) is the only writer
of the switch, which lives in `ai_artists.db` (a missing row is off), not
in config (`/settings` copies config between instances) and not in the
environment. No restart, deploy or migration turns it on; a restart keeps
it as it was. When `SETTINGS_PASSPHRASE_HASH` is set the toggle needs the
`/settings` session (unlock on `/settings`, come back); unset, as on
production today, it is open, as Block is. Block, Dismiss and Unblock
stay open. To list speakers, edit `guard.players` in the live
`music.yaml` on `/settings`.

**Telemetry.** Every decision that touches a blocked artist, and every
action, is a row in `guard_log` and the root of its own trace,
`ai_guard.decision` (`ai_guard.entity`, `.case`, `.action`, `.would`,
`.outcome`, `.live`, `.why`; artist and title as text), with the dislike's
`ma.command` and the skip's `ha.call_service` under it. The 5 s reads are
not traced.

**A recorded pair, by hand** (dev only): `docker exec -i
kronk-tool_service-dev-1 python -m ai_guard feed - < pair.json`, where the
file holds `{"ha_state": …, "queue": …}` (HA's state and the
`player_queues/get` result read at one moment). It runs one decision
through the same executor choice and store as the loop, prints it, and
refuses on production, writing nothing. No HTTP route feeds a pair.

## Where things are

| What | Where |
|---|---|
| Store, history read, MusicBrainz, facts | `tool_service/ai_artists.py`; routes `/ai_artists*` in `tool_service/main.py` |
| Store file | `ai_artists.db` in tool_service's `/data` (production `data/`, dev `data/dev/`) |
| The run, signal test, verdict check | `orchestrator/ai_artist_review.py` |
| Page, data, actions, `/internal/` routes | `orchestrator/ai_artists_api.py`, `orchestrator/static/ai_artists.html` |
| Agent | `agents.AGENTS["artist_check"]`, tools in `orchestrator/tools.py` |
| Batch lock class | `orchestrator/model_lock.py` (`BATCH`, `batch`) |
| Picks | `taste.is_blocked`, applied in `local_genre_picks` and `provider_genre_picks`; `main._genre_plan_inner` puts the block list on the doc |
| Tuning | `config/tuning.yaml` `ai_artist_review`, `agent_loop.max_rounds.artist_check` |
| Timer | `systemd/kronk-ai-artist-review.{service,timer}`, `scripts/ai_artist_review.sh` |
| nginx | `location ^~ /internal/` and `^~ /dev/internal/` return 404 |
| The guard: decision, executors, loop, feed command | `tool_service/ai_guard.py`; `thumb_down_and_skip`, the loop's start and stop and `POST /ai_artists/guard` in `tool_service/main.py` |
| The guard's store | tables `guard_switch`, `guard_actions` (the cap and the same-track key), `guard_log` in `ai_artists.db` |
| The guard's speakers | `guard.players` in the live `music.yaml` |
| Tests | `tests/test_m58_ai_artists.py`, `tests/test_m58_step2_guard.py` |

## Operations

- Start a run by hand: `scripts/ai_artist_review.sh prod` (or `dev`, with
  `--cap N` to cap the artists). 202 started, 409 one is running (exit 3).
- One artist through facts, signal and agent, written nowhere:
  `POST /internal/ai_artists/check {"name": …, "force_agent": true}` by
  `docker exec` into the orchestrator (the build's calibration).
- Telemetry: one trace per run, root `ai_artists.run` (route `ai_artists`),
  one `ai_artists.artist` span per artist (`ai.outcome`, `ai.signal`,
  `ai.detail`, `ai.facts_ms`, `ai.model_ms`), the agent's spans under it.
  Events `ai_artist_reviewed` and `ai_artist_verdict_discarded`.
- Thresholds: edit `ai_artist_review` in the live `tuning.yaml` (on
  `/settings`); a run reads them when it starts.

## Blog hooks

- **Kronk does the research, code decides who needs a model.** Facts for
  every artist cost seconds and no model time; the agent runs only where the
  facts show a signal. Three hundred artists on the first night, a handful
  of model calls.
- **A verdict has to cite what it was shown.** Every URL and every number
  in the agent's reasons is checked against the fact sheet and its tool
  results; an invented link or figure throws the verdict away. A 4B model
  is useful here because code checks its homework.
- **HA's history API hides most of the music.** The default
  `significant_changes_only` drops a track change on a player that stays
  `playing`: 14 artists a day instead of 79.
- **MusicBrainz is busy, not hostile.** A generic client name with no
  contact works; half the answers are a global "busy" 503 that a polite
  client waits out.
- **The block list is a fact, not a prompt.** Taste reads it from the store
  at pick time; nothing tells a model "don't play X".
- **The queue knows who picked the song.** Music Assistant marks each queue
  item with where it came from; a station's pick and the album someone
  asked for look the same to Home Assistant and different in the queue.
- **Dev can't send, by construction.** The guard on dev holds an object
  with no path to a speaker; no flag to forget, no test that could thumb a
  real track down.
- **Fans make AI too.** "AI music video for Awake by Tycho" is a fan's
  video, not a report about Tycho; the search signal had to learn to tell an
  act called AI from AI made near an act.
