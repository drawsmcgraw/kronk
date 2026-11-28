# M39 promotion checks

Coordinator, 2026-11-28. Tag `item-M39` (build `78ab677`). A host script;
nothing in a container changed, so no deploy: `kronk-music-canary.timer`
runs the script from the working tree.

| Check | Result |
| :-- | :-- |
| Diff read against the criteria's plumbing | probe reads `config/providers` then `config/providers/get` per failing domain, keeps `last_error`; reload error kept; cookie hint only on `error_code == 6` or MA's cookie/login wording; "MA gave no reason" when empty; 160-char cut per provider, full text in the log; exit codes, cooldown, state keys unchanged (new key `message`); test hooks unset in production run the original `curl`, `docker exec` and `ha_notify` |
| Criterion 1 (build) | `5 passed in 0.27s` (`tests/test_music_provider_canary.py`) |
| The build's open question: can tool_service's MA token read provider configs | yes, read-only call from `kronk-tool_service-1`: `config/providers ok: 26 entries`; `ytmusic ytmusic--kGmHoQDn last_error = null`, `pandora pandora last_error = null`, `filesystem_local filesystem_local--C7G2mf6f last_error = null` |
| Criterion 2, live run (nothing on YouTube Music; only the Shields playing) | `2026-11-28 09:42:44 music-canary: available: {"filesystem_local":true,"pandora":true,"ytmusic":true}` / `2026-11-28 09:42:44 music-canary: PASS`, exit 0 |

Suite: not run, by Drew's condition in the criteria ("only test what's
necessary, not a full regression test"); the change touches one shell
script and nothing the suite imports.

Testing cost: one build (3.5 minutes, its own five-case test file), no
test agent (tier 1), no fix round.
