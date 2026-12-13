# M58 pass criteria: Kronk reviews each night's artists for AI-generated music, lists the suspects for Drew to block, and an opt-in guard skips blocked artists on stations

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

Handoff line: each night Kronk reviews the artists the house played for
signs of AI-generated music and lists the suspects with reasons on
`/ai-artists` for Drew to block or dismiss; a guard, off until Drew turns
it on, thumbs down and skips a blocked artist's track when a station or
radio picked it.

Plan doc: this file. **Tier 3**: a new host timer, a new agent, a new
watcher that acts on players. Design review first. Queued after M57, so
the page lands in the `/pages` registry.

## What exists (coordinator, 2026-12-13)

- **The day's plays.** HA's recorder holds every Music Assistant player's
  state with `media_artist`, `media_title` and time (read-only check
  2026-12-13: 7 MA players, 568 state rows and 57 distinct artists in 24
  hours). Retention is HA's default, 10 days. Music Assistant's own play
  history has no timestamps (`tool_service/taste.py:19`), so HA's history
  is the source.
- **Thumbs.** `POST /music/rate` (`tool_service/main.py`, `rate_music`)
  thumbs the track playing on a Pandora station through MA's
  `music/favorites/set_item`, which MA's Pandora provider forwards to
  Pandora's `station/addFeedback`. Feedback needs a `trackToken` that
  exists only for a track the station is serving
  (`docs/plans/PANDORA_STATIONS_AND_THUMBS_PLAN.md`): a thumb after the
  fact, or for an artist, is not possible, and a thumb is per station.
  Under `MUSIC_DRY_RUN` it returns before any MA call.
- **Never play.** `music_taste.yaml` `never` keeps an artist out of
  Kronk's own picks; asking by name still plays it.
- **Models.** Every agent runs gemma-4-e4b; one general model server.
- **Pandora bot block.** Automated traffic to Pandora has tripped its bot
  block before (`docs/plans/MA_UPSTREAM_LESSONS.md`).

## Scope

1. **Nightly review, 04:00**, a host timer (`kronk-ai-artist-review`)
   calling an orchestrator endpoint; Kronk does the work.
   - Artists from HA's history for every MA player over the last 24 hours;
     the first run reads all the recorder holds (10 days).
   - Skipped: artists on `love`, already blocked or dismissed, or reviewed
     in the last 90 days (an *unsure* verdict is reviewed again after 30).
   - Read-only: the job writes only its own store. It never thumbs,
     skips, or edits `music_taste.yaml`.
2. **Facts, gathered by code.** Per artist: MusicBrainz release groups
   (albums and EPs with first release dates; singles, compilations and
   live albums left out): releases in the last 90 days, the most in any
   60-day window, first appearance, total; web search through SearXNG for
   AI-generation reports (snippets and links); absences (no MusicBrainz
   entry, no label, no Wikipedia). Only the artist name leaves the house;
   MusicBrainz gets a generic client name and no contact details.
   MusicBrainz's rate limit (1 request a second) is kept.
3. **A dedicated agent decides.** A new batch-only agent (`artist_check`),
   not reachable from chat routing, its prompt in the live config. Its
   first round carries the fact sheet; tools: a MusicBrainz lookup,
   `web_search`, `fetch_url`, and terminal `record_verdict` (likely AI /
   unsure / human, reasons, sources); every round calls a tool; a small
   round budget (about 4) in `tuning.yaml`. Code checks every figure in
   the reasons against the fact sheet and the agent's own tool results,
   and discards a verdict that cites one it did not see.
4. **`/ai-artists`**, registered in M57's `/pages`:
   - **For review:** likely AI and unsure, each with reasons, release
     dates and source links; **Block** and **Dismiss** per artist.
   - **Blocked:** with **Unblock**.
   - **Guard:** the on/off toggle, and the log of every guard action (time,
     speaker, track, artist, what it did, or what it would have done).
   - **Last run:** artists read, reviewed, flagged, errors, in plain words.
