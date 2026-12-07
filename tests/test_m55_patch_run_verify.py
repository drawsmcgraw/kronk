"""Work item M55: the monthly patch run re-asks a replay sentence that fails
once before it rolls back, judges telemetry components on image, health and
stack checks alone, and quotes the failing test when the suite fails
(docs/sprint/M55-criteria.md; the evidence is the 2026-12-07 run logs).

No sockets, no docker, no notifier; git is real in a temporary repository."""
import json
import tomllib
from pathlib import Path

import pytest

from tests.m18_helpers import NOW, FakeOps, U, base_files, make_repo, rules, standard_web

pytestmark = pytest.mark.usefixtures("no_network")

STAMP = NOW.strftime("%Y%m%dT%H%M%SZ")


@pytest.fixture(autouse=True)
def _no_state_env(monkeypatch):
    monkeypatch.delenv("KRONK_UPGRADE_STATE", raising=False)


@pytest.fixture
def house(tmp_path):
    ops = FakeOps(make_repo(tmp_path, base_files()), standard_web())
    return ops, tmp_path / "state"


def _status(sd):
    return json.loads((sd / "status.json").read_text())


def _log(sd):
    return (sd / "runs" / f"{STAMP}-minor.log").read_text()


def _replays(ops):
    return [c for c in ops.calls if c[0] == "replay"]


def _outcome(sd, name):
    return next(o for o in _status(sd)["last_run"]["outcomes"] if o["name"] == name)


# ── criterion 1: a regressed row is asked again once before a rollback ───

def _flaky(ops, row, reask_status="pass", reask=None):
    """The replay after tempo's change fails `row` once; the re-ask gives
    it `reask_status`, or `reask(out)` decides the whole re-ask."""
    orig = ops.replay

    def replay(label, out, check_only=False, ids=None):
        if label == "upgrade-tempo-reask" and reask is not None:
            ops.calls.append(("replay", label, check_only, tuple(ids or ())))
            return reask(out)
        r = orig(label, out, check_only, ids)
        if label in ("upgrade-tempo", "upgrade-tempo-reask"):
            doc = json.loads(Path(out).read_text())
            want = "fail" if label == "upgrade-tempo" else reask_status
            for x in doc["rows"]:
                if x["id"] == row:
                    x["status"] = want
            Path(out).write_text(json.dumps(doc))
            return U.Result(1 if want == "fail" else 0)
        return r
    ops.replay = replay


def test_a_row_that_fails_once_and_passes_when_asked_again_keeps_the_component(house):
    ops, sd = house
    _flaky(ops, "row-b", "pass")
    assert U.minor_run(ops, rules(["tempo"]), sd) == 0
    assert ops.containers["kronk-telemetry-tempo-1"] == "grafana/tempo:3.1.2"
    assert _outcome(sd, "tempo")["result"] == "kept"
    assert "replay row row-b: failed once, passed when asked again" in _log(sd)
    (_, _, body), = ops.notices
    assert "row-b" in body and "failed once, passed when asked again" in body
    # Only the regressed row was asked again, once, under its own label and file.
    assert [c for c in _replays(ops) if c[1].endswith("-reask")] == [
        ("replay", "upgrade-tempo-reask", False, ("row-b",))]
    assert (sd / "runs" / f"{STAMP}-replay-tempo-reask.json").exists()


def test_a_row_that_fails_again_rolls_back_and_says_it_failed_twice(house):
    ops, sd = house
    _flaky(ops, "row-b", "fail")
    assert U.minor_run(ops, rules(["tempo"]), sd) == 1
    assert ops.containers["kronk-telemetry-tempo-1"] == "grafana/tempo:3.1.1"
    o = _outcome(sd, "tempo")
    assert o["result"] == "rolled_back"
    assert "failed twice" in o["detail"] and "row-b" in o["detail"]
    assert "failed twice" in ops.notices[0][2]
    assert len([c for c in _replays(ops) if c[1].endswith("-reask")]) == 1


