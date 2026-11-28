"""scripts/coord_handoff.py, the coordinator's handoff between work items, and
work.py's switch for it (work item M41, docs/sprint/M41-criteria.md).

These pin: arm refuses, writing nothing and starting no unit, in each case
of plumbing 3, when an agent is working, and when it is not in a state to
arm (criterion 2); fire never types into a pane that is not idle or whose
input line holds text, waits, then gives up with a push (dry run), and a
stale or missing file does nothing (criterion 3); `work.py handoff on|off`,
`fired` and resume's line (criterion 5).

herdr, systemd-run and systemctl are fake scripts on PATH that keep their
state in a JSON file beside them. The push goes through the real
scripts/lib/notify.sh with KRONK_NOTIFY_DRY_RUN=1, or to a fake curl. No
socket is opened.
"""
import contextlib
import io
import json
import os
import stat
import sys
import time
from pathlib import Path

import pytest

from tests.test_m28_agent_tool import _load

pytestmark = pytest.mark.usefixtures("no_network")

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "scripts" / "coord_handoff.py"
BASE_PATH = "/usr/bin:/bin"
ME = "w1:p1"                 # the coordinator's pane in these tests
PROBE = "w7:p1"              # another pane, for fire run from elsewhere
E = "\x1b"
RULE = f"{E}[0m{E}[38;2;136;136;136m" + "─" * 60 + f"{E}[0m"
SCREENS = {
    "empty": f"● done\n\n{RULE}\n❯ \n{RULE}\n  ⏵⏵ bypass permissions on\n",
    "suggest": f"● done\n\n{RULE}\n❯ {E}[0m{E}[2m/clear{E}[0m\r\n{RULE}\n  ⏵⏵ bypass\n",
    "typed": f"● done\n\n{RULE}\n❯ half a sentence Drew is typing\n{RULE}\n  ⏵⏵ bypass\n",
    "multiline": f"● done\n\n{RULE}\n❯ first line\n  second line\n{RULE}\n  ⏵⏵ bypass\n",
    "dialog": "Do you want to proceed?\n❯ 1. Yes\n  2. No\n",
}

FAKE_HERDR = r'''#!{python}
import json, os, sys
D = os.path.dirname(os.path.abspath(__file__))
SP = os.path.join(D, "state.json")
st = json.load(open(SP))
args = sys.argv[1:]
st["calls"].append(args)
def save():
    json.dump(st, open(SP, "w"))
def ok(res):
    save(); print(json.dumps({{"id": "cli", "result": res}})); sys.exit(0)
def err(code):
    save(); print(json.dumps({{"error": {{"code": code, "message": "x"}}, "id": "cli"}}), file=sys.stderr); sys.exit(1)
key = " ".join(args[:2])
def pane(p):
    return st["panes"].get(p)
def agent_of(p, pn):
    status = pn["status"]
    if pn.get("status_seq"):
        status = pn["status"] = pn["status_seq"].pop(0)
    a = {{"agent": pn.get("kind", "claude"), "agent_status": status, "pane_id": p,
          "workspace_id": p.split(":")[0]}}
    if pn.get("session"):
        a["agent_session"] = {{"agent": "claude", "kind": "id", "source": "herdr:claude", "value": pn["session"]}}
    if pn.get("name"):
        a["name"] = pn["name"]
    return a
if key == "agent list":
    ok({{"agents": [agent_of(p, pn) for p, pn in st["panes"].items() if pn.get("kind") != "none"]}})
if key == "agent get":
    t = args[2]
    p = next((k for k, v in st["panes"].items() if k == t or v.get("name") == t), None)
    pn = pane(p) if p else None
    if pn is None or pn.get("kind") == "none":
        err("agent_not_found")
    if pn.get("drop_file_on_get"):
        try:
            os.unlink(pn["drop_file_on_get"])
        except FileNotFoundError:
            pass
    ok({{"agent": agent_of(p, pn), "type": "agent"}})
if key == "pane read":
    pn = pane(args[2])
    if pn is None:
        err("pane_not_found")
    scr = pn["screen"]
    if pn.get("screen_seq"):
        scr = pn["screen"] = pn["screen_seq"].pop(0)
    save()
    sys.stdout.write(st["screens"][scr])
    sys.exit(0)
if key == "agent prompt":
    pn = pane(args[2])
    if pn is None:
        err("agent_not_found")
    text = args[3]
    st["prompts"].append([args[2], text])
    if text == "/clear":
        if pn.get("clear_works", True):
            pn["session"] = pn["session"] + "-new"
            pn["status"] = "idle"
            pn["screen"] = "empty"
    else:
        pn["status"] = pn.get("after_prompt", "working")
        if pn.get("quick_turn"):                    # herdr saw working; the turn is over by the next get
            a = agent_of(args[2], pn)
            pn["status"] = "idle"
            ok({{"agent": a}})
    ok({{"agent": agent_of(args[2], pn)}})
err("unknown_command")
'''

