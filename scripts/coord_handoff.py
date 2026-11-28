#!/usr/bin/env python3
"""Clear the coordinator's Claude Code session between work items and resume
it (work item M41, docs/sprint/M41-criteria.md,
docs/features/coordinator-handoff.md). Run on the host.

    coord_handoff.py arm [--reason T] [--db PATH] [--unit NAME] [--delay S] [--prompt T]
    coord_handoff.py fire [--wait-limit S] [--interval S] [--settle S] [--clear-timeout S]
    coord_handoff.py cancel

A session cannot type /clear into itself, so the coordinator arms a
one-shot transient unit as the last step of an item and ends its turn; the
unit types /clear into the coordinator's herdr pane and then the resume
prompt, so the next item starts in a fresh session that reads its state
from the work-state database.

arm (the coordinator, inside herdr, as its last step): refuses, writing
nothing and starting no unit, when the handoff is switched off in the
work-state database (`work.py handoff on|off`), when an item is under way,
when the queue has no item that can start next, when that item waits on
Drew, when the escape watch has tripped (two escapes within the last ten
promoted items), after HANDOFF_PER_DAY handoffs in one day, when an agent
scripts/agent.py launched is working, when the caller is not in herdr or
its pane hosts no Claude session herdr can name, when a handoff file is
there already (pending or failed: `cancel` first), and when the unit
exists. Otherwise writes the handoff file (pane, socket, session, time,
reason, the resume prompt) and starts
`systemd-run --user --on-active=30s --unit=kronk-coord-handoff`, which
runs `fire`.

fire (the unit): the file must be there, fresh (under FRESH_S), not marked
failed, and name a pane other than the caller's own HERDR_PANE_ID; a
missing, stale or unreadable file does nothing. It waits up to --wait-limit
for the pane to be idle with an empty input line, twice --settle apart, in
the same Claude session that armed it, so it never types over Drew; sends
/clear; waits for herdr to report a new session id, idle, input empty;
sends the resume prompt and checks a turn started; deletes the file;
records the handoff (`work.py handoff fired`). Any failure after the file
is read: the file is kept and marked failed, nothing more is typed, and a
push goes to Drew's phone through scripts/lib/notify.sh saying what
stopped it (KRONK_NOTIFY_DRY_RUN=1 prints it instead).

cancel: stops the unit if it is loaded and removes the file.

The handoff file is ~/.local/state/kronk-agents/handoff.json
(KRONK_AGENT_STATE overrides the directory, as for scripts/agent.py), mode
600. Every answer is one line of JSON on stdout; a refusal is one line on
stderr and exit 1. herdr is driven through scripts/agent.py's own herdr
caller. Standard library only.
"""
from __future__ import annotations

import argparse
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
NOTIFY_SH = HERE / "lib" / "notify.sh"

# The prompt the fresh session gets. Kept here and nowhere else.
RESUME_PROMPT = ("Resume as the coordinator: read CLAUDE.md, run python3 scripts/work.py resume, "
                 "and run the next queued work item by docs/sprint/WORKFLOW.md. At its promotion, "
                 "arm the handoff (scripts/coord_handoff.py arm).")
CLEAR = "/clear"
UNIT = "kronk-coord-handoff"
UNIT_RE = re.compile(r"^kronk-coord-handoff(-probe[a-z0-9-]{0,40})?$")   # probe units may carry a test prompt
DELAY_S = 30
FRESH_S = 15 * 60          # fire does nothing with a file older than this
WAIT_S = 15 * 60           # how long fire waits for the pane to be ready
INTERVAL_S = 5.0
SETTLE_S = 3.0             # two ready reads this far apart before typing
CLEAR_TIMEOUT_S = 90.0     # for the new session after /clear
TURN_TIMEOUT_S = 30.0      # for the resume prompt's turn to start
RUNTIME_MAX_S = 30 * 60    # the unit's backstop
PUSH_TAG = "kronk-coord-handoff"
SETTLED = ("idle", "done")
PROMPT_CHAR = "❯"          # Claude Code's input line
RULE_CHAR = "─"            # the rules above and below Claude Code's input box


