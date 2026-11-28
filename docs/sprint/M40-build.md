# M40 build report: bgutil-pot-provider 2.0.0 → 2.0.2

Build agent, 2026-11-28. Criteria: `docs/sprint/M40-criteria.md`.

## What changed

`docker-compose.ma.yml`, `bgutil-pot-provider` service only: the image tag
`2.0.0` → `2.0.2`, plus a dated three-line comment carrying the full digest,
the node-variant note and the rollback (2.0.0). Nothing else in the file.

`scripts/upgrade_rules.toml` is unchanged. Its `match`
(`^\s*image:\s*brainicism/bgutil-ytdlp-pot-provider:(\S+)`) captures `2.0.2`
from the edited file and the `pattern` (`^(\d+)\.(\d+)\.(\d+)$`) accepts it
(checked with a one-off regex run against the file: `2.0.2 True`).

The production container was not touched. `docker ps` after the build:
`bgutil-pot-provider  brainicism/bgutil-ytdlp-pot-provider:2.0.0  Up 3 weeks`.
The recreate is the coordinator's, at promotion.

## Digest, and 2.0.2 == 2.0.2-node

Both tags pulled. `docker image inspect`:

```
2.0.2      id=sha256:d7d34108b76e52c7d3b575fe9e797e4bf41c1b2a08f80c5292eff6f851ce8472
2.0.2-node id=sha256:d7d34108b76e52c7d3b575fe9e797e4bf41c1b2a08f80c5292eff6f851ce8472
```

Repo digest (`{{index .RepoDigests 0}}` on `2.0.2`):
`brainicism/bgutil-ytdlp-pot-provider@sha256:d7d34108b76e52c7d3b575fe9e797e4bf41c1b2a08f80c5292eff6f851ce8472`.
Same image; it matches the `d7d34108b76e` prefix in the criteria.

## Premise check (throwaway container)

The server's routes, read from `/app/build/main.js` in the image: `GET /`,
`POST /get_pot`, `POST /invalidate_caches`, `POST /invalidate_it`,
`GET /ping`, `GET /minter_cache`. `/ping` is the health route.

Throwaway `m40-pot-throwaway` on `127.0.0.1:4417:4416`:

```
$ curl -s http://127.0.0.1:4417/ping
{"server_uptime":1.01470602,"version":"2.0.2"}
```

Its log: `Started POT server (v2.0.2) on address 0.0.0.0:4416`. Stopped and
removed by name; `docker ps -a --filter name=m40-pot-throwaway` is empty.

## Tests (criterion 4)

Upgrade-rules / compose tests (`test_m18_rules`, `test_m18_fix2`,
`test_m18_fix3`, `test_m18_major`, `test_m24_catalog`,
`test_m31_devstral_retired`) via `./scripts/run_tests.sh <files>`:
`265 passed in 6.47s`.

Full suite, `./scripts/run_tests.sh`, last line:

```
===== 8674 passed, 3 skipped, 62 xfailed, 6 warnings in 227.01s (0:03:47) ======
```

## Not settled here

- Criteria 1–3 (recreate, canary with no `different versions` warning,
  stream probe) are the coordinator's after the recreate.
- MA upgrades the plugin unpinned at each provider load, so a future plugin
  release reopens the mismatch; out of scope per the criteria.
