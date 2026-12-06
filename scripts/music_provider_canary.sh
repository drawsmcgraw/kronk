#!/usr/bin/env bash
# Music provider canary — fired daily by kronk-music-canary.timer (one-shot).
#
# Reads Music Assistant and checks the YouTube Music cookie without changing
# anything in MA: no provider reload, reconfigure, save or remove, no player
# or queue command, no restart, no install (work item M50).
#
# 1. MA state, through kronk-tool_service-1's MA client, read commands only
#    (`providers`, `config/providers`, `config/providers/get`; anything else
#    is refused before it is sent): is ytmusic / pandora / filesystem_local
#    available, and MA's last_error for each one that is not.
# 2. MA's log since its last start (`docker logs --since StartedAt`), for
#    "yt-dlp was updated from X to Y, restart the server": the ytmusic
#    provider upgrades yt-dlp in place on every load, and the old yt-dlp in
#    memory can break against the new solver on disk
#    (INVESTIGATION_2026-12-06_ytmusic_down.md).
# 3. The cookie: scripts/lib/ytmusic_cookie_probe.py, a separate short-lived
#    Python process inside music-assistant-server (`docker exec`, `python
#    -I -B`), runs MA's own Premium check (format 141 on the provider's check
#    track) with the provider's options and the stored cookie, decrypted
#    in-process and never printed. It uses yt-dlp from MA's venv on disk,
#    installs nothing, keeps rotated cookies in memory, and writes its yt-dlp
#    and deno caches to a temp dir it removes. A dead cookie still streams
#    signed-out (format 140) while MA reports the provider available, which
#    is why this check exists (INVESTIGATION_2026-10-06_youtube_cookie.md).
#
# Until M50 (2026-12-06) the canary reloaded the ytmusic provider to re-run
# MA's check; the 2026-12-06 07:01 reload upgraded yt-dlp in place and took
# YouTube Music down until an MA restart. Nothing is reloaded now, so there
# is no skip while YouTube plays.
#
# Outcomes (one log line each: PASS or FAIL: <message>):
#   pass                 all three available, the probe gets format 141.
#   cookie dead          the probe gets no 141 and yt-dlp says the cookies
#                        are no longer valid (or YouTube cleared LOGIN_INFO),
#                        or MA's last_error is LoginFailed (error_code 6) or
#                        cookie text: the "paste a fresh cookie" hint.
#   MA restart needed    ytmusic unavailable in MA and either MA's log has
#                        the "restart the server" warning since its start or
#                        the probe passes: says so and names the restart as
#                        Drew's step. The canary never restarts MA. The
#                        warning with ytmusic available is logged as a NOTE
#                        and does not fail the run.
#   provider down        pandora / filesystem_local (or ytmusic for another
#                        reason) unavailable: MA's last_error, or "MA gave no
#                        reason".
#   probe could not run  the cookie check did not reach YouTube (container
#                        down, settings unreadable, timeout): a failure, so
#                        the canary never goes blind quietly.
# Each reason is cut to ERR_MAX (160) characters in the message so a phone
# notification shows it; the full text goes to the log. One HA mobile-app
# push per failing run, 24 h cooldown; state, including the first day a
# provider was seen failing, in data/music_canary.json.
#
# Test hooks (unset in production): MUSIC_CANARY_MA_CMD prints the MA state
# JSON line, MUSIC_CANARY_LOG_CMD prints MA's log since its start,
# MUSIC_CANARY_PROBE_CMD prints the cookie probe's JSON line,
# MUSIC_CANARY_NOTIFY_CMD is called as `CMD TAG TITLE MSG` in place of
# ha_notify (tests/test_music_provider_canary.py).
#
# Operations:
#   run now:  scripts/music_provider_canary.sh      (exit 0 pass, 1 fail, 2 no HA token)
#   timer:    systemctl --user list-timers kronk-music-canary.timer
#   log:      journalctl --user -u kronk-music-canary.service -n 50
set -uo pipefail
REPO_DIR="${KRONK_REPO_DIR:-/home/drew/git-repos/drawsmcgraw/kronk}"
STATE_FILE="${STATE_FILE:-$REPO_DIR/data/music_canary.json}"
COOLDOWN_SEC="${COOLDOWN_SEC:-86400}"
YT_INSTANCE="${YT_INSTANCE:-ytmusic--kGmHoQDn}"
MA_CONTAINER="${MA_CONTAINER:-music-assistant-server}"
TOOL_CONTAINER="${TOOL_CONTAINER:-kronk-tool_service-1}"
PROBE_PY="$REPO_DIR/scripts/lib/ytmusic_cookie_probe.py"
NOTIFY_LOG_PREFIX="music-canary"
log() { echo "$(date '+%Y-%m-%d %H:%M:%S') music-canary: $*"; }
source "$REPO_DIR/scripts/lib/notify.sh"
load_ha_token || exit 2

