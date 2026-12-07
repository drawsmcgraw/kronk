# M54 pass criteria: the monthly patch run vets every version it would apply and holds back any with a finding

Source: decision #161 (M53), Drew, 2026-12-07: "Automatic advisory check
is perfect. I need you/kronk vetting the patches. I don't have the time."
The question it answered: "Build a check into it (e.g. an OSV/GitHub
advisory lookup per target version, holding back any hit), or keep
vetting by hand before each run and switch the timer to report-only?"
Earlier the same day: "research the versions we're upgrading to before
upgrading. Make sure we're not about to install something infected with
malware or is part of a supply chain attack." The by-hand vetting it
replaces: `docs/upgrades/2026-12-07-vetting.md`.

Handoff line: the monthly patch run looks up every version it would
apply in OSV, PyPI and GitHub's advisories, holds back any with a
finding and names it to Drew, and `upgrades.py vet` does the same by
hand.

Plan doc: this file. **Tier 1** (tooling: `scripts/upgrades.py`,
`scripts/upgrade_rules.toml`; no production request runs through either,
no image carries them; the timer runs them from the working tree). Small
item: no design review, no test agent by default.

## What the premise check found (coordinator, 2026-12-07)

- **What the run can apply.** The 2026-12-07 14:22Z run's plan
  (`data/upgrades/runs/20261207T142242Z-minor.log`): tempo, grafana,
  wyoming-piper, searxng, litellm and homeassistant are `minor = "auto"`
  with exact pins. nginx, the three Python bases and uv are skipped
  (floating pins, never changed). Lockfiles are report-only. Music
  Assistant is excluded. So six components need a source.
- **The run checks nothing today.** `plan_component()`
  (`scripts/upgrades.py:1116`) takes the newest release that is in the
  release list and the registry, both at least `min_age_days` (14) old,
  with no moved tag. No advisory or compromise lookup.
- **OSV answers for the compromises that matter** (`POST
  https://api.osv.dev/v1/query`, anonymous):
  - PyPI `litellm` 1.82.7 and 1.82.8 (March compromise) and 1.107.0
    (October hijack) each return `MAL-2026-2144` ("Malicious code in
    litellm (PyPI)", alias `PYSEC-2026-2`; affected versions exactly
    those three). 1.82.6 returns none.
  - PyPI `litellm` 1.88.6 (the December candidate) returns one advisory,
    `GHSA-g5ff-637f-6q2m`, which 1.88.1 (the pin) also has; the pin has
    two more. The by-hand verdict "clean" is what a pin-against-target
    comparison gives.
  - PyPI `homeassistant` 2026.5.4: 6 entries. Go
    `github.com/grafana/tempo` 2.6.0: 2. PyPI `wyoming-piper` 1.5.0: 0.
  - Go `github.com/grafana/grafana`: 46 entries for 13.2.4 and the same
    46 for 13.2.6. The module has no `/v13` path, so OSV matches it
    loosely; CVE-2026-88943 (fixed in 13.2.7) does not show. A
    pin-against-target comparison is unaffected by the noise, but grafana's
    advisories are weakly covered. Its malware entries, if any, would show.
  - OSV by commit (`{"commit": "a7163d091037"}`, SearXNG): 0. SearXNG
    publishes no package.
- **PyPI** (`https://pypi.org/pypi/<pkg>/<ver>/json`, already an allowed
  lookup host): litellm 1.107.0 is gone ("Not Found", removed after the
  hijack); 1.88.6 is there, not yanked; wyoming-piper 2.2.2 is there.
- **GitHub repository advisories** (`GET
  /repos/<owner>/<repo>/security-advisories`, anonymous): searxng/searxng
  has 0; BerriAI/litellm 31 (pip ranges, also in OSV); grafana/grafana 28
  with free-form ranges that cannot be matched. Global advisories
  (`/advisories`) return malware only with `type=malware`
  (`GHSA-92x9-889m-jgmw` for litellm); OSV carries it as `MAL-2026-2144`.
