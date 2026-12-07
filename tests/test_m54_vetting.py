"""Work item M54: the monthly patch run vets every version it would apply
(OSV, PyPI, GitHub repository advisories) and holds back any with a finding
(docs/sprint/M54-criteria.md).

- a finding (malicious, a new advisory, gone from PyPI, a repository
  advisory newer than the pin) holds the component for the month, named
  to Drew once;
- an advisory the pin and the target both have is carried, not a finding;
- a lookup with no usable answer, or no source, leaves it not vetted: not
  applied, not held, the month not done;
- `upgrades.py vet` does the same by hand.

No sockets, no docker, no notifier; git is real in a temporary repository."""
import datetime as dt
import json
import urllib.error

import pytest

from tests.m18_helpers import NOW, FakeOps, FakeWeb, U, base_files, git, iso, make_repo, rules, standard_web

pytestmark = pytest.mark.usefixtures("no_network")

MAL = {"id": "MAL-2026-2144", "aliases": ["PYSEC-2026-2"], "summary": "Malicious code in litellm (PyPI)"}
CARRIED = {"id": "GHSA-g5ff-637f-6q2m", "summary": "litellm: an old one"}


@pytest.fixture(autouse=True)
def _no_state_env(monkeypatch):
    monkeypatch.delenv("KRONK_UPGRADE_STATE", raising=False)


@pytest.fixture
def house(tmp_path):
    ops = FakeOps(make_repo(tmp_path, base_files()), standard_web())
    return ops, tmp_path / "state"


def osv(table: dict):
    """OSV's query answered from {(package, version): [entries]}; `{}` when none."""
    def answer(q):
        vulns = table.get((q["package"]["name"], q["version"]))
        return {"vulns": vulns} if vulns else {}
    return answer


def status(sd):
    return json.loads((sd / "status.json").read_text())


def commits(repo):
    return git(repo, "log", "--format=%s").splitlines()


def vet_litellm(table: dict, web: FakeWeb | None = None, to="v1.88.6"):
    web = web or standard_web()
    web.osv = osv(table)
    return U.vet(web, rules(["litellm"]).component("litellm"), "v1.88.1", to)


# ── what a finding is ───────────────────────────────────────────────────

@pytest.mark.parametrize("entry", [MAL, {"id": "PYSEC-2026-2", "aliases": ["MAL-2026-2144"]}],
                         ids=["by-id", "by-alias"])
def test_a_malicious_entry_is_a_finding(entry):
    v = vet_litellm({("litellm", "1.88.6"): [entry]})
    assert v.verdict == "finding"
    (f,) = v.findings
    assert f.startswith("malicious: ") and "MAL-2026-2144" in f and "PYSEC-2026-2" in f


def test_a_malicious_entry_the_pin_also_has_is_still_a_finding():
    v = vet_litellm({("litellm", "1.88.1"): [MAL], ("litellm", "1.88.6"): [MAL]})
    assert v.verdict == "finding" and v.carried == []


def test_a_new_advisory_is_a_finding_and_a_carried_one_is_not():
    v = vet_litellm({("litellm", "1.88.1"): [CARRIED, {"id": "GHSA-fixed"}],
                     ("litellm", "1.88.6"): [CARRIED, {"id": "GHSA-new1", "summary": "SSRF in the proxy"}]})
    assert v.findings == ["new advisory: GHSA-new1: SSRF in the proxy"]
    assert v.carried == ["GHSA-g5ff-637f-6q2m"]


def test_entries_are_matched_by_alias_and_an_advisory_under_two_ids_counts_once():
    pin = [{"id": "GHSA-aaaa", "aliases": ["CVE-2026-1"]}]
    to = [{"id": "PYSEC-2026-9", "aliases": ["CVE-2026-1", "GHSA-aaaa"]}, {"id": "GHSA-aaaa", "aliases": ["CVE-2026-1"]}]
    v = vet_litellm({("litellm", "1.88.1"): pin, ("litellm", "1.88.6"): to})
    assert v.verdict == "clean" and v.carried == ["PYSEC-2026-9"]