ERR_MAX="${ERR_MAX:-160}"
DOMAINS=(ytmusic pandora filesystem_local)

# MA state, one JSON line:
#   {"available": {domain: bool}, "errors": {domain: [{"code": int|null, "message": str}]}}
# "errors" holds MA's last_error (config/providers/get) for each unavailable
# domain's configured instances; an empty list means MA recorded none.
ma_state() {
  timeout 60 docker exec -i "$TOOL_CONTAINER" python - <<'PY'
import asyncio, json, sys, main
DOMAINS = ("ytmusic", "pandora", "filesystem_local")
# The canary reads MA and never changes it (M50): any other command is
# refused here, before anything is sent.
READ_ONLY = frozenset({"providers", "config/providers", "config/providers/get"})
async def read(command, **args):
    if command not in READ_ONLY:
        raise main.MAError(f"refused: {command} is not a read command")
    return await main.ma_command(command, **args)
def norm(err):
    # last_error is MA's ProviderError dict; older configs may hold a plain string
    if not err:
        return None
    if isinstance(err, dict):
        return {"code": err.get("error_code"), "message": str(err.get("message") or "")}
    return {"code": None, "message": str(err)}
async def go():
    r = await read("providers")
    avail = {p["domain"]: bool(p.get("available")) for p in r if p.get("domain") in DOMAINS}
    errors = {}
    down = [d for d in DOMAINS if not avail.get(d)]
    if down:
        try:
            confs = await read("config/providers")
        except main.MAError as e:
            print(f"config/providers failed: {e}", file=sys.stderr)
            confs = []
        for d in down:
            errors[d] = []
            for c in confs:
                if c.get("domain") != d:
                    continue
                try:
                    full = await read("config/providers/get", instance_id=c["instance_id"])
                except main.MAError as e:
                    print(f"config/providers/get {c['instance_id']} failed: {e}", file=sys.stderr)
                    full = c
                if (le := norm(full.get("last_error"))) is not None:
                    errors[d].append(le)
    print(json.dumps({"available": avail, "errors": errors}))
asyncio.run(go())
PY
}

# MA's log since its last start (docker keeps the container's whole output).
ma_log() {
  local started
  started=$(docker inspect -f '{{.State.StartedAt}}' "$MA_CONTAINER") || return 1
  timeout 60 docker logs --since "$started" "$MA_CONTAINER" 2>&1
}

# The cookie probe: see scripts/lib/ytmusic_cookie_probe.py.
cookie_probe() {
  timeout 150 docker exec -i "$MA_CONTAINER" timeout 120 /app/venv/bin/python3 -I -B - "$YT_INSTANCE" < "$PROBE_PY"
}

run_hook() { bash -c "$1"; }

# --- 1. MA state -----------------------------------------------------------
if [ -n "${MUSIC_CANARY_MA_CMD:-}" ]; then out=$(run_hook "$MUSIC_CANARY_MA_CMD" 2>&1); else out=$(ma_state 2>&1); fi
ma_json=$(echo "$out" | grep -E '^\{' | tail -1)
ma_ok=true
if [ -z "$ma_json" ] || ! jq -e . >/dev/null 2>&1 <<<"$ma_json"; then
  ma_ok=false
  log "MA read failed: ${out:0:300}"
  ma_json=$(jq -cn --arg e "MA read failed: $(echo "$out" | tail -1 | cut -c1-200)" \
    '{available: {}, errors: {ytmusic: [{code: null, message: $e}], pandora: [{code: null, message: $e}], filesystem_local: [{code: null, message: $e}]}}')