5. **Block** keeps the artist out of Kronk's own picks and puts it under
   the guard. Dismiss keeps it off future lists. Neither sends anything
   anywhere.
6. **The guard.** Off by default; its state is stored, and no restart,
   deploy or migration turns it on. When on, it watches the MA players and,
   when a track by a blocked artist starts:
   - **Only on a track a station or radio chose:** a Pandora station
     track, or a track MA's radio mode added. Never on anything queued
     directly (an album, artist, track or playlist asked for through
     Kronk, the blueprint, the MA app or a phone), and never on a station
     named for a blocked artist (asked for by name). A specific ask always
     plays (Drew). The build determines the source from MA's queue, not
     from guessing the request.
   - **Pandora:** thumbs down and skip, through `rate_music`'s path.
     **Other radio:** skip only.
   - **Players:** the pucks and the Sonos. Never a Shield or the TV.
   - **Limits:** the same track is thumbed at most once; a cap on thumbs
     an hour (the build proposes the number against Pandora's bot block);
     every action is logged and on a span.

## Testing never sends a thumbs down (Drew)

Every one of these is a pass criterion and a guard rail in every brief:

- The guard acts through `rate_music`'s path, which under
  `MUSIC_DRY_RUN=1` returns before any MA call.
- The dev instance's guard can never send, whatever `MUSIC_DRY_RUN` says:
  it checks its instance (`SETTINGS_INSTANCE`) and on dev only logs what
  it would do. Dev and production share one MA and one Pandora account.
- No test plays a blocked artist on a speaker. The guard is exercised by
  feeding it recorded HA state changes; unit tests mock MA and HA and
  open no sockets; a test asserts a firing guard on dev calls neither
  `music/favorites/set_item` nor `media_next_track`.
- No agent sends any command to MA or to any player, for any reason.
- After the production deploy the coordinator checks the guard reads off
  and its log is empty, and records both in the promotion.

## Out of scope

- Asking Kronk "is this an AI artist?" in chat (the dedicated agent makes
  it cheap later).
- A bigger model: only if calibration fails, and then Drew's call.
- Any MA code change (MA changes go upstream only).
- Thumbs for a track not playing, or an artist-wide Pandora ban (Pandora
  has none).

## Pass criteria

1. **Calibration.** A labelled set of at least 10 artists: widely reported
   AI acts and prolific human producers from the house's own history (the
   lo-fi and beat producers). No human is returned *likely AI*; the AI
   acts come back *likely AI* or *unsure*. Reported per artist with the
   reasons.
2. **A night on dev.** One run over the recorder's 10 days on the dev
   instance: artists read, reviewed, flagged, time taken, errors; the
   flagged list read by the coordinator for sense.
3. **The verdict check.** Unit: a verdict citing a figure that is on no
   fact sheet or tool result is discarded and logged.
4. **The page.** Block, Dismiss, Unblock and the toggle work on dev; the
   page is in `/pages`; phone width readable.
5. **The guard, by recorded states** (no playback): a Pandora station
   track by a blocked artist → would thumb down and skip; a radio-mode
   track → would skip; a directly queued album or track by the same artist
   → nothing; a station named for the artist → nothing; a Shield or the TV
   → nothing; the same track twice → once; the cap holds; guard off →
   nothing. Each logged on the page and on a span. On dev, no MA call
   (criterion in "Testing never sends").
6. **Picks.** A blocked artist is never chosen by Kronk's genre picks;
   asking for it by name still plays (dry run).
7. **Telemetry and failure.** The nightly run is one trace; a MusicBrainz
   or search failure is named on the page's last-run line, not silent.
8. **Docs.** `docs/features/ai-artist-review.md` with Blog hooks; the
   timer's reference copy in `systemd/`; README's timer list.
9. **Suite.** `./scripts/run_tests.sh` passes.
