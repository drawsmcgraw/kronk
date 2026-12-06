"""YouTube Music cookie probe for scripts/music_provider_canary.sh (M50).

Runs Music Assistant's own Premium check (providers/ytmusic
`_user_has_ytm_premium` / `_get_stream_format(require_login=True)`) in a
separate, short-lived Python process inside the music-assistant-server
container, without touching the running server:

- reads /data/settings.json and decrypts the provider's stored cookie and
  PO-token URL in-process with MA's Fernet key; neither is ever printed;
- runs yt-dlp from MA's venv with the provider's options on the check track
  (`player_client ["web_music"]`, `skip ["translated_subs", "dash"]`, the
  bgutil PO-token server), `cookiefile` as a StringIO, so cookies YouTube
  rotates stay in this process and never reach MA's config;
- `cachedir` off, and HOME, XDG_CACHE_HOME and DENO_DIR point at a temp
  dir removed on exit, so nothing lands in MA's yt-dlp or deno caches
  (/root/.cache/yt-dlp, /root/.cache/deno); the canary runs it with
  `python -I -B`, so no bytecode is written;
- installs nothing.

Prints one JSON line:
  {"ran": bool,          # the extraction was attempted
   "format": str|null,   # the format MA's selector ("m4a/bestaudio") picks
   "premium": bool,      # format == "141"
   "had_login": bool, "login_lost": bool,  # LOGIN_INFO before / cleared by YouTube
   "cookie_warning": bool,                 # yt-dlp says the cookies are no longer valid
   "error": str|null, "warnings": [str],   # scrubbed of every secret, cut
   "ytdlp": str|null, "ejs": str|null}     # versions on disk (what MA loads on restart)

Usage (inside the container): python3 -I -B - <instance_id> [settings_path]
"""
import io
import json
import os
import re
import sys
import tempfile
from http.cookies import SimpleCookie

# Mirrors of MA 2.11.0b11 providers/ytmusic/__init__.py constants; the
# provider module is not imported (its package init pulls in the whole
# provider and the server models).
CHECK_TRACK_ID = "dQw4w9WgXcQ"  # YTM_PREMIUM_CHECK_TRACK_ID
PREMIUM_FORMAT = "141"
YTM_DOMAIN = "https://music.youtube.com"
COOKIE_DOMAIN = ".youtube.com"  # YTM_COOKIE_DOMAIN
DEFAULT_PO_TOKEN_SERVER_URL = "http://127.0.0.1:4416"
ENCRYPT_SUFFIX = "_encrypted_"  # music_assistant.constants
SETTINGS_PATH = "/data/settings.json"
MSG_MAX = 600
COOKIE_INVALID_RE = re.compile(
    r"cookies are no longer valid|cookies? (have )?expired", re.IGNORECASE)


class Scrubber:
    """Replaces every known secret in a text before it leaves the process."""

    def __init__(self):
        self.secrets = []

    def add(self, *values):
        for v in values:
            if isinstance(v, str) and len(v) >= 4:
                self.secrets.append(v)
        # longest first, so a value inside another is not half-replaced
        self.secrets.sort(key=len, reverse=True)

    def __call__(self, text):
        text = str(text)
        for s in self.secrets:
            text = text.replace(s, "<redacted>")
        return text[:MSG_MAX]


def provider_secrets(settings, instance_id, decrypt):
    """Return (cookie, po_token_url) from MA's settings dict.

    `decrypt` takes the token after ENCRYPT_SUFFIX and returns plain text
    (MA's ConfigController.decrypt_string).
    """
    setup = settings["providers"][instance_id].get("setup_data") or {}

    def value(key):
        v = setup.get(key)
        if isinstance(v, str) and v.startswith(ENCRYPT_SUFFIX):
            return decrypt(v[len(ENCRYPT_SUFFIX):])
        return v

    return str(value("cookie") or ""), value("po_token_server_url") or DEFAULT_PO_TOKEN_SERVER_URL