FAKE_SYSTEMD_RUN = r'''#!{python}
import json, os, sys
D = os.path.dirname(os.path.abspath(__file__))
SP = os.path.join(D, "state.json")
st = json.load(open(SP))
st["systemd_run"].append(sys.argv[1:])
json.dump(st, open(SP, "w"))
if st.get("systemd_run_fails"):
    print("Failed to start transient timer unit: Unit kronk-coord-handoff.timer was already loaded", file=sys.stderr)
    sys.exit(1)
print("Running timer as unit: kronk-coord-handoff.timer", file=sys.stderr)
'''

FAKE_SYSTEMCTL = r'''#!{python}
import json, os, sys
D = os.path.dirname(os.path.abspath(__file__))
SP = os.path.join(D, "state.json")
st = json.load(open(SP))
args = sys.argv[1:]
st["systemctl"].append(args)
json.dump(st, open(SP, "w"))
if "list-units" in args:
    for u in st["units"]:
        if any(a.startswith(u) for a in args):
            print(u + ".timer loaded active waiting x")
sys.exit(0)
'''

FAKE_CURL = r'''#!{python}
import json, os, sys
D = os.path.dirname(os.path.abspath(__file__))
SP = os.path.join(D, "state.json")
st = json.load(open(SP))
st["curl"].append(sys.argv[1:])
json.dump(st, open(SP, "w"))
'''


class Fake:
    def __init__(self, bindir: Path):
        self.path = bindir / "state.json"

    def load(self):
        return json.loads(self.path.read_text())

    def save(self, st):
        self.path.write_text(json.dumps(st))

    def pane(self, p, **kw):
        st = self.load()
        st["panes"].setdefault(p, {"kind": "claude", "status": "idle", "session": "sess-" + p, "screen": "empty"})
        st["panes"][p].update(kw)
        self.save(st)

    def set(self, **kw):
        st = self.load()
        st.update(kw)
        self.save(st)

    def __getitem__(self, k):
        return self.load()[k]


@pytest.fixture
def fake(tmp_path, monkeypatch):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    for name, src in (("herdr", FAKE_HERDR), ("systemd-run", FAKE_SYSTEMD_RUN), ("systemctl", FAKE_SYSTEMCTL),
                      ("curl", FAKE_CURL)):
        (bindir / name).write_text(src.format(python=sys.executable))
        (bindir / name).chmod(0o755)
    f = Fake(bindir)
    f.save({"calls": [], "panes": {}, "screens": SCREENS, "prompts": [], "systemd_run": [], "systemctl": [],
            "units": [], "curl": []})
    f.pane(ME)
    monkeypatch.setenv("PATH", f"{bindir}:{BASE_PATH}")
    monkeypatch.setenv("HERDR_ENV", "1")
    monkeypatch.setenv("HERDR_PANE_ID", ME)
    monkeypatch.setenv("HERDR_SOCKET_PATH", str(tmp_path / "herdr.sock"))
    monkeypatch.setenv("KRONK_AGENT_STATE", str(tmp_path / "agents"))
    monkeypatch.setenv("KRONK_WORK_DB", str(tmp_path / "work" / "work.db"))
    monkeypatch.setenv("KRONK_WORK_WHO", "test-session")
    monkeypatch.setenv("KRONK_NOTIFY_DRY_RUN", "1")
    monkeypatch.delenv("HA_TOKEN", raising=False)
    f.bindir, f.agents = bindir, tmp_path / "agents"
    return f