- **Where a hold fits.** The month record already has `held_back`
  (`months.<m>.held_back`, name → reason; set today only for a recovered
  component, `upgrades.py:2795`), honoured at planning
  (`upgrades.py:3012`) and in the status schema
  (`orchestrator/upgrade_status.py:41`), as is `attention` (the
  `/services` warning, `add_attention()`). No schema change is needed.

## Scope

1. **A source per component.** Each component in
   `scripts/upgrade_rules.toml` the run may apply gets `advisories`, a
   list of sources:
   - `osv:<ecosystem>:<package>`: OSV's query for that package and the
     version (one leading `v` dropped: litellm's `v1.88.6` is PyPI's
     `1.88.6`);
   - `github-repo:<owner>/<repo>`: the repository's published security
     advisories.

   Mapping: tempo `osv:Go:github.com/grafana/tempo`; grafana
   `osv:Go:github.com/grafana/grafana`; wyoming-piper
   `osv:PyPI:wyoming-piper`; searxng `github-repo:searxng/searxng`;
   litellm `osv:PyPI:litellm`; homeassistant `osv:PyPI:homeassistant`.
   The floating-pin components (nginx, the Python bases) get none and a
   comment saying a source is needed before their pins are made exact.
   `load_rules()` refuses a source of any other kind.
2. **The vet.** After planning and the month's own adjustments, before
   the list of what to apply, every plan whose action is `upgrade` is
   vetted, the pin against the target. In a dry run too. A **finding**
   is any of:
   - **malicious**: an entry for the target whose id or an alias starts
     `MAL-`;
   - **new advisory**: an entry for the target that the pin does not
     have (entries matched by id and aliases; a `withdrawn` entry is
     ignored);
   - **gone from PyPI**: for an `osv:PyPI` source, PyPI has the pin and
     not the target, or marks the target yanked;
   - **repository advisory**: for `github-repo`, a published advisory
     newer than the pin's release date (commit builds cannot be matched
     to a range, so any new advisory waits for Drew's look).

   An advisory the pin and the target both have is **carried**: not a
   finding (the upgrade does not add it), logged with its ids, and its
   count shown on the plan line.
3. **A finding holds the component for the month.** The plan's action
   becomes `held` with the finding in its detail (ids and one line). It is
   not applied. The month's `held_back` records it, prefixed `vetting:`,
   so later nights do not re-vet it. It is named to Drew once, the night
   it is first held: as lines in that night's notice when the run sends
   one, otherwise in a notice of its own ("Kronk upgrade: held back
   <name> <to>: <finding>"); and an `attention` entry for `/services`. A
   month whose every planned component is applied, rolled back or held is
   done as today.
4. **No answer is not a pass.** A lookup that fails, an answer of a shape
   the code does not expect, or a component that may be applied and has no
   source: the component is **not vetted**. It is not applied that night,
   not held for the month, and tried again the next night; the night's
   record (`record_night`) names it; it never marks the month done. The
   dry run shows it.
5. **By hand: `python3 scripts/upgrades.py vet <component> <version>
   [--from <pin>]`.** The same vet, the pin read from the repo unless
   `--from` gives one. Prints each source's ids for the pin and the target,
   the carried ones, the findings and a verdict line. Exit 0 clean, 1 a
   finding, 2 not vetted. Takes no lock, writes no status, sends no notice.
   For a pin bump outside the run (the standing rule: vet every upgrade).
6. **Lookups.** `api.osv.dev` joins `LOOKUP_HOSTS`. The one non-GET
   request the lookups make: `POST https://api.osv.dev/v1/query` with a
   JSON body of the package, ecosystem and version (or a commit), the
   generic User-Agent, nothing about this system. Every other host stays
   GET only. Answers are cached for the run like the others. The log's
   `lookups:` line counts them.
7. **Docs.** `docs/features/upgrade-cadence.md`: a "Vetting" section
   (sources, what a finding is, held, not vetted, the `vet` command, what
   it does not cover, below), and the monthly-run steps mention it.
   `scripts/upgrade_minor.sh` and the rules file's header comments name it.

Out of scope: lockfile report lines and the quarterly major report (no
vetting there; Drew applies neither unread); walking down to an older
clean release when the newest has a finding (the month holds the
component; next month re-plans); news or web-search reports without a
structured entry (see "What it does not cover"); `orchestrator/` (no
schema change); running the patch run.

## What it does not cover (goes in the feature doc)

- A compromise of an image alone, with no package entry (a re-pushed
  Docker tag of a clean source release). The existing guards stand for
  it: both dates at least 14 days old, the moved-tag check, the digest
  pulled checked against the one at planning.
- A compromise not yet in OSV's malicious-package feed. `min_age_days`
  (14) gives the feeds two weeks; both 2026 litellm compromises were
  entered within that.
- grafana's own advisories (the Go module matches loosely; see the
  premise).