@pytest.mark.parametrize("status", ["error", "skip", "xfail", None])
def test_a_reasked_row_with_any_status_but_pass_or_xpass_failed_again(house, status):
    ops, sd = house
    _flaky(ops, "row-b", status)
    assert U.minor_run(ops, rules(["tempo"]), sd) == 1
    assert "failed twice" in _outcome(sd, "tempo")["detail"]


def test_an_xpass_on_the_reask_counts_as_passing(house):
    ops, sd = house
    _flaky(ops, "row-b", "xpass")
    assert U.minor_run(ops, rules(["tempo"]), sd) == 0


def test_only_the_regressed_rows_are_asked_again(house):
    """Two rows regress, one passes throughout: the re-ask sees the two."""
    ops, sd = house
    ops.replay_regress = {"3.1.2": ["row-a", "row-c"]}
    assert U.minor_run(ops, rules(["tempo"]), sd) == 1
    reasks = [c for c in _replays(ops) if c[1].endswith("-reask")]
    assert reasks == [("replay", "upgrade-tempo-reask", False, ("row-a", "row-c"))]
    assert "2 row(s) passed before and failed twice" in _outcome(sd, "tempo")["detail"]


def test_a_flapper_is_not_asked_again(house):
    ops, sd = house
    ops.replay_regress = {"3.1.2": ["flap"]}       # the fake's flapping row fails
    assert U.minor_run(ops, rules(["tempo"]), sd) == 0
    assert not [c for c in _replays(ops) if c[1].endswith("-reask")]


def _write(out, doc):
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    Path(out).write_text(json.dumps(doc) if not isinstance(doc, str) else doc)


@pytest.mark.parametrize("reask, cause", [
    (lambda out: (_write(out, {"meta": {"stopped": "media_player state changed after row-b"}, "rows": []}),
                  U.Result(3, "", "voice_replay: STOPPED"))[1],
     "exit 3: stopped by the player or dry-run check: media_player state changed after row-b"),
    (lambda out: U.Result(2, "", "MUSIC_DRY_RUN is not 1 on the dev pair"),
     "exit 2: a safety precondition refused it"),
    (lambda out: (_write(out, {"rows": [{"id": "row-b", "status": "pass",
                                         "player_change": [{"entity_id": "media_player.kitchen"}]}]}),
                  U.Result(0))[1],
     "row row-b changed a player after it executed"),
    (lambda out: (_write(out, "{not json"), U.Result(0))[1],
     "wrote no readable result"),
    (lambda out: U.Result(124, "", "timed out after 3600s"),
     "wrote no readable result"),
    (lambda out: (_write(out, {"rows": []}), U.Result(0))[1],
     "wrote 0 of 1 row(s)"),
])
def test_a_reask_that_cannot_complete_rolls_back_with_its_cause(house, reask, cause):
    ops, sd = house
    _flaky(ops, "row-b", reask=reask)
    assert U.minor_run(ops, rules(["tempo"]), sd) == 1
    o = _outcome(sd, "tempo")
    assert o["result"] == "rolled_back"
    assert "the re-ask did not complete" in o["detail"] and cause in o["detail"]
    assert "row-b" in o["detail"]


def test_the_reasks_own_runs_are_the_runs_not_the_households(house):
    """The re-ask's pipeline runs are held by voice_tracer like any replay's;
    the next component's house check sets them aside."""
    ops, sd = house
    _flaky(ops, "row-b", "pass")
    assert U.minor_run(ops, rules(["tempo", "grafana"]), sd) == 0
    assert _outcome(sd, "grafana")["result"] == "kept"


# ── criterion 2: telemetry is judged on its health alone ─────────────────

def test_the_rules_file_marks_tempo_and_grafana_stack_and_nothing_else():
    data = tomllib.loads(U.RULES_FILE.read_text())
    marked = {c["name"]: c["verify"] for c in data["component"] if "verify" in c}
    assert marked == {"tempo": "stack", "grafana": "stack"}
    r = U.load_rules(env={})
    assert {c["name"] for c in r.components if U.verify_mode(c) == "stack"} == {"tempo", "grafana"}