@pytest.fixture
def ch():
    return _load("m41_coord_handoff", SCRIPT)


@pytest.fixture
def db(tmp_path):
    return tmp_path / "work" / "work.db"


def work(ch, db, *argv, rc=0):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stderr(err):
        got = ch.WK.main(["--db", str(db), *map(str, argv)], out=out)
    assert got == rc, (argv, got, err.getvalue())
    return out.getvalue()


@pytest.fixture
def ready_db(ch, db):
    """A database for this repo: one queued item, the handoff on."""
    work(ch, db, "init")
    work(ch, db, "add", "--title", "the next thing")
    work(ch, db, "handoff", "on")
    return db


def run(ch, capsys, *argv):
    rc = ch.main([str(a) for a in argv])
    out, err = capsys.readouterr()
    return rc, out, err


def handoff_file(fake) -> Path:
    return fake.agents / "handoff.json"


def assert_nothing_armed(fake):
    assert not handoff_file(fake).exists()
    assert fake["systemd_run"] == []


# ── criterion 2: arm refuses, writing nothing, starting no unit ─────────────

def test_arm_arms_writes_the_file_and_starts_the_unit(ch, fake, ready_db, capsys):
    rc, out, err = run(ch, capsys, "arm", "--db", ready_db, "--reason", "M9 promoted")
    assert rc == 0, err
    got = json.loads(out)
    assert got["armed"] is True and got["pane"] == ME and got["unit"] == "kronk-coord-handoff"
    assert got["fires_in_s"] == 30 and got["next"] == "M1"
    p = handoff_file(fake)
    assert stat.S_IMODE(p.stat().st_mode) == 0o600
    st = json.loads(p.read_text())
    assert st["pane"] == ME and st["session"] == f"sess-{ME}" and st["reason"] == "M9 promoted"
    assert st["prompt"] == ch.RESUME_PROMPT and st["db"] == str(ready_db.resolve())
    (argv,) = fake["systemd_run"]
    assert "--user" in argv and "--unit=kronk-coord-handoff" in argv and "--on-active=30s" in argv
    assert "--property=CollectMode=inactive-or-failed" in argv
    assert argv[-2:] == [str(SCRIPT), "fire"]
    env = dict(a[len("--setenv="):].split("=", 1) for a in argv if a.startswith("--setenv="))
    assert env["HERDR_SOCKET_PATH"] == os.environ["HERDR_SOCKET_PATH"]
    assert env["KRONK_NOTIFY_DRY_RUN"] == "1" and env["KRONK_AGENT_STATE"] == str(fake.agents)
    assert "HERDR_PANE_ID" not in env
    assert any(a.startswith("--property=UnsetEnvironment=HERDR_PANE_ID") for a in argv)


def test_the_resume_prompt_is_the_criteria_words(ch):
    assert ch.RESUME_PROMPT == ("Resume as the coordinator: read CLAUDE.md, run python3 scripts/work.py resume, "
                                "and run the next queued work item by docs/sprint/WORKFLOW.md. At its promotion, "
                                "arm the handoff (scripts/coord_handoff.py arm).")


def refused(ch, fake, capsys, db, *extra, says):
    rc, out, err = run(ch, capsys, "arm", "--db", db, *extra)
    assert rc == 1 and out == "", (out, err)
    assert err.count("\n") == 1 and says in err, err
    assert_nothing_armed(fake)


def test_arm_refuses_when_the_handoff_is_off(ch, fake, ready_db, capsys):
    work(ch, ready_db, "handoff", "off")
    refused(ch, fake, capsys, ready_db, says="the handoff is off")


def test_arm_refuses_by_default_on_a_new_database(ch, fake, db, capsys):
    work(ch, db, "init")
    work(ch, db, "add", "--title", "x")
    refused(ch, fake, capsys, db, says="the handoff is off")


