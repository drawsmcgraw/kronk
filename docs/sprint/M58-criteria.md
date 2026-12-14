# M58 pass criteria: Kronk reviews each night's artists for AI-generated music and lists the suspects for Drew to block

Source: Drew, 2026-12-13: "We should have a nightly batch job that reviews
all of them and for each of the artists looks for indications that that
artist that we played was an AI-generated artist. We need to avoid playing
a lot of music made by AI artists right now. The best way to find an
indicator … is that they have a prolific amount of music that's been
generated in a very short amount of time, like multiple albums released in
only a couple of months. … The batch job should be performed by kronk,
including the act of performing the research … The end result should only
be a list of artists that we should not play. The batch job should not
actually downvote or otherwise post any negative feedback."

Then, same day, Drew's decisions on the coordinator's plan:
- the list on a web page; page only, no phone push;
- the guard, with an on/off toggle on the page, **default off**: "I want to
  be able to turn it on when I'm ready";
- artist names leaving the house (MusicBrainz, web search) is fine;
- a dedicated music research agent rather than the general research agent;
- "specific name requests should go through. A specific ask from a user
  should always override something like this";
- "Make certain that the testing phase never sends any actual thumbs down
  messages to music assistant."

**Split (coordinator, 2026-12-13, after the design review).** The item was
written as one build. It is two steps, each with its own build and test:

- **M58 (this file):** the nightly review, the store, the `artist_check`
  agent, `/ai-artists` with For review, Blocked and Last run, Block /
  Dismiss / Unblock, and a block keeping the artist out of Kronk's picks.
  Sends nothing to Music Assistant or any player.
- **M58-step2** (`docs/sprint/M58-step2-criteria.md`): the guard, its
  toggle and its log on the page. Starts after M58 is promoted.

The guard needs blocked artists to act on; this step produces them, and
the guard is the only part that sends anything to Pandora. One build
session, one goal (WORKFLOW.md step 4).

Handoff line: each night Kronk reviews the artists the house played for
signs of AI-generated music and lists the suspects with reasons on
`/ai-artists`, where Drew blocks or dismisses each; a blocked artist is
kept out of Kronk's own picks.

Plan doc: this file. **Tier 3**: a new host timer, a new agent, a new
lock class on the model server. Design review done
(`docs/sprint/M58-review.md`, e3c95d5); rulings below.

## What exists (coordinator, 2026-12-13)

- **The day's plays.** HA's recorder holds every Music Assistant player's
  state with `media_artist`, `media_title` and time (read-only check
  2026-12-13: 7 MA players, 568 state rows and 57 distinct artists in 24
  hours). Retention is HA's default, 10 days. Music Assistant's own play
  history has no timestamps (`tool_service/taste.py:19`), so HA's history
  is the source. The review (B4) found HA's default history call drops
  track changes: 14 artists against 79 in the same 24 h; 351 distinct
  artist strings in the 10 days held; new artists a day 6 to 77, median 28.
- **Thumbs.** `POST /music/rate` (`tool_service/main.py`, `rate_music`)
  thumbs the track playing on a Pandora station. Not used by this step.
- **Never play.** `music_taste.yaml` `never` keeps an artist out of
  Kronk's own picks; asking by name still plays it.
- **Models.** Every agent runs gemma-4-e4b; one general model server, its
  generations p50 2.3 s, p90 3.7 s, max 5.6 s at more than 1 500 prompt
  tokens (review B5, Tempo, 7 days).
- **HA_TOKEN** is tool_service's alone (CLAUDE.md tenet 10).

## Rulings on the design review (coordinator, 2026-12-13)

Each finding of `M58-review.md`, checked against the code it cites.

- **B1, B2, B3, the cap, A5, A8:** the guard. Ruled in
  `M58-step2-criteria.md`.
- **B4 accepted.** The nightly read names the call:
  `GET /api/history/period/<start>?filter_entity_id=<the MA media
  players>&end_time=<now>&significant_changes_only=0`, and keeps a row
  only when `attributes.app_id == "music_assistant"` (drops the Shields'
  Crunchyroll rows). The run endpoint is reached by `docker exec` into the
  orchestrator, as `scripts/config_reload.sh` does, and nginx answers 404
  for it.