def test_an_unknown_verify_value_is_refused_with_the_component_named(tmp_path):
    text = U.RULES_FILE.read_text()
    bad = tmp_path / "rules.toml"
    bad.write_text(text.replace('verify = "stack"', 'verify = "quick"', 1))
    with pytest.raises(U.RulesError, match=r"component tempo: verify = 'quick', not one of \('full', 'stack'\)"):
        U.load_rules(bad, env={})


def test_a_stack_component_runs_no_suite_and_no_replay_and_failing_ones_do_not_roll_it_back(house):
    ops, sd = house
    ops.tests_fail = True                               # a suite that would fail
    ops.replay_regress = {"3.1.2": ["row-a"]}           # a replay that would regress
    assert U.minor_run(ops, rules(["tempo"], verify_as_filed=True), sd) == 0
    assert ops.containers["kronk-telemetry-tempo-1"] == "grafana/tempo:3.1.2"
    assert _outcome(sd, "tempo")["result"] == "kept"
    assert ("run_tests",) not in ops.calls and not _replays(ops)       # no baseline either
    log = _log(sd)
    assert "baseline: none" in log and "verify = stack" in log


def test_a_stack_component_with_a_failing_health_check_still_rolls_back(house):
    ops, sd = house
    ops.bad_versions = {"3.1.2"}
    assert U.minor_run(ops, rules(["tempo"], verify_as_filed=True), sd) == 1
    assert ops.containers["kronk-telemetry-tempo-1"] == "grafana/tempo:3.1.1"
    assert "http://localhost:3200/ready: HTTP 500" in _outcome(sd, "tempo")["detail"]


def test_one_full_component_among_stack_ones_takes_the_baseline_and_the_stack_ones_still_skip(house):
    ops, sd = house
    r = rules(["tempo", "grafana"], verify_as_filed=True)
    r.component("grafana").pop("verify")                # grafana under the full verify
    orig = ops.replay

    def replay(label, out, check_only=False, ids=None):
        if label.startswith("upgrade-tempo"):           # would fail tempo if tempo were replayed
            return U.Result(2, "", "refused")
        return orig(label, out, check_only, ids)
    ops.replay = replay
    assert U.minor_run(ops, r, sd) == 0
    labels = [c[1] for c in _replays(ops)]
    assert labels == ["upgrade-baseline", "upgrade-grafana"]
    assert ops.calls.count(("run_tests",)) == 2         # the baseline's and grafana's
    assert {o["name"]: o["result"] for o in _status(sd)["last_run"]["outcomes"]} == {"tempo": "kept",
                                                                                     "grafana": "kept"}


def test_the_rollbacks_own_check_is_unchanged_for_a_stack_component(house):
    """A stack component that fails health is rolled back and the rollback
    is verified by image and health, as before."""
    ops, sd = house
    ops.bad_versions = {"3.1.2"}
    U.minor_run(ops, rules(["tempo"], verify_as_filed=True), sd)
    assert "rolled back and verified: tempo 3.1.1" in _log(sd)


# ── criterion 3: a failed suite names the test ───────────────────────────

# The 2026-12-07 14:12:55Z failure: pytest-asyncio's deprecation warning on
# stderr, which the old reason (the last 300 characters of stdout+stderr)
# quoted instead of the failing test.
WARNING = (
    "/home/drew/git-repos/drawsmcgraw/kronk/tests/.venv/lib/python3.13/site-packages/pytest_asyncio/plugin.py:217: "
    "PytestDeprecationWarning: The configuration option \"asyncio_default_fixture_loop_scope\" is unset.\n"
    "The event loop scope for asynchronous fixtures will default to the fixture caching scope. Future versions of "
    "pytest-asyncio will default the loop scope for asynchronous fixtures to function scope. Set the default fixture "
    "loop scope explicitly in order to avoid unexpected behavior in the future. Valid fixture loop scopes are: "
    "\"function\", \"class\", \"module\", \"package\", \"session\"\n"
    "\n"
    "  warnings.warn(PytestDeprecationWarning(_DEFAULT_FIXTURE_LOOP_SCOPE_UNSET))\n")