fi
avail=$(jq -c '.available // {}' <<<"$ma_json")
log "available: $avail"
is_up() { [ "$(jq -r --arg d "$1" '.[$d] // false' <<<"$avail")" = "true" ]; }

# --- 2. MA's log: yt-dlp upgraded in place since MA started ----------------
# Streamed through grep (the log is megabytes); the reader's exit code rides
# along as a last "__rc=" line.
UPDATED_RE='yt-dlp was updated from .* restart the server'
lines=$( { if [ -n "${MUSIC_CANARY_LOG_CMD:-}" ]; then run_hook "$MUSIC_CANARY_LOG_CMD"; else ma_log; fi; echo "__rc=$?"; } \
  | grep -a -E "$UPDATED_RE|^__rc=" )
rc=$(sed -n 's/^__rc=//p' <<<"$lines" | tail -1)
updated=""
if [ "${rc:-1}" != "0" ]; then
  log "MA log read failed (exit ${rc:-?}); restart check skipped"
else
  # "yt-dlp was updated from 2026.11.23 to 2026.12.06, restart the server ..."
  updated=$(grep -a -E "$UPDATED_RE" <<<"$lines" | tail -1 \
    | sed -E 's/\x1b\[[0-9;]*m//g; s/.*yt-dlp was updated from ([^ ]+) to ([^ ,]+).*/\1 to \2/')
fi

# --- 3. The cookie probe ---------------------------------------------------
if [ -n "${MUSIC_CANARY_PROBE_CMD:-}" ]; then out=$(run_hook "$MUSIC_CANARY_PROBE_CMD" 2>&1); rc=$?; else out=$(cookie_probe 2>&1); rc=$?; fi
probe_json=$(echo "$out" | grep -E '^\{' | tail -1)
if [ -z "$probe_json" ] || ! jq -e . >/dev/null 2>&1 <<<"$probe_json"; then
  probe_json=$(jq -cn --arg e "no result (exit $rc): $(echo "$out" | tail -1 | cut -c1-200)" '{ran: false, error: $e}')
fi
probe_ran=$(jq -r '.ran == true' <<<"$probe_json")
probe_premium=$(jq -r '.premium == true' <<<"$probe_json")
probe_cookie_dead=$(jq -r '(.premium != true) and (.ran == true) and ((.login_lost == true) or (.cookie_warning == true))' <<<"$probe_json")
log "cookie check: $(jq -r '"ran=\(.ran) format=\(.format) premium=\(.premium) login_lost=\(.login_lost) cookie_warning=\(.cookie_warning) yt-dlp=\(.ytdlp) ejs=\(.ejs)" + (if .error then " error=" + .error else "" end)' <<<"$probe_json")"