- **B5 accepted.** A run deadline, a per-run artist cap, a `batch` lock
  class every household request overtakes, SearXNG paced, per-artist
  commits so a restart loses at most one artist.
- **B6 accepted** as the checkable form of the verdict check (criterion 3).
- **B7 accepted.** `artist_check` goes in `AGENTS` and in
  `_AGENT_TOOL_EXCLUDE`; no routing rule; `MaxRounds` gains the field.
- **The simpler design accepted.** Code gathers the facts for every
  artist; the agent runs only on an artist whose fact sheet shows a
  signal. Kronk still does all the research (the facts are Kronk's), and
  the dedicated agent decides every case with a signal. An artist with no
  signal is recorded `no_signal` by code and looked at again in 90 days;
  it is never on the page. Tenet 5. The thresholds are in `tuning.yaml`
  and calibration sets them.
- **A1 accepted** (whole string first, split only when MusicBrainz has no
  exact artist). **A2 accepted** (`music_resolve.fold` keys everywhere).
  **A3 accepted** (the fact sheet names the match count and MBID used, and
  the candidates' disambiguation when several). **A4 accepted:** block
  wins over love in picks; the page marks a blocked artist that is also
  loved. **A6:** Unblock moves the artist to dismissed. **A7 accepted:** a
  block also keeps out a station named "<artist> Radio". **A9:** the build
  records what MusicBrainz answers to a generic client name; if it
  refuses or throttles, the build stops and reports, and the coordinator
  puts it to Drew. **A10 accepted** (criterion 1).

## Plumbing (coordinator's decisions)

- **Store: tool_service owns it.** One SQLite file, `ai_artists.db`, in
  tool_service's `/data` (production `data/`, dev `data/dev/`), so dev and
  production never share it. Tables for verdicts (artist key, display
  name, verdict, reasons, sources, the fact sheet, reviewed at, review
  after), decisions (blocked / dismissed, when), and runs. tool_service
  already holds HA (history), taste (picks) and will hold the guard
  (step 2). It serves the store to the orchestrator over its internal
  routes; the orchestrator never opens the file.
- **MusicBrainz: in tool_service**, one client, one 1-per-second limiter
  shared by the fact gatherer and the agent's lookup tool. A generic client
  name (`kronk-music-check/1.0` or similar), no contact details, no
  personal details in any request (Drew).
- **The run: in the orchestrator.** `POST /internal/ai_artists/run`
  starts the run as a background task and answers 202 at once; a second
  start while one runs answers 409. nginx: `location ^~ /internal/` and
  `^~ /dev/internal/` return 404. The run asks tool_service for the night's
  candidates, then per artist: facts from tool_service, the signal test,
  the agent when there is a signal, the verdict check, the verdict written
  to tool_service.
- **The page: orchestrator-served**, `/ai-artists`, registered in
  `orchestrator/pages_api.py` `PAGES`. Its data `GET /api/ai_artists`;
  actions `POST /api/ai_artists/block|dismiss|unblock` with the artist key.
  The orchestrator forwards to tool_service, as `/api/shopping_list` does.
  Data calls are relative (leftover #175: an absolute path on a `/dev/`
  page reads production).
- **Timer:** `kronk-ai-artist-review.timer`, 04:20 local (after the STT
  prompt timer at 04:00; before the music canary at 07:00). The service
  runs `docker exec kronk-orchestrator-1` to the orchestrator's own
  localhost. Reference copies in `systemd/`. The coordinator installs and
  enables it at promotion; no agent does.
- **Tuning:** `tuning.yaml` gains an `ai_artist_review` section: run
  deadline (06:30 local), artists per run (cap), review intervals (90 days,
  30 for unsure), SearXNG spacing, signal thresholds. `MaxRounds` gains
  `artist_check: 4`. Every new key has a default in code and in the repo's
  `config/`, so neither live config directory needs an edit to start.
- **The prompt:** `config/prompts/artist_check.md` as the shipped default.
  The coordinator copies it into `kronk-config/dev` before the test and
  `kronk-config/prod` at promotion.
- **Lock class:** `batch`, in `orchestrator/model_lock.py`, below
  `DISPLAY`: a waiting household request (voice or display) is always
  served before a waiting batch generation. One batch generation already
  running still delays a request by up to its own length; the feature doc
  says so with the p90 figure.

## Scope

1. **Nightly review, 04:20.**
   - Artists from HA's history (B4's call and row filter) over the last
     24 hours; the first run reads all the recorder holds (10 days).
   - Skipped: artists on `love`, already blocked or dismissed, or reviewed
     within their review interval (90 days; *unsure* 30).
   - Stops starting new artists at the deadline or the cap; the rest wait
     for the next night, and the last-run line says how many.
   - Read-only to the world: the job writes only its own store. It never
     thumbs, skips, or edits `music_taste.yaml`.
2. **Facts, gathered by code.** Per artist: MusicBrainz release groups
   (albums and EPs with first release dates; singles, compilations and
   live albums left out): releases in the last 90 days, the most in any
   60-day window, first appearance, total; the match count and MBID (A3);
   web search through SearXNG for AI-generation reports (snippets and
   links); absences (no MusicBrainz entry, no label, no Wikipedia). Only
   the artist name leaves the house. MusicBrainz's 1-per-second limit is
   kept. Dates appear on the sheet both as ISO and as "Month YYYY".
3. **Signal, by code.** A burst (at least N album or EP release groups in
   any 60 days), a first appearance under M months ago, no MusicBrainz
   entry, or a search snippet naming AI generation. No signal:
   `no_signal`, no model call.
4. **The agent decides the rest.** `artist_check`, batch-only, its prompt
   in the live config. First round carries the fact sheet; tools: a
   MusicBrainz lookup, `web_search`, `fetch_url`, and terminal
   `record_verdict(verdict: likely_ai | unsure | human, reasons: list,
   sources: list)`; every round calls a tool (`tools_required`); 4 rounds.
   A run that ends without `record_verdict` is discarded and retried the
   next night.
5. **The verdict check** (review B6): every URL in `sources` and in
   `reasons` appeared exactly in the fact sheet or a tool result of this
   artist's run; number words one to twenty become digits, and every digit
   run in `reasons` (a date split into its parts) appears as a number in
   the fact sheet or a tool result; a `likely_ai` verdict cites at least one
   source or one fact-sheet figure. A failing verdict is discarded, logged
   with the offending token, counted on the last-run line, and the artist
   retried the next night. Stated limit: a small number can pass by
   coincidence; the check stops invented figures, not misread ones.
6. **`/ai-artists`**, in `/pages`:
   - **For review:** likely AI and unsure, each with reasons, release
     dates and source links; **Block** and **Dismiss** per artist.
   - **Blocked:** with **Unblock** (to dismissed); a blocked artist also
     on `love` is marked.
   - **Last run:** when, artists read, reviewed by the agent, no signal,
     flagged, discarded, left for tomorrow, errors, in plain words.
   - No guard section in this step.
7. **Block** keeps the artist out of Kronk's own picks: local and provider
   genre picks, an artist's own tracks and a station named "<artist>
   Radio" (A7), whether or not the artist is loved (A4). Asking by name
   still plays. Dismiss keeps it off future lists. Neither sends anything
   anywhere, and neither edits `music_taste.yaml`: taste reads the block
   list from the store.

## Never sends anything (Drew)

Every one of these is a pass criterion and a guard rail in every brief:

- This step has no code path to `music/favorites/set_item`, `rate_music`,
  `media_next_track` or any player command. A test asserts the nightly
  run and every page action make zero `ma_command` and zero
  `ha_call_service` calls (both patched).
- No agent sends any command to MA or to any player, for any reason.

## Out of scope

- The guard (M58-step2).
- Asking Kronk "is this an AI artist?" in chat.
- A bigger model: only if calibration fails, and then Drew's call.
- Any MA code change (MA changes go upstream only).

## Pass criteria

1. **Calibration.** A labelled set of at least 10 artists, each label with
   its source: widely reported AI acts (each with the report's link; at
   least two absent from MusicBrainz), and prolific human producers from
   the house's own history (the lo-fi and beat producers), among them at
   least two whose fact sheet trips the burst signal, so the agent, not the
   gate, decides them. No human comes back *likely AI*; the AI acts come
   back *likely AI* or *unsure*. One verdict per artist, a sanity check,
   not a rate. Reported per artist with the signal, the verdict and the
   reasons. The thresholds are set from it and recorded.
2. **A night on dev.** One run on the dev instance over the recorder's 10
   days, capped at 60 artists (estimate 15 to 25 minutes of wall clock:
   about 8 s of MusicBrainz and search per artist, about 25 s of model per
   artist with a signal, on the model server the household shares; the
   test agent names the time it ran): artists read, no signal, reviewed by the agent, flagged,
   discarded, time taken, errors; the flagged list read by the coordinator
   for sense. A second start during the run answers 409.
3. **The verdict check.** Unit: a passing verdict; an invented number; an
   invented URL; a number word. Each failing one discarded and logged.
4. **The page.** Block, Dismiss and Unblock work on dev; the page is in
   `/pages`; readable at phone width; its data calls are relative.
5. **Picks.** A blocked artist, and a station named "<artist> Radio", is
   never chosen by Kronk's genre picks, loved or not; asking for it by
   name still plays (dry run).
6. **Off chat.** The coordinator's tool list has no `ask_artist_check`; no
   rule in `rules_table()` routes to it; `POST /internal/ai_artists/run`
   through nginx answers 404 on both instances.
7. **The batch lock.** Unit: with a batch generation waiting, a display or
   voice request that arrives later is served first.
8. **Telemetry and failure.** The nightly run is one trace with a span per
   artist; a MusicBrainz or SearXNG failure is named on the last-run line,
   not silent. A restart mid-run loses at most the artist in hand.
9. **Never sends** (section above): the zero-call test passes.
10. **Docs.** `docs/features/ai-artist-review.md` with Blog hooks; the
    timer's reference copy in `systemd/`; README's timer list and agent
    table.
11. **Suite.** `./scripts/run_tests.sh` passes.

## Rulings on the test (coordinator, 2026-12-13, `M58-e2e.md`, 0ba16c2)

Graded **fail**: finding 1 happens in the dev night's live data.

- **Finding 1, blocker, to fix round 1.** In the night, 3 of 12 agent runs
  wrote prose as a source; on a re-run two artists with no MusicBrainz
  entry came back *likely AI* on a bare absence and passed the check. The
  fix is structural, in `record_verdict`'s validation, which hands a bad
  call back to the model (`continue_turn`) as it does for a bad enum:
  - every entry of `sources` must be an http(s) URL; prose is refused;
  - a *likely_ai* verdict needs positive evidence: a source URL the sheet
    marks as an AI-naming search result, or a URL from one of the agent's
    own tool results this run, or a MusicBrainz AI tag on the sheet, or the
    burst figure in its reasons. An absence ("no MusicBrainz entry", no
    label, no Wikipedia) alone is refused with a sentence saying so; the
    model then answers *unsure* or *human*, or looks further with its tools.
  - URL comparison in the verdict check normalises scheme, a leading
    `www.` and a trailing slash (The Beatles' discard: the model added
    `www.`).
  Test: the night's three shapes (prose sources; likely_ai on absence only;
  a `www.` variant of a sheet URL) as unit cases.
- **Finding 2, to fix round 1.** It is the whole page after the dev night
  (1 of 1 flagged): "Bitter Sweet Symphony" AI covers counted for the duo
  Bitter:Sweet. `names_artist` stops counting a match where the artist's
  name runs straight on into more words of a title (the fix agent picks the
  rule), checked against the night's five web-signal artists (Aerosmith,
  Aether, BABYMETAL, Blazo, Bitter:Sweet) and the calibration AI acts'
  snippets, which must all still count. Facts-only re-checks, paced.
- **Finding 3, leftover.** A legacy act can trip the burst signal on real
  1960s release groups (The Beatles); with finding 1's URL normalisation
  its discard would not recur. Recorded.
- **Findings 4 and 5, leftovers** (the MusicBrainz link shown twice on the
  page; the span attribute is `kronk.ai.artist`, which the feature doc
  should name).
- Criterion 2's estimate: 12.9 minutes for 60 artists, measured.