def test_a_withdrawn_entry_is_ignored():
    v = vet_litellm({("litellm", "1.88.6"): [{"id": "GHSA-gone", "withdrawn": "2026-11-30T00:00:00Z"}]})
    assert v.verdict == "clean" and v.findings == [] and v.carried == []


def test_the_query_drops_one_leading_v_and_names_only_the_package_and_version():
    web = standard_web()
    vet_litellm({}, web)
    assert [q for _, q in web.posts] == [{"package": {"name": "litellm", "ecosystem": "PyPI"}, "version": "1.88.1"},
                                         {"package": {"name": "litellm", "ecosystem": "PyPI"}, "version": "1.88.6"}]
    assert {u for u, _ in web.posts} == {U.OSV_QUERY}


def _pypi(web, version, yanked=False):
    web.table[f"https://pypi.org/pypi/litellm/{version}/json"] = {"info": {"yanked": yanked},
                                                                  "urls": [{"yanked": yanked}]}


def test_pypi_having_the_pin_and_not_the_target_is_a_finding():
    web = standard_web()
    _pypi(web, "1.88.1")
    v = vet_litellm({}, web)
    assert v.findings == ["gone from PyPI: PyPI has litellm 1.88.1 and not 1.88.6"]


def test_pypi_having_neither_is_not_a_finding():
    v = vet_litellm({})
    assert v.verdict == "clean"
    assert "pypi litellm: 1.88.1 missing, 1.88.6 missing" in v.lines


def test_a_yanked_target_is_a_finding():
    web = standard_web()
    _pypi(web, "1.88.1")
    _pypi(web, "1.88.6", yanked=True)
    assert vet_litellm({}, web).findings == ["gone from PyPI: litellm 1.88.6 is yanked"]


def _searxng(advisories):
    web = standard_web()
    web.table["https://api.github.com/repos/searxng/searxng/security-advisories"] = advisories
    return U.vet(web, rules(["searxng"]).component("searxng"), "2026.11.9-57ff753ad", "2026.11.17-b99cf7496")


def _ghsa(gid, days_ago, **kw):
    return {"ghsa_id": gid, "cve_id": None, "summary": "XSS in a result template", "state": "published",
            "published_at": iso(days_ago), "withdrawn_at": None, **kw}


def test_a_repository_advisory_newer_than_the_pin_is_a_finding():
    v = _searxng([_ghsa("GHSA-newr-0000-0000", 10)])      # the pin's tag: 22 days old
    (f,) = v.findings
    assert f.startswith("repository advisory: GHSA-newr-0000-0000: XSS") and "after 2026.11.9-57ff753ad" in f


def test_a_repository_advisory_older_than_the_pin_or_withdrawn_is_not():
    v = _searxng([_ghsa("GHSA-oldr-0000-0000", 40), _ghsa("GHSA-wdrn-0000-0000", 5, withdrawn_at=iso(1))])
    assert v.verdict == "clean"


@pytest.mark.parametrize("answer", [
    urllib.error.URLError("no route"),
    {"vulns": "not a list"},
    {"vulns": [{"id": 7}]},
    {"vulns": [{"id": "GHSA-x", "aliases": "GHSA-y"}]},
    ["a list, not an object"],
    (b"<html>maintenance</html>", {}),
], ids=["failed", "vulns-not-list", "id-not-str", "aliases-not-list", "not-object", "not-json"])
def test_a_failed_or_malformed_answer_is_not_vetted_never_a_pass(answer):
    web = standard_web()
    web.osv = lambda q: answer
    v = U.vet(web, rules(["litellm"]).component("litellm"), "v1.88.1", "v1.88.6")
    assert v.verdict == "not_vetted" and v.unvetted[0].startswith("osv:PyPI:litellm: ")


def test_a_repository_whose_pin_date_is_unknown_is_not_vetted():
    web = standard_web()
    v = U.vet(web, rules(["searxng"]).component("searxng"), "2026.10.1-0000000aa", "2026.11.17-b99cf7496")
    assert v.verdict == "not_vetted" and "release date is unknown" in v.unvetted[0]


