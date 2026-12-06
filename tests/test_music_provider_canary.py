"""The music canary (scripts/music_provider_canary.sh, work items M39, M50).

M39: the failure message carries MA's own error. M50: the canary changes
nothing in Music Assistant (no provider reload or any other state-changing
command) and checks the YouTube cookie with a separate probe
(scripts/lib/ytmusic_cookie_probe.py).

The script tests drive it with its test hooks: MA's state, MA's log, the
cookie probe and the push are stubbed by env vars, and `docker` / `curl` on
PATH are replaced by stubs that fail, so a run never reaches Docker, HA or a
phone. The one test without hooks swaps in a `docker` stub that records
what the script would send. The probe tests load the probe module with fake
`yt_dlp` and `cryptography.fernet` modules. No sockets; every value is fake.
"""
import contextlib
import importlib.util
import io
import json
import os
import re
import stat
import subprocess
import sys
import time
import types


REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(REPO_ROOT, "scripts", "music_provider_canary.sh")
PROBE = os.path.join(REPO_ROOT, "scripts", "lib", "ytmusic_cookie_probe.py")

COOKIE_HINT = "YouTube: paste a fresh cookie"
RESTART = "MA restart needed"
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
# MA's last_error on 2026-12-06 (INVESTIGATION_2026-12-06_ytmusic_down.md).
UNPLAYABLE_ERR = (
    "ERROR: [youtube] dQw4w9WgXcQ: Requested format is not available. "
    "Use --list-formats for a list of available formats"
)
# MA's warning as docker logs prints it, colour codes included.
UPDATED_LOG = (
    "\x1b[33m2026-12-06 07:01:33.389 WARNING (MainThread) [music_assistant.ytmusic] "
    "yt-dlp was updated from 2026.11.23 to 2026.12.06, restart the server to use "
    "the new version\x1b[0m\n"
)
ALL_UP = {"ytmusic": True, "pandora": True, "filesystem_local": True}
YT_DOWN = {"ytmusic": False, "pandora": True, "filesystem_local": True}
PREMIUM = {"ran": True, "format": "141", "premium": True, "had_login": True,
           "login_lost": False, "cookie_warning": False, "error": None,
           "warnings": [], "ytdlp": "2026.12.06", "ejs": "0.9.0"}
SIGNED_OUT = dict(PREMIUM, format="140", premium=False, login_lost=True, cookie_warning=True,
                  warnings=["The provided YouTube account cookies are no longer valid."])


def _write_exec(path, body):
    with open(path, "w") as f:
        f.write("#!/usr/bin/env bash\n" + body)
    os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)


def _hook(tmp_path, name, text):
    """A hook command that prints `text` (written to a file, so no quoting)."""
    f = tmp_path / name
    f.write_text(text)
    return f"cat {f}"


def run_canary(tmp_path, ma, probe=PREMIUM, ma_log="", state=None, probe_cmd=None, ma_cmd=None):
    """Run the script with stubbed MA state, MA log and cookie probe.

    `ma` and `probe` are dicts printed as JSON lines; `probe_cmd` replaces
    the probe hook outright, `ma_cmd` the MA hook. Returns (exit code, output, push calls as
    [tag, title, msg], state dict).
    """
    bindir = tmp_path / "bin"
    bindir.mkdir()
    marker = tmp_path / "forbidden_calls"
    for tool in ("docker", "curl"):
        _write_exec(bindir / tool, f'echo "{tool} $*" >> "{marker}"; exit 99\n')
    pushes = tmp_path / "pushes.jsonl"
    notify = tmp_path / "notify.sh"
    _write_exec(
        notify,
        f'jq -cn --arg a "$1" --arg b "$2" --arg c "$3" \'[$a,$b,$c]\' >> "{pushes}"\n',
    )
    state_file = tmp_path / "state" / "music_canary.json"
    if state is not None:
        state_file.parent.mkdir()
        state_file.write_text(json.dumps(state))
    env = {
        "PATH": f"{bindir}:{os.environ['PATH']}",
        "HOME": str(tmp_path),
        "KRONK_REPO_DIR": REPO_ROOT,
        "HA_TOKEN": "test-token-not-real",
        "STATE_FILE": str(state_file),
        "MUSIC_CANARY_MA_CMD": ma_cmd or _hook(tmp_path, "ma.json", json.dumps(ma) + "\n"),
        "MUSIC_CANARY_LOG_CMD": _hook(tmp_path, "ma.log", ma_log),
        "MUSIC_CANARY_PROBE_CMD": probe_cmd or _hook(tmp_path, "probe.json", json.dumps(probe) + "\n"),
        "MUSIC_CANARY_NOTIFY_CMD": str(notify),
    }
    p = subprocess.run(["bash", SCRIPT], env=env, capture_output=True, text=True, timeout=30)
    assert not marker.exists(), marker.read_text()
    calls = [json.loads(l) for l in pushes.read_text().splitlines()] if pushes.exists() else []
    st = json.loads(state_file.read_text()) if state_file.exists() else None
    return p.returncode, p.stdout + p.stderr, calls, st


