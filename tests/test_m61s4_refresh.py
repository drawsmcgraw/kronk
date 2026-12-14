"""Work item M61-step4: the music agent can refresh Music Assistant's Pandora
stations and YouTube Music playlists, once per request and once per ten
minutes, and sees what the refresh added (docs/sprint/M61-step4-criteria.md).

Offline (no socket: Music Assistant stubbed at ma_command, so ma_read's
guard runs; tool_service stubbed at the orchestrator's httpx client):
  - criterion 4, the route: the targets come from the constant table and
    `providers` (filesystem_local never sent, Spotify sent when loaded,
    none loaded is no_provider); a running sync skips with nothing sent;
    the 10 s bound answers timeout with the lists; added and removed
    names; the window refuses inside 600 s and frees after; a concurrent
    call is capped_busy; dry run sends no music/sync and keeps the cap;
    ma_read still refuses music/sync and tasks/run; the span;
  - criterion 5, the tool: the music agent has it, home and the
    coordinator do not; a second call in one run sends nothing; the result
    text carries the added names, the refusal's reason or the error's
    cause; the run goes on after it and a play in the same run still works.
"""
import asyncio
import inspect
import json
import logging
from unittest.mock import patch

import pytest
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

import agents
import tools
import tool_service.main as ts
from tests.test_m43_music_agent import MUSIC, PLAYED, Model, ToolService, _call, _events, _run, _spoken

pytestmark = pytest.mark.usefixtures("no_network")

PANDORA = {"type": "music", "domain": "pandora", "instance_id": "pandora", "name": "Pandora", "available": True}
YTM = {"type": "music", "domain": "ytmusic", "instance_id": "ytmusic--kGmHoQDn", "name": "YouTube Music",
       "available": True}
NAS = {"type": "music", "domain": "filesystem_local", "instance_id": "filesystem_local--C7G2mf6f",
       "name": "Local files", "available": True}
BUILTIN = {"type": "music", "domain": "builtin", "instance_id": "builtin", "name": "Music Assistant",
           "available": True}
SPOTIFY = {"type": "music", "domain": "spotify", "instance_id": "spotify--x1", "name": "Spotify",
           "available": True}
LOADED = [BUILTIN, NAS, PANDORA, YTM]


def _radio(name):
    return {"name": name, "provider": "library", "provider_mappings": [{"provider_domain": "pandora"}]}


def _playlist(name):
    return {"name": name, "provider": "library", "provider_mappings": [{"provider_domain": "ytmusic"}]}


RADIOS = [_radio("Nujabes Radio"), _radio("Orbital Radio")]
RADIOS_AFTER = [_radio("nujabes radio"), _radio("Orbital Radio"), _radio("Hipster Holiday Radio")]
PLAYLISTS = [_playlist("Neo soul chill h hop"), _playlist("Old mix")]
PLAYLISTS_AFTER = [_playlist("Neo soul chill h hop")]


class MA:
    """ts.ma_command stand-in. Records every call. The library lists answer
    the `after` lists once music/sync was sent; tasks/get answers each
    task's statuses in turn (the last one repeats); a status "missing"
    answers MA's not-found error; "hang" waits on `release`."""

    def __init__(self, loaded=LOADED, statuses=None, sync_error=None):
        self.calls: list[tuple[str, dict]] = []
        self.loaded = loaded
        self.statuses = {k: list(v) for k, v in (statuses or {}).items()}
        self.synced = False
        self.sync_error = sync_error
        self.release = asyncio.Event()

    def sent(self, command):
        return [a for c, a in self.calls if c == command]

    async def __call__(self, command, _timeout=20, **args):
        self.calls.append((command, args))
        if command == "providers":
            return json.loads(json.dumps(self.loaded))
        if command == "music/radios/library_items":
            return (RADIOS_AFTER if self.synced else RADIOS) if args.get("offset", 0) == 0 else []
        if command == "music/playlists/library_items":
            return (PLAYLISTS_AFTER if self.synced else PLAYLISTS) if args.get("offset", 0) == 0 else []
        if command == "tasks/get":
            seq = self.statuses.get(args["task_id"], ["missing" if not self.synced else "success"])
            s = seq.pop(0) if len(seq) > 1 else seq[0]
            if s == "hang":
                await self.release.wait()
                s = "success"
            if s == "missing":
                raise ts.MAError(f"Task {args['task_id']} not found")
            return {"id": args["task_id"], "status": s}
        if command == "music/sync":
            if self.sync_error:
                raise self.sync_error
            self.synced = True
            return [{"id": f"music_sync_{p}_{t}", "status": "pending"}
                    for t in args["media_types"] for p in args["providers"]
                    if (p, t) in {("pandora", "radio"), ("ytmusic--kGmHoQDn", "playlist"),
                                  ("spotify--x1", "playlist")}]
        raise AssertionError(f"unexpected MA command {command}")