def test_a_component_with_no_source_is_not_vetted():
    comp = dict(rules(["litellm"]).component("litellm"))
    comp.pop("advisories")
    v = U.vet(standard_web(), comp, "v1.88.1", "v1.88.6")
    assert v.verdict == "not_vetted" and v.unvetted == ["no advisory source in scripts/upgrade_rules.toml"]


# ── the run: held ───────────────────────────────────────────────────────

def test_a_held_component_is_not_applied_and_is_held_for_the_month_with_one_notice(house, capsys):
    ops, sd = house
    ops.web.osv = osv({("litellm", "1.88.6"): [MAL]})
    before = commits(ops.repo)
    assert U.minor_run(ops, rules(["litellm"]), sd) == 0
    out = capsys.readouterr().out
    assert commits(ops.repo) == before and not [c for c in ops.calls if c[0] == "deploy_tag" and c[1] == "deploy"]
    assert "vet litellm v1.88.1 -> v1.88.6: HELD: malicious: MAL-2026-2144 (PYSEC-2026-2)" in out
    assert "HELD" in out.split("plan:")[1]
    m = status(sd)["months"]["2026-12"]
    assert m["held_back"]["litellm"].startswith("vetting: v1.88.6: malicious: MAL-2026-2144")
    assert m["done"] is True                         # every planned component applied, rolled back or held
    (_, title, body), = ops.notices
    assert title.startswith("Kronk upgrade: held back litellm v1.88.6: malicious: MAL-2026-2144")
    assert "Held back litellm v1.88.1 -> v1.88.6 this month: malicious: MAL-2026-2144" in body
    att = {a["id"]: a["text"] for a in status(sd)["attention"]}
    assert "MAL-2026-2144" in att["vetting:litellm"]


def test_a_held_component_is_not_vetted_again_and_not_named_again_the_next_night(house, capsys):
    ops, sd = house
    ops.web.osv = osv({("litellm", "1.88.6"): [MAL]})
    U.minor_run(ops, rules(["litellm"]), sd)
    assert len(ops.notices) == 1
    ops.clock = NOW + dt.timedelta(days=1)
    ops.web = standard_web()
    capsys.readouterr()
    assert U.minor_run(ops, rules(["litellm"]), sd, ignore_month=True) == 0
    out = capsys.readouterr().out
    assert ops.web.posts == []
    assert "held back this month: vetting: v1.88.6: malicious" in out
    assert len(ops.notices) == 1


def test_the_held_line_rides_in_the_runs_own_notice_when_there_is_one(house):
    ops, sd = house
    ops.web.osv = osv({("litellm", "1.88.6"): [MAL]})
    assert U.minor_run(ops, rules(["tempo", "litellm"]), sd) == 0
    assert "upgrade: tempo 3.1.1 -> 3.1.2" in commits(ops.repo)
    assert not any("litellm" in c for c in commits(ops.repo))
    (_, title, body), = ops.notices                  # one notice, not two
    assert title == "Kronk upgrade: 1 upgraded, 1 held back"
    assert "tempo 3.1.1 -> 3.1.2" in body
    assert "Held back litellm v1.88.1 -> v1.88.6 this month: malicious: MAL-2026-2144" in body
    assert status(sd)["months"]["2026-12"]["done"] is True


def test_a_clean_vet_applies_and_logs_the_carried_ids(house, capsys):
    ops, sd = house
    ops.web.osv = osv({("litellm", "1.88.1"): [CARRIED, {"id": "GHSA-old2"}], ("litellm", "1.88.6"): [CARRIED]})
    U.minor_run(ops, rules(["litellm"]), sd)
    out = capsys.readouterr().out
    assert "upgrade: litellm v1.88.1 -> v1.88.6" in commits(ops.repo)
    assert "vet litellm v1.88.1 -> v1.88.6: clean: clean, 1 carried (GHSA-g5ff-637f-6q2m)" in out
    plan_line = next(ln for ln in out.split("plan:")[1].splitlines() if " litellm " in ln)
    assert "UPGRADE" in plan_line and "vetted: 1 carried (GHSA-g5ff-637f-6q2m)" in plan_line
    assert "held_back" not in status(sd)["months"]["2026-12"]