## Decisions (coordinator)

- **Pin against target, not "any advisory".** Holding a target that
  carries the pin's own advisories keeps the same exposure and loses
  the fixes; the by-hand vetting applied grafana 13.2.6 while it still
  carried two CVEs for that reason, and Drew accepted it.
- **Hold the component, do not walk down.** A finding in the newest
  release can mean a compromised project; an older release newer than
  the pin is not known to be safer. Drew decides.
- **Fail closed.** A version that could not be vetted is not applied,
  but it is retried, because a lookup outage is not a finding.
- **OSV first.** OSV carries OpenSSF's malicious-package feed, PyPA's
  and GitHub's reviewed advisories, and the Go database in one query.
  The GitHub repository source only where OSV has nothing (SearXNG).
- **The POST.** OSV's query is POST only. The body names a public
  package and version, as the existing GET URLs to GitHub and PyPI
  already do, so nothing new leaves the box (tenet 1). Drew's answer to
  #161 named an OSV lookup.
- **Status file unchanged.** `held_back` and `attention` already exist
  and are in the schema; a held component is not an outcome.

## Pass criteria

1. **Tests**, each failing on today's code (fake `Web`, no sockets): a
   target with a `MAL-` entry (by id; by alias) is held; a new advisory
   holds; a carried one does not and is logged; a withdrawn one is
   ignored; PyPI missing the target while having the pin holds, missing
   both does not; a yanked target holds; a `github-repo` advisory newer
   than the pin holds, an older one does not; a failed or malformed
   lookup leaves the component not vetted, not applied, not in
   `held_back`, the month not done; a component with no source is not
   vetted; a held component is in `held_back` and is not re-vetted the
   next night; the held notice is sent once (in the run's notice when
   there is one, alone otherwise); the dry run shows vet lines and writes
   nothing; `vet` exits 0, 1 and 2 on the three cases; `load_rules()`
   refuses an unknown source kind; the `Web` refuses a POST to any URL
   but OSV's query. Existing upgrade tests pass. Suite passes.
2. **The build's live check (the premise), once each:**
   `python3 scripts/upgrades.py vet litellm v1.107.0` → 1, names
   `MAL-2026-2144`; `vet litellm v1.82.7 --from v1.82.6` → 1, malicious;
   `vet litellm v1.88.6` → 0, carried `GHSA-g5ff-637f-6q2m`; `vet` on
   each other component's pin as target (`--from` itself, or the version
   before it where one is known) → 0 or a finding the report explains;
   then `scripts/upgrade_minor.sh --dry-run` (changes nothing) shows a
   vet line for each `UPGRADE` plan, or none if nothing is planned. Each
   result quoted in the report, with the lookups count.
3. **Live, at promotion (coordinator):** one `vet` (litellm v1.107.0) and
   one `--dry-run` on the tagged tree.
4. **Docs** as scope 7.

## Testing

Tier 1: no test agent. Criterion 2 and the suite are the test. The
build may run `scripts/upgrades.py vet` and `scripts/upgrade_minor.sh
--dry-run` (both change nothing; M53's brief allowed the dry run the
same way) and no other `upgrades.py` command.

## Expected latency

None on any request path. The run adds about two lookups per planned
component, once a night.
