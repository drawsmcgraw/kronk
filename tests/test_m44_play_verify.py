"""Work item M44 step 2: the play verify's cadence (docs/sprint/M44-step2-criteria.md).

_play_verified_inner reads each target's state as soon as play_media
returns, then every verify.poll_s (config/music.yaml, 0.25) until
verify.timeout_s. Before, it slept a fixed second before every read, and
every verified play on production was seen on that first read (verify_lag
p50 1,003 ms).

A fake clock drives the loop: the event loop's time() reads it and
asyncio.sleep advances it. HA is stubbed (_get_state, ha_call_service); no
sockets.
"""
import asyncio
import shutil
import types
from pathlib import Path
from unittest.mock import patch

import pytest

from tool_service import config_loader
from tool_service import main as ts

REPO = Path(__file__).resolve().parent.parent
CONFIG = REPO / "config"

KITCHEN = "media_player.kitchen_ma"
BASEMENT = "media_player.basement_ma"
RESOLVE = "Could not resolve ['zxqv radio'] to playable media item"
MA_MSG = "Playback failed for Portishead Radio - no more tracks available"


def _state(playing: bool, title: str) -> dict:
    return {"state": "playing" if playing else "idle",
            "attributes": {"media_title": title, "media_content_id": f"ytmusic://track/{title}"}}


class Rig:
    """A fake clock and stubbed players. `starts_at`: clock time (seconds
    after the play call returns) at which each target plays the new item;
    None never. `before`: what each target plays before the call."""

    def __init__(self, entities, starts_at=None, before=None, fail=None):
        self.t = 0.0
        self.entities = entities
        self.starts_at = starts_at or {}
        self.before = before or {}
        self.fail = fail
        self.called = False
        self.reads: list[tuple[str, float]] = []     # (entity, clock) after the call
        self.sleeps: list[float] = []

    async def get_state(self, client, headers, entity):
        if not self.called:                           # the before-read
            b = self.before.get(entity)
            return _state(b is not None, b or "Glory Box")
        self.reads.append((entity, self.t))
        at = self.starts_at.get(entity)
        if at is not None and self.t >= at:
            return _state(True, "new item")
        b = self.before.get(entity)
        return _state(b is not None, b or "Glory Box")

    async def call(self, domain, service, service_data=None, target=None):
        assert (domain, service) == ("music_assistant", "play_media")
        self.called = True                            # the clock is 0 when it returns
        if self.fail:
            raise ts.HAServiceError(self.fail)

    async def sleep(self, secs):
        self.sleeps.append(secs)
        self.t += secs

    def run(self, timeout_s=8, poll_s=0.25):
        seen: dict = {}
        loop = asyncio.new_event_loop()
        loop.time = lambda: self.t                    # the loop's clock is the fake one
        verify = config_loader.current().music.verify
        try:
            with patch.object(ts, "_get_state", new=self.get_state), \
                 patch.object(ts, "ha_call_service", new=self.call), \
                 patch.object(ts.asyncio, "sleep", new=self.sleep), \
                 patch.object(verify, "timeout_s", timeout_s), \
                 patch.object(verify, "poll_s", poll_s):
                started, failure = loop.run_until_complete(
                    ts._play_verified_inner(None, {}, self.entities, {"media_id": "x"}, seen))
        finally:
            loop.close()
        return types.SimpleNamespace(started=started, failure=failure, seen=seen, t=self.t)


def test_a_player_already_playing_the_new_item_is_seen_with_no_sleep():
    rig = Rig([KITCHEN], starts_at={KITCHEN: 0})
    r = rig.run()
    assert r.started[0] == KITCHEN and r.failure is None
    assert rig.sleeps == [] and r.t == 0
    assert rig.reads == [(KITCHEN, 0)]


def test_a_player_that_starts_0_6_s_after_the_call_is_seen_at_0_75_not_1():
    rig = Rig([KITCHEN], starts_at={KITCHEN: 0.6})
    r = rig.run()
    assert r.started[0] == KITCHEN and r.failure is None
    assert 0.5 <= r.t <= 0.75 and r.t == 0.75
    assert rig.sleeps == [0.25, 0.25, 0.25]
    assert [t for _, t in rig.reads] == [0, 0.25, 0.5, 0.75]


def test_a_player_that_never_changes_ends_at_timeout_s_with_no_start():
    rig = Rig([KITCHEN])
    r = rig.run(timeout_s=8)
    assert (r.started, r.failure) == (None, None)    # play_music speaks _no_start_sentence
    assert r.t == 8 and rig.reads[-1] == (KITCHEN, 8)
    assert "within 8s" in ts._no_start_sentence("the Kitchen speaker")


