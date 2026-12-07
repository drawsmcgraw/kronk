"""Work item M53: the patch run does not decline on its own replay's noise,
and says why when it declines (docs/sprint/M53-criteria.md; the evidence is
docs/incidents/INVESTIGATION_2026-12-07_patch_run_declines.md).

- voice_replay.py records every kronk-dev run a row starts
  (pipeline_run_ids), each claimed by one row only;
- its player guard sets aside a player going unavailable/unknown or coming
  back, unless it comes back active;
- upgrades.py claims every id in the list, quotes the replay's
  meta.stopped when it exits 3, and keeps each declined or not-started
  night's cause in the month record for the month-end notice.

No sockets, no docker, no notifier; git is real in a temporary repository."""
import asyncio
import datetime as dt
import importlib.util
import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.m18_helpers import NOW, FakeOps, U, base_files, git, make_repo, rules, standard_web

pytestmark = pytest.mark.usefixtures("no_network")

_SPEC = importlib.util.spec_from_file_location(
    "voice_replay_m53", Path(__file__).resolve().parent.parent / "scripts" / "voice_replay.py")
vr = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(vr)


@pytest.fixture(autouse=True)
def _no_state_env(monkeypatch):
    monkeypatch.delenv("KRONK_UPGRADE_STATE", raising=False)


def _p(state, title=None):
    return {"state": state, "media_title": title, "media_artist": None, "media_content_id": None}


# ── scope 2: the player guard sets availability changes aside ────────────

@pytest.mark.parametrize("before, after", [
    ("idle", "unavailable"),          # 12-07: the battery Sonos Move dropped off
    ("unavailable", "off"),           # 12-05: the TV came back, off
    ("unknown", "idle"),
])
def test_an_availability_change_is_set_aside_and_printed_once(before, after, capsys):
    a = {"media_player.x": _p(before), "media_player.y": _p("idle")}
    b = {"media_player.x": _p(after), "media_player.y": _p("idle")}
    assert vr.snapshot_diff(a, b) == []                 # no change that stops the replay
    aside: list = []
    assert vr.snapshot_diff(a, b, aside) == []
    assert vr.snapshot_diff(a, b, aside) == []          # the same change again: not a second line
    assert [c["entity_id"] for c in aside] == ["media_player.x"]
    lines = [ln for ln in capsys.readouterr().out.splitlines() if "set aside" in ln]
    assert lines == [f"voice_replay: set aside media_player.x: {before} -> {after} "
                     f"(availability, not something the replay can cause)"]


@pytest.mark.parametrize("before, after", [
    ("unavailable", "playing"),       # back mid-song, or started by the replay: cannot tell
    ("idle", "playing"),
    ("playing", "paused"),
])
def test_a_real_player_change_still_counts(before, after):
    """A guard: these count today and must still count."""
    a, b = {"media_player.x": _p(before)}, {"media_player.x": _p(after)}
    assert [c["entity_id"] for c in vr.snapshot_diff(a, b)] == ["media_player.x"]


def test_a_row_runs_when_a_player_went_unavailable_since_the_baseline(monkeypatch, capsys):
    """The 12-07 stop: a speaker idle at the start is unavailable before the
    next row. The row runs; the change is recorded once."""
    base = {"media_player.satellite1_d8d1bc": _p("idle"), "media_player.sonos_move": _p("idle", "Lovetalk")}
    now = {**base, "media_player.sonos_move": _p("unavailable")}
    _gates(monkeypatch, now)
    ha = RunsHA([[]])
    aside: list = []
    rec = asyncio.run(vr.replay_row(ha, "tok", TARGET, _row("r1"), {}, ARGS, base, aside=aside, claimed=set()))
    assert ha.runs == 1 and rec["method"] == "executed"
    assert [c["entity_id"] for c in aside] == ["media_player.sonos_move"]


# ── scope 1: every run a row starts is the row's, claimed once ───────────

ARGS = SimpleNamespace(device="office_sat1", check_only=False, timeout=5)
TARGET = {"pipeline_id": "P2", "orchestrator": "o", "tool_service": "t"}


def _row(rid):
    e = {"tier": "kronk", "route": "home", "rule": "playback", "tool": "control_music", "action": "pause",
         "player": "origin"}
    return {"id": rid, "text": "pause", "origin": {"area": "Office", "device": "office_sat1"},
            "expect": e, "tags": ["playback"], "source": ["x"]}


def _gates(monkeypatch, snap):
    monkeypatch.setattr(vr, "require_dry_run", lambda target: {"music_dry_run": True})
    monkeypatch.setattr(vr, "player_snapshot", lambda token: dict(snap))
    monkeypatch.setattr(vr, "kronk_evidence", lambda *a, **k: {
        "rid": "abc", "route": "home", "rule": "playback", "tools": ["home:control_music"],
        "trace_id": "T", "events": [], "dry_run": [], "music_requests": []})