@pytest.fixture(autouse=True)
def fresh_cap(monkeypatch):
    """A fresh cap per test, real runs (not dry), a fast poll."""
    monkeypatch.setattr(ts, "_refresh_cap", ts._RefreshCap())
    monkeypatch.setattr(ts, "MUSIC_DRY_RUN", False)
    monkeypatch.setattr(ts, "MUSIC_REFRESH_POLL_S", 0.01)


def _refresh(ma):
    with patch.object(ts, "ma_command", new=ma):
        return asyncio.run(ts.music_refresh())


# ── criterion 4: the route ───────────────────────────────────────────────────

def test_the_targets_come_from_the_table_and_providers():
    ma = MA()
    got = _refresh(ma)
    assert got["outcome"] == "synced"
    assert ma.sent("music/sync") == [{"media_types": ["playlist", "radio"],
                                      "providers": ["ytmusic--kGmHoQDn", "pandora"]}]
    assert got["targets"] == [{"provider": "YouTube Music", "media_type": "playlist"},
                              {"provider": "Pandora", "media_type": "radio"}]
    assert got["tasks"] == [{"id": "music_sync_pandora_radio", "status": "success"},
                            {"id": "music_sync_ytmusic--kGmHoQDn_playlist", "status": "success"}]


def test_a_loaded_nas_is_never_sent():
    ma = MA()
    _refresh(ma)
    assert ma.sent("music/sync")
    for command, args in ma.calls:
        assert "filesystem_local" not in json.dumps(args), (command, args)
        assert "builtin" not in json.dumps(args), (command, args)


def test_the_table_is_pandora_radio_and_ytmusic_and_spotify_playlists():
    assert ts.MUSIC_REFRESH_TARGETS == {"pandora": "radio", "ytmusic": "playlist", "spotify": "playlist"}


def test_spotify_is_sent_when_loaded():
    ma = MA(loaded=LOADED + [SPOTIFY])
    got = _refresh(ma)
    assert got["outcome"] == "synced"
    assert ma.sent("music/sync")[0]["providers"] == ["spotify--x1", "ytmusic--kGmHoQDn", "pandora"]
    assert {"provider": "Spotify", "media_type": "playlist"} in got["targets"]


def test_none_loaded_answers_no_provider_and_syncs_nothing():
    ma = MA(loaded=[BUILTIN, NAS])
    got = _refresh(ma)
    assert got["outcome"] == "no_provider" and got["targets"] == []
    assert [c for c, _ in ma.calls] == ["providers"]
    assert ts._refresh_cap.last_mono is None                      # no sync: the window does not start


def test_an_unavailable_provider_is_not_a_target():
    ma = MA(loaded=[NAS, dict(PANDORA, available=False), YTM])
    got = _refresh(ma)
    assert ma.sent("music/sync")[0]["providers"] == ["ytmusic--kGmHoQDn"]
    assert got["targets"] == [{"provider": "YouTube Music", "media_type": "playlist"}]


@pytest.mark.parametrize("status", ["running", "pending"])
def test_a_running_sync_skips_with_nothing_sent(status):
    ma = MA(statuses={"music_sync_pandora_radio": [status]})
    got = _refresh(ma)
    assert got["outcome"] == "skipped_running" and got["running"] == ["music_sync_pandora_radio"]
    assert ma.sent("music/sync") == []
    assert ts._refresh_cap.last_mono is None


def test_the_running_check_asks_for_each_targets_task():
    ma = MA()
    _refresh(ma)
    asked = [a["task_id"] for a in ma.sent("tasks/get")][:2]
    assert sorted(asked) == ["music_sync_pandora_radio", "music_sync_ytmusic--kGmHoQDn_playlist"]