def fail_line(out):
    lines = [l for l in out.splitlines() if "music-canary: FAIL: " in l]
    assert len(lines) == 1, out
    return lines[0]


# --- M50: no side effects ----------------------------------------------------

STATE_CHANGING = re.compile(
    r"reload|reconfigure|/save|/remove|players/cmd|player_queues|restart", re.IGNORECASE)
MA_READS = {"providers", "config/providers", "config/providers/get"}


def test_never_sends_a_state_changing_ma_command(tmp_path):
    """Without hooks, record every docker call and what it would send to MA.

    Fails on the pre-M50 script, which sent config/providers/reload.
    """
    bindir = tmp_path / "bin"
    bindir.mkdir()
    calls = tmp_path / "docker_calls"
    calls.mkdir()
    # Each call: argv in N.argv, stdin in N.stdin; inspect answers a start time,
    # everything else fails, as if Docker were down.
    _write_exec(bindir / "docker", f'''
n=$(ls "{calls}" | wc -l)
printf '%s\\n' "$@" > "{calls}/$n.argv"
if [ "$1" = exec ]; then cat > "{calls}/$n.stdin"; fi
if [ "$1" = inspect ]; then echo 2026-11-27T20:56:10.091494125Z; exit 0; fi
exit 1
''')
    _write_exec(bindir / "curl", f'echo "curl $*" >> "{tmp_path}/curl_calls"; exit 99\n')
    notify = tmp_path / "notify.sh"
    _write_exec(notify, "exit 0\n")
    env = {
        "PATH": f"{bindir}:{os.environ['PATH']}",
        "HOME": str(tmp_path),
        "KRONK_REPO_DIR": REPO_ROOT,
        "HA_TOKEN": "test-token-not-real",
        "STATE_FILE": str(tmp_path / "state.json"),
        # The pre-M50 script skipped everything when this printed non-zero.
        "MUSIC_CANARY_PLAYING_CMD": "echo 0",
        "MUSIC_CANARY_NOTIFY_CMD": str(notify),
    }
    p = subprocess.run(["bash", SCRIPT], env=env, capture_output=True, text=True, timeout=60)
    out = p.stdout + p.stderr
    assert not (tmp_path / "curl_calls").exists()
    argvs = {f.stem: f.read_text().split("\n") for f in calls.glob("*.argv")}
    stdins = {f.stem: f.read_text() for f in calls.glob("*.stdin")}
    assert argvs, out
    for n, argv in argvs.items():
        assert argv[0] in ("exec", "inspect", "logs"), argv
        assert not {"restart", "stop", "kill", "compose", "rm", "cp", "update"} & set(argv), argv
    # The MA client call: read commands only, nothing that changes state.
    ma_calls = [s for s in stdins.values() if "ma_command" in s]
    assert len(ma_calls) == 1, stdins.keys()
    sent = re.findall(r'(?:ma_command|read)\(\s*"([^"]+)"', ma_calls[0])
    assert "providers" in sent, sent
    assert set(sent) <= MA_READS, sent
    assert not STATE_CHANGING.search(ma_calls[0]), STATE_CHANGING.search(ma_calls[0])
    # The cookie probe: a separate python in MA's container, isolated, no bytecode, no installs.
    (probe_n,) = [n for n, a in argvs.items() if "music-assistant-server" in a and a[0] == "exec"]
    assert {"-I", "-B"} <= set(argvs[probe_n]), argvs[probe_n]
    probe_src = stdins[probe_n]
    assert probe_src == open(PROBE).read()
    for bad in ("pip install", "install_package", "uv pip", "subprocess", "_update_setup_data",
                "settings.json\", \"w", "ma_command"):
        assert bad not in probe_src, bad
    assert '"cachedir": False' in probe_src
    # MA's log is read with --since its start.
    (log_n,) = [n for n, a in argvs.items() if a[0] == "logs"]
    assert argvs[log_n][:3] == ["logs", "--since", "2026-11-27T20:56:10.091494125Z"], argvs[log_n]


# --- Outcomes ------------------------------------------------------------------

