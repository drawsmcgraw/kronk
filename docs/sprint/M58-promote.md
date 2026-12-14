# M58 promotion checks

Item: each night Kronk reviews the artists the house played for signs of
AI-generated music and lists the suspects with reasons on `/ai-artists`,
where Drew blocks or dismisses each; a blocked artist is kept out of
Kronk's own picks.

Tag `item-M58` on 3c316a6 (build 92bb4d4 and follow-up 067921a, fix
round 1 d0b2e0b). Deployed 2026-12-13 with `scripts/deploy_tag.sh deploy
item-M58`. Tier 3: design review (`M58-review.md`; the guard split out as
M58-step2), build with a follow-up on its own unsettled list, test (one
blocker), one fix round, a fresh narrow retest (passes).

## Checks (coordinator, 2026-12-13)

- **Suite on the tagged tree:** `9600 passed, 3 skipped, 65 xfailed, 6
  warnings in 243.64s (0:04:03)`.
- **Deploy plan:** between `item-M60` and `item-M58` the only change among
  compose, litellm, nginx, searxng, requirements and lockfiles is
  `nginx/nginx.conf` (+5: the `/internal/` and `/dev/internal/` 404s). No
  pin moved. Production config valid against item-M58's schema; the new
  `ai_artist_review` and `max_rounds.artist_check` keys take the code
  defaults.
- **Deploy script's checks:** `ok /api/status`, `ok /api/chat (shim)`.
- **Live config:** `config/prompts/artist_check.md` (fix round 1's text)
  committed in `kronk-config/prod` (149bf51) and `kronk-config/dev`
  (0572e6f); `scripts/config_reload.sh prod` 200 for both services, no
  warning for `artist_check.md` (the existing `music.md` warning stands).
- **Live, production:**
  - `GET /ai-artists` 200 `text/html`; `GET /api/ai_artists` 200
    `{"review":[],"blocked":[],"last_run":null,"queued":0,"dismissed":0,"running":false}`;
    `GET /api/pages` lists `/ai-artists`.
  - `POST /internal/ai_artists/run` and `POST /dev/internal/ai_artists/run`
    through nginx: **404** both (criterion 6's part left for promotion).
  - Production store `data/ai_artists.db` created by that first GET, all
    four tables empty (verdicts 0, decisions 0, runs 0, queue 0).
  - Shims: `/api/chat` "what is two plus two?" → "Four."; `/voice/api/chat`
    → "Two plus two equals four."
- **Timer:** `kronk-ai-artist-review.{service,timer}` copied from
  `systemd/` to `~/.config/systemd/user/`, `daemon-reload`, `enable --now`.
  `list-timers`: next run Mon 2026-12-14 04:20 EST. No production run was
  started by hand; the first run is tonight's, a first run over the
  recorder's 10 days, capped at 100 artists (about 25 minutes from the
  dev figures), the rest queued for following nights.
- **Never sends:** this step has no path to Music Assistant or a player
  (criterion 9, test `test_a_night_reviews_flags_and_sends_nothing`; MA's
  log clean over both dev nights, `M58-e2e.md`).

## The dev figures this rests on

- Calibration (`M58-build.md`): 7 reported AI acts → 7 likely_ai; 10 house
  producers → 0 likely_ai (8 human, 2 discarded for invented URLs).
- Dev night 1 (`M58-e2e.md`, 60 artists, 12.9 min): 45 no signal, 12 to
  the agent, 1 flagged (a false one, fixed). Dev night 2 after fix 1
  (`M58-e2e2.md`, 40 artists, 10.5 min): 35 no signal, 4 to the agent, 1
  flagged unsure (Dawid Podsiadlo, a human, through a diacritic; leftover).
  The evidence rule refused the one likely_ai a human drew.

## Testing cost

Review 1 (9.8 min). Build 1, with a follow-up the coordinator ordered on
the build's own unsettled list (MusicBrainz AI-tag signal, five-try
give-up, store in backups). Test rounds 2: round 1 found finding 1 (prose
sources let likely_ai through on a bare absence: in live data, 3 of 12
agent runs on the dev night, two re-runs passing as likely_ai) and
finding 2 (a song title counted as the artist: the night's only flag);
both happen. Fix rounds 1. Round 2, narrow, found nothing that happens as
a blocker; its findings A and C happen in live data at one artist a night
each and end at an unsure card Drew dismisses, so they are leftovers, not
a second round.

## Left over

- Coordinator: #184 (legacy acts trip the burst signal), #185 (link shown
  twice; span attribute name), and from the retest: an unsure verdict
  with a prose source can be handed back until its rounds run out (A); any
  URL from the agent's own tool results counts as evidence (B); a name
  played without its diacritic reads as "no MusicBrainz entry" (C).
- Drew: a look at `/ai-artists` after tonight's first run.
- Next item: M58-step2, the guard (`M58-step2-criteria.md`), off by
  default; its criteria are re-read against M58 as built before its brief.

No escape recorded.