class RunsHA:
    """A Kronk row each time; HA's debug list for the pipeline is the next
    entry of `lists` on each read (what HA holds after that row)."""

    def __init__(self, lists, starts=("2026-12-07T08:34:10.000000+00:00", "2026-12-07T08:34:40.000000+00:00")):
        self.lists, self.starts, self.runs = list(lists), list(starts), 0

    async def call(self, type_, **kw):
        if type_ == "conversation/agent/homeassistant/debug":
            return {"results": [None]}
        if type_ == "assist_pipeline/pipeline_debug/list":
            assert kw["pipeline_id"] == "P2"
            return {"pipeline_runs": self.lists.pop(0)}
        raise AssertionError(type_)

    async def run_intent(self, *a, **k):
        ts = self.starts[self.runs]
        self.runs += 1
        return [{"type": "run-start", "data": {"conversation_id": "C"}, "timestamp": ts},
                {"type": "intent-end", "data": {"processed_locally": False, "intent_output": {}}},
                {"type": "run-end"}]


def _run(rid, ts):
    return {"pipeline_run_id": rid, "timestamp": ts}


def test_a_row_records_every_run_it_started_and_the_next_row_does_not_claim_them():
    idle = {"media_player.satellite1_d8d1bc": _p("idle")}
    old = _run("01OLDER", "2026-12-07T08:20:00.000000+00:00")
    r1 = [_run("01A", "2026-12-07T08:34:10.100000+00:00"),       # the row's own run
          _run("01B", "2026-12-07T08:34:12.000000+00:00"),       # two more it started (a music play)
          _run("01C", "2026-12-07T08:34:40.500000+00:00")]       # late: after the next row's run-start
    r2 = [_run("01D", "2026-12-07T08:34:40.900000+00:00")]
    ha = RunsHA([[old] + r1, [old] + r1 + r2])
    mp = pytest.MonkeyPatch()
    try:
        _gates(mp, idle)
        claimed: set = set()
        one = asyncio.run(vr.replay_row(ha, "tok", TARGET, _row("r1"), {}, ARGS, idle, aside=[], claimed=claimed))
        two = asyncio.run(vr.replay_row(ha, "tok", TARGET, _row("r2"), {}, ARGS, idle, aside=[], claimed=claimed))
    finally:
        mp.undo()
    assert one["pipeline_run_ids"] == ["01A", "01B", "01C"] and one["pipeline_run_id"] == "01A"
    assert two["pipeline_run_ids"] == ["01D"] and two["pipeline_run_id"] == "01D"
    assert claimed == {"01A", "01B", "01C", "01D"}


# ── scope 1, upgrades.py: _own_runs and the house check ──────────────────

def test_own_runs_claims_every_id_in_the_list_and_falls_back_to_the_single_id():
    ctx = SimpleNamespace(own=U.Own())
    U._own_runs(ctx, [{"id": "a", "pipeline_run_id": "01A", "pipeline_run_ids": ["01A", "01B", "01C"]},
                      {"id": "b", "pipeline_run_id": "01D"},                      # a replay before M53
                      {"id": "c", "pipeline_run_id": None, "pipeline_run_ids": []}, "junk"])
    assert ctx.own.runs == {"01A", "01B", "01C", "01D"}


def test_held_runs_that_are_all_the_replays_are_not_the_households(tmp_path):
    """12-07: the tracer held 28 kronk-dev runs, 6 of them no row's
    pipeline_run_id, and HA's 10-run debug list had moved past them."""
    ops = FakeOps(make_repo(tmp_path, base_files()), standard_web())
    ops.held_ids = ["01A", "01B", "01C", "01D"]
    ops.dev_runs = {"01D"}                                 # HA's list kept only the newest
    ctx = SimpleNamespace(own=U.Own(ua="kronk-upgrade/test"))
    U._own_runs(ctx, [{"pipeline_run_id": "01A", "pipeline_run_ids": ["01A", "01B", "01C"]},
                      {"pipeline_run_id": "01D", "pipeline_run_ids": ["01D"]}])
    info: list = []
    assert U.house_busy(ops, rules(), NOW, ctx.own, info) == []
    assert any("set aside 4 held run(s)" in n for n in info)


# ── scope 3: an exit-3 decline names the stop ────────────────────────────

STOP = ("media_player state changed after m19-ask-kronk-search-the-web: [{'entity_id': "
        "'media_player.sonos_move_derp_2', 'before': {'state': 'playing'}, 'after': {'state': 'paused'}}]")
TAIL = ("  skipped m4b-fetch-and-run-on-the-mirror: typed link; a spoken request carries no URL\n"
        "voice_replay: wrote /home/drew/git-repos/drawsmcgraw/kronk/docs/bench/voice_replay_x.json\n")