# --- Outcome ---------------------------------------------------------------
cut() { local t="$1"; if (( ${#t} > ERR_MAX )); then echo "${t:0:$((ERR_MAX-1))}…"; else echo "$t"; fi; }
# MA's last_error messages for a domain, deduplicated.
ma_reason() {
  jq -r --arg d "$1" '[ (.errors[$d] // [])[] | .message | select(. != null and . != "") ] | unique | join("; ")' <<<"$ma_json"
}
# MA's LoginFailed (error_code 6) or its cookie wording (cookies_expired,
# "Invalid Cookie detected", "fresh cookie"); yt-dlp's generic "--cookies"
# advice does not count.
ma_cookie_error() {
  jq -e '
    ([ (.errors.ytmusic // [])[] | select(.code == 6) ] | length > 0)
    or ([ (.errors.ytmusic // [])[] | .message ]
        | map(test("cookies? (have )?expired|invalid cookie|fresh cookie|login ?failed"; "i")) | any)
  ' <<<"$ma_json" >/dev/null 2>&1
}

failures=(); parts=(); reasons_full=(); causes=()
add_failure() {  # domain, reason (may be empty)
  failures+=("$1")
  if [ -z "$2" ]; then parts+=("$1: MA gave no reason")
  else parts+=("$1: $(cut "$2")"); reasons_full+=("$1: $2"); fi
}

# ytmusic: MA's availability plus the cookie probe.
yt_reason=""; restart_needed=""; cookie_dead=""
yt_up=false; is_up ytmusic && yt_up=true
if [ "$probe_ran" != "true" ]; then
  yt_reason="cookie check could not run: $(jq -r '.error // "no result"' <<<"$probe_json")"
  causes+=("probe-failed")
elif [ "$probe_premium" != "true" ]; then
  if [ "$probe_cookie_dead" = "true" ]; then
    yt_reason="cookie check: YouTube says the cookies are no longer valid (format $(jq -r '.format // "none"' <<<"$probe_json"), not Premium 141)"
    cookie_dead=1
  else
    yt_reason="cookie check: $(jq -r 'if .error then .error else "no Premium format (got \(.format // "none"), not 141)" end' <<<"$probe_json")"
  fi
fi
if [ "$yt_up" != "true" ]; then
  r=$(ma_reason ytmusic)
  yt_reason="${r}${yt_reason:+${r:+; }$yt_reason}"
  if [ -n "$updated" ]; then
    restart_needed="yt-dlp was updated in place from $updated; MA needs a restart (Drew's step)"
  elif [ "$probe_premium" = "true" ] && [ "$ma_ok" = "true" ]; then
    restart_needed="the cookie check passes but MA's provider is down; MA needs a restart (Drew's step)"
  fi
  ma_cookie_error && cookie_dead=1
elif [ -n "$updated" ]; then
  log "NOTE: yt-dlp was updated in place from $updated; ytmusic is available, restart MA when convenient"
fi
[ -n "$restart_needed" ] && causes+=("restart-needed")
[ -n "$cookie_dead" ] && causes+=("cookie-dead")
if [ "$yt_up" != "true" ] || [ -n "$yt_reason" ]; then
  add_failure ytmusic "$yt_reason"
fi
for d in pandora filesystem_local; do
  is_up "$d" || { add_failure "$d" "$(ma_reason "$d")"; causes+=("$d-down"); }
done

mkdir -p "$(dirname "$STATE_FILE")"; now=$(date +%s); today=$(date +%F)
prev=$(cat "$STATE_FILE" 2>/dev/null || echo '{}')
if [ "${#failures[@]}" -eq 0 ]; then
  log PASS; jq --arg t "$(date -Iseconds)" '{last_run:$t, result:"pass", last_alert:(.last_alert // 0)}' <<<"$prev" > "$STATE_FILE"; exit 0
fi
first_dead=$(jq -r '.first_dead // empty' <<<"$prev"); [ -z "$first_dead" ] && first_dead=$today

joined=""; for x in "${parts[@]}"; do joined="${joined:+$joined | }$x"; done
msg="Not available (first seen $first_dead): $joined"
[[ "$msg" =~ [.…!?]$ ]] || msg="$msg."
[ -n "$restart_needed" ] && msg="$msg MA restart needed: $restart_needed."
[ -n "$cookie_dead" ] && msg="$msg YouTube: paste a fresh cookie (docs/features/voice-music-control.md)."
for r in "${reasons_full[@]}"; do log "error ${r:0:2000}"; done
log "FAIL: $msg"
last_alert=$(jq -r '.last_alert // 0' <<<"$prev")
notify() {
  if [ -n "${MUSIC_CANARY_NOTIFY_CMD:-}" ]; then "$MUSIC_CANARY_NOTIFY_CMD" "$@"; else ha_notify "$@"; fi
}
if (( now - last_alert >= COOLDOWN_SEC )); then
  notify music-canary "Kronk music provider down" "$msg" && last_alert=$now
else
  log "push held: last push $(( (now - last_alert) / 60 )) min ago, cooldown $(( COOLDOWN_SEC / 3600 )) h"
fi
causes_csv=$(IFS=,; echo "${causes[*]}")
jq -n --arg t "$(date -Iseconds)" --arg f "${failures[*]}" --arg fd "$first_dead" --argjson la "$last_alert" --arg m "$msg" --arg c "$causes_csv" \
  '{last_run:$t, result:"fail", failing:$f, causes:($c | split(",") | map(select(. != ""))), first_dead:$fd, last_alert:$la, message:$m}' > "$STATE_FILE"
exit 1