def load(name: str, path: Path):
    """A sibling script as a module, no bytecode written beside it."""
    before = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        spec = importlib.util.spec_from_file_location(name, path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        sys.dont_write_bytecode = before


AT = load("kronk_agent_tool_for_handoff", HERE / "agent.py")
WK = load("kronk_work_tool_for_handoff", HERE / "work.py")
Refusal, HerdrError, herdr, emit = AT.Refusal, AT.HerdrError, AT.herdr, AT.emit


def log(msg: str) -> None:
    """fire's progress on stderr (the unit's journal)."""
    print(f"coord_handoff.py fire: {time.strftime('%H:%M:%S')} {msg}", file=sys.stderr, flush=True)


def handoff_path() -> Path:
    return WK.handoff_file()


def read_file() -> dict | None:
    p = handoff_path()
    try:
        st = json.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as e:
        raise Refusal(f"{p} cannot be read ({type(e).__name__}); nothing typed") from None
    if not isinstance(st, dict) or st.get("kind") != "kronk-coord-handoff" or not isinstance(st.get("pane"), str):
        raise Refusal(f"{p} is not coord_handoff.py's; nothing typed")
    return st


def write_file(st: dict) -> None:
    AT.write_private(handoff_path(), json.dumps(st, indent=1, sort_keys=True) + "\n")


# ═══════════════════════════════ herdr reads ═══════════════════════════════

def agent_at(pane: str) -> dict | None:
    """herdr's agent in the pane, or None when the pane hosts none."""
    try:
        res = herdr("agent get", ["agent", "get", pane], AT.T_QUERY)
    except HerdrError as e:
        if e.code in ("agent_not_found", "pane_not_found"):
            return None
        raise
    a = res.get("agent")
    return a if isinstance(a, dict) else None


def session_of(a: dict | None) -> str | None:
    s = (a or {}).get("agent_session")
    v = s.get("value") if isinstance(s, dict) else None
    return v if isinstance(v, str) and v else None


ESC_RE = re.compile(r"\x1b\[([0-9;:?]*)([A-Za-z])|\x1b[\]P^_][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b.")


def strip_ansi(line: str) -> str:
    return ESC_RE.sub("", line)


def typed_chars(line: str) -> str:
    """The characters of an ANSI line drawn without the faint attribute
    (SGR 2). Claude Code draws its next-prompt suggestion faint in an empty
    input line; what someone typed is drawn normally."""
    out, faint, pos = [], False, 0
    for m in ESC_RE.finditer(line):
        out.append("" if faint else line[pos:m.start()])
        pos = m.end()
        if m.group(2) == "m":
            params = [x for x in re.split("[;:]", m.group(1) or "0")]
            i = 0
            while i < len(params):
                v = params[i] or "0"
                if v in ("38", "48", "58"):          # extended colour: its own arguments follow
                    i += 3 if i + 1 < len(params) and params[i + 1] == "5" else 5
                    continue
                if v == "0":
                    faint = False
                elif v == "2":
                    faint = True
                elif v == "22":
                    faint = False
                i += 1
    out.append("" if faint else line[pos:])
    return "".join(out)


def input_state(text: str) -> str:
    """'empty', 'typed' or 'none' for the input box at the bottom of a Claude
    Code screen read with --format ansi: the last two full rules, with the
    prompt line between them. Normal (not faint) text after the prompt
    character, or more than one line in the box, is text someone typed; a
    faint next-prompt suggestion is not."""
    raw = [l.rstrip("\r\n") for l in text.splitlines()]
    lines = [strip_ansi(l).rstrip() for l in raw]
    rules = [i for i, l in enumerate(lines) if len(l.strip()) >= 20 and set(l.strip()) == {RULE_CHAR}]
    if len(rules) < 2:
        return "none"
    top, bottom = rules[-2], rules[-1]
    box = lines[top + 1:bottom]
    if not box or not box[0].startswith(PROMPT_CHAR):
        return "none"
    if len(box) != 1:
        return "typed"
    typed = typed_chars(raw[top + 1])
    after = typed.split(PROMPT_CHAR, 1)[1] if PROMPT_CHAR in typed else typed
    return "empty" if not after.strip() else "typed"


def ready(pane: str, session: str | None) -> tuple[bool, str, str | None]:
    """(ready, why not, session id): idle or done, the input line empty,
    and (session given) the same Claude session."""
    a = agent_at(pane)
    if a is None:
        return False, f"pane {pane} hosts no agent", None
    sid = session_of(a)
    if session is not None and sid != session:
        return False, f"pane {pane} holds another session than the one that armed", sid
    status = a.get("agent_status")
    if status not in SETTLED:
        return False, f"agent is {status}", sid
    text = herdr("pane read", ["pane", "read", pane, "--source", "visible", "--format", "ansi"],
                 AT.T_QUERY, text=True)
    box = input_state(text)
    if box != "empty":
        return False, ("the input line holds text" if box == "typed" else "no input box on screen"), sid
    return True, "", sid


# ════════════════════════════════════ arm ═══════════════════════════════════

def working_agents(own_pane: str) -> list[str]:
    """Agents scripts/agent.py launched that herdr says are working, the
    caller's own pane left out."""
    states = AT.all_states()
    if not states:
        return []
    live = {x.get("name"): x for x in AT.herdr_agents()}
    busy = []
    for st in states:
        x = live.get(st["name"])
        if x is None or AT.other_pane(x, st.get("pane_id")) or x.get("pane_id") == own_pane:
            continue
        if x.get("agent_status") == "working":
            busy.append(st["name"])
    return sorted(busy)


def unit_loaded(unit: str) -> bool:
    rc, out, err = AT.run(["systemctl", "--user", "list-units", "--all", "--plain", "--no-legend",
                           f"{unit}.timer", f"{unit}.service"], None, AT.T_QUERY)
    if rc != 0:
        raise Refusal(f"systemctl --user list-units failed ({(err or out).strip()[:200] or rc}); not armed")
    return bool(out.strip())


def cmd_arm(a) -> int:
    if not UNIT_RE.match(a.unit):
        raise Refusal(f"--unit {a.unit!r}: kronk-coord-handoff, or kronk-coord-handoff-probe… for a probe")
    probe = a.unit != UNIT
    if a.prompt is not None and not probe:
        raise Refusal("--prompt is for a probe unit only (kronk-coord-handoff-probe…); the coordinator's "
                      "resume prompt is fixed in the script")
    if not (5 <= a.delay <= 600):
        raise Refusal("--delay is 5 to 600 seconds")
    for opt, val in (("--reason", a.reason), ("--prompt", a.prompt)):
        if val is not None and (not val.strip() or any(WK.is_control(ch) for ch in val)):
            raise Refusal(f"{opt}: one line of text, not empty")
    prompt = a.prompt if a.prompt is not None else RESUME_PROMPT
    pane = os.environ.get("HERDR_PANE_ID") or ""
    if os.environ.get("HERDR_ENV") != "1" or not pane:
        raise Refusal("not inside herdr (HERDR_ENV is not 1 or HERDR_PANE_ID is unset); not armed")

    db = Path(a.db).resolve() if a.db else WK.default_db()
    try:
        v = WK.handoff_view(db, REPO)
    except WK.WorkError as e:
        raise Refusal(f"work state: {e}; not armed") from None
    if not v["on"]:
        raise Refusal("the handoff is off (`python3 scripts/work.py handoff on` is Drew's); not armed")
    if v["active"]:
        raise Refusal(f"an item is under way ({', '.join(v['active'])}); arm after its promotion; not armed")
    if v["next"] is None:
        raise Refusal("the queue has no item that can start next; not armed")
    if v["next_waits_drew"]:
        raise Refusal(f"the next item waits on Drew ({v['next_waits_drew']}); not armed")
    if v["escapes"] >= 2:
        raise Refusal(f"the escape watch has tripped ({v['escapes']} escapes within the last "
                      f"{WK.ESCAPE_WINDOW} promoted items); not armed")
    if v["fired_today"] >= v["per_day"]:
        raise Refusal(f"{v['fired_today']} handoffs today already (the limit is {v['per_day']}); not armed")

    path = handoff_path()
    if path.exists():
        raise Refusal(f"a handoff file is there already ({path}: pending or failed); "
                      f"`coord_handoff.py cancel` first; not armed")
    busy = working_agents(pane)
    if busy:
        raise Refusal(f"an agent scripts/agent.py launched is working ({', '.join(busy)}); not armed")
    me = agent_at(pane)
    if me is None or me.get("agent") != "claude":
        raise Refusal(f"pane {pane} hosts no Claude session herdr knows; not armed")
    session = session_of(me)
    if session is None:
        raise Refusal(f"herdr names no session id for pane {pane}, so fire could not check the clear; not armed")
    if unit_loaded(a.unit):
        raise Refusal(f"unit {a.unit} exists (`systemctl --user list-units '{a.unit}*'`); not armed")

    systemd_run = shutil.which("systemd-run")
    herdr_bin = shutil.which("herdr")
    if not systemd_run or not herdr_bin:
        raise Refusal("systemd-run or herdr is not on PATH; not armed")
    AT.ensure_state_dir()
    now = time.time()
    st = {"kind": "kronk-coord-handoff", "pane": pane, "socket": os.environ.get("HERDR_SOCKET_PATH"),
          "session": session, "armed": now, "armed_iso": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
          "reason": a.reason, "prompt": prompt, "unit": a.unit, "db": str(db), "repo": str(REPO),
          "next": v["next"], "probe": probe,
          "notify_dry_run": os.environ.get("KRONK_NOTIFY_DRY_RUN") == "1"}
    write_file(st)

    env = {"PATH": os.pathsep.join(dict.fromkeys([str(Path(herdr_bin).parent), *os.environ.get("PATH", "").split(os.pathsep)])),
           "HOME": str(Path.home()), "KRONK_WORK_WHO": f"coord_handoff.py fire ({a.unit})"}
    for k in ("HERDR_SOCKET_PATH", "KRONK_AGENT_STATE", "KRONK_NOTIFY_DRY_RUN", "KRONK_WORK_DB"):
        if os.environ.get(k):
            env[k] = os.environ[k]
    cmd = [systemd_run, "--user", f"--unit={a.unit}", f"--on-active={a.delay}s",
           "--timer-property=AccuracySec=1s", "--property=CollectMode=inactive-or-failed",
           f"--property=RuntimeMaxSec={RUNTIME_MAX_S}",
           "--property=UnsetEnvironment=HERDR_PANE_ID HERDR_TAB_ID HERDR_WORKSPACE_ID",
           f"--working-directory={REPO}", f"--description=Kronk coordinator handoff (M41): clear and resume {pane}",
           *[f"--setenv={k}={val}" for k, val in sorted(env.items())],
           "--", sys.executable, str(HERE / "coord_handoff.py"), "fire"]
    rc, out, err = AT.run(cmd, None, AT.T_CHANGE)
    if rc != 0:
        path.unlink(missing_ok=True)
        why = (err or out).strip().splitlines()
        raise Refusal(f"systemd-run failed ({why[-1][:200] if why else rc}); the file is removed; not armed")
    emit({"armed": True, "pane": pane, "unit": a.unit, "fires_in_s": a.delay, "next": v["next"],
          "file": str(path), "session": session, "probe": probe,
          "fired_today": v["fired_today"], "per_day": v["per_day"]})
    return 0


# ═══════════════════════════════════ fire ═══════════════════════════════════

def push(st: dict, why: str, kept: bool = True) -> None:
    """One push to Drew's phone through scripts/lib/notify.sh, or its text on
    stdout when KRONK_NOTIFY_DRY_RUN=1 (or the file was armed so)."""
    title = "Coordinator handoff stopped"
    tail = "nothing more typed; file kept: coord_handoff.py cancel clears it" if kept else "the handoff itself ran"
    message = f"{why[:300]} (pane {st.get('pane')}; {tail})"
    env = {"KRONK_REPO_DIR": str(REPO)}
    if st.get("notify_dry_run"):
        env["KRONK_NOTIFY_DRY_RUN"] = "1"
    script = ('source "$1"; NOTIFY_LOG_PREFIX=coord-handoff; '
              'if [[ "${KRONK_NOTIFY_DRY_RUN:-}" == "1" ]]; then '
              'printf "DRY RUN tag=%s\\ntitle=%s\\nmessage=%s\\n" "$2" "$3" "$4"; '
              'else load_ha_token && ha_notify "$2" "$3" "$4"; fi')
    rc, out, err = AT.run(["bash", "-c", script, "coord-handoff", str(NOTIFY_SH), PUSH_TAG, title, message],
                          None, AT.T_CHANGE, env)
    sys.stdout.write(out)
    if rc != 0:
        print(f"coord_handoff.py fire: the push was not sent ({(err or out).strip()[:200] or rc})",
              file=sys.stderr)


def fail(st: dict, why: str) -> int:
    st.update(failed=why, failed_at=time.strftime("%Y-%m-%dT%H:%M:%S%z"))
    try:
        if handoff_path().exists():
            write_file(st)
    except OSError:
        pass
    push(st, why)
    print(f"coord_handoff.py fire: {why}", file=sys.stderr)
    return 1


def span(s: float) -> str:
    return f"{s / 60:.0f} min" if s >= 60 else f"{s:g} s"


def wait_ready(pane: str, session: str | None, limit: float, interval: float, settle: float) -> tuple[bool, str]:
    """Ready at two reads settle apart, within limit. (ok, last reason)."""
    deadline = time.monotonic() + limit
    why = "not read"
    while True:
        ok, why, _ = ready(pane, session)
        if ok:
            time.sleep(settle)
            ok, why, _ = ready(pane, session)
            if ok:
                return True, ""
        if time.monotonic() + interval > deadline:
            return False, why
        time.sleep(interval)


def cmd_fire(a) -> int:
    st = read_file()
    if st is None:
        print(f"coord_handoff.py fire: no handoff armed ({handoff_path()}); nothing done", file=sys.stderr)
        return 0
    pane = st["pane"]
    if st.get("failed"):
        raise Refusal(f"the handoff failed at {st.get('failed_at')} ({st['failed']}); kept for Drew; nothing typed")
    age = time.time() - float(st.get("armed") or 0)
    if not (0 <= age < FRESH_S):
        raise Refusal(f"the handoff file is stale (armed {st.get('armed_iso')}, {age / 60:.0f} min ago); nothing typed")
    if pane == os.environ.get("HERDR_PANE_ID"):
        raise Refusal(f"pane {pane} is this process's own pane; fire types only into another pane; nothing typed")

    try:
        session = st.get("session")
        log(f"waiting for pane {pane} to be idle with an empty input line (session {str(session)[:8]})")
        ok, why = wait_ready(pane, session, a.wait_limit, a.interval, a.settle)
        if not ok:
            return fail(st, f"the pane was not idle with an empty input line within {span(a.wait_limit)} "
                            f"({why}); /clear not sent")
        if read_file() is None:
            print("coord_handoff.py fire: the handoff was cancelled while waiting; nothing typed", file=sys.stderr)
            return 0
        log(f"sending {CLEAR}")
        herdr("agent prompt", ["agent", "prompt", pane, CLEAR], AT.T_PROMPT)

        deadline = time.monotonic() + a.clear_timeout
        new = None
        while True:
            ok, why, sid = ready(pane, None)
            if sid and sid != session and ok:
                new = sid
                break
            if time.monotonic() + a.interval > deadline:
                break
            time.sleep(a.interval)
        if new is None:
            return fail(st, f"/clear was sent but no fresh session was ready within {a.clear_timeout:g} s "
                            f"({why or 'the session id did not change'}); the resume prompt not sent")

        log(f"fresh session {new[:8]}; sending the resume prompt")
        seen = None
        try:
            res = herdr("agent prompt", ["agent", "prompt", pane, st.get("prompt") or RESUME_PROMPT, "--wait",
                                         "--until", "working", "--until", "blocked", "--timeout",
                                         str(AT.PROMPT_TIMEOUT_MS)], AT.T_PROMPT)
            seen = (res.get("agent") or {}).get("agent_status")     # herdr saw this state after the send
        except HerdrError as e:
            if e.code not in ("timeout", "agent_prompt_stalled"):
                raise
        deadline = time.monotonic() + a.turn_timeout
        status = None
        while True:
            status = (agent_at(pane) or {}).get("agent_status")
            if status in ("working", "blocked") or seen in ("working", "blocked"):
                break
            if time.monotonic() + a.interval > deadline:
                return fail(st, f"the session was cleared ({new[:8]}) and the resume prompt sent, but no turn "
                                f"started (agent is {status})")
            time.sleep(a.interval)
    except HerdrError as e:
        return fail(st, f"herdr: {e}")

    handoff_path().unlink(missing_ok=True)
    out = {"fired": True, "pane": pane, "session_before": session, "session_after": new,
           "agent_status": status, "unit": st.get("unit"), "next": st.get("next")}
    rec = None
    try:
        buf = io.StringIO()
        rc = WK.main(["--db", st["db"], "--repo", st.get("repo") or str(REPO), "handoff", "fired", "--pane", pane],
                     out=buf)
        rec = buf.getvalue().strip() if rc == 0 else None
    except Exception as e:                  # the handoff ran; only its record is missing
        print(f"coord_handoff.py fire: work.py handoff fired: {type(e).__name__}", file=sys.stderr)
    out["recorded"] = json.loads(rec) if rec else None
    emit(out)
    if not rec:
        push(st, "the handoff ran but was not recorded in the work-state database (work.py handoff fired)", kept=False)
        return 1
    return 0


# ══════════════════════════════════ cancel ══════════════════════════════════

def cmd_cancel(a) -> int:
    try:
        st = read_file()
    except Refusal:
        st = None
    unit = (st or {}).get("unit") or UNIT
    if not UNIT_RE.match(unit):
        unit = UNIT
    stopped = False
    if unit_loaded(unit):
        rc, out, err = AT.run(["systemctl", "--user", "stop", f"{unit}.timer", f"{unit}.service"], None, AT.T_CHANGE)
        if rc != 0:
            raise Refusal(f"systemctl --user stop {unit}: {(err or out).strip()[:200] or rc}; file kept")
        stopped = True
    p = handoff_path()
    had = p.exists()
    p.unlink(missing_ok=True)
    emit({"cancelled": True, "unit": unit, "unit_stopped": stopped, "file_removed": had,
          "was": {k: (st or {}).get(k) for k in ("pane", "armed_iso", "failed")} if st else None})
    return 0


# ═══════════════════════════════════ main ═══════════════════════════════════

def parser() -> argparse.ArgumentParser:
    ap = AT.Parser(prog="coord_handoff.py", description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True, parser_class=AT.Parser)
    p = sub.add_parser("arm", help="the coordinator's last step of an item: start the one-shot unit")
    p.add_argument("--reason", help="one line: why (the item promoted)")
    p.add_argument("--db", help="the work-state database (default: work.py's)")
    p.add_argument("--unit", default=UNIT, help=argparse.SUPPRESS)
    p.add_argument("--delay", type=int, default=DELAY_S, help=argparse.SUPPRESS)
    p.add_argument("--prompt", help=argparse.SUPPRESS)
    p.set_defaults(fn=cmd_arm)
    p = sub.add_parser("fire", help="the unit: clear the pane and send the resume prompt")
    p.add_argument("--wait-limit", type=float, default=WAIT_S, help=argparse.SUPPRESS)
    p.add_argument("--interval", type=float, default=INTERVAL_S, help=argparse.SUPPRESS)
    p.add_argument("--settle", type=float, default=SETTLE_S, help=argparse.SUPPRESS)
    p.add_argument("--clear-timeout", type=float, default=CLEAR_TIMEOUT_S, help=argparse.SUPPRESS)
    p.add_argument("--turn-timeout", type=float, default=TURN_TIMEOUT_S, help=argparse.SUPPRESS)
    p.set_defaults(fn=cmd_fire)
    p = sub.add_parser("cancel", help="stop the unit and remove the handoff file")
    p.set_defaults(fn=cmd_cancel)
    return ap


def main(argv=None) -> int:
    cmd = "coord_handoff.py"
    try:
        a = parser().parse_args(argv)
        cmd = f"coord_handoff.py {a.cmd}"
        return a.fn(a)
    except Refusal as e:
        print(f"{cmd}: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print(f"{cmd}: interrupted", file=sys.stderr)
        return 1
    except Exception as e:                     # never a traceback to the coordinator
        print(f"{cmd}: internal error ({type(e).__name__}: {str(e)[:200]})", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
