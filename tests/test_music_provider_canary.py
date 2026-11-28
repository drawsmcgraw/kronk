"""Work item M39: the music canary's failure message carries MA's own error.

Drives scripts/music_provider_canary.sh with its test hooks: the HA "is
YouTube playing" check, the MA probe and the push are stubbed by env vars,
and `docker` / `curl` on PATH are replaced by stubs that fail, so a run
never reaches Docker, HA or a phone. No sockets.
"""
import json
import os
import stat
import subprocess


REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(REPO_ROOT, "scripts", "music_provider_canary.sh")

COOKIE_HINT = "YouTube: paste a fresh cookie"
# The yt-dlp error shape from the 2026-11-27 outage
# (INCIDENT_2026-11-27_ytmusic_challenge_solver.md): not a cookie problem.
CHALLENGE_ERR = (
    'ERROR: [youtube] dQw4w9WgXcQ: Requested format is not available. '
    '[jsc] Error solving 2 challenge requests using "deno" provider: Error running '
    'deno process (returncode: 1): error: Uncaught (in promise) TypeError: '
    'a.addOnDisposeCallback is not a function. Use --cookies-from-browser or '
    '--cookies for the authentication.'
)
COOKIE_ERR = (
    "Your YouTube Music cookies have expired. Reconfigure this provider with "
    "fresh cookies, and close the browser window you exported them from right away."
)
ALL_UP = {"ytmusic": True, "pandora": True, "filesystem_local": True}


def _write_exec(path, body):
    with open(path, "w") as f:
        f.write("#!/usr/bin/env bash\n" + body)
    os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)


def run_canary(tmp_path, probe):
    """Run the script with `probe` as the probe's JSON line.

    Returns (exit code, stdout, list of push calls as [tag, title, msg]).
    """
    bindir = tmp_path / "bin"
    bindir.mkdir()
    marker = tmp_path / "forbidden_calls"
    for tool in ("docker", "curl"):
        _write_exec(bindir / tool, f'echo "{tool} $*" >> "{marker}"; exit 99\n')
    probe_file = tmp_path / "probe.json"
    probe_file.write_text(json.dumps(probe) + "\n")
    pushes = tmp_path / "pushes.jsonl"
    notify = tmp_path / "notify.sh"
    _write_exec(
        notify,
        f'jq -cn --arg a "$1" --arg b "$2" --arg c "$3" \'[$a,$b,$c]\' >> "{pushes}"\n',
    )
    env = {
        "PATH": f"{bindir}:{os.environ['PATH']}",
        "HOME": str(tmp_path),
        "KRONK_REPO_DIR": REPO_ROOT,
        "HA_TOKEN": "test-token-not-real",
        "STATE_FILE": str(tmp_path / "state" / "music_canary.json"),
        "MUSIC_CANARY_PLAYING_CMD": "echo 0",
        "MUSIC_CANARY_PROBE_CMD": f"cat {probe_file}",
        "MUSIC_CANARY_NOTIFY_CMD": str(notify),
    }
    p = subprocess.run(["bash", SCRIPT], env=env, capture_output=True, text=True, timeout=30)
    assert not marker.exists(), marker.read_text()
    calls = [json.loads(l) for l in pushes.read_text().splitlines()] if pushes.exists() else []
    return p.returncode, p.stdout + p.stderr, calls


def fail_line(out):
    lines = [l for l in out.splitlines() if "music-canary: FAIL: " in l]
    assert len(lines) == 1, out
    return lines[0]


def test_provider_down_with_error_text_in_fail_line_and_push(tmp_path):
    err = "Authentication failed: invalid partner credentials"
    code, out, calls = run_canary(tmp_path, {
        "available": {"ytmusic": True, "pandora": False, "filesystem_local": True},
        "errors": {"pandora": [{"code": 6, "message": err}]},
        "reload_error": None,
    })
    assert code == 1, out
    line = fail_line(out)
    assert f"pandora: {err}" in line
    assert len(calls) == 1
    tag, title, msg = calls[0]
    assert tag == "music-canary" and title == "Kronk music provider down"
    assert f"pandora: {err}" in msg
    # The YouTube cookie hint belongs to ytmusic only.
    assert COOKIE_HINT not in msg


def test_cookie_error_keeps_cookie_hint(tmp_path):
    code, out, calls = run_canary(tmp_path, {
        "available": {"ytmusic": False, "pandora": True, "filesystem_local": True},
        "errors": {"ytmusic": [{"code": 6, "message": COOKIE_ERR}]},
        "reload_error": None,
    })
    assert code == 1, out
    assert COOKIE_HINT in fail_line(out)
    (msg,) = [c[2] for c in calls]
    assert "ytmusic: Your YouTube Music cookies have expired." in msg
    assert COOKIE_HINT in msg


def test_non_cookie_error_drops_cookie_hint_and_is_cut(tmp_path):
    code, out, calls = run_canary(tmp_path, {
        "available": {"ytmusic": False, "pandora": True, "filesystem_local": True},
        "errors": {"ytmusic": [{"code": 999, "message": CHALLENGE_ERR}]},
        "reload_error": None,
    })
    assert code == 1, out
    line = fail_line(out)
    (msg,) = [c[2] for c in calls]
    for text in (line, msg):
        assert COOKIE_HINT not in text
        assert "ytmusic: ERROR: [youtube] dQw4w9WgXcQ: Requested format is not available." in text
    # Cut to ERR_MAX (160) characters, ellipsis included; the full text is logged.
    reason = msg.split("ytmusic: ", 1)[1].rstrip(".")
    assert len(reason) == 160 and reason.endswith("…"), reason
    assert "a.addOnDisposeCallback is not a function" in out


def test_no_error_text_says_ma_gave_no_reason(tmp_path):
    code, out, calls = run_canary(tmp_path, {
        "available": {"ytmusic": True, "pandora": True},
        "errors": {"filesystem_local": []},
        "reload_error": None,
    })
    assert code == 1, out
    assert "filesystem_local: MA gave no reason" in fail_line(out)
    (msg,) = [c[2] for c in calls]
    assert "filesystem_local: MA gave no reason" in msg
    assert COOKIE_HINT not in msg


def test_all_providers_up_pass_exit_0(tmp_path):
    code, out, calls = run_canary(tmp_path, {
        "available": ALL_UP, "errors": {}, "reload_error": None,
    })
    assert code == 0, out
    assert any(l.endswith("music-canary: PASS") for l in out.splitlines()), out
    assert "FAIL" not in out
    assert calls == []
    state = json.loads((tmp_path / "state" / "music_canary.json").read_text())
    assert state["result"] == "pass"
