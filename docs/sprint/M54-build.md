# M54 build report: the monthly patch run vets every version it would apply and holds back any with a finding

Build agent, 2026-12-07. Criteria: `docs/sprint/M54-criteria.md`.

## Files changed

- `scripts/upgrades.py`
  - Rules (scope 1): `ADVISORY_KINDS`, `advisory_source(spec)` parses
    `osv:<ecosystem>:<package>` and `github-repo:<owner>/<repo>`;
    `load_rules()` refuses `advisories` that is not a list, or any entry of
    another kind or form (`component <name>: advisory source …`).
  - Lookups (scope 6): `api.osv.dev` in `LOOKUP_HOSTS`; `OSV_QUERY`;
    `Web.post_json(url, payload)` refuses any URL but
    `https://api.osv.dev/v1/query` (exact string). `Web.get` and
    `post_json` share `Web._fetch()`; the POST's cache key carries its
    method and body, so it is cached and counted like the GETs. Headers:
    the generic User-Agent and `Content-Type: application/json`.
  - The vet (scope 2, 4), one unit in a new "Vetting (M54)" section:
    `Vet` (findings, carried, unvetted, lines; `verdict` finding |
    not_vetted | clean; `summary()`), `vet(web, comp, pin, to)`,
    `osv_entries()`, `pypi_version_state()` (present | yanked | missing),
    `repo_advisories()` (follows the Link header; skips withdrawn),
    `pin_release_date()`, `_vet_osv()`, `_vet_repo()`. A
    `LookupFailed` or any other exception from a source is that source's
    not-vetted line, never a pass.
  - The run (scope 3, 4): `vet_plans(web, plans, log)` runs in
    `_minor_run()` after the month's adjustments (held_back, done this
    month) and before the `plan:` block, in a dry run too. `HeldNotice`
    (`take()` for the night's own notice, `alone()` for one of its own).
    Held: `months.<m>.held_back[name] = "vetting: <to>: <finding>"`,
    attention `vetting:<name>`, the notice once. Not vetted:
    `record_night(… "not vetted: <name> <to>")`, counted in `pending` so it
    never marks the month done; a night with nothing else to do writes
    `last_run.result = "not_vetted"` and leaves the month open; the last
    attempt sends `month_ended_empty()` ("ended with <name> <to> not
    vetted"). `notice_text()` lists not-vetted plans; `month_ended_empty()`
    and `_baseline_declined()` take the held lines; the dry run prints
    "would hold back …" and "would not apply tonight …".
  - CLI (scope 5): `vet_cli()` and the `vet` subcommand (`<component>
    <version> [--from <pin>]`), handled before `state_dir()`: no lock, no
    status, no notice. Module docstring: usage line and step 3.
- `scripts/upgrade_rules.toml`: the `advisories` field documented in the
  header; the six sources as the criteria map them; grafana's and
  searxng's comments; nginx and the Python bases carry the "give it a
  source before the pin is made exact" comment.
- `scripts/upgrade_minor.sh`: header names the vet and the `vet` command.
- `docs/features/upgrade-cadence.md`: a "Vetting" section (sources, what a
  finding is, carried, held, not vetted, by hand, lookups, what it does
  not cover); monthly-run step 5, "By hand", "Reading a run's log", the
  GitHub rate-limit gotcha and a blog hook mention it.
- `tests/m18_helpers.py`: `FakeWeb` answers OSV's POST through
  `osv(query)` (default `{}`, OSV's answer for no entries) and records
  `posts`; `standard_web()` gains SearXNG's repository advisories (`[]`)
  and the SearXNG pin's Docker Hub tag (22 days old), so the existing
  upgrade tests plan and apply as before with a clean vet.
- `tests/test_m54_vetting.py` (new, 46 tests).

## Criterion 1: tests

`./scripts/run_tests.sh -q`: `9274 passed, 3 skipped, 64 xfailed, 6 warnings in 236.85s (0:03:56)`.

Against HEAD's `scripts/upgrades.py` and `scripts/upgrade_rules.toml` (the
two files swapped for `git show HEAD:` copies, the test file and helpers
kept, then restored and compared byte for byte): `46 failed in 0.78s`.
With this build: `46 passed in 0.55s`.

| Criterion | Test(s) in `tests/test_m54_vetting.py` |
| --- | --- |
| MAL- by id, by alias held | `test_a_malicious_entry_is_a_finding[by-id]`, `[by-alias]`; `test_a_malicious_entry_the_pin_also_has_is_still_a_finding`; in the run: `test_a_held_component_is_not_applied_and_is_held_for_the_month_with_one_notice` |
| new advisory holds; carried does not and is logged | `test_a_new_advisory_is_a_finding_and_a_carried_one_is_not`, `test_entries_are_matched_by_alias_and_an_advisory_under_two_ids_counts_once`, `test_a_clean_vet_applies_and_logs_the_carried_ids` |
| withdrawn ignored | `test_a_withdrawn_entry_is_ignored` |
| PyPI has pin not target holds; neither does not; yanked holds | `test_pypi_having_the_pin_and_not_the_target_is_a_finding`, `test_pypi_having_neither_is_not_a_finding`, `test_a_yanked_target_is_a_finding` |
| github-repo newer than pin holds, older does not | `test_a_repository_advisory_newer_than_the_pin_is_a_finding`, `test_a_repository_advisory_older_than_the_pin_or_withdrawn_is_not` |
| failed / malformed lookup: not vetted, not applied, not in held_back, month not done | `test_a_failed_or_malformed_answer_is_not_vetted_never_a_pass` (6 shapes), `test_a_component_not_vetted_is_not_applied_not_held_and_keeps_the_month_open[failed]`, `[malformed]`, `test_not_vetted_is_tried_again_the_next_night_and_applied_when_the_lookup_answers`, `test_not_vetted_beside_an_applied_component_keeps_the_month_open`, `test_the_last_attempt_with_nothing_vetted_ends_the_month_and_says_so`, `test_a_repository_whose_pin_date_is_unknown_is_not_vetted` |
| no source: not vetted | `test_a_component_with_no_source_is_not_vetted`, `test_a_component_with_no_source_is_not_vetted_and_not_applied` |
| held in held_back, not re-vetted the next night | `test_a_held_component_is_not_applied_and_is_held_for_the_month_with_one_notice`, `test_a_held_component_is_not_vetted_again_and_not_named_again_the_next_night` (no OSV POST on night two) |
| held notice once: in the run's notice, alone otherwise | `test_the_held_line_rides_in_the_runs_own_notice_when_there_is_one` (one notice, "Kronk upgrade: 1 upgraded, 1 held back"); alone: the held test above; once: the next-night test |
| dry run shows vet lines, writes nothing | `test_the_dry_run_shows_the_vet_and_writes_nothing` |
| `vet` exits 0, 1, 2 | `test_vet_by_hand_exits_0_1_and_2_and_changes_nothing` (also: unknown component and no-source component exit 2; no state dir, no notice, tree clean) |
| `load_rules()` refuses an unknown kind | `test_load_rules_refuses_a_source_of_another_kind_or_form` (6 forms); `test_every_component_the_run_may_apply_has_a_source` |
| `Web` refuses a POST but OSV's query | `test_the_web_refuses_a_post_to_any_url_but_osvs_query` (6 URLs), `test_the_osv_post_sends_a_generic_client_name_and_is_cached` |
| existing upgrade tests pass | the suite above (the M18/M53 files: 411 passed before the full run) |

## Criterion 2: live check (2026-12-07, ~23:30Z, once each)

Each command as run, its output and exit code verbatim.

```
$ python3 scripts/upgrades.py vet litellm v1.107.0
vet litellm v1.88.1 -> v1.107.0 (sources: osv:PyPI:litellm)
  osv PyPI litellm 1.88.1: GHSA-3cv6-jpf6-8222, GHSA-g5ff-637f-6q2m, PYSEC-2026-4066
  osv PyPI litellm 1.107.0: MAL-2026-2144
  pypi litellm: 1.88.1 present, 1.107.0 missing
  carried: none
  FINDING malicious: MAL-2026-2144 (PYSEC-2026-2): Malicious code in litellm (PyPI)
  FINDING gone from PyPI: PyPI has litellm 1.88.1 and not 1.107.0
verdict: HOLD: malicious: MAL-2026-2144 (PYSEC-2026-2): Malicious code in litellm (PyPI); gone from PyPI: PyPI has litellm 1.88.1 and not 1.107.0
lookups: 4 request(s) to api.osv.dev, pypi.org
rc=1
```

```
$ python3 scripts/upgrades.py vet litellm v1.82.7 --from v1.82.6
vet litellm v1.82.6 -> v1.82.7 (sources: osv:PyPI:litellm)
  osv PyPI litellm 1.82.6: GHSA-3cv6-jpf6-8222, GHSA-4g5m-c9r5-49xf, GHSA-4jcj-7x88-m979, GHSA-4xpc-pv4p-pm3w, GHSA-53mr-6c8q-9789, GHSA-5jmr-gcrj-2c9q, GHSA-69x8-hrgq-fjj8, GHSA-6wvf-77m9-58rm, GHSA-7488-6r32-c95q, GHSA-g5ff-637f-6q2m, GHSA-hhww-mrg2-969h, GHSA-hx8v-g79f-8w5f, GHSA-jjhc-v7c2-5hh6, GHSA-qrc4-49gv-mv9m, GHSA-r75f-5x8p-qvmc, GHSA-v4p8-mg3p-g94g, GHSA-wpfp-gwwc-vwq6, GHSA-wxxx-gvqv-xp7p, GHSA-xqmj-j6mv-4862, PYSEC-2026-2597, PYSEC-2026-2598, PYSEC-2026-2599, PYSEC-2026-2600, PYSEC-2026-2601, PYSEC-2026-2602, PYSEC-2026-3476, PYSEC-2026-3477, PYSEC-2026-3479, PYSEC-2026-3861, PYSEC-2026-388, PYSEC-2026-390, PYSEC-2026-391, PYSEC-2026-4066, PYSEC-2026-4067, PYSEC-2026-4070
  osv PyPI litellm 1.82.7: GHSA-3cv6-jpf6-8222, GHSA-4g5m-c9r5-49xf, GHSA-4jcj-7x88-m979, GHSA-4xpc-pv4p-pm3w, GHSA-53mr-6c8q-9789, GHSA-5jmr-gcrj-2c9q, GHSA-5mg7-485q-xm76, GHSA-69x8-hrgq-fjj8, GHSA-6wvf-77m9-58rm, GHSA-7488-6r32-c95q, GHSA-g5ff-637f-6q2m, GHSA-hhww-mrg2-969h, GHSA-hx8v-g79f-8w5f, GHSA-jjhc-v7c2-5hh6, GHSA-qrc4-49gv-mv9m, GHSA-r75f-5x8p-qvmc, GHSA-v4p8-mg3p-g94g, GHSA-wpfp-gwwc-vwq6, GHSA-wxxx-gvqv-xp7p, GHSA-xqmj-j6mv-4862, MAL-2026-2144, PYSEC-2026-2, PYSEC-2026-2597, PYSEC-2026-2598, PYSEC-2026-2599, PYSEC-2026-2600, PYSEC-2026-2601, PYSEC-2026-2602, PYSEC-2026-3476, PYSEC-2026-3477, PYSEC-2026-3479, PYSEC-2026-3861, PYSEC-2026-388, PYSEC-2026-390, PYSEC-2026-391, PYSEC-2026-4066, PYSEC-2026-4067, PYSEC-2026-4070
  pypi litellm: 1.82.6 present, 1.82.7 missing
  carried: GHSA-3cv6-jpf6-8222, GHSA-4g5m-c9r5-49xf, GHSA-4jcj-7x88-m979, GHSA-4xpc-pv4p-pm3w, GHSA-53mr-6c8q-9789, GHSA-5jmr-gcrj-2c9q, GHSA-69x8-hrgq-fjj8, GHSA-6wvf-77m9-58rm, GHSA-7488-6r32-c95q, GHSA-g5ff-637f-6q2m, GHSA-hhww-mrg2-969h, GHSA-hx8v-g79f-8w5f, GHSA-jjhc-v7c2-5hh6, GHSA-qrc4-49gv-mv9m, GHSA-r75f-5x8p-qvmc, GHSA-v4p8-mg3p-g94g, GHSA-wpfp-gwwc-vwq6, GHSA-wxxx-gvqv-xp7p, GHSA-xqmj-j6mv-4862
  FINDING new advisory: GHSA-5mg7-485q-xm76: Two LiteLLM versions published containing credential harvesting malware
  FINDING malicious: MAL-2026-2144 (PYSEC-2026-2): Malicious code in litellm (PyPI)
  FINDING gone from PyPI: PyPI has litellm 1.82.6 and not 1.82.7
verdict: HOLD: new advisory: GHSA-5mg7-485q-xm76: Two LiteLLM versions published containing credential harvesting malware; malicious: MAL-2026-2144 (PYSEC-2026-2): Malicious code in litellm (PyPI); gone from PyPI: PyPI has litellm 1.82.6 and not 1.82.7
lookups: 4 request(s) to api.osv.dev, pypi.org
rc=1
```

```
$ python3 scripts/upgrades.py vet litellm v1.88.6
vet litellm v1.88.1 -> v1.88.6 (sources: osv:PyPI:litellm)
  osv PyPI litellm 1.88.1: GHSA-3cv6-jpf6-8222, GHSA-g5ff-637f-6q2m, PYSEC-2026-4066
  osv PyPI litellm 1.88.6: GHSA-g5ff-637f-6q2m
  pypi litellm: 1.88.1 present, 1.88.6 present
  carried: GHSA-g5ff-637f-6q2m
verdict: CLEAN: clean, 1 carried (GHSA-g5ff-637f-6q2m)
lookups: 4 request(s) to api.osv.dev, pypi.org
rc=0
```

Each other component, its pin as the target (`--from` itself; grafana from
13.2.4, the version before its pin, and SearXNG from 2026.11.9-57ff753ad,
the pin before the 2026-12-07 bump):

```
$ python3 scripts/upgrades.py vet tempo 3.1.1 --from 3.1.1
vet tempo 3.1.1 -> 3.1.1 (sources: osv:Go:github.com/grafana/tempo)
  osv Go github.com/grafana/tempo 3.1.1: none
  osv Go github.com/grafana/tempo 3.1.1: none
  carried: none
verdict: CLEAN: clean, 0 carried
lookups: 1 request(s) to api.osv.dev
rc=0
```

```
$ python3 scripts/upgrades.py vet grafana 13.2.6 --from 13.2.4
vet grafana 13.2.4 -> 13.2.6 (sources: osv:Go:github.com/grafana/grafana)
  osv Go github.com/grafana/grafana 13.2.4: GHSA-3q27-7qjq-p9c5, GHSA-3w66-95m3-8jxg, GHSA-9493-h4f5-633x, GHSA-9g84-39mm-q4p3, GHSA-f74p-cwhp-x2wx, GO-2024-2513, GO-2024-2515, GO-2024-2516, GO-2024-2517, GO-2024-2519, GO-2024-2520, GO-2024-2523, GO-2024-2629, GO-2024-2661, GO-2024-2697, GO-2024-2843, GO-2024-2844, GO-2024-2847, GO-2024-2848, GO-2024-2851, GO-2024-2852, GO-2024-2854, GO-2024-2855, GO-2024-2856, GO-2024-2857, GO-2024-2858, GO-2024-2867, GO-2024-3079, GO-2024-3215, GO-2024-3240, GO-2025-3438, GO-2025-3704, GO-2025-3740, GO-2025-3742, GO-2025-3814, GO-2025-3817, GO-2026-5095, GO-2026-5219, GO-2026-5332, GO-2026-5409, GO-2026-5708, GO-2026-6541, GO-2026-6542, GO-2026-6544, GO-2026-6545, GO-2026-6664
  osv Go github.com/grafana/grafana 13.2.6: GHSA-3q27-7qjq-p9c5, GHSA-3w66-95m3-8jxg, GHSA-9493-h4f5-633x, GHSA-9g84-39mm-q4p3, GHSA-f74p-cwhp-x2wx, GO-2024-2513, GO-2024-2515, GO-2024-2516, GO-2024-2517, GO-2024-2519, GO-2024-2520, GO-2024-2523, GO-2024-2629, GO-2024-2661, GO-2024-2697, GO-2024-2843, GO-2024-2844, GO-2024-2847, GO-2024-2848, GO-2024-2851, GO-2024-2852, GO-2024-2854, GO-2024-2855, GO-2024-2856, GO-2024-2857, GO-2024-2858, GO-2024-2867, GO-2024-3079, GO-2024-3215, GO-2024-3240, GO-2025-3438, GO-2025-3704, GO-2025-3740, GO-2025-3742, GO-2025-3814, GO-2025-3817, GO-2026-5095, GO-2026-5219, GO-2026-5332, GO-2026-5409, GO-2026-5708, GO-2026-6541, GO-2026-6542, GO-2026-6544, GO-2026-6545, GO-2026-6664
  carried: GHSA-3q27-7qjq-p9c5, GHSA-3w66-95m3-8jxg, GHSA-9493-h4f5-633x, GHSA-9g84-39mm-q4p3, GHSA-f74p-cwhp-x2wx, GO-2024-2513, GO-2024-2515, GO-2024-2516, GO-2024-2517, GO-2024-2519, GO-2024-2520, GO-2024-2523, GO-2024-2629, GO-2024-2661, GO-2024-2697, GO-2024-2843, GO-2024-2844, GO-2024-2847, GO-2024-2848, GO-2024-2851, GO-2024-2852, GO-2024-2854, GO-2024-2855, GO-2024-2856, GO-2024-2857, GO-2024-2858, GO-2024-2867, GO-2024-3079, GO-2024-3215, GO-2024-3240, GO-2025-3438, GO-2025-3704, GO-2025-3740, GO-2025-3742, GO-2025-3814, GO-2025-3817, GO-2026-5219, GO-2026-5332, GO-2026-5409, GO-2026-5708, GO-2026-6664
verdict: CLEAN: clean, 41 carried (GHSA-3q27-7qjq-p9c5, GHSA-3w66-95m3-8jxg, GHSA-9493-h4f5-633x, GHSA-9g84-39mm-q4p3, GHSA-f74p-cwhp-x2wx, GO-2024-2513, GO-2024-2515, GO-2024-2516, GO-2024-2517, GO-2024-2519, GO-2024-2520, GO-2024-2523, GO-2024-2629, GO-2024-2661, GO-2024-2697, GO-2024-2843, GO-2024-2844, GO-2024-2847, GO-2024-2848, GO-2024-2851, GO-2024-2852, GO-2024-2854, GO-2024-2855, GO-2024-2856, GO-2024-2857, GO-2024-2858, GO-2024-2867, GO-2024-3079, GO-2024-3215, GO-2024-3240, GO-2025-3438, GO-2025-3704, GO-2025-3740, GO-2025-3742, GO-2025-3814, GO-2025-3817, GO-2026-5219, GO-2026-5332, GO-2026-5409, GO-2026-5708, GO-2026-6664)
lookups: 2 request(s) to api.osv.dev
rc=0
```

```
$ python3 scripts/upgrades.py vet wyoming-piper 2.2.2 --from 2.2.2
vet wyoming-piper 2.2.2 -> 2.2.2 (sources: osv:PyPI:wyoming-piper)
  osv PyPI wyoming-piper 2.2.2: none
  osv PyPI wyoming-piper 2.2.2: none
  pypi wyoming-piper: 2.2.2 present, 2.2.2 present
  carried: none
verdict: CLEAN: clean, 0 carried
lookups: 2 request(s) to api.osv.dev, pypi.org
rc=0
```

```
$ python3 scripts/upgrades.py vet searxng 2026.11.23-a7163d091 --from 2026.11.9-57ff753ad
vet searxng 2026.11.9-57ff753ad -> 2026.11.23-a7163d091 (sources: github-repo:searxng/searxng)
  github searxng/searxng: 0 published advisories, 0 after 2026.11.9-57ff753ad (2026-11-09): none
  carried: none
verdict: CLEAN: clean, 0 carried
lookups: 2 request(s) to api.github.com, hub.docker.com
rc=0
```

```
$ python3 scripts/upgrades.py vet homeassistant 2026.5.4 --from 2026.5.4
vet homeassistant 2026.5.4 -> 2026.5.4 (sources: osv:PyPI:homeassistant)
  osv PyPI homeassistant 2026.5.4: GHSA-5hxg-r395-fqxx, GHSA-wx4m-69m9-gx3m, GHSA-x84v-g949-293w, PYSEC-2026-241, PYSEC-2026-3669, PYSEC-2026-4052
  osv PyPI homeassistant 2026.5.4: GHSA-5hxg-r395-fqxx, GHSA-wx4m-69m9-gx3m, GHSA-x84v-g949-293w, PYSEC-2026-241, PYSEC-2026-3669, PYSEC-2026-4052
  pypi homeassistant: 2026.5.4 present, 2026.5.4 present
  carried: GHSA-5hxg-r395-fqxx, GHSA-wx4m-69m9-gx3m, GHSA-x84v-g949-293w
verdict: CLEAN: clean, 3 carried (GHSA-5hxg-r395-fqxx, GHSA-wx4m-69m9-gx3m, GHSA-x84v-g949-293w)
lookups: 2 request(s) to api.osv.dev, pypi.org
rc=0
```

Tempo 3.1.1 has no entries at all, so one more query to show OSV knows the
module under this name (the premise's 2.6.0, 2 entries):

```
$ python3 scripts/upgrades.py vet tempo 2.6.0 --from 2.6.0
vet tempo 2.6.0 -> 2.6.0 (sources: osv:Go:github.com/grafana/tempo)
  osv Go github.com/grafana/tempo 2.6.0: GHSA-ffqx-q65f-36jf, GHSA-p4r4-xvrq-gvmc
  osv Go github.com/grafana/tempo 2.6.0: GHSA-ffqx-q65f-36jf, GHSA-p4r4-xvrq-gvmc
  carried: GHSA-ffqx-q65f-36jf, GHSA-p4r4-xvrq-gvmc
verdict: CLEAN: clean, 2 carried (GHSA-ffqx-q65f-36jf, GHSA-p4r4-xvrq-gvmc)
lookups: 1 request(s) to api.osv.dev
rc=0
```

Then the dry run. `data/upgrades/status.json` md5 before and after:
`a3a956683b4e66cb07249dfc57754ed0` both. Nothing is planned tonight
(litellm done this month, grafana 13.2.7 13 days old, SearXNG's newer
builds 1 day old), so there is no `UPGRADE` plan and no vet line, which
the criterion allows. The vet path inside the run is shown by the tests,
not live.

```
$ scripts/upgrade_minor.sh --dry-run
23:33:09Z upgrade_minor DRY RUN 2026-12-07T23:33:09+00:00 repo /home/drew/git-repos/drawsmcgraw/kronk branch rule 'main'
23:33:09Z lock /home/drew/git-repos/drawsmcgraw/kronk/data/upgrades/lock: free (dry run takes no lock)
23:33:19Z plan:
23:33:19Z   tempo                      3.1.1                  CURRENT   no newer release inside the minor line
23:33:19Z   grafana                    13.2.6                 CURRENT   newer minor releases exist, none taken yet
23:33:19Z                                                               . 13.2.7: 13 days old, under 14
23:33:19Z   wyoming-piper              2.2.2                  CURRENT   no newer release inside the minor line
23:33:19Z   searxng                    2026.11.23-a7163d091   CURRENT   newer minor releases exist, none taken yet
23:33:19Z                                                               . 2026.12.6-410179429: 1 days old, under 14
23:33:19Z                                                               . 2026.12.6-8db8dcca1: 1 days old, under 14
23:33:19Z                                                               . 2026.12.6-fb4f59582: 1 days old, under 14
23:33:19Z                                                               . 2026.12.6-7a6554a91: 1 days old, under 14
23:33:19Z                                                               . 2026.12.6-e994da0de: 1 days old, under 14
23:33:19Z                                                               . 2026.12.6-d777993e0: 1 days old, under 14
23:33:19Z   nginx                      1.29-alpine            SKIP      pin '1.29-alpine' (docker-compose.yml:13) is not an exact version under the rule; never changed
23:33:19Z   litellm                    v1.88.1                SKIP      done this month: rolled_back (v1.88.6)
23:33:19Z   python-base-orchestrator   3.12-slim              SKIP      pin '3.12-slim' (orchestrator/Dockerfile:1) is not an exact version under the rule; never changed
23:33:19Z   python-base-tool_service   3.12-slim              SKIP      pin '3.12-slim' (tool_service/Dockerfile:1) is not an exact version under the rule; never changed
23:33:19Z   python-base-voice_tracer   3.12-slim              SKIP      pin '3.12-slim' (voice_tracer/Dockerfile:1) is not an exact version under the rule; never changed
23:33:19Z   uv                         uv                     SKIP      pin 'uv' (orchestrator/Dockerfile:13) is not an exact version under the rule; never changed
23:33:19Z   git-orchestrator           -                      NONE      a Debian package series pin; no registry to read
23:33:19Z   homeassistant              2026.5.4               CURRENT   no newer release inside the minor line
23:33:19Z   lock-orchestrator          41 packages            REPORT    12 patch release(s) available; report only
23:33:19Z                                                               . opentelemetry-exporter-http-transport==0.66b1: not an exact X.Y[.Z] version; skipped
23:33:19Z                                                               . opentelemetry-exporter-otlp-common==0.66b1: not an exact X.Y[.Z] version; skipped
23:33:19Z                                                               . opentelemetry-instrumentation==0.66b1: not an exact X.Y[.Z] version; skipped
23:33:19Z                                                               . opentelemetry-instrumentation-asgi==0.66b1: not an exact X.Y[.Z] version; skipped
23:33:19Z                                                               . opentelemetry-instrumentation-fastapi==0.66b1: not an exact X.Y[.Z] version; skipped
23:33:19Z                                                               . opentelemetry-instrumentation-httpx==0.66b1: not an exact X.Y[.Z] version; skipped
23:33:19Z                                                               > charset-normalizer 3.4.7 -> 3.4.9
23:33:19Z                                                               > click 8.3.2 -> 8.3.3
23:33:19Z                                                               > fastapi 0.115.0 -> 0.115.14
23:33:19Z                                                               > googleapis-common-protos 1.75.0 -> 1.75.5
23:33:19Z                                                               > opentelemetry-api 1.45.1 -> 1.45.2
23:33:19Z                                                               > opentelemetry-exporter-otlp-proto-common 1.45.1 -> 1.45.2
23:33:19Z                                                               > opentelemetry-exporter-otlp-proto-http 1.45.1 -> 1.45.2
23:33:19Z                                                               > opentelemetry-proto 1.45.1 -> 1.45.2
23:33:19Z                                                               > opentelemetry-sdk 1.45.1 -> 1.45.2
23:33:19Z                                                               > python-multipart 0.0.9 -> 0.0.34
23:33:19Z                                                               > pyyaml 6.0.2 -> 6.0.4
23:33:19Z                                                               > typing-inspection 0.4.2 -> 0.4.5
23:33:19Z   lock-tool_service          55 packages            REPORT    13 patch release(s) available; report only
23:33:19Z                                                               . opentelemetry-exporter-http-transport==0.66b1: not an exact X.Y[.Z] version; skipped
23:33:19Z                                                               . opentelemetry-exporter-otlp-common==0.66b1: not an exact X.Y[.Z] version; skipped
23:33:19Z                                                               . opentelemetry-instrumentation==0.66b1: not an exact X.Y[.Z] version; skipped
23:33:19Z                                                               . opentelemetry-instrumentation-asgi==0.66b1: not an exact X.Y[.Z] version; skipped
23:33:19Z                                                               . opentelemetry-instrumentation-fastapi==0.66b1: not an exact X.Y[.Z] version; skipped
23:33:19Z                                                               . opentelemetry-instrumentation-httpx==0.66b1: not an exact X.Y[.Z] version; skipped
23:33:19Z                                                               > charset-normalizer 3.4.7 -> 3.4.9
23:33:19Z                                                               > click 8.3.2 -> 8.3.3
23:33:19Z                                                               > dateparser 1.4.0 -> 1.4.3
23:33:19Z                                                               > fastapi 0.115.0 -> 0.115.14
23:33:19Z                                                               > lxml 6.1.1 -> 6.1.3
23:33:19Z                                                               > lxml-html-clean 0.4.5 -> 0.4.6
23:33:19Z                                                               > opentelemetry-api 1.45.1 -> 1.45.2
23:33:19Z                                                               > opentelemetry-exporter-otlp-proto-common 1.45.1 -> 1.45.2
23:33:19Z                                                               > opentelemetry-exporter-otlp-proto-http 1.45.1 -> 1.45.2
23:33:19Z                                                               > opentelemetry-proto 1.45.1 -> 1.45.2
23:33:19Z                                                               > opentelemetry-sdk 1.45.1 -> 1.45.2
23:33:19Z                                                               > soupsieve 2.8.3 -> 2.8.4
23:33:19Z                                                               > typing-inspection 0.4.2 -> 0.4.5
23:33:19Z   lock-voice_tracer          22 packages            REPORT    6 patch release(s) available; report only
23:33:19Z                                                               . opentelemetry-exporter-http-transport==0.66b1: not an exact X.Y[.Z] version; skipped
23:33:19Z                                                               . opentelemetry-exporter-otlp-common==0.66b1: not an exact X.Y[.Z] version; skipped
23:33:19Z                                                               . opentelemetry-semantic-conventions==0.66b1: not an exact X.Y[.Z] version; skipped
23:33:19Z                                                               > charset-normalizer 3.5.2 -> 3.5.3
23:33:19Z                                                               > opentelemetry-api 1.45.1 -> 1.45.2
23:33:19Z                                                               > opentelemetry-exporter-otlp-proto-common 1.45.1 -> 1.45.2
23:33:19Z                                                               > opentelemetry-exporter-otlp-proto-http 1.45.1 -> 1.45.2
23:33:19Z                                                               > opentelemetry-proto 1.45.1 -> 1.45.2
23:33:19Z                                                               > opentelemetry-sdk 1.45.1 -> 1.45.2
23:33:19Z   llama.cpp                  -                      NONE      llama.cpp builds have no stable scheme; any new build waits for the quarterly report and the model benches
23:33:19Z   wyoming-faster-whisper     -                      NONE      not in the minor/major table; a GPU (ROCm) build in a host venv, not a pin in the repo
23:33:19Z   ma-blueprint               -                      NONE      a hand-merged fork of the upstream blueprint
23:33:19Z   music-assistant            -                      EXCLUDED  Music Assistant is excluded (Drew 2026-11-14): beta channel; Pandora create-station not upstream yet
23:33:19Z   bgutil-pot-provider        -                      EXCLUDED  part of the Music Assistant stack, excluded with it
23:33:19Z lookups: 75 request(s) to api.github.com, ghcr.io, hub.docker.com, pypi.org
23:33:19Z nothing to upgrade this month; no notice
rc=0
```

Lookups: 4 + 4 + 4 + 1 + 2 + 2 + 2 + 2 + 1 = 22 requests for the nine
`vet` runs (api.osv.dev, pypi.org, api.github.com, hub.docker.com), and 75
for the dry run (api.github.com, ghcr.io, hub.docker.com, pypi.org; no OSV,
nothing planned).

Results against the criterion: `v1.107.0` → 1, names `MAL-2026-2144`
(plus "gone from PyPI": 1.107.0 was removed after the hijack).
`v1.82.7 --from v1.82.6` → 1, malicious (plus a new advisory,
`GHSA-5mg7-485q-xm76`, GitHub's own entry for the same compromise, and
gone from PyPI). `v1.88.6` → 0, carried `GHSA-g5ff-637f-6q2m`. The five
other components → 0. No mapping needed changing.

## Decided here (the criteria did not say)

- **A finding beats not vetted.** When one source finds something and
  another fails, the component is held: what was found is enough to hold.
- **Advisories under two ids count once.** OSV returns a PYSEC entry and
  its GHSA as two entries that alias each other; a target entry whose ids
  meet an earlier one's is skipped. Home Assistant's 6 entries are 3
  carried; grafana's 46 are 41.
- **A `MAL-` entry the pin also has is still a finding** (the criteria's
  "an entry for the target whose id or an alias starts MAL-", read
  literally).
- **The pin's release date for `github-repo`**: its GitHub release where
  the rule's `releases` is GitHub, else the registry's Docker Hub tag
  (SearXNG). Unknown → not vetted. This is a hub.docker.com GET, a host
  the brief's live-check list did not name; it is already a lookup host
  and the dry run reads it every night.
- **Repository advisories older than the pin** are logged as a count, not
  as carried (the pin may or may not have the fix; they are not a
  finding).
- **OSV pagination**: `next_page_token` followed up to 10 pages; more is
  not vetted. GitHub advisories: the Link header, up to 10 pages.
- **Attention id** `vetting:<name>` (one per component, replaced if held
  again; cleared by `ack` like the rest).
- **A held-only night** (nothing else to apply) marks the month done and
  sends the held notice alone; the log line is "nothing to upgrade this
  month (N held back by the vet)".
- **The night record** for not vetted is its own entry
  (`not vetted: <name> <to>`); a night that also declines has two entries
  with the same date.
- **The changed notice's title** gains ", N held back" when the vet held
  something that night.

## Not settled

- OSV answers `{}` for a version it does not know as for a clean one. A
  wrong version form in a mapping would read as clean, not as not vetted.
  The live check shows each mapping returns entries for some version
  (litellm, homeassistant, grafana, tempo 2.6.0) and PyPI has the
  wyoming-piper pin; nothing in the code checks that per run.
- `tests/test_m54_vetting.py` got one assertion after the full suite run
  (`test_not_vetted_is_tried_again…` now also asserts nothing was applied
  on night one, so it fails on HEAD's code). Test-only; the file was rerun
  (46 passed), the suite was not.