def to_netscape(raw_cookie):
    """providers/ytmusic/helpers.py convert_to_netscape; returns (text, values)."""
    cookie = SimpleCookie()
    cookie.load(rawdata=raw_cookie)
    text = "# Netscape HTTP Cookie File\n"
    for morsel in cookie.values():
        text += f"{COOKIE_DOMAIN}\tTRUE\t/\tTRUE\t0\t{morsel.key}\t{morsel.value}\n"
    return text, [m.value for m in cookie.values()]


class _Logger:
    """yt-dlp logger: keeps warnings and errors, scrubbed; drops the rest."""

    def __init__(self, scrub):
        self.scrub = scrub
        self.lines = []

    def debug(self, msg):
        pass

    info = debug

    def warning(self, msg):
        self.lines.append(self.scrub(msg))

    error = warning


def _has_login(jar):
    return any(c.name == "LOGIN_INFO" for c in jar)


def run_probe(yt_dlp, netscape_cookie, po_token_url, scrub, result):
    """The Premium check, as _get_stream_format(require_login=True) runs it."""
    logger = _Logger(scrub)
    opts = {
        "quiet": True,
        "logger": logger,
        "cachedir": False,
        "socket_timeout": 20,
        "cookiefile": io.StringIO(netscape_cookie),
        "extractor_args": {
            "youtubepot-bgutilhttp": {"base_url": [po_token_url]},
            "youtube": {"skip": ["translated_subs", "dash"], "player_client": ["web_music"]},
        },
    }
    with yt_dlp.YoutubeDL(opts) as ydl:
        result["had_login"] = _has_login(ydl.cookiejar)
        result["ran"] = True
        info = None
        try:
            info = ydl.extract_info(f"{YTM_DOMAIN}/watch?v={CHECK_TRACK_ID}", download=False)
        except yt_dlp.utils.DownloadError as err:
            result["error"] = scrub(err)
        result["login_lost"] = result["had_login"] and not _has_login(ydl.cookiejar)
        if info:
            selector = ydl.build_format_selector("m4a/bestaudio")
            fmt = next(selector({"formats": info.get("formats") or []}), None)
            result["format"] = fmt["format_id"] if fmt else None
            if fmt is None and not result["error"]:
                result["error"] = "No stream formats found"
    result["premium"] = result["format"] == PREMIUM_FORMAT
    result["cookie_warning"] = any(COOKIE_INVALID_RE.search(l) for l in logger.lines)
    result["warnings"] = logger.lines[-5:]


def main(argv):
    instance_id = argv[1]
    settings_path = argv[2] if len(argv) > 2 else SETTINGS_PATH
    scrub = Scrubber()
    result = {"ran": False, "format": None, "premium": False, "had_login": False,
              "login_lost": False, "cookie_warning": False, "error": None,
              "warnings": [], "ytdlp": None, "ejs": None}
    try:
        with open(settings_path) as f:
            settings = json.load(f)
        key = settings.get("encryption_key") or ""
        scrub.add(key)
        from cryptography.fernet import Fernet
        fernet = Fernet(key.encode())
        cookie, po_token_url = provider_secrets(
            settings, instance_id, lambda tok: fernet.decrypt(tok.encode()).decode())
        del settings, fernet, key
        netscape, values = to_netscape(cookie)
        scrub.add(cookie, netscape, *values)
        if not values:
            raise ValueError("the stored cookie is empty")
        import yt_dlp
        from importlib.metadata import version
        result["ytdlp"] = yt_dlp.version.__version__
        try:
            result["ejs"] = version("yt-dlp-ejs")
        except Exception:
            pass
        run_probe(yt_dlp, netscape, po_token_url, scrub, result)
    except Exception as err:  # anything above: report it, scrubbed, as one line
        result["error"] = scrub(f"{type(err).__name__}: {err}")
    print(json.dumps(result))


def isolated_main(argv):
    """main() with HOME and the caches in a temp dir, removed on exit."""
    with tempfile.TemporaryDirectory(prefix="kronk-music-canary.") as tmp:
        os.environ["HOME"] = tmp
        os.environ["XDG_CACHE_HOME"] = os.path.join(tmp, "cache")
        os.environ["DENO_DIR"] = os.path.join(tmp, "deno")
        main(argv)


if __name__ == "__main__":
    isolated_main(sys.argv)