def test_arm_refuses_when_the_queue_is_empty(ch, fake, db, capsys):
    work(ch, db, "init")
    work(ch, db, "handoff", "on")
    refused(ch, fake, capsys, db, says="no item that can start next")


def test_arm_refuses_when_every_queued_item_is_held(ch, fake, ready_db, capsys):
    work(ch, ready_db, "hold", "M1", "--why", "parked")
    refused(ch, fake, capsys, ready_db, says="no item that can start next")


def test_arm_refuses_when_the_next_item_waits_on_drew(ch, fake, ready_db, capsys):
    work(ch, ready_db, "note", "M1", "--waits", "drew", "--waits-note", "the go")
    refused(ch, fake, capsys, ready_db, says="waits on Drew")


def test_arm_refuses_when_drew_owes_a_blocking_decision_on_the_next_item(ch, fake, ready_db, capsys):
    work(ch, ready_db, "matter", "add", "decision", "--owner", "drew", "--item", "M1", "--text", "which?", "--blocks")
    refused(ch, fake, capsys, ready_db, says="waits on Drew's decision")


def test_arm_does_not_count_a_decision_that_does_not_block(ch, fake, ready_db, capsys):
    work(ch, ready_db, "matter", "add", "decision", "--owner", "drew", "--item", "M1", "--text", "later?")
    assert run(ch, capsys, "arm", "--db", ready_db)[0] == 0


def test_arm_refuses_when_an_item_is_under_way(ch, fake, ready_db, capsys):
    work(ch, ready_db, "add", "--title", "second")
    work(ch, ready_db, "start", "M1")
    refused(ch, fake, capsys, ready_db, says="an item is under way (M1)")


def test_arm_refuses_when_the_escape_watch_has_tripped(ch, fake, ready_db, capsys):
    for n in (2, 3):
        work(ch, ready_db, "add", "--title", f"done {n}")
        work(ch, ready_db, "start", f"M{n}")
        work(ch, ready_db, "promote", f"M{n}", "--no-tag", "--deployed", "no", "--verified", "README.md")
    work(ch, ready_db, "matter", "add", "escape", "--owner", "coordinator", "--item", "M2", "--text", "one")
    assert run(ch, capsys, "arm", "--db", ready_db)[0] == 0      # one escape: still arms
    run(ch, capsys, "cancel")
    fake.set(systemd_run=[])
    work(ch, ready_db, "matter", "add", "escape", "--owner", "coordinator", "--item", "M3", "--text", "two")
    refused(ch, fake, capsys, ready_db, says="the escape watch has tripped (2 escapes")


def test_arm_refuses_after_six_handoffs_in_one_day(ch, fake, ready_db, capsys):
    for _ in range(5):
        work(ch, ready_db, "handoff", "fired", "--pane", ME)
    assert run(ch, capsys, "arm", "--db", ready_db)[0] == 0      # five: still arms
    run(ch, capsys, "cancel")
    fake.set(systemd_run=[])
    work(ch, ready_db, "handoff", "fired", "--pane", ME)
    refused(ch, fake, capsys, ready_db, says="6 handoffs today already (the limit is 6)")


def test_arm_refuses_when_an_agent_the_tool_launched_is_working(ch, fake, ready_db, capsys):
    fake.agents.mkdir(mode=0o700)
    (fake.agents / "m9-build.json").write_text(json.dumps({"name": "m9-build", "pane_id": "w3:p1"}))
    fake.pane("w3:p1", name="m9-build", status="working")
    refused(ch, fake, capsys, ready_db, says="is working (m9-build)")
    fake.pane("w3:p1", status="idle")
    assert run(ch, capsys, "arm", "--db", ready_db)[0] == 0


def test_arm_does_not_count_its_own_pane_as_a_working_agent(ch, fake, ready_db, capsys):
    """The probe of criterion 4 is an agent the tool launched, and it is
    working while it runs arm in its own pane."""
    fake.agents.mkdir(mode=0o700)
    (fake.agents / "m41-probe-test.json").write_text(json.dumps({"name": "m41-probe-test", "pane_id": ME}))
    fake.pane(ME, name="m41-probe-test", status="working")
    assert run(ch, capsys, "arm", "--db", ready_db)[0] == 0


