# M61 promotion checks (step 1 of 4)

Item, step 1: the M11 decision path is retired (the shadow, `POST
/music/say`, `POST /music/voice`, `MUSIC_SHADOW`, the `decision:` config
block), and the `/settings` check of a `music.yaml` save runs the corpus
through the live resolver instead. What `/music` plays and says is
unchanged. Steps 2 to 4 are M61-step2, -step3, -step4, after M62.

Tag `item-M61` on 7c58f82 (build 82cb796, test 0969ef0,
rulings). Deployed 2026-12-14 with `scripts/deploy_tag.sh deploy
item-M61`. Tier 3: design review (`M61-review.md`, the whole item), build,
test (passes, no blocker). No fix round.

## Checks (coordinator, 2026-12-14)

- **Suite on the tagged tree:** `9472 passed, 3 skipped, 33 xfailed, 6
  warnings in 234.66s (0:03:54)`. Fewer than at item-M58-step2 (9660 /
  65 xfailed): the M11 tests and the 35 rows' `xfail.parser` markers went
  with the code.
- **Live config first.** The `decision:` block removed from
  `kronk-config/dev/music.yaml` (1738f8c; dev's tool_service had fallen to
  built-in defaults on the strict loader, `decision: unknown key`) and from
  `kronk-config/prod/music.yaml` (cee2402, lines 79 to 135) before the
  plan. The trimmed production file validates against `item-M61` and
  against `item-M58-step2` (test, check 6), so a rollback stays valid.
- **Deploy plan:** `production live config against item-M61's schema:
  valid`. Infrastructure between `item-M58-step2` and `item-M61`:
  `docker-compose.yml` (`MUSIC_SHADOW=1` off both tool_services,
  `MUSIC_MODEL_URL` off dev, comments) and `tool_service/Dockerfile` (two
  modules off the COPY line). No pin moved. The kitchen puck was playing;
  the deploy recreated Kronk's containers only, and it kept playing ("I
  Guess It's Time to Wake Up" after the deploy).
- **Deploy script's checks:** `ok /api/status`, `ok /api/chat (shim)`.
- **Live, production:** `GET :8003/config/status` → `source files, ok
  true, errors []`; `MUSIC_SHADOW` absent from `kronk-tool_service-1`'s
  env; `POST /music/say` 404, `POST /music/voice` 404; `GET
  /music/playing` 200; `/voice/api/chat` "what is two plus two?" →
  "Four."; `data/music_shadow.jsonl` at 114 rows, no longer written.

## Testing cost

Review 1 (whole item, 7.5 min). Build 1 (17.8 min). Test rounds 1 (8.8
min): 14 real asks on dev against production's answers, an A/B of the
`/music` code on live MA reads (12 of 12 identical), a 115-row voice
replay (108 same, 7 skips), the `/settings` check, the deploy's
validation. Its should-fix S1 (a threshold change meets snapshot reads
nobody recorded) happens only on a `music.yaml` save that moves a
resolver threshold: carried into step 2, which moves them. Fix rounds 0.

## Left over

- Coordinator: #198 (#129/#131 cache figure), #199 (HA's dead
  `rest_command.kronk_music`), #200 (`voice_tracer` reads the retired
  span).
- Next: M62 (the hand-back), then M61-step2, -step3, -step4.

No escape recorded.