def test_pass_exit_0(tmp_path):
    code, out, calls, st = run_canary(tmp_path, {"available": ALL_UP, "errors": {}})
    assert code == 0, out
    assert any(l.endswith("music-canary: PASS") for l in out.splitlines()), out
    assert "format=141 premium=true" in out
    assert "FAIL" not in out
    assert calls == []
    assert st["result"] == "pass"


def test_cookie_dead_while_ma_says_available(tmp_path):
    """The case the canary exists for: signed-out streams, provider 'available'."""
    code, out, calls, st = run_canary(tmp_path, {"available": ALL_UP, "errors": {}}, probe=SIGNED_OUT)
    assert code == 1, out
    line = fail_line(out)
    assert "ytmusic: cookie check: YouTube says the cookies are no longer valid (format 140, not Premium 141)" in line
    assert COOKIE_HINT in line and RESTART not in line
    (msg,) = [c[2] for c in calls]
    assert COOKIE_HINT in msg
    assert st["causes"] == ["cookie-dead"] and st["failing"] == "ytmusic"


def test_cookie_error_from_ma_keeps_cookie_hint(tmp_path):
    code, out, calls, _ = run_canary(tmp_path, {
        "available": YT_DOWN,
        "errors": {"ytmusic": [{"code": 6, "message": COOKIE_ERR}]},
    }, probe=SIGNED_OUT)
    assert code == 1, out
    assert COOKIE_HINT in fail_line(out)
    (msg,) = [c[2] for c in calls]
    assert "ytmusic: Your YouTube Music cookies have expired." in msg
    assert COOKIE_HINT in msg
    assert RESTART not in msg


def test_restart_needed_from_ma_log(tmp_path):
    """2026-12-06: yt-dlp upgraded in place, MA's provider down, cookie fine."""
    code, out, calls, st = run_canary(tmp_path, {
        "available": YT_DOWN,
        "errors": {"ytmusic": [{"code": 13, "message": UNPLAYABLE_ERR}]},
    }, ma_log="2026-12-06 07:01:30 INFO something else\n" + UPDATED_LOG)
    assert code == 1, out
    line = fail_line(out)
    (msg,) = [c[2] for c in calls]
    for text in (line, msg):
        assert ("MA restart needed: yt-dlp was updated in place from 2026.11.23 to 2026.12.06; "
                "MA needs a restart (Drew's step).") in text
        assert COOKIE_HINT not in text
        assert "ytmusic: ERROR: [youtube] dQw4w9WgXcQ: Requested format is not available." in text
    assert st["causes"] == ["restart-needed"]


def test_restart_needed_when_probe_passes_and_ma_is_down(tmp_path):
    code, out, calls, st = run_canary(tmp_path, {"available": YT_DOWN, "errors": {"ytmusic": []}})
    assert code == 1, out
    (msg,) = [c[2] for c in calls]
    assert "ytmusic: MA gave no reason." in msg
    assert ("MA restart needed: the cookie check passes but MA's provider is down; "
            "MA needs a restart (Drew's step).") in msg
    assert COOKIE_HINT not in msg


def test_update_warning_with_ytmusic_up_is_a_note_not_a_failure(tmp_path):
    code, out, calls, _ = run_canary(tmp_path, {"available": ALL_UP, "errors": {}}, ma_log=UPDATED_LOG)
    assert code == 0, out
    assert "NOTE: yt-dlp was updated in place from 2026.11.23 to 2026.12.06" in out
    assert calls == []


def test_pandora_down_with_error_text_in_fail_line_and_push(tmp_path):
    err = "Authentication failed: invalid partner credentials"
    code, out, calls, st = run_canary(tmp_path, {
        "available": {"ytmusic": True, "pandora": False, "filesystem_local": True},
        "errors": {"pandora": [{"code": 6, "message": err}]},
    })
    assert code == 1, out
    line = fail_line(out)
    assert f"pandora: {err}" in line
    assert len(calls) == 1
    tag, title, msg = calls[0]
    assert tag == "music-canary" and title == "Kronk music provider down"
    assert f"pandora: {err}" in msg
    # The YouTube cookie hint belongs to ytmusic only.
    assert COOKIE_HINT not in msg and RESTART not in msg
    assert st["causes"] == ["pandora-down"]


def test_filesystem_down_no_error_text_says_ma_gave_no_reason(tmp_path):
    code, out, calls, _ = run_canary(tmp_path, {
        "available": {"ytmusic": True, "pandora": True},
        "errors": {"filesystem_local": []},
    })
    assert code == 1, out
    assert "filesystem_local: MA gave no reason" in fail_line(out)
    (msg,) = [c[2] for c in calls]
    assert "filesystem_local: MA gave no reason" in msg
    assert COOKIE_HINT not in msg


