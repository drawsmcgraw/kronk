# M40 promotion checks

Coordinator, 2026-11-28. Tag `item-M40` (build `348effe`). The image runs
in the `kronk-ma` stack, which `deploy_tag.sh` does not deploy; the deploy
is the recreate of the one container below, from the working tree at the
tag. Music Assistant was not restarted.

| Check | Result |
| :-- | :-- |
| Diff read against the criteria's plumbing | `docker-compose.ma.yml` only: tag `2.0.0` → `2.0.2`, dated comment with digest `sha256:d7d34108b76e52c7d3b575fe9e797e4bf41c1b2a08f80c5292eff6f851ce8472`, rollback 2.0.0; `upgrade_rules.toml` unchanged (its `match` reads `2.0.2`) |
| Before the recreate | every MA player idle; the four Shields playing the YouTube / YouTube TV apps (not MA); no `media_content_id` starting `ytmusic` |
| Recreate (14:51:55Z) | `docker compose -f docker-compose.ma.yml up -d --no-deps bgutil-pot-provider`; dry run first showed only `bgutil-pot-provider`; `music-assistant-server` still `Up 18 hours` after |
| Criterion 1 | `bgutil-pot-provider	brainicism/bgutil-ytdlp-pot-provider:2.0.2	Up 3 seconds`; `curl -s http://127.0.0.1:4416/ping` → `{"server_uptime":3.043639261,"version":"2.0.2"}` |
| Criterion 2 | `scripts/music_provider_canary.sh`: `2026-11-28 09:52:32 music-canary: available: {"filesystem_local":true,"pandora":true,"ytmusic":true}` / `PASS`, exit 0; MA log since 14:52:03Z: `Loaded music provider YouTube Music`, no `different versions` line (3 such lines in the 30 h before) |
| Criterion 3 | MA's yt-dlp options (`web_music`, skip `translated_subs`/`dash`, `m4a/bestaudio`, bgutil base URL `http://127.0.0.1:4416`, no cookies) inside the live container: `xxRnd7kkIJ4 OK 140 mp4a.40.2 yt-dlp 2026.11.23`, `RVO3n6v-efI OK 140 mp4a.40.2 yt-dlp 2026.11.23`; the server's log shows `Generating POT for` each; no mismatch warning |
| Criterion 4 (suite on the tagged tree) | `===== 8674 passed, 3 skipped, 62 xfailed, 6 warnings in 226.80s (0:03:46) ======` |

Rollback: set the tag back to `2.0.0` and recreate the same container.

Testing cost: one build (about 6 minutes, with the suite), no test agent
(tier 1), no fix round. The coordinator's live checks: one recreate, one
canary run, two stream probes.

Left open: MA installs the plugin unpinned at each provider load, so a
plugin release after 2.0.2 reopens the mismatch (out of scope by the
criteria; the warning is the sign).