def test_arm_refuses_outside_herdr(ch, fake, ready_db, capsys, monkeypatch):
    monkeypatch.delenv("HERDR_PANE_ID")
    refused(ch, fake, capsys, ready_db, says="not inside herdr")
    monkeypatch.setenv("HERDR_PANE_ID", ME)
    monkeypatch.setenv("HERDR_ENV", "0")
    refused(ch, fake, capsys, ready_db, says="not inside herdr")


def test_arm_refuses_when_its_pane_hosts_no_claude_session(ch, fake, ready_db, capsys):
    fake.pane(ME, kind="none")
    refused(ch, fake, capsys, ready_db, says="hosts no Claude session")
    fake.pane(ME, kind="claude", session=None)
    refused(ch, fake, capsys, ready_db, says="names no session id")


def test_arm_refuses_when_a_handoff_file_is_there(ch, fake, ready_db, capsys):
    fake.agents.mkdir(mode=0o700)
    handoff_file(fake).write_text('{"kind": "kronk-coord-handoff", "pane": "w1:p1", "failed": "x"}')
    rc, out, err = run(ch, capsys, "arm", "--db", ready_db)
    assert rc == 1 and "a handoff file is there already" in err and "cancel" in err
    assert fake["systemd_run"] == []
    assert json.loads(handoff_file(fake).read_text())["failed"] == "x"       # left as it was


def test_arm_refuses_when_the_unit_exists(ch, fake, ready_db, capsys):
    fake.set(units=["kronk-coord-handoff"])
    refused(ch, fake, capsys, ready_db, says="unit kronk-coord-handoff exists")


def test_arm_removes_the_file_when_systemd_run_fails(ch, fake, ready_db, capsys):
    fake.set(systemd_run_fails=True)
    rc, out, err = run(ch, capsys, "arm", "--db", ready_db)
    assert rc == 1 and "systemd-run failed" in err and "already loaded" in err
    assert not handoff_file(fake).exists()


def test_arm_refuses_a_missing_database(ch, fake, db, capsys):
    refused(ch, fake, capsys, db, says="work state: missing")


def test_arm_takes_a_test_prompt_only_for_a_probe_unit(ch, fake, ready_db, capsys):
    refused(ch, fake, capsys, ready_db, "--prompt", "say hi", says="--prompt is for a probe unit only")
    refused(ch, fake, capsys, ready_db, "--unit", "other-unit", says="--unit 'other-unit'")
    rc, out, err = run(ch, capsys, "arm", "--db", ready_db, "--unit", "kronk-coord-handoff-probe-x",
                       "--prompt", "say hi")
    assert rc == 0, err
    assert json.loads(handoff_file(fake).read_text())["prompt"] == "say hi"
    assert "--unit=kronk-coord-handoff-probe-x" in fake["systemd_run"][0]


# ── criterion 3: fire ───────────────────────────────────────────────────────

FAST = ("--interval", "0.01", "--settle", "0.01", "--wait-limit", "0.3", "--clear-timeout", "0.3",
        "--turn-timeout", "0.3")


def armed(ch, fake, db, capsys, pane=PROBE, **kw):
    """Arm from the coordinator's pane, then point the file at another pane
    and run fire from ME (the unit has no pane of its own)."""
    fake.pane(pane)
    rc, out, err = run(ch, capsys, "arm", "--db", db)
    assert rc == 0, err
    p = handoff_file(fake)
    st = json.loads(p.read_text())
    st.update(pane=pane, session=f"sess-{pane}", **kw)
    p.write_text(json.dumps(st))
    return st


def fire(ch, capsys, *extra):
    return run(ch, capsys, "fire", *FAST, *extra)