def test_the_wait_polls_until_every_task_is_done():
    ma = MA(statuses={"music_sync_pandora_radio": ["idle", "running", "running", "success"],
                      "music_sync_ytmusic--kGmHoQDn_playlist": ["missing", "partial_success"]})
    got = _refresh(ma)
    assert got["outcome"] == "synced"
    assert got["tasks"] == [{"id": "music_sync_pandora_radio", "status": "success"},
                            {"id": "music_sync_ytmusic--kGmHoQDn_playlist", "status": "partial_success"}]


def test_the_bound_answers_timeout_with_the_lists(monkeypatch, caplog):
    monkeypatch.setattr(ts, "MUSIC_REFRESH_WAIT_S", 0.1)
    ma = MA(statuses={"music_sync_pandora_radio": ["idle", "running"]})
    with caplog.at_level(logging.WARNING, logger=ts.logger.name):
        got = _refresh(ma)
    assert got["outcome"] == "timeout"
    assert {"id": "music_sync_pandora_radio", "status": "running"} in got["tasks"]
    assert got["stations"] == {"count": 3, "added": ["Hipster Holiday Radio"], "removed": []}
    assert got["playlists"]["count"] == 1
    warned = [r.getMessage() for r in caplog.records if "music refresh" in r.getMessage()]
    assert warned == ["music refresh: timeout: tasks still running at the bound: music_sync_pandora_radio"]


def test_the_bound_is_ten_seconds_polled_every_quarter_second():
    assert ts.MUSIC_REFRESH_WAIT_S == 10.0 and ts.MUSIC_REFRESH_WINDOW_S == 600
    # The fixture shortens the poll; the module's own value is 0.25 s.
    assert "MUSIC_REFRESH_POLL_S = 0.25\n" in inspect.getsource(ts)


def test_added_and_removed_names_compare_folded():
    got = _refresh(MA())
    # "Nujabes Radio" -> "nujabes radio" is the same station, folded.
    assert got["stations"] == {"count": 3, "added": ["Hipster Holiday Radio"], "removed": []}
    assert got["playlists"] == {"count": 1, "added": [], "removed": ["Old mix"]}


def test_the_window_refuses_inside_600_s_and_frees_after():
    ma = MA()
    assert _refresh(ma)["outcome"] == "synced"
    ts._refresh_cap.last_mono -= 599
    ts._refresh_cap.last_wall -= 599
    got = _refresh(ma)
    assert got["outcome"] == "capped_window"
    assert got["minutes_since"] == 10.0 and got["frees_in_s"] == 1
    assert got["frees_at"] and got["reason"] == ("the last refresh was asked for 10.0 minutes ago; one "
                                                 f"refresh per 10 minutes, next at {got['frees_at']}")
    assert len(ma.sent("music/sync")) == 1
    ts._refresh_cap.last_mono -= 2
    assert _refresh(ma)["outcome"] == "synced"
    assert len(ma.sent("music/sync")) == 2


def test_a_refusal_sends_nothing_to_ma():
    ma = MA()
    _refresh(ma)
    n = len(ma.calls)
    assert _refresh(ma)["outcome"] == "capped_window"
    assert len(ma.calls) == n


def test_a_concurrent_call_answers_capped_busy():
    ma = MA(statuses={"music_sync_pandora_radio": ["missing", "hang"]})

    async def go():
        first = asyncio.create_task(ts.music_refresh())
        while not ma.sent("music/sync"):
            await asyncio.sleep(0.005)
        second = await ts.music_refresh()
        ma.release.set()
        return await first, second
    with patch.object(ts, "ma_command", new=ma):
        first, second = asyncio.run(go())
    assert second["outcome"] == "capped_busy" and "already running" in second["reason"]
    assert first["outcome"] == "synced"
    assert len(ma.sent("music/sync")) == 1
    assert ts._refresh_cap.busy is False


def test_busy_is_checked_before_the_first_read():
    ma = MA()
    ts._refresh_cap.busy = True
    got = _refresh(ma)
    assert got["outcome"] == "capped_busy" and ma.calls == []