# ── the run: not vetted ─────────────────────────────────────────────────

@pytest.mark.parametrize("answer", [urllib.error.URLError("no route"), {"vulns": {"x": 1}}], ids=["failed", "malformed"])
def test_a_component_not_vetted_is_not_applied_not_held_and_keeps_the_month_open(house, capsys, answer):
    ops, sd = house
    ops.web.osv = lambda q: answer
    before = commits(ops.repo)
    assert U.minor_run(ops, rules(["litellm"]), sd) == 0
    out = capsys.readouterr().out
    assert commits(ops.repo) == before
    assert "vet litellm v1.88.1 -> v1.88.6: NOT VETTED: osv:PyPI:litellm:" in out
    assert "UNVETTED" in out.split("plan:")[1]
    s = status(sd)
    m = s["months"]["2026-12"]
    assert "held_back" not in m and m["done"] is False
    assert m["nights"] == [{"date": "2026-12-01", "why": "not vetted: litellm v1.88.6"}]
    assert s["last_run"]["result"] == "not_vetted"
    assert ops.notices == []


def test_not_vetted_is_tried_again_the_next_night_and_applied_when_the_lookup_answers(house):
    ops, sd = house
    ops.web.osv = lambda q: urllib.error.URLError("no route")
    U.minor_run(ops, rules(["litellm"]), sd)
    assert not any("litellm" in c for c in commits(ops.repo))
    ops.clock = NOW + dt.timedelta(days=1)
    ops.web = standard_web()
    U.minor_run(ops, rules(["litellm"]), sd)
    assert "upgrade: litellm v1.88.1 -> v1.88.6" in commits(ops.repo)
    assert status(sd)["months"]["2026-12"]["done"] is True


def test_not_vetted_beside_an_applied_component_keeps_the_month_open(house):
    ops, sd = house
    ops.web.osv = lambda q: {"vulns": "?"} if q["package"]["name"] == "litellm" else {}
    U.minor_run(ops, rules(["tempo", "litellm"]), sd)
    assert "upgrade: tempo 3.1.1 -> 3.1.2" in commits(ops.repo)
    assert not any("litellm" in c for c in commits(ops.repo))
    m = status(sd)["months"]["2026-12"]
    assert m["done"] is False and "held_back" not in m
    (_, _, body), = ops.notices
    assert "Not vetted (tried again the next night): litellm v1.88.6" in body


def test_a_component_with_no_source_is_not_vetted_and_not_applied(house, capsys):
    ops, sd = house
    r = rules(["litellm"])
    r.component("litellm").pop("advisories")
    before = commits(ops.repo)
    U.minor_run(ops, r, sd)
    assert commits(ops.repo) == before
    assert "NOT VETTED: no advisory source in scripts/upgrade_rules.toml" in capsys.readouterr().out
    assert status(sd)["months"]["2026-12"]["done"] is False


def test_the_last_attempt_with_nothing_vetted_ends_the_month_and_says_so(house):
    ops, sd = house
    ops.web.osv = lambda q: urllib.error.URLError("no route")
    r = rules(["litellm"], max_attempts=1)
    U.minor_run(ops, r, sd)
    (_, title, body), = ops.notices
    assert title == "Kronk upgrade: this month's patch run ended with litellm v1.88.6 not vetted"
    assert "12-01 not vetted: litellm v1.88.6" in body


# ── dry run ─────────────────────────────────────────────────────────────

def test_the_dry_run_shows_the_vet_and_writes_nothing(house, capsys):
    ops, sd = house
    ops.web.osv = osv({("litellm", "1.88.6"): [MAL]})
    head = git(ops.repo, "rev-parse", "HEAD")
    assert U.minor_run(ops, rules(["tempo", "litellm"]), sd, dry_run=True) == 0
    out = capsys.readouterr().out
    assert "vet tempo 3.1.1 -> 3.1.2: clean: clean, 0 carried" in out
    assert "vet litellm v1.88.1 -> v1.88.6: HELD: malicious: MAL-2026-2144" in out
    assert "would hold back for the month (a vet finding; named to Drew once): litellm v1.88.6" in out
    assert "lookups: " in out and "api.osv.dev" in out.split("lookups: ")[1].splitlines()[0]
    assert not sd.exists() and ops.notices == [] and git(ops.repo, "rev-parse", "HEAD") == head