def test_fire_clears_the_pane_sends_the_prompt_removes_the_file_and_records(ch, fake, ready_db, capsys):
    armed(ch, fake, ready_db, capsys)
    rc, out, err = fire(ch, capsys)
    assert rc == 0, err
    lines = out.splitlines()
    got = json.loads(lines[-1])
    assert got["fired"] is True and got["session_before"] == f"sess-{PROBE}"
    assert got["session_after"] == f"sess-{PROBE}-new" and got["agent_status"] == "working"
    assert got["recorded"]["today"] == 1
    assert fake["prompts"] == [[PROBE, "/clear"], [PROBE, ch.RESUME_PROMPT]]
    assert not handoff_file(fake).exists()
    assert "DRY RUN" not in out
    v = ch.WK.handoff_view(ready_db, REPO)
    assert v["fired_today"] == 1 and f"pane {PROBE}" in v["last_fired"]


@pytest.mark.parametrize("screen", ["typed", "multiline", "dialog"])
def test_fire_never_types_into_a_pane_whose_input_line_is_not_empty(ch, fake, ready_db, capsys, screen):
    armed(ch, fake, ready_db, capsys)
    fake.pane(PROBE, screen=screen)
    rc, out, err = fire(ch, capsys)
    assert rc == 1
    assert fake["prompts"] == []
    assert "DRY RUN tag=kronk-coord-handoff" in out and "title=Coordinator handoff stopped" in out
    assert "/clear not sent" in out and f"pane {PROBE}" in out
    why = "the input line holds text" if screen != "dialog" else "no input box on screen"
    assert why in out and why in err
    st = json.loads(handoff_file(fake).read_text())          # kept, marked
    assert why in st["failed"] and st["failed_at"]
    assert fake["curl"] == []


@pytest.mark.parametrize("status", ["working", "blocked", "unknown"])
def test_fire_never_types_into_a_pane_that_is_not_idle(ch, fake, ready_db, capsys, status):
    armed(ch, fake, ready_db, capsys)
    fake.pane(PROBE, status=status)
    rc, out, err = fire(ch, capsys)
    assert rc == 1 and fake["prompts"] == []
    assert f"agent is {status}" in out and "DRY RUN" in out


def test_fire_waits_for_the_pane_to_settle_then_types(ch, fake, ready_db, capsys):
    armed(ch, fake, ready_db, capsys)
    fake.pane(PROBE, status="working", status_seq=["working", "working", "idle", "idle", "idle", "idle"],
              screen="typed", screen_seq=["typed", "empty"])
    rc, out, err = fire(ch, capsys)
    assert rc == 0, err
    assert fake["prompts"][0] == [PROBE, "/clear"]


def test_fire_reads_a_faint_suggestion_as_an_empty_line(ch, fake, ready_db, capsys):
    armed(ch, fake, ready_db, capsys)
    fake.pane(PROBE, screen="suggest")
    assert fire(ch, capsys)[0] == 0
    assert fake["prompts"][0] == [PROBE, "/clear"]


def test_fire_types_nothing_when_it_must_ready_twice_and_the_second_read_is_typed(ch, fake, ready_db, capsys):
    armed(ch, fake, ready_db, capsys)
    fake.pane(PROBE, screen_seq=["empty"] + ["typed"] * 200)
    rc, out, err = fire(ch, capsys)
    assert rc == 1 and fake["prompts"] == []


def test_fire_with_a_missing_file_does_nothing(ch, fake, capsys):
    rc, out, err = fire(ch, capsys)
    assert rc == 0 and out == "" and "no handoff armed" in err
    assert fake["prompts"] == [] and fake["calls"] == []


def test_fire_with_a_stale_file_does_nothing(ch, fake, ready_db, capsys):
    st = armed(ch, fake, ready_db, capsys, armed=time.time() - 16 * 60)
    before = handoff_file(fake).read_text()
    calls = len(fake["calls"])
    rc, out, err = fire(ch, capsys)
    assert rc == 1 and "stale" in err and out == ""
    assert fake["prompts"] == [] and len(fake["calls"]) == calls      # not even a read of the pane
    assert handoff_file(fake).read_text() == before


def test_fire_with_a_failed_or_foreign_file_does_nothing(ch, fake, ready_db, capsys):
    armed(ch, fake, ready_db, capsys, failed="earlier", failed_at="t")
    rc, out, err = fire(ch, capsys)
    assert rc == 1 and "failed at t (earlier)" in err and out == "" and fake["prompts"] == []
    handoff_file(fake).write_text('{"pane": "w7:p1"}')
    rc, out, err = fire(ch, capsys)
    assert rc == 1 and "is not coord_handoff.py's" in err and fake["prompts"] == []