def test_dry_run_sends_no_sync_and_still_applies_the_cap(monkeypatch, caplog):
    monkeypatch.setattr(ts, "MUSIC_DRY_RUN", True)
    ma = MA()
    with caplog.at_level(logging.INFO, logger=ts.logger.name):
        got = _refresh(ma)
    assert got["outcome"] == "dry_run"
    assert ma.sent("music/sync") == []
    assert got["sync"] == {"media_types": ["playlist", "radio"], "providers": ["ytmusic--kGmHoQDn", "pandora"]}
    assert got["stations"] == {"count": 2, "added": [], "removed": []}
    assert got["playlists"]["count"] == 2
    assert {"providers", "tasks/get", "music/radios/library_items",
            "music/playlists/library_items"} == {c for c, _ in ma.calls}
    assert any("dry run, would send music/sync media_types=['playlist', 'radio'] "
               "providers=['ytmusic--kGmHoQDn', 'pandora']" in r.getMessage() for r in caplog.records)
    assert _refresh(ma)["outcome"] == "capped_window"


def test_ma_read_still_refuses_sync_and_task_writes():
    sent = []

    async def fake(cmd, _timeout=20, **a):
        sent.append(cmd)
    with patch.object(ts, "ma_command", new=fake):
        for command in ("music/sync", "tasks/run", "tasks/cancel", "tasks/retry", "tasks/remove"):
            with pytest.raises(ts.MAError, match="not a read command"):
                asyncio.run(ts.ma_read(command, task_id="x"))
    assert sent == []
    assert "tasks/get" in ts.MA_READ_COMMANDS
    assert {c for c in ts.MA_READ_COMMANDS if c.startswith("tasks/")} == {"tasks/get"}


def test_music_sync_is_sent_from_one_function_only():
    src = inspect.getsource(ts)
    assert src.count('"music/sync"') == 1
    assert '"music/sync"' in inspect.getsource(ts._send_music_sync)


def test_the_sync_function_refuses_arguments_outside_the_table():
    ma = MA()
    with patch.object(ts, "ma_command", new=ma):
        with pytest.raises(ts.MAError, match="refused"):
            asyncio.run(ts._send_music_sync([]))
        with pytest.raises(ts.MAError, match="refused"):
            asyncio.run(ts._send_music_sync([{"instance_id": "filesystem_local--C7G2mf6f",
                                              "media_type": "track"}]))
    assert ma.calls == []


@pytest.mark.parametrize("where", ["providers", "sync"])
def test_a_failure_answers_failed_with_its_cause_and_frees_the_lock(where, caplog):
    ma = MA(sync_error=ts.MAError("Insufficient permissions") if where == "sync" else None)
    if where == "providers":
        ma.loaded = None

        async def boom(command, _timeout=20, **args):
            ma.calls.append((command, args))
            raise ts.MAError("Music Assistant is unreachable (OSError).")
        ma_fn = boom
    else:
        ma_fn = ma
    with caplog.at_level(logging.WARNING, logger=ts.logger.name), patch.object(ts, "ma_command", new=ma_fn):
        got = asyncio.run(ts.music_refresh())
    cause = "Insufficient permissions" if where == "sync" else "Music Assistant is unreachable (OSError)."
    assert got["outcome"] == "failed" and got["cause"] == f"MAError: {cause}"
    assert ts._refresh_cap.busy is False
    assert [r.getMessage() for r in caplog.records if "music refresh" in r.getMessage()] == \
        [f"music refresh: failed: MAError: {cause}"]


def test_a_refusal_logs_one_line_naming_the_reason(caplog):
    ma = MA(loaded=[NAS])
    with caplog.at_level(logging.WARNING, logger=ts.logger.name):
        _refresh(ma)
    assert [r.getMessage() for r in caplog.records if "music refresh" in r.getMessage()] == \
        ["music refresh: no_provider: no Pandora, YouTube Music or Spotify provider is loaded in Music Assistant"]


def test_the_route_is_post_music_refresh():
    assert any(getattr(r, "path", None) == "/music/refresh" and "POST" in r.methods for r in ts.app.routes)


@pytest.fixture
def ts_spans():
    from tool_service import telemetry as tel
    exp = InMemorySpanExporter()
    was = tel.ENABLED
    tel.enable_for_tests(exp)
    yield exp
    tel.ENABLED = was