# ── vet by hand ─────────────────────────────────────────────────────────

def test_vet_by_hand_exits_0_1_and_2_and_changes_nothing(house, tmp_path, monkeypatch):
    ops, sd = house
    monkeypatch.setenv("KRONK_UPGRADE_STATE", str(sd))
    printed = []
    ops.web.osv = osv({("litellm", "1.88.1"): [CARRIED], ("litellm", "1.88.6"): [CARRIED]})
    assert U.vet_cli(ops, U.load_rules(env={}), "litellm", "v1.88.6", out=printed.append) == 0
    assert "  carried: GHSA-g5ff-637f-6q2m" in printed and printed[-2].startswith("verdict: CLEAN")
    printed.clear()
    ops.web = standard_web()
    ops.web.osv = osv({("litellm", "1.82.7"): [MAL]})
    assert U.vet_cli(ops, U.load_rules(env={}), "litellm", "v1.82.7", "v1.82.6", out=printed.append) == 1
    assert printed[0].startswith("vet litellm v1.82.6 -> v1.82.7")
    assert any(ln.startswith("  FINDING malicious: MAL-2026-2144") for ln in printed)
    ops.web = standard_web()
    ops.web.osv = lambda q: urllib.error.URLError("no route")
    assert U.main(["vet", "litellm", "v1.88.6"], ops=ops) == 2
    assert U.main(["vet", "nginx", "1.29.3-alpine", "--from", "1.29.2-alpine"], ops=ops) == 2    # no source
    assert U.main(["vet", "no-such-thing", "1"], ops=ops) == 2
    assert not sd.exists() and ops.notices == []
    assert git(ops.repo, "status", "--porcelain") == ""


# ── rules and the one POST ──────────────────────────────────────────────

@pytest.mark.parametrize("bad", ['["nvd:litellm"]', '["osv:PyPI"]', '["github-repo:searxng"]', '"osv:PyPI:litellm"',
                                 '["osv::litellm"]', '[" osv:PyPI:litellm"]'])
def test_load_rules_refuses_a_source_of_another_kind_or_form(tmp_path, bad):
    text = U.RULES_FILE.read_text().replace('advisories = ["osv:PyPI:litellm"]', f"advisories = {bad}")
    assert f"advisories = {bad}" in text
    (tmp_path / "r.toml").write_text(text)
    with pytest.raises(U.RulesError, match="component litellm"):
        U.load_rules(tmp_path / "r.toml", env={})


def test_every_component_the_run_may_apply_has_a_source():
    for c in U.load_rules(env={}).components:
        if c["minor"] == "auto" and c["name"] not in ("nginx", "python-base-orchestrator", "python-base-tool_service",
                                                       "python-base-voice_tracer"):
            assert c.get("advisories"), c["name"]


@pytest.mark.parametrize("url", ["https://api.osv.dev/v1/querybatch", "https://api.osv.dev/v1/query?x=1",
                                 "http://api.osv.dev/v1/query", "https://api.github.com/repos/a/b",
                                 "https://pypi.org/pypi/x/json", "https://example.com/v1/query"])
def test_the_web_refuses_a_post_to_any_url_but_osvs_query(url):
    w = FakeWeb()
    with pytest.raises(U.LookupFailed, match="refused"):
        w.post_json(url, {"version": "1"})
    assert w.seen == [] and w.requests == 0


def test_the_osv_post_sends_a_generic_client_name_and_is_cached():
    w = FakeWeb()
    assert w.post_json(U.OSV_QUERY, {"version": "1"}) == {}
    (url, hdrs), = w.seen
    assert url == U.OSV_QUERY and hdrs == {"User-agent": "upgrade-check/1.0", "Content-type": "application/json"}
    assert w.hosts == {"api.osv.dev"}
    w.post_json(U.OSV_QUERY, {"version": "1"})
    assert w.requests == 1
    w.post_json(U.OSV_QUERY, {"version": "2"})
    assert w.requests == 2