FAILED = "FAILED tests/test_litellm_route.py::test_streams_a_reply - AssertionError: assert 502 == 200"
SUMMARY = "1 failed, 4988 passed, 22 skipped, 3 warnings in 231.40s (0:03:51)"
PYTEST_OUT = (
    "........................................................................ [ 98%]\n"
    "..........F...........                                                    [100%]\n"
    "=================================== FAILURES ===================================\n"
    "____________________________ test_streams_a_reply _____________________________\n"
    "    def test_streams_a_reply():\n"
    ">       assert r.status_code == 200\n"
    "E       assert 502 == 200\n"
    "=========================== short test summary info ============================\n"
    f"{FAILED}\n"
    f"{SUMMARY}\n")


def _suite(ops, out, err, rc=1, when=None):
    """run_tests() returns `out`/`err` (while a version in `when` runs, or always)."""
    def run_tests():
        ops.calls.append(("run_tests",))
        running = {v.rsplit(":", 1)[-1] for v in ops.containers.values()}
        if when is None or running & when:
            return U.Result(rc, out, err)
        return U.Result(0, "4989 passed in 230.00s\n")
    ops.run_tests = run_tests


def _no_warning(text):
    assert "warnings.warn" not in text and "PytestDeprecationWarning" not in text
    assert "fixture loop scope" not in text


def test_a_failed_suite_in_verify_quotes_the_failed_line_and_the_summary_and_keeps_the_output(house):
    ops, sd = house
    _suite(ops, PYTEST_OUT, WARNING, when={"3.1.2"})
    assert U.minor_run(ops, rules(["tempo"]), sd) == 1
    detail = _outcome(sd, "tempo")["detail"]
    assert FAILED in detail and SUMMARY in detail
    _no_warning(detail)
    _no_warning(ops.notices[0][2])
    kept = sd / "runs" / f"{STAMP}-suite-tempo.txt"
    assert PYTEST_OUT in kept.read_text() and WARNING in kept.read_text()
    assert f"suite: {FAILED}" in _log(sd)
    assert f"suite exit 1; output in {kept}" in _log(sd)


def test_a_failed_baseline_suite_declines_quoting_the_failed_line_and_the_summary(house):
    ops, sd = house
    _suite(ops, PYTEST_OUT, WARNING)
    assert U.minor_run(ops, rules(["tempo"]), sd) == 0
    summary = _status(sd)["last_run"]["summary"]
    assert summary.startswith("offline corpus fails before any change: ")
    assert FAILED in summary and SUMMARY in summary
    _no_warning(summary)
    kept = sd / "runs" / f"{STAMP}-suite-baseline.txt"
    assert PYTEST_OUT in kept.read_text()


def test_the_1412_failure_fed_through_yields_a_reason_without_the_warning(house):
    """Its stdout was dropped and is unknown: with stdout empty, and with
    pytest's usual shape, the reason carries no warning text."""
    ops, sd = house
    _suite(ops, "", WARNING, when={"3.1.2"})
    assert U.minor_run(ops, rules(["tempo"]), sd) == 1
    detail = _outcome(sd, "tempo")["detail"]
    _no_warning(detail)
    assert "no pytest summary in its output; stdout was empty" in detail
    assert f"{STAMP}-suite-tempo.txt" in detail


def test_a_crash_before_pytest_quotes_the_end_of_stdout_and_names_the_file(house):
    ops, sd = house
    crash = ("ImportError while loading conftest '/repo/tests/conftest.py'.\n"
             "tests/conftest.py:12: in <module>\n"
             "    import fastembed\n"
             "E   ModuleNotFoundError: No module named 'fastembed'\n")
    _suite(ops, crash, WARNING, rc=4, when={"3.1.2"})
    assert U.minor_run(ops, rules(["tempo"]), sd) == 1
    detail = _outcome(sd, "tempo")["detail"]
    assert "ModuleNotFoundError: No module named 'fastembed'" in detail
    assert "exit 4, no pytest summary in its output" in detail and f"{STAMP}-suite-tempo.txt" in detail
    _no_warning(detail)