def test_the_span_carries_outcome_targets_ms_and_added_counts(ts_spans):
    from tool_service import telemetry as tel
    with tel.root_span("POST /music/refresh"):                        # the request's server span
        _refresh(MA())
    span = next(s for s in ts_spans.get_finished_spans() if s.name == "music.refresh")
    a = dict(span.attributes)
    assert a["music.refresh.outcome"] == "synced"
    assert list(a["music.refresh.targets"]) == ["YouTube Music/playlist", "Pandora/radio"]
    assert a["music.refresh.stations_added"] == 1 and a["music.refresh.playlists_added"] == 0
    assert isinstance(a["music.refresh.ms"], int)


# ── criterion 5: the tool ────────────────────────────────────────────────────

SYNCED = (200, {"outcome": "synced", "ms": 412,
                "targets": [{"provider": "YouTube Music", "media_type": "playlist"},
                            {"provider": "Pandora", "media_type": "radio"}],
                "stations": {"count": 51, "added": ["Hipster Holiday Radio"], "removed": []},
                "playlists": {"count": 21, "added": [], "removed": []}})
REFRESHED = ("[Refreshed YouTube Music playlists and Pandora radio stations in 0.4 s. "
             "Stations added: Hipster Holiday Radio. Playlists added: none. Now 51 stations and 21 playlists.]")
PLAY = _call("play_music", {"query": "Hipster Holiday Radio", "media_type": "radio"}, cid="c2")


def test_the_music_agent_has_it_and_home_and_the_coordinator_do_not():
    assert "refresh_music_library" in MUSIC.tool_names
    assert "refresh_music_library" not in MUSIC.terminal_tools
    for name, agent in agents.AGENTS.items():
        if name != "music":
            assert "refresh_music_library" not in agent.tool_names, name
    assert "refresh_music_library" not in agents.COORDINATOR.tool_names
    assert "refresh_music_library" in tools.TAKES_TURN
    assert "refresh_music_library" not in tools.READ_ONLY_TOOLS     # it writes MA's library


def test_the_definition_takes_no_arguments_and_states_facts():
    d = next(t["function"] for t in tools.TOOL_DEFINITIONS if t["function"]["name"] == "refresh_music_library")
    assert d["parameters"] == {"type": "object", "properties": {}}
    for fact in ("Pandora radio stations", "YouTube Music", "every 12 hours", "may be on neither list",
                 "does not search and plays nothing"):
        assert fact in d["description"], fact


def test_a_refresh_then_a_play_in_one_run():
    model = Model([_call("refresh_music_library", {})], [PLAY])
    svc = ToolService(SYNCED, PLAYED)
    events = _run(MUSIC, model, svc)
    assert [p[0] for p in svc.posts] == ["refresh", "music"]
    assert svc.posts[0][1] is None                                     # no body
    assert _spoken(events) == PLAYED[1]["detail"]
    # Non-terminal: the run went on to a second round, which read the result.
    assert len(model.calls) == 2
    tool_msgs = [m for m in model.calls[1]["messages"] if m["role"] == "tool"]
    assert tool_msgs[-1]["content"] == REFRESHED
    # The system text is not rewritten mid-run (the cached prefix stays).
    assert model.calls[1]["messages"][0] == model.calls[0]["messages"][0]


def test_the_tool_event_carries_the_outcome(caplog):
    model = Model([_call("refresh_music_library", {})], [PLAY])
    with caplog.at_level(logging.INFO, logger="kronk.events"):
        _run(MUSIC, model, ToolService(SYNCED, PLAYED))
    done = [e for e in _events(caplog, "tool_complete") if e["tool"] == "refresh_music_library"]
    assert len(done) == 1 and done[0]["outcome"] == "synced"
    assert all("outcome" not in e for e in _events(caplog, "tool_complete") if e["tool"] == "play_music")


def test_a_second_call_in_one_run_sends_nothing():
    model = Model([_call("refresh_music_library", {})],
                  [_call("refresh_music_library", {"provider": "pandora"}, cid="c3")], [PLAY])
    svc = ToolService(SYNCED, PLAYED)
    events = _run(MUSIC, model, svc)
    assert [p[0] for p in svc.posts] == ["refresh", "music"]
    second = [m for m in model.calls[2]["messages"] if m["role"] == "tool"][-1]["content"]
    assert second == ("[No refresh: the stations and playlists were already refreshed in this request; "
                      "the first result stands.]")
    assert _spoken(events) == PLAYED[1]["detail"]