def test_non_cookie_error_drops_cookie_hint_and_is_cut(tmp_path):
    code, out, calls, _ = run_canary(tmp_path, {
        "available": YT_DOWN,
        "errors": {"ytmusic": [{"code": 999, "message": CHALLENGE_ERR}]},
    }, probe=dict(PREMIUM, format=None, premium=False, error=CHALLENGE_ERR))
    assert code == 1, out
    line = fail_line(out)
    (msg,) = [c[2] for c in calls]
    for text in (line, msg):
        assert COOKIE_HINT not in text and RESTART not in text
        assert "ytmusic: ERROR: [youtube] dQw4w9WgXcQ: Requested format is not available." in text
    # Cut to ERR_MAX (160) characters, ellipsis included; the full text is logged.
    reason = msg.split("ytmusic: ", 1)[1].rstrip(".")
    assert len(reason) == 160 and reason.endswith("…"), reason
    assert "a.addOnDisposeCallback is not a function" in out


def test_probe_could_not_run_is_a_failure(tmp_path):
    code, out, calls, st = run_canary(
        tmp_path, {"available": ALL_UP, "errors": {}},
        probe_cmd="echo 'Error response from daemon: container is not running' >&2; exit 1")
    assert code == 1, out
    line = fail_line(out)
    assert ("ytmusic: cookie check could not run: no result (exit 1): "
            "Error response from daemon: container is not running") in line
    assert COOKIE_HINT not in line and RESTART not in line
    assert len(calls) == 1
    assert st["causes"] == ["probe-failed"]


def test_probe_reports_its_own_failure(tmp_path):
    code, out, calls, _ = run_canary(
        tmp_path, {"available": ALL_UP, "errors": {}},
        probe={"ran": False, "error": "KeyError: 'ytmusic--kGmHoQDn'"})
    assert code == 1, out
    assert "ytmusic: cookie check could not run: KeyError: 'ytmusic--kGmHoQDn'" in fail_line(out)


def test_ma_read_failure_names_it_and_claims_no_restart(tmp_path):
    code, out, calls, st = run_canary(
        tmp_path, None, ma_cmd="echo 'MAError: cannot connect to MA' >&2; exit 1")
    assert code == 1, out
    line = fail_line(out)
    for d in ("ytmusic", "pandora", "filesystem_local"):
        assert f"{d}: MA read failed: MAError: cannot connect to MA" in line
    # The probe passed, but MA was never read: no restart claim.
    assert RESTART not in line and COOKIE_HINT not in line
    assert len(calls) == 1


def test_push_cooldown_holds(tmp_path):
    code, out, calls, st = run_canary(
        tmp_path, {"available": YT_DOWN, "errors": {"ytmusic": []}}, ma_log=UPDATED_LOG,
        state={"result": "fail", "first_dead": "2026-12-06", "last_alert": int(time.time()) - 3600})
    assert code == 1, out
    assert calls == []
    assert "push held: last push 60 min ago, cooldown 24 h" in out
    assert "(first seen 2026-12-06)" in fail_line(out)
    assert st["first_dead"] == "2026-12-06"


# --- The probe module ----------------------------------------------------------

FAKE_KEY = "fake-fernet-key-not-real"
FAKE_COOKIE = ("LOGIN_INFO=fakelogininfovalue; __Secure-3PAPISID=fakesapisidvalue; "
               "SID=fakesidvalue123")