def _stopping_replay(ops, stopped):
    def replay(label, out, check_only=False, ids=None):
        ops.calls.append(("replay", label, check_only))
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        meta = {"stopped": stopped} if stopped else {}
        Path(out).write_text(json.dumps({"meta": meta, "rows": [{"id": "row-a", "status": "pass"}]}))
        return U.Result(3, "", TAIL)
    return replay


@pytest.fixture
def house(tmp_path):
    ops = FakeOps(make_repo(tmp_path, base_files()), standard_web())
    return ops, tmp_path / "state"


def _status(sd):
    return json.loads((sd / "status.json").read_text())


def test_an_exit_3_decline_quotes_the_replays_stop_reason(house):
    ops, sd = house
    ops.replay = _stopping_replay(ops, STOP)
    assert U.minor_run(ops, rules(["tempo"]), sd) == 0
    summary = _status(sd)["last_run"]["summary"]
    assert "exit 3" in summary and "media_player state changed after m19-ask-kronk-search-the-web" in summary
    assert "skipped m4b" not in summary


def test_an_exit_3_with_no_stop_reason_in_its_json_falls_back_to_its_output(house):
    ops, sd = house
    ops.replay = _stopping_replay(ops, None)
    U.minor_run(ops, rules(["tempo"]), sd)
    assert "voice_replay: wrote" in _status(sd)["last_run"]["summary"]


# ── scope 4: a month with nothing applied names each night's cause ───────

def _each_night(body):
    part = body.split("Each night: ", 1)[1]
    return re.findall(r"(?:^|; )(12-\d\d) (declined|not started)", part)


def test_a_month_of_seven_declines_sends_one_notice_listing_seven_dated_causes(house):
    """December as it happened: house busy on 12-01 to 12-04 and 12-06,
    the replay stopped on 12-05 and 12-07."""
    ops, sd = house
    real_replay = ops.replay
    for night in range(7):
        ops.clock = NOW + dt.timedelta(days=night)
        ops.held_ids = []
        if night in (4, 6):
            ops.replay = _stopping_replay(ops, STOP)
        else:
            ops.replay = real_replay
            ops.held_ids = ["01JHOUSEHOLD0001"]
        assert U.minor_run(ops, rules(["tempo"]), sd) == 0
        assert len(ops.notices) == (1 if night == 6 else 0)
    (_, title, body), = ops.notices
    assert title == "Kronk upgrade: this month's patch run applied nothing"
    nights = _each_night(body)
    assert [d for d, _ in nights] == [f"12-0{n}" for n in range(1, 8)]
    assert "12-01 declined: voice_tracer holds 1 run(s)" in body
    assert "12-05 declined: live replay cannot run" in body and "12-07 declined: live replay cannot run" in body
    rec = _status(sd)["months"]["2026-12"]["nights"]
    assert [n["date"] for n in rec] == [f"2026-12-0{n}" for n in range(1, 8)]
    assert all(len(n["why"]) <= U.NIGHT_CUT for n in rec)


def test_seven_nights_never_quiet_list_each_night_in_their_one_notice(house):
    ops, sd = house
    for night in range(7):
        ops.clock = NOW + dt.timedelta(days=night)
        ops.held_ids = ["01JHOUSEHOLD0001"]
        U.minor_run(ops, rules(["tempo"]), sd)
    (_, title, body), = ops.notices
    assert title == "Kronk upgrade: this month's patch run never found a quiet moment"
    assert [d for d, _ in _each_night(body)] == [f"12-0{n}" for n in range(1, 8)]


def test_a_not_started_night_is_recorded_with_its_components_named_together(house):
    ops, sd = house
    (ops.repo / "orchestrator").mkdir()
    (ops.repo / "orchestrator" / "main.py").write_text("# new\n")
    git(ops.repo, "add", "-A")
    git(ops.repo, "commit", "-q", "-m", "work not yet deployed")
    U.minor_run(ops, rules(["searxng", "litellm"]), sd)
    (n,) = _status(sd)["months"]["2026-12"]["nights"]
    assert n["date"] == "2026-12-01"
    assert n["why"].startswith("not started: searxng, litellm: HEAD has changes not deployed to production")


def test_a_change_set_aside_without_a_list_prints_nothing(capsys):
    """snapshot_diff without a list sets the change aside silently (the
    callers that report pass one)."""
    assert vr.snapshot_diff({"m.x": _p("idle")}, {"m.x": _p("unavailable")}) == []
    assert capsys.readouterr().out == ""


def test_the_list_fits_the_cut_and_every_date_shows():
    m = {"nights": [{"date": f"2026-12-{d:02d}", "why": "declined: " + "x" * 200} for d in range(1, 8)]}
    text = U.nights_text(m)
    assert len(text) <= 700
    assert re.findall(r"12-0\d", text) == [f"12-0{n}" for n in range(1, 8)]