def test_a_second_call_after_a_refusal_says_so_and_sends_nothing():
    turn = tools.Turn()
    svc = ToolService((200, {"outcome": "capped_window", "reason": "x", "ms": 1}))
    with patch("tools.httpx.AsyncClient", new=svc):
        asyncio.run(tools.execute("refresh_music_library", {}, turn=turn))
        got = asyncio.run(tools.execute("refresh_music_library", {}, turn=turn))
    assert got.text == "[No refresh: refresh_music_library was already called in this request (capped_window).]"
    assert len(svc.posts) == 1


def test_an_exact_repeat_ends_the_run_by_the_loops_duplicate_rule_and_sends_nothing():
    """The same call twice (no arguments both times) is the loop's M43
    duplicate rule, before the Turn: the run ends on its no-answer sentence."""
    model = Model([_call("refresh_music_library", {})], [_call("refresh_music_library", {}, cid="c3")])
    svc = ToolService(SYNCED)
    events = _run(MUSIC, model, svc)
    assert [p[0] for p in svc.posts] == ["refresh"]
    assert _spoken(events) == MUSIC.no_answer


def _tool(answer):
    svc = ToolService(answer)
    with patch("tools.httpx.AsyncClient", new=svc):
        return asyncio.run(tools.execute("refresh_music_library", {}, turn=tools.Turn()))


def test_the_result_names_the_added_names_and_counts():
    got = _tool(SYNCED)
    assert got.text == REFRESHED and not got.failed and got.outcome == "synced"


def test_the_result_says_none_when_nothing_was_added():
    body = json.loads(json.dumps(SYNCED[1]))
    body["stations"]["added"] = []
    got = _tool((200, body))
    assert "Stations added: none. Playlists added: none." in got.text


def test_the_dry_run_result_says_nothing_was_sent():
    got = _tool((200, {"outcome": "dry_run", "ms": 31, "targets": SYNCED[1]["targets"],
                       "stations": {"count": 50, "added": [], "removed": []},
                       "playlists": {"count": 21, "added": [], "removed": []}}))
    assert got.text == ("[Dry run: would have refreshed YouTube Music playlists and Pandora radio stations; "
                        "nothing was sent to Music Assistant (0.0 s). The lists as they are: Stations added: "
                        "none. Playlists added: none. Now 50 stations and 21 playlists.]")


def test_the_timeout_result_says_the_lists_are_as_ma_had_them():
    body = dict(SYNCED[1], outcome="timeout", ms=10250)
    got = _tool((200, body))
    assert got.text.startswith("[Refreshed YouTube Music playlists and Pandora radio stations; Music "
                               "Assistant had not finished after 10.2 s, so these are the lists as it had them then.")
    assert "Hipster Holiday Radio" in got.text


@pytest.mark.parametrize("outcome,reason", [
    ("capped_window", "the last refresh was asked for 3.0 minutes ago; one refresh per 10 "
                      "minutes, next at 9:12 PM"),
    ("capped_busy", "a refresh is already running"),
    ("skipped_running", "Music Assistant is already syncing music_sync_pandora_radio"),
    ("no_provider", "no Pandora, YouTube Music or Spotify provider is loaded in Music Assistant")])
def test_the_result_carries_the_refusals_reason(outcome, reason):
    got = _tool((200, {"outcome": outcome, "reason": reason, "ms": 2}))
    assert got.text == f"[No refresh: {reason}.]" and not got.failed and got.outcome == outcome


def test_the_result_carries_the_errors_cause():
    got = _tool((200, {"outcome": "failed", "cause": "MAError: Insufficient permissions", "ms": 40}))
    assert got.text == "[refresh_music_library error: MAError: Insufficient permissions]"
    assert got.failed and got.outcome == "failed"
    got = _tool((500, {"detail": "Internal Server Error"}))
    assert got.text == "[refresh_music_library error: HTTP 500: Internal Server Error]" and got.failed


def test_the_result_renders_the_routes_own_answer():
    """The route's answer, through the tool's renderer."""
    got = _refresh(MA())
    text = tools.refresh_text(got)
    assert "Stations added: Hipster Holiday Radio. Playlists added: none. Now 3 stations and 1 playlist." in text