def test_the_last_read_lands_on_the_deadline_whatever_poll_s_is():
    rig = Rig([KITCHEN])
    r = rig.run(timeout_s=3, poll_s=2)
    assert r.started is None and r.t == 3
    assert [t for _, t in rig.reads] == [0, 2, 3]


def test_the_same_item_is_still_accepted_at_the_deadline():
    rig = Rig([KITCHEN], before={KITCHEN: "Jazz Radio"})   # asked for what is playing
    r = rig.run(timeout_s=8)
    assert r.started[0] == KITCHEN and r.started[1]["attributes"]["media_title"] == "Jazz Radio"
    assert r.failure is None and r.seen == {"same_item": True}
    assert r.t == 8


def test_a_resolve_miss_makes_no_state_read():
    rig = Rig([KITCHEN], fail=RESOLVE)
    r = rig.run()
    assert (r.started, r.failure) == (None, RESOLVE)
    assert rig.reads == [] and rig.sleeps == []


def test_a_failed_call_that_plays_anyway_is_still_seen():
    rig = Rig([KITCHEN], starts_at={KITCHEN: 0.3}, fail=MA_MSG)
    r = rig.run()
    assert r.started[0] == KITCHEN and r.failure == MA_MSG and r.t == 0.5


def test_state_reads_per_target_stay_at_most_one_per_poll_s():
    rig = Rig([KITCHEN, BASEMENT])
    r = rig.run(timeout_s=8, poll_s=0.25)
    assert r.started is None and r.t == 8
    for entity in (KITCHEN, BASEMENT):
        times = [t for e, t in rig.reads if e == entity]
        assert len(times) == 8 / 0.25 + 1                  # 0, 0.25, ..., 8
        assert all(b - a >= 0.25 for a, b in zip(times, times[1:]))
        for start in range(8):                             # any one-second window
            assert len([t for t in times if start <= t < start + 1]) <= 1 / 0.25


def test_the_rollback_value_restores_a_read_a_second():
    rig = Rig([KITCHEN], starts_at={KITCHEN: 0.6})
    r = rig.run(poll_s=1)
    assert r.t == 1 and rig.sleeps == [1]
    assert [t for _, t in rig.reads] == [0, 1]


def test_only_the_play_verify_reads_poll_s():
    """Scope: the pause/resume/volume and skip verify loops and the shuffle
    settle keep their one-second sleep (the next candidate)."""
    src = (REPO / "tool_service" / "main.py").read_text()
    assert src.count("music.verify.poll_s") == 1
    assert src.count("await asyncio.sleep(1)") == 3


# ── the config key (criterion 2) ─────────────────────────────────────────────

@pytest.fixture
def cfgdir(tmp_path, monkeypatch):
    d = tmp_path / "config"
    shutil.copytree(CONFIG, d)
    monkeypatch.setenv("KRONK_CONFIG_DIR", str(d))
    config_loader.start()
    yield d
    monkeypatch.setenv("KRONK_CONFIG_DIR", str(CONFIG))
    config_loader.start()


def _problems(cfgdir, text):
    (cfgdir / "music.yaml").write_text(text)
    with pytest.raises(config_loader.ConfigInvalid) as e:
        config_loader.load(cfgdir)
    return [(p.file, p.line, p.message) for p in e.value.problems]


def test_shipped_poll_s_equals_the_builtin_default():
    assert config_loader.load(CONFIG).music.verify.poll_s == config_loader.Verify().poll_s == 0.25
    assert config_loader.defaults().music.verify.poll_s == 0.25


def test_a_file_without_the_key_runs_on_the_default(cfgdir):
    (cfgdir / "music.yaml").write_text("verify:\n  timeout_s: 8\n")
    assert config_loader.load(cfgdir).music.verify.poll_s == 0.25


@pytest.mark.parametrize("value,message", [
    ("0", "verify.poll_s: Input should be greater than 0"),
    ("-0.25", "verify.poll_s: Input should be greater than 0"),
    ("2.5", "verify.poll_s: Input should be less than or equal to 2"),
    ("'0.25'", "verify.poll_s: Input should be a number"),
])
def test_a_bad_poll_s_is_refused_with_file_and_line(cfgdir, value, message):
    ((f, line, msg),) = _problems(cfgdir, f"# c\nverify:\n  timeout_s: 8\n  poll_s: {value}\n")
    assert (f, line) == ("music.yaml", 4)
    assert msg.startswith(message), msg


def test_the_rollback_value_loads_and_reload_names_the_change(cfgdir):
    m = cfgdir / "music.yaml"
    m.write_text(m.read_text().replace("poll_s: 0.25", "poll_s: 1"))
    assert config_loader.reload() == {"ok": True, "changed": ["music.yaml:verify.poll_s: 0.25 -> 1"]}
    assert config_loader.current().music.verify.poll_s == 1
