# Feature: the nightly AI-artist review, /ai-artists

**Shipped:** work item M58 (2026-12-13 build). **Origin:** Drew, 2026-12-13:
"We should have a nightly batch job that reviews all of them and for each
of the artists looks for indications that that artist that we played was
an AI-generated artist. … The end result should only be a list of artists
that we should not play. The batch job should not actually downvote or
otherwise post any negative feedback." Criteria, rulings and plumbing:
`docs/sprint/M58-criteria.md`; design review: `M58-review.md`; build and
calibration: `M58-build.md`. The guard that skips a blocked artist on a
station is a separate step, M58-step2.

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

**It sends nothing to Music Assistant or any player.** No thumbs, no skip,
no favourite. The only requests that leave the house carry an artist name:
MusicBrainz lookups (client name `kronk-music-check/1.0`, no contact or
personal details) and the SearXNG query (Drew, 2026-12-13).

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
| Tests | `tests/test_m58_ai_artists.py` |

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
- **Fans make AI too.** "AI music video for Awake by Tycho" is a fan's
  video, not a report about Tycho; the search signal had to learn to tell an
  act called AI from AI made near an act.
