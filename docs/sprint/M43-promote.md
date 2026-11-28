# M43 promotion checks

Coordinator, 2026-11-28. Tag `item-M43` at `89f4655` (build `c01c63a`
and its neighbours, fix 1 `2f587cf` with `d49c29e`, fix 2 `31e8b38`).
Deployed with `scripts/deploy_tag.sh deploy item-M43` at about 20:11 UTC:
nginx, orchestrator, tool_service, litellm, searxng and voice_tracer
recreated from the tag. Then the blueprint, installed in Home Assistant
without a restart. Neither Home Assistant nor Music Assistant was
restarted.

| Check | Result |
| :-- | :-- |
| Suite on the tagged tree | `===== 8901 passed, 3 skipped, 62 xfailed, 6 warnings in 233.01s (0:03:53) ======` |
| Plan | live config valid against item-M43's loaders, with the designed warning `config/prompts/music.md: file is missing; the built-in default prompt is in effect (save it on /settings to write the file)`; shipped defaults differ from the live files on `prompts/music.md` (absent live) and `tuning.yaml` `max_rounds.music` (absent live, field default 2) |
| Before the deploy | no assist satellite busy; no MA player playing or buffering (kitchen and basement pucks idle, Sonos Move off, satellite1 unavailable) |
| Deploy script's own checks | `ok /api/status`, `ok /api/chat (shim)`; every `kronk` container `tag item-M43` |
| Both shims | "What is the weather tomorrow?" on `/api/chat` and `/voice/api/chat`: both answered with tomorrow's forecast (mostly sunny, high near 58°F) |
| Production config | orchestrator startup: `config at startup: config/prompts/music.md: file is missing; the built-in default prompt is in effect …`; `/api/settings` lists the `music` agent and routes `music`, `music_url`, `music_another` to `music`, `playback` to `home` |
| Criterion 2, one sample on dev | "Play the song Spirit on the Water by Bob Dylan. in the Kitchen" on `/dev/voice/api/chat`: `query='Spirit on the Water' artist='Bob Dylan' media_type='track' player='the Kitchen'`, resolve `'Spirit on the Water by Bob Dylan' [track] … -> track 'Spirit On The Water' by 'Bob Dylan' library://track/4105 (1.03)`, dry run on the kitchen puck. Not sent to production: it would play |
| Blueprint install | installed file was byte-equal to item-M42's `ha/blueprints/mass_assist_kronk.yaml` (`kronk15`; copy kept); nothing busy or playing, checked again; `docker cp` of item-M43's file, `automation.reload`; HA reads `version: 20250404-kronk16`; `automation.kronk_music_assistant_voice_device_first` `on`, no error in HA's log |
| Rollout, stage 1 | `kronk_plans_types: [track, album]` set through `POST /api/config/automation/config/kronk_mass_voice_device_first` (`{"result":"ok"}`); read back `{'default_player_entity_id_input': 'media_player.home_assistant_voice_0ac919_pe_01', 'kronk_plans_types': ['track', 'album']}`; automation `on`, no error |
| Live spoken run | **not yet.** The coordinator plays nothing on the house's speakers. Drew's spoken test is owed (below); leftover #114 (M42's first live music run) is also still unseen: no voice run since the M42 deploy at 16:38 |

## Rollback

- **Blueprint hand-off, seconds:** set `kronk_plans_types` back to `[]` (or
  drop one type) through the same API or HA's automation editor. Empty is
  kronk15's behaviour.
- **Blueprint file:** `git show item-M42:ha/blueprints/mass_assist_kronk.yaml`
  copied into `homeassistant:/config/blueprints/automation/kronk/`, then
  `automation.reload`. Remove the `kronk_plans_types` input from the
  automation first: kronk15 has no such input.
- **Kronk:** `scripts/deploy_tag.sh deploy item-M42`. Clean while the live
  directories carry no `prompts/music.md` and no `music:` line in
  `tuning.yaml`. Once either exists (a save on `/settings`), item-M42's
  loaders refuse it ("unknown prompt file"; `MaxRounds` is strict): undo it
  with a revert commit in `kronk-config/prod`, then plan again.
- Nothing stored was migrated or deleted.

## Testing cost

- Design review: one agent, 10.8 minutes. Found what happens: the incident
  sentence would have reached Kronk with no room (the blueprint trusted the
  bogus "Water by Bob Dylan" slot), and a candidate round reopened the
  free-text exits.
- Build: one agent, 70 minutes, including the before-bench and before-replay.
- Test round 1: one agent, 30 minutes. Found three things that happen (F1
  wrong picks 5 of 8; F2 the separate artist searched badly, 3 of 17 "by"
  rows; F3 plays delegated to home failing, one false "Playing") and a
  fourth raised to a fix (F4, the pick dropping the room).
- Fix round 1: one agent, 36 minutes.
- Test round 2 (narrow): one agent, 22 minutes. Found one thing that
  happens, caused by fix 1 (F7: "Play Pink Floyd" played an album, 4 of 4
  untyped calls).
- Fix round 2: one agent, 9 minutes. Second round ordered on F7, which
  happens in the plainest play there is (WORKFLOW.md, point 4).
- Test round 3 (narrow): one agent, 15 minutes. Found nothing that happens
  in the diff.
- Three test rounds, two fix rounds; no third fix round.

## Left over

- Second rollout stage (`artist`, `radio`, `playlist`): switched on once
  three real handed-off track or album runs read `played == asked` in
  `music_stages.py report` with none wrong. `radio_mode` ("… using radio
  mode") has no tool argument on the Kronk path; `/music/voice` keeps the
  bare-title search (fix 1's combine not applied there). Audiobook stays
  on the blueprint for good.
- Production's live `home.md` still carries its pre-M43 text, which is
  right again since fix 1 gave home `play_music` back; no edit owed.
- #115, #120 (coordinator rewrite drops the room or words), #116 (typed
  album literal play), #117 (bench radio verdict), #118 (loader
  `[pandora:]`), #119 (pick-0 narration), #121 (25 s round 1, no-query
  call) recorded during the item.
- #114 still open.