def load_probe():
    spec = importlib.util.spec_from_file_location("ytmusic_cookie_probe", PROBE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class _Cookie:
    def __init__(self, name):
        self.name = name


def fake_yt_dlp(fmt="141", clear_login=False, warn=None, raise_msg=None):
    """A yt_dlp stand-in: one extraction with the given outcome."""
    mod = types.ModuleType("yt_dlp")

    class DownloadError(Exception):
        pass

    mod.utils = types.SimpleNamespace(DownloadError=DownloadError)
    mod.version = types.SimpleNamespace(__version__="2026.12.06")
    seen = {}

    class YoutubeDL:
        def __init__(self, opts):
            seen["opts"] = opts
            names = re.findall(r"\t(\S+)\t\S+\n", opts["cookiefile"].getvalue())
            self.cookiejar = [_Cookie(n) for n in names]

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def extract_info(self, url, download):
            seen["url"] = url
            if warn:
                seen["opts"]["logger"].warning(warn)
            if clear_login:
                self.cookiejar = [c for c in self.cookiejar if c.name != "LOGIN_INFO"]
            if raise_msg:
                raise DownloadError(raise_msg)
            return {"formats": [{"format_id": fmt}]}

        def build_format_selector(self, spec):
            seen["selector"] = spec
            return lambda ctx: iter(ctx["formats"][:1])

    mod.YoutubeDL = YoutubeDL
    return mod, seen


def test_probe_uses_the_providers_options_and_finds_premium():
    probe = load_probe()
    yt, seen = fake_yt_dlp("141")
    netscape, values = probe.to_netscape(FAKE_COOKIE)
    result = {"ran": False, "format": None, "error": None}
    probe.run_probe(yt, netscape, "http://127.0.0.1:4416", probe.Scrubber(), result)
    assert result["premium"] is True and result["had_login"] and not result["login_lost"]
    assert seen["url"] == "https://music.youtube.com/watch?v=dQw4w9WgXcQ"
    assert seen["selector"] == "m4a/bestaudio"
    opts = seen["opts"]
    assert opts["cachedir"] is False
    assert isinstance(opts["cookiefile"], io.StringIO)
    assert opts["extractor_args"] == {
        "youtubepot-bgutilhttp": {"base_url": ["http://127.0.0.1:4416"]},
        "youtube": {"skip": ["translated_subs", "dash"], "player_client": ["web_music"]},
    }


def test_probe_cookie_dead_signals():
    probe = load_probe()
    yt, _ = fake_yt_dlp("140", clear_login=True,
                        warn="The provided YouTube account cookies are no longer valid. They have likely been rotated")
    netscape, _ = probe.to_netscape(FAKE_COOKIE)
    result = {"ran": False, "format": None, "error": None}
    probe.run_probe(yt, netscape, "http://x", probe.Scrubber(), result)
    assert result["format"] == "140" and result["premium"] is False
    assert result["login_lost"] is True and result["cookie_warning"] is True


def test_probe_main_never_prints_a_secret(tmp_path, monkeypatch):
    """Secrets in yt-dlp's error and warnings come out redacted; key and cookie never."""
    probe = load_probe()
    leak = f"bad cookie SID=fakesidvalue123 in {FAKE_COOKIE} key {FAKE_KEY}"
    yt, _ = fake_yt_dlp(raise_msg=leak, warn="warning about fakesapisidvalue")
    fernet_mod = types.ModuleType("cryptography.fernet")

    class Fernet:
        def __init__(self, key):
            assert key == FAKE_KEY.encode()

        def decrypt(self, token):
            return token[::-1]  # the fake "cipher": reversed text

    fernet_mod.Fernet = Fernet
    monkeypatch.setitem(sys.modules, "cryptography", types.ModuleType("cryptography"))
    monkeypatch.setitem(sys.modules, "cryptography.fernet", fernet_mod)
    monkeypatch.setitem(sys.modules, "yt_dlp", yt)
    settings = {
        "encryption_key": FAKE_KEY,
        "providers": {"ytmusic--test": {"setup_data": {
            "cookie": "_encrypted_" + FAKE_COOKIE[::-1],
            "po_token_server_url": "http://127.0.0.1:4416",
        }}},
    }
    path = tmp_path / "settings.json"
    path.write_text(json.dumps(settings))
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        probe.main(["-", "ytmusic--test", str(path)])
    out = buf.getvalue()
    result = json.loads(out)
    assert result["ran"] is True and result["premium"] is False
    assert result["ytdlp"] == "2026.12.06"
    assert "<redacted>" in result["error"] and "<redacted>" in result["warnings"][0]
    for secret in (FAKE_KEY, FAKE_COOKIE, FAKE_COOKIE[::-1], "fakelogininfovalue",
                   "fakesapisidvalue", "fakesidvalue123"):
        assert secret not in out, secret


def test_probe_main_reports_a_missing_provider_without_secrets(tmp_path, monkeypatch):
    probe = load_probe()
    fernet_mod = types.ModuleType("cryptography.fernet")
    fernet_mod.Fernet = lambda key: types.SimpleNamespace(decrypt=lambda t: t)
    monkeypatch.setitem(sys.modules, "cryptography", types.ModuleType("cryptography"))
    monkeypatch.setitem(sys.modules, "cryptography.fernet", fernet_mod)
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"encryption_key": FAKE_KEY, "providers": {}}))
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        probe.main(["-", "ytmusic--gone", str(path)])
    result = json.loads(buf.getvalue())
    assert result["ran"] is False
    assert result["error"] == "KeyError: 'ytmusic--gone'"
    assert FAKE_KEY not in buf.getvalue()