def test_fire_refuses_its_own_pane(ch, fake, ready_db, capsys):
    armed(ch, fake, ready_db, capsys, pane=ME)
    calls = len(fake["calls"])
    rc, out, err = fire(ch, capsys)
    assert rc == 1 and "this process's own pane" in err and out == ""
    assert fake["prompts"] == [] and len(fake["calls"]) == calls


def test_fire_stops_when_the_pane_holds_another_session(ch, fake, ready_db, capsys):
    armed(ch, fake, ready_db, capsys)
    fake.pane(PROBE, session="someone-cleared-it-by-hand")
    rc, out, err = fire(ch, capsys)
    assert rc == 1 and fake["prompts"] == []
    assert "another session than the one that armed" in out


def test_fire_sends_no_prompt_when_the_clear_did_not_give_a_fresh_session(ch, fake, ready_db, capsys):
    armed(ch, fake, ready_db, capsys)
    fake.pane(PROBE, clear_works=False)
    rc, out, err = fire(ch, capsys)
    assert rc == 1
    assert fake["prompts"] == [[PROBE, "/clear"]]
    assert "/clear was sent but no fresh session" in out and "the resume prompt not sent" in out
    assert handoff_file(fake).exists()


def test_fire_says_so_when_the_prompt_started_no_turn(ch, fake, ready_db, capsys):
    armed(ch, fake, ready_db, capsys)
    fake.pane(PROBE, after_prompt="idle")
    rc, out, err = fire(ch, capsys)
    assert rc == 1 and len(fake["prompts"]) == 2
    assert "no turn started" in out and handoff_file(fake).exists()


def test_fire_counts_a_turn_herdr_saw_start_even_when_it_is_already_over(ch, fake, ready_db, capsys):
    armed(ch, fake, ready_db, capsys)
    fake.pane(PROBE, quick_turn=True)
    rc, out, err = fire(ch, capsys)
    assert rc == 0, err
    assert json.loads(out.splitlines()[-1])["fired"] is True


def test_fire_pushes_when_the_handoff_ran_but_was_not_recorded(ch, fake, ready_db, capsys):
    st = armed(ch, fake, ready_db, capsys)
    st["db"] = str(ready_db.parent / "gone.db")
    handoff_file(fake).write_text(json.dumps(st))
    rc, out, err = fire(ch, capsys)
    assert rc == 1 and len(fake["prompts"]) == 2
    assert json.loads(out.splitlines()[0])["recorded"] is None
    assert "was not recorded" in out and "the handoff itself ran" in out and "file kept" not in out
    assert not handoff_file(fake).exists()


def test_fire_types_nothing_when_the_handoff_is_cancelled_while_it_waits(ch, fake, ready_db, capsys):
    armed(ch, fake, ready_db, capsys)
    fake.pane(PROBE, drop_file_on_get=str(handoff_file(fake)))
    rc, out, err = fire(ch, capsys)
    assert rc == 0 and "cancelled while waiting" in err and fake["prompts"] == []


def test_fire_without_dry_run_pushes_through_notify_sh(ch, fake, ready_db, capsys, monkeypatch):
    """The push path goes to HA's notify service through scripts/lib/notify.sh
    (curl is a fake that records; nothing leaves the test)."""
    monkeypatch.delenv("KRONK_NOTIFY_DRY_RUN")
    monkeypatch.setenv("HA_TOKEN", "fake-token-for-the-test")
    armed(ch, fake, ready_db, capsys, notify_dry_run=False)
    fake.pane(PROBE, screen="typed")
    rc, out, err = fire(ch, capsys)
    assert rc == 1 and "DRY RUN" not in out
    (c,) = fake["curl"]
    assert any("api/services/notify/mobile_app_" in a for a in c)
    body = json.loads(c[c.index("-d") + 1])
    assert body["title"] == "Coordinator handoff stopped" and body["data"]["tag"] == "kronk-coord-handoff"


