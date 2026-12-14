# M58-step2 promotion checks

Item: a guard, off until Drew turns it on at `/ai-artists`, thumbs down
and skips a blocked artist's track when a Pandora station or autoplay
picked it, and never touches a track someone asked for.

Tag `item-M58-step2` on 02941ef (build f6c2d50, report 0ea6510; rulings
39a5131, 9319760, 0c927cf). Deployed 2026-12-13 with
`scripts/deploy_tag.sh deploy item-M58-step2`. Tier 3: design review
(M58's, `M58-review.md` B1-B3), criteria re-read against M58 as built
(R1-R8), build, test (passes, no blocker). No fix round.

## Checks (coordinator, 2026-12-13)

- **Suite on the tagged tree:** `9660 passed, 3 skipped, 65 xfailed, 6
  warnings in 242.58s (0:04:02)`. The run before it, on 0c927cf, had one
  failure, `tests/test_m27_work_export.py::test_real_tree_every_test_report_has_a_verdict`
  (`assert ['M58-step2-e2e.md'] == []`): the test report's verdict line
  was below line 40, where the work export reads. A verdict line at the
  top (02941ef, as at M58) fixed it.
- **Deploy plan:** between `item-M58` and `item-M58-step2` the only
  infrastructure changes are `docker-compose.yml` (+7: `SETTINGS_INSTANCE`
  on `tool_service` and `tool_service-dev`, with comments) and
  `tool_service/Dockerfile` (`ai_guard.py` in the COPY line). No pin
  moved. Production config valid against the tag's schema. Nothing was
  playing at deploy time; HA and MA were not touched.
- **Deploy script's checks:** `ok /api/status`, `ok /api/chat (shim)`.
- **Criterion 8, production:**
  - `SETTINGS_INSTANCE`: `production` on `kronk-tool_service-1` and
    `kronk-orchestrator-1`; `dev` on both dev containers (dev
    `MUSIC_DRY_RUN=1`). tool_service's startup line: `ai guard: executor
    live`.
  - `GET /api/ai_artists` guard: `on: false, since: null, loop: false`,
    log 0 rows, cap 0 of 6 / 0 of 30. Production store
    `data/ai_artists.db`: `guard_switch` 0 rows (off), `guard_actions` 0,
    `guard_log` 0, `decisions` 0.
  - `guard.players` set in `kronk-config/prod` (8ba0424): the three pucks
    and the Sonos (`home_assistant_voice_0ac919_pe_01`,
    `home_assistant_voice_0ab117`, `satellite1_d8d1bc`,
    `sonos_move_derp_2`); `config_reload.sh prod` 200 for both services.
    Re-read after: still off, no loop, log empty. Dev's list was set the
    same way for the test (`kronk-config/dev` 30f32e2).
  - No passphrase on production (`guard_auth.passphrase: false`): the
    toggle is open, as Block is (ruling R5; the feature doc says so).
- **Live:** `GET /ai-artists` 200. Shims: `/voice/api/chat` "what is two
  plus two?" → "Two plus two equals four."; `/api/chat` → "Four.".
  tool_service's log since the deploy: no error or traceback.

## Testing cost

Build 1 (25.8 min). Test rounds 1 (8.5 min of agent wall time): 14
recorded pairs through the real loop on dev, the page at 1280 and 390 px,
MA's log for the window (no connection from dev after the test's own
reads). It found S1, which happens only on a path Kronk never takes and
the logs cannot show in use (MA's Play next / Add to queue); stated, not
fixed. Fix rounds 0.

## For Drew before switching the guard on

Your rule was that a specific ask always wins. On one path the guard
cannot see the ask: a track added by hand with Music Assistant's "Play
next" or "Add to queue" (MA's web UI, HA's media browser) looks like
autoplay or the station's pick, and the guard skips it if its artist is
blocked. Kronk's own plays never add that way. Also stated: a station
seeded on a song does not protect that song's artist, and a pause and
resume after a mid-track block can act on that track. All in
`docs/features/ai-artist-review.md`, "Stated limits".

## Left over

- Coordinator: #190 (an endless mix seeded on a track or album skips
  the seed artist's other tracks), #191 (a non-Pandora track hand-added
  into a Pandora station could be left alone), #192 (page wording: off
  state, entity ids, badge), #193 (httpx log line every 5 s while on),
  #194 (feed into production with an overridden instance; the skip race).
- Drew: switch the guard on at `/ai-artists` when ready.

No escape recorded.