def test_the_reason_keeps_the_failed_line_the_summary_and_the_file_inside_the_notices_cut(tmp_path):
    """As the patch run runs it: the state under the repo's data/upgrades,
    a long FAILED line, and the rollback's 300-character cut."""
    ctx = _ctx_for_unit(tmp_path)
    ctx.sd = tmp_path / "data" / "upgrades"
    long = "FAILED tests/test_orchestrator_streaming_shim.py::test_voice_shim_streams_the_reply_in_order - " + "x" * 200
    why = U.suite_failed(ctx, U.Result(1, f"{long}\n{SUMMARY}\n", WARNING), "litellm")
    reason = f"offline corpus failed: {why}"[:300]                 # rollback()'s cut
    assert long[:100] in reason and SUMMARY in reason
    assert reason.endswith(f"output in data/upgrades/runs/{STAMP}-suite-litellm.txt")


def test_a_suite_timeout_says_so(tmp_path):
    ctx = _ctx_for_unit(tmp_path)
    why = U.suite_failed(ctx, U.Result(124, "", "timed out after 3600s: scripts/run_tests.sh"), "baseline")
    assert why.startswith("exit 124 (timed out), no pytest summary in its output; stdout was empty; read ")


def test_more_than_eight_failed_lines_quote_eight_and_log_every_one(tmp_path):
    ctx = _ctx_for_unit(tmp_path)
    out = "".join(f"FAILED tests/test_x.py::test_{i} - assert 0\n" for i in range(11)) + "11 failed, 1 passed in 2.00s\n"
    why = U.suite_failed(ctx, U.Result(1, out, WARNING), "grafana")
    assert why.count("FAILED ") == 8 and "and 3 more" in why and "11 failed, 1 passed in 2.00s" in why
    assert sum("suite: FAILED tests/test_x.py" in ln for ln in ctx.log.lines) == 11


@pytest.mark.parametrize("out, failed, summary", [
    (PYTEST_OUT, [FAILED], SUMMARY),
    ("ERROR tests/test_y.py - ImportError: boom\n!!! Interrupted: 1 error during collection !!!\n"
     "=============================== 1 error in 0.52s ===============================\n",
     ["ERROR tests/test_y.py - ImportError: boom"], "1 error in 0.52s"),
    ("no tests ran in 0.01s\n", [], "no tests ran in 0.01s"),
    ("collecting ...\n", [], ""),
])
def test_suite_quote_reads_pytests_short_summary_and_final_line(out, failed, summary):
    assert U.suite_quote(out) == (failed, summary)


def _ctx_for_unit(tmp_path):
    ops = FakeOps.__new__(FakeOps)          # only its repo is read
    ops.repo = tmp_path
    return U.Ctx(ops, rules([]), U.RunLog(None), tmp_path / "state", STAMP, NOW)


# ── dry run: how each component would be verified, and the baseline ──────

def test_the_dry_run_says_each_components_verify_and_that_no_baseline_would_be_taken(house, capsys):
    ops, sd = house
    assert U.minor_run(ops, rules(["tempo", "grafana"], verify_as_filed=True), sd, dry_run=True) == 0
    out = capsys.readouterr().out
    assert out.count("verify stack: image, health, stack checks") == 2
    assert "baseline: none would be taken (every component to apply is verify = stack)" in out
    assert not (sd / "status.json").exists() and not (sd / "runs").exists()


def test_the_dry_run_says_a_baseline_would_be_taken_for_a_full_component(house, capsys):
    ops, sd = house
    r = rules(["tempo", "grafana"], verify_as_filed=True)
    r.component("grafana").pop("verify")
    U.minor_run(ops, r, sd, dry_run=True)
    out = capsys.readouterr().out
    assert "verify full: suite and replay" in out and "verify stack: image, health, stack checks" in out
    assert "baseline: would take one (offline corpus, live replay) before any change" in out