def test_cancel_stops_the_unit_and_removes_the_file(ch, fake, ready_db, capsys):
    armed(ch, fake, ready_db, capsys)
    fake.set(units=["kronk-coord-handoff"])
    rc, out, err = run(ch, capsys, "cancel")
    got = json.loads(out)
    assert rc == 0 and got["unit_stopped"] is True and got["file_removed"] is True
    assert ["--user", "stop", "kronk-coord-handoff.timer", "kronk-coord-handoff.service"] in fake["systemctl"]
    assert not handoff_file(fake).exists()


# ── the input line ──────────────────────────────────────────────────────────

@pytest.mark.parametrize("screen,want", [("empty", "empty"), ("suggest", "empty"), ("typed", "typed"),
                                         ("multiline", "typed"), ("dialog", "none")])
def test_input_state(ch, screen, want):
    assert ch.input_state(SCREENS[screen]) == want


def test_input_state_counts_coloured_typed_text_and_not_faint(ch):
    box = lambda mid: f"{RULE}\n{mid}\n{RULE}\n"
    assert ch.input_state(box(f"❯ {E}[38;2;2;2;2mred text{E}[0m")) == "typed"       # the 2 is a colour, not faint
    assert ch.input_state(box(f"❯ {E}[2mghost{E}[22mreal")) == "typed"
    assert ch.input_state(box(f"❯ {E}[2mghost{E}[0m   ")) == "empty"
    assert ch.input_state(box(f"❯ {E}[7m {E}[0m")) == "empty"                       # a drawn cursor
    assert ch.input_state("no box at all") == "none"


# ── criterion 5: work.py handoff on|off, fired, resume's line ───────────────

def test_handoff_is_off_by_default_and_switches(ch, fake, db):
    work(ch, db, "init")
    assert json.loads(work(ch, db, "handoff"))["on"] is False
    assert json.loads(work(ch, db, "handoff", "on")) == {"handoff": "on", "changed": True}
    assert json.loads(work(ch, db, "handoff", "on")) == {"handoff": "on", "changed": False}
    assert json.loads(work(ch, db, "handoff"))["on"] is True
    assert json.loads(work(ch, db, "handoff", "off"))["changed"] is True
    assert json.loads(work(ch, db, "handoff"))["on"] is False
    log = [json.loads(x) for x in work(ch, db, "log").splitlines()]
    assert sum(1 for x in log if x["cmd"].split()[-2:-1] == ["handoff"]) == 2           # a no-op writes no log row


def test_handoff_fired_counts_each_even_in_the_same_second(ch, fake, db):
    work(ch, db, "init")
    for n in (1, 2, 3):
        assert json.loads(work(ch, db, "handoff", "fired", "--pane", ME))["today"] == n
    assert json.loads(work(ch, db, "handoff"))["fired_today"] == 3
    work(ch, db, "handoff", "fired", rc=1)                               # --pane is needed


def test_handoff_fired_refuses_another_repos_database(ch, fake, db, tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stderr(err):
        assert ch.WK.main(["--db", str(db), "--repo", str(other), "init"], out=out) == 0
    work(ch, db, "handoff", "fired", "--pane", ME, rc=1)


def test_resume_prints_the_handoff_line(ch, fake, ready_db, capsys):
    text = work(ch, ready_db, "resume")
    line = next(l for l in text.splitlines() if l.startswith("== Handoff"))
    assert "on; last fired never; no handoff armed" in line
    assert text.index("== Escapes within") < text.index("== Handoff") < text.index("== Tree:")
    work(ch, ready_db, "handoff", "off")
    assert "): off; last fired never" in work(ch, ready_db, "resume")
    work(ch, ready_db, "handoff", "on")
    armed(ch, fake, ready_db, capsys)
    assert f"armed at " in work(ch, ready_db, "resume")
    st = json.loads(handoff_file(fake).read_text())
    st.update(failed="the pane was not idle", failed_at="2026-11-27T20:00:00-0500")
    handoff_file(fake).write_text(json.dumps(st))
    assert "FAILED at 2026-11-27T20:00:00-0500: the pane was not idle" in work(ch, ready_db, "resume")
