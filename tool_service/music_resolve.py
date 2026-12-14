"""Named-request resolution for /music (docs/plans/MUSIC_TASTE_AGENT_PLAN.md).

Before 2026-10-21 /music handed the query string to HA's
`music_assistant.play_media` and MA resolved it literally. That failed on
three shapes (INVESTIGATION_2026-10-19_ytmusic_album_misses.md):

- a provider hint left in the query — "X on YouTube Music", "X from
  Atlas" — which MA searches for as part of the title and finds nothing;
- an STT or typing misspelling — "Destiny Waving" for "Destiny Waiving",
  "Kuru Dorf Meister" for "Kruder & Dorfmeister" — where MA's search has
  no tolerance once the artist words are in the query;
- a pasted YouTube Music link, which MA can play directly by URI.

This module is pure: `normalize` cleans a query, `rank` scores MA search
results against it. main.py does the I/O (the MA search, the play, the
verify). Scoring is stdlib difflib on folded strings — no phonetic
library; the space-collapsed comparison is what catches split/merged
words ("kurudorfmeister" vs "kruderdorfmeister").
"""
import asyncio
import re
import unicodedata
from dataclasses import dataclass, field
from difflib import SequenceMatcher

try:
    from . import config_loader
except ImportError:
    import config_loader


# What every play does to the player's queue: replace it. Music Assistant's
# per-queue default for a track is "play" (insert at the current position
# and keep the rest of the queue); every other type defaults to "replace".
# Left unset, "play the song X" played X and then went back to whatever was
# queued (INVESTIGATION_2026-11-21_cracker_radio.md). Sent by every play
# tool_service makes (main._named_play_data, taste.Pick.play_data) and by
# the blueprint (ha/blueprints/mass_assist_kronk.yaml, change 15). HA's
# music_assistant.play_media takes it as `enqueue` (play, replace, next,
# replace_next, add). No path adds to a queue today.
PLAY_ENQUEUE = "replace"


def policy() -> "config_loader.Resolver":
    """The resolver thresholds in effect: config/music.yaml resolver
    (sprint M21). Read at use, so a reload applies to the next request."""
    return config_loader.current().music.resolver

# Provider hint → MA provider domain. "Atlas" is the Synology NAS that
# backs the local-files provider.
_PROVIDERS = {
    "ytmusic": r"(?:youtube\s*music|you\s*tube\s*music|yt\s*music|youtube|you\s*tube)",
    "pandora": r"pandora",
    "spotify": r"spotify",
    "filesystem_local": r"(?:atlas|the\s+nas|nas|my\s+library|the\s+library|local\s+files|my\s+collection)",
}
_HINT_RE = re.compile(
    r"[\s,]+(?:on|from|via|using|through)\s+(?:the\s+)?(?:"
    + "|".join(f"(?P<{k}>{v})" for k, v in _PROVIDERS.items())
    + r")[\s.!?]*$",
    re.IGNORECASE,
)

# YouTube Music links → MA URIs. A domain-only URI (`ytmusic://…`) resolves
# to the configured instance (verified 2026-10-21 against MA 2.11).
_URL_RES = [
    (re.compile(r"music\.youtube\.com/playlist\?(?:.*&)?list=([\w-]+)"), "playlist"),
    (re.compile(r"music\.youtube\.com/browse/(MPREb_[\w-]+)"), "album"),
    (re.compile(r"music\.youtube\.com/(?:channel|browse)/(UC[\w-]+)"), "artist"),
    (re.compile(r"(?:music\.youtube\.com|(?:www\.)?youtube\.com)/watch\?(?:.*&)?v=([\w-]+)"), "track"),
    (re.compile(r"youtu\.be/([\w-]+)"), "track"),
]

# Spoken numbers → digits. STT writes "ninety's two thousands" where the
# catalogue says "90s, 2000s" (INVESTIGATION_2026-11-07_ma_pandora_and_ui.md:
# the spelled-out query scored 0.51–0.63 against "90s, 2000s, Today's Hits
# Radio", the digit form 0.91), and the model passing the query does not
# reliably convert them. The digit form is scored *alongside* the query as
# said, never instead of it, so a name that is spelled out for real
# ("Three Dog Night", "Twenty One Pilots") still matches itself.
_UNITS = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen "
    "fourteen fifteen sixteen seventeen eighteen nineteen".split())}
_TENS = {w: 10 * i for i, w in enumerate(
    "twenty thirty forty fifty sixty seventy eighty ninety".split(), start=2)}
_TENS_STEM = {"twent": 20, "thirt": 30, "fort": 40, "fift": 50, "sixt": 60,
              "sevent": 70, "eight": 80, "ninet": 90}
_U19 = "|".join(sorted(_UNITS, key=len, reverse=True))
_U9 = "one|two|three|four|five|six|seven|eight|nine"
_T = "|".join(_TENS)
_SEP = r"[\s-]+"
_NUMERAL_RULES = [
    # "two thousands", "the two thousand's" → 2000s
    (re.compile(r"\btwo" + _SEP + r"thousand'?s\b", re.I), lambda m: "2000s"),
    # "ninety's", "nineties", "ninetys" → 90s
    (re.compile(r"\b(" + "|".join(_TENS_STEM) + r")(?:ies|y'?s)\b", re.I),
     lambda m: f"{_TENS_STEM[m.group(1).lower()]}s"),
    # "nineteen eighty four" → 1984, "nineteen ninety" → 1990
    (re.compile(r"\bnineteen" + _SEP + r"(" + _T + r")(?:" + _SEP + r"(" + _U9 + r"))?\b", re.I),
     lambda m: str(1900 + _TENS[m.group(1).lower()] + (_UNITS[m.group(2).lower()] if m.group(2) else 0))),
    # "two thousand (and) seven" → 2007
    (re.compile(r"\btwo" + _SEP + r"thousand(?:" + _SEP + r"and)?" + _SEP + r"(" + _U19 + r")\b", re.I),
     lambda m: str(2000 + _UNITS[m.group(1).lower()])),
    (re.compile(r"\btwo" + _SEP + r"thousand\b", re.I), lambda m: "2000"),
    # "twenty one" → 21, then the lone words
    (re.compile(r"\b(" + _T + r")" + _SEP + r"(" + _U9 + r")\b", re.I),
     lambda m: str(_TENS[m.group(1).lower()] + _UNITS[m.group(2).lower()])),
    (re.compile(r"\b(" + _T + r")\b", re.I), lambda m: str(_TENS[m.group(1).lower()])),
    (re.compile(r"\b(" + _U19 + r")\b", re.I), lambda m: str(_UNITS[m.group(1).lower()])),
]


# A radio request in the user's own words: "play <name> radio [on Pandora]
# [in the kitchen]" or "play the radio station <name> [in the kitchen]".
# "radio"/"station" must close the name, or "radio station"/"station" open
# it, so "play Radio Ga Ga by Queen" is not a station request.
_VERB = r"^\W*(?:(?:ok(?:ay)?|hey)\s+\w+[,\s]+)?(?:please\s+)?(?:play|put\s+on|listen\s+to|start|turn\s+on)\s+"
# After the station word: a place or provider ("on Pandora", "in the
# kitchen"), or the end of the sentence — anything after a full stop is
# other speech the transcript caught ("Play Anime Pop Radio. That's probably
# about it…", INVESTIGATION_2026-11-08_anime_pop_radio_hang.md).
_TAIL = r"(?:\s+(?:on|from|via|in|using)\b.*|[.!?]\s.*)?[\s.!?]*$"
_RADIO_AFTER = re.compile(_VERB + r"(?:the\s+|my\s+|some\s+)?(?P<name>.+?),?\s+(?:radio(?:\s+station)?|station)" + _TAIL, re.I)
_RADIO_BEFORE = re.compile(_VERB + r"(?:the\s+)?(?:radio\s+station|station)\s+(?P<name>.+?)"
                           r"(?:\s+(?:in|on)\s+(?:the\s+)?\S.*)?[\s.!?]*$", re.I)


def radio_name(said: str | None) -> str | None:
    """The station name when `said` asks for a radio station, else None."""
    for rx in (_RADIO_AFTER, _RADIO_BEFORE):
        m = rx.match(said or "")
        if m and m.group("name").strip(" ,"):
            return m.group("name").strip(" ,")
    return None


def numerals(text: str | None) -> str:
    """Spoken numbers in `text` written as digits; everything else untouched."""
    out = text or ""
    for rx, fn in _NUMERAL_RULES:
        out = rx.sub(fn, out)
    return out


_BY_RE = re.compile(r"^(?P<name>.+)\s+by\s+(?:the\s+)?(?:artist\s+|band\s+)?(?P<artist>.+)$", re.IGNORECASE)


@dataclass
class Query:
    text: str                         # cleaned query, as MA should search it
    provider: str | None = None       # provider domain the user named, if any
    uri: str | None = None            # direct MA URI from a pasted link
    uri_type: str | None = None       # its media type
    name: str | None = None           # "X" of "X by Y"
    artist: str | None = None         # "Y" of "X by Y"

    def digits(self) -> "Query | None":
        """The same query with spoken numbers as digits, or None when it has none."""
        alt = Query(text=numerals(self.text), provider=self.provider, uri=self.uri,
                    uri_type=self.uri_type, name=self.name and numerals(self.name),
                    artist=self.artist and numerals(self.artist))
        return alt if (alt.text, alt.name, alt.artist) != (self.text, self.name, self.artist) else None


def normalize(query: str, artist: str | None = None, *, combine_artist: bool = False) -> Query:
    """Clean one spoken/typed query. Never raises; worst case returns it as-is.

    combine_artist (work item M43, fix round 1, F2): a separate `artist` is
    read as if the query had said "X by Y", so the combined text and the
    bare title are both searched and scored, as they are when the artist
    comes in the query. Without it (the default; /music/voice did so until
    M61 retired it) the query is the name and the artist only re-ranks, as before M43: "Destiny
    Waving" searched alone with artist "Ulrich Schnauss" let a stranger's
    "DESTINY WAVE" win (docs/sprint/M43-e2e.md, F2). An artist the query
    already names (as whole words, folded) is not appended: "Pink Floyd" +
    "Pink Floyd" read as "Pink Floyd by Pink Floyd" let an album by the band
    beat the artist, and "Justin Johnson Radio" + "Justin Johnson" fell
    under the threshold (docs/sprint/M43-e2e2.md, F7); the artist then
    re-ranks as before M43."""
    raw = (query or "").strip()
    for rx, kind in _URL_RES:
        m = rx.search(raw)
        if m:
            return Query(text=raw, provider="ytmusic", uri=f"ytmusic://{kind}/{m.group(1)}", uri_type=kind)
    text, provider = raw, None
    # Strip repeatedly: "X from YouTube Music on Pandora" is nonsense, but
    # "X, on YouTube" then a stray period should both go.
    while True:
        m = _HINT_RE.search(text)
        if not m or m.start() == 0:
            break
        provider = provider or next(k for k in _PROVIDERS if m.group(k))
        text = text[:m.start()].rstrip(" ,")
    if artist and artist.strip() and combine_artist:
        said = _BY_RE.match(text)
        if said and fold(said.group("artist")) == fold(artist):
            artist = None               # read from the text below, as when it was said
        elif f" {fold(artist)} " not in f" {fold(text)} ":
            text = f"{text} by {artist.strip()}"
            artist = None               # read from the text below, as when it was said
    q = Query(text=text, provider=provider)
    if artist:
        q.name, q.artist = text, artist.strip()
    else:
        m = _BY_RE.match(text)
        if m:
            q.name, q.artist = m.group("name").strip(), m.group("artist").strip()
    return q


# ── scoring ──────────────────────────────────────────────────────────────────

def fold(s: str | None) -> str:
    """Lowercase, strip accents and punctuation, '&' → 'and', drop a leading 'the'."""
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c)).lower().replace("&", " and ")
    s = re.sub(r"[^\w\s]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s[4:] if s.startswith("the ") else s


def _ratio(a: str, b: str) -> float:
    return SequenceMatcher(None, a, b).ratio() if a and b else 0.0


def similarity(a: str | None, b: str | None) -> float:
    """0..1. Max of the token-level and space-collapsed ratios, with 'and'
    dropped from the collapsed form ('Kruder & Dorfmeister' ≈ 'Kuru Dorf Meister')."""
    fa, fb = fold(a), fold(b)
    if not fa or not fb:
        return 0.0
    if fa == fb:
        return 1.0
    squash = lambda s: re.sub(r"\band\b|\s", "", s)  # noqa: E731
    return max(_ratio(fa, fb), _ratio(squash(fa), squash(fb)))


def prefix_similarity(q: str | None, name: str | None) -> float:
    """`q` against the same number of leading words of `name`, discounted —
    'Hotel Costes 3' vs 'Hôtel Costes 3 - Etage 3'. Never beats an exact match."""
    fq, fn = fold(q).split(), fold(name).split()
    if not fq or len(fn) <= len(fq):
        return 0.0
    return 0.92 * similarity(" ".join(fq), " ".join(fn[:len(fq)]))


@dataclass
class Candidate:
    uri: str
    media_type: str
    name: str
    artists: list[str] = field(default_factory=list)
    providers: set[str] = field(default_factory=set)
    in_library: bool = False
    score: float = 0.0

    @property
    def artist(self) -> str | None:
        return " and ".join(self.artists) if self.artists else None


# Small preferences when two candidates score the same (music.yaml
# resolver): type_bonus, a whole album over its title track and the artist
# over a same-named album; provider_bonus, the user named this provider;
# library_bonus, we own it (a near-tie goes to the household's copy).


def candidates_from_search(result: dict | None) -> list[Candidate]:
    """MA `music/search` result → flat, URI-deduplicated candidates."""
    out: dict[str, Candidate] = {}
    for key in ("artists", "albums", "tracks", "playlists", "radio"):
        for it in (result or {}).get(key) or []:
            uri = it.get("uri")
            if not uri or uri in out:
                continue
            providers = {it.get("provider")} | {m.get("provider_domain") for m in it.get("provider_mappings") or []}
            providers = {p.split("--")[0] for p in providers if p}
            out[uri] = Candidate(
                uri=uri,
                media_type=it.get("media_type") or key.rstrip("s"),
                name=it.get("name") or "",
                artists=[a.get("name", "") for a in it.get("artists") or [] if a.get("name")],
                providers=providers,
                in_library=uri.startswith("library://"),
            )
    return list(out.values())


def _digits(s: str | None) -> set[str]:
    return set(re.findall(r"\d+", fold(s)))


def name_similarity(q: str | None, name: str | None) -> float:
    """Title match. A number the query names and the title lacks is a
    different record — 'Hotel Costes 3' is not 'Hôtel Costes' or '… 6'."""
    s = max(similarity(q, name), prefix_similarity(q, name))
    missing = _digits(q) - _digits(name)
    return s * 0.8 if missing else s


def word_coverage(q: str | None, c: Candidate) -> float:
    """How well the candidate covers every word of the request: the worst
    query word's best match among the candidate's name and artist words."""
    # "by" and "and" are glue, not content: "90s, 2000's and today's hits"
    # names "90s, 2000s, Today's Hits Radio" (similarity() drops "and" too).
    words = [w for w in fold(q).split() if w not in ("by", "and")]
    pool = fold(" ".join([c.name] + c.artists)).split()
    if not words or not pool:
        return 0.0
    return min(max(_ratio(w, p) for p in pool) for w in words)


# Ranking only (work item M61-step2): with no artist to confirm it, a near
# match that does not cover every word of the request is held at
# COVERAGE_CAP, under the candidates that do. "Destiny Waving" alone scored
# 0.92 against "Destiny Wave" by a stranger ("waving"→"wave" 0.60 per
# word); "Destiny Waiving" covers it at 0.92. 0.80, not 0.85: one misheard
# vowel in a six-letter word is 0.83 ("costas"→"costes", the "Hotel Costas"
# playlist miss, 2026-11-08). Until M61-step2 these were music.yaml's
# resolver.coverage_min and play_min_score (0.75, the cap 0.01 under it),
# and a score decided a play; now no score does (exact_match), and the
# values stay here so the ranking does not move.
COVERAGE_MIN = 0.80
COVERAGE_CAP = 0.74


def score(c: Candidate, q: Query) -> float:
    full = q.text
    s = name_similarity(full, c.name)
    if c.artists:
        # Discounted when the request named an artist: the split comparison
        # below is the precise one, and this one let the right artist pull a
        # wrong title over the line.
        k = 0.9 if q.artist else 1.0
        s = max(s, k * similarity(full, f"{c.name} {c.artists[0]}"),
                k * similarity(full, f"{c.name} by {c.artists[0]}"))
    if q.artist:
        if c.media_type == "artist":
            s = max(s, 0.85 * similarity(q.artist, c.name))
        elif c.artists:
            # Collapsed credit too: 'Ulrich Schnauss and Mark Peters'.
            art_s = max([similarity(q.artist, a) for a in c.artists] + [similarity(q.artist, c.artist)])
            # Multiplicative: the right artist cannot carry the wrong title
            # ('Far Away Trains Passing By' for 'Destiny Waving').
            s = max(s, name_similarity(q.name, c.name) * (0.75 + 0.25 * art_s))
    p = policy()
    if c.media_type in type(p.type_bonus).model_fields:
        s += getattr(p.type_bonus, c.media_type)
    if q.provider and q.provider in c.providers:
        s += p.provider_bonus
    if c.in_library:
        s += p.library_bonus
    if not q.artist and fold(full) != fold(c.name) and word_coverage(full, c) < COVERAGE_MIN:
        s = min(s, COVERAGE_CAP)                # after the bonuses, so none can lift it back
    return s


def rank(cands: list[Candidate], q: Query, media_type: str | None = None,
         also: list[Query] | tuple = ()) -> list[Candidate]:
    """Scored, best first. A typed request only considers that type. Each
    candidate scores its best against `q`, the extra readings in `also`
    (the name cut from the user's own sentence), and their digit forms."""
    pool = [c for c in cands if not media_type or c.media_type == media_type]
    queries = [x for q0 in (q, *also) for x in (q0, q0.digits()) if x is not None]
    for c in pool:
        c.score = max(score(c, x) for x in queries)
    return sorted(pool, key=lambda c: c.score, reverse=True)


# ── the exact rule (work item M61-step2) ────────────────────────────────────
# Code plays only an exact match; everything else goes to the music agent
# as ranked candidates (docs/sprint/M61-step2-criteria.md, scope 1; M61
# ruling 2.1). A request is exact when, after folding and merging one item
# across providers (same name, artist and type), exactly one item matches
# the name, and the artist and the type when the call gives them. Before,
# the top score played when it cleared 0.75: 11 of 47 production plays
# failed on that threshold, both ways (a title taken with the artist or
# type word ignored; a near miss dropped before the model saw it).

# Pandora names owned stations "<seed> Radio"; the model sends "Nujabes"
# with type radio, a user says "Nujabes station". One trailing word goes.
_RADIO_SUFFIX_RE = re.compile(r"\s+(?:radio station|radio|station)$")


def radio_key(s: str | None) -> str:
    """fold() with one trailing "radio", "station" or "radio station" off."""
    return _RADIO_SUFFIX_RE.sub("", fold(s))


def _name_key(name: str | None, media_type: str | None) -> str:
    return radio_key(name) if media_type == "radio" else fold(name)


def artist_key(a: str | None) -> str:
    """fold() of an artist credit, with an inverted "Last, First" read as
    "First Last" (M61-step2 fix round 1, F5): the library holds "Beans and
    Cornbread" credited both "Louis Jordan" and "Jordan, Louis". Only one
    comma with words on both sides, and no "&" or "and" on either side, so a
    band name with a comma ("Crosby, Stills & Nash", "Earth, Wind & Fire")
    stays as it is."""
    parts = (a or "").split(",")
    if len(parts) == 2:
        last, first = (fold(x) for x in parts)
        if last and first and "and" not in last.split() + first.split():
            return f"{first} {last}"
    return fold(a)


def _credits(c: Candidate) -> set[str]:
    names = c.artists + ([c.artist] if c.artist else [])
    return {fold(a) for a in names} | {artist_key(a) for a in names}


def _merge_key(c: Candidate) -> tuple:
    return (c.media_type, fold(c.name), tuple(sorted(artist_key(a) for a in c.artists)))


def merged(cands: list[Candidate], provider: str | None = None) -> list[Candidate]:
    """One copy per item: the same name, artist and type across providers
    (and within one) is one item. The copy kept is the one on the provider
    the user named, else the household's library copy, else the best
    ranked (the order given)."""
    groups: dict[tuple, list[Candidate]] = {}
    for c in cands:
        groups.setdefault(_merge_key(c), []).append(c)
    out = []
    for group in groups.values():
        out.append(min(enumerate(group), key=lambda ic: (
            not (provider and provider in ic[1].providers), not ic[1].in_library, ic[0]))[1])
    return out


def _readings(q: Query, media_type: str | None) -> list[tuple[str, str | None, str | None]]:
    """(name, artist, type) readings of the model's query. M43 F7: an artist
    equal to the query with no type given is the artist. A title with " by "
    in it ("Stand by Me") is also read whole, with no artist."""
    out = []
    for x in (q, q.digits()):
        if x is None:
            continue
        if x.artist and x.name:
            if not media_type and fold(x.artist) == fold(x.name):
                out.append((x.name, None, "artist"))
                continue
            out.append((x.name, x.artist, media_type))
        out.append((x.text, None, media_type))
    return list(dict.fromkeys(out))


def exact_matches(cands: list[Candidate], q: Query, media_type: str | None) -> list[Candidate]:
    """Every merged item that matches one reading of the model's query:
    the name equal after folding (radio: radio_key), the artist one of the
    credited when given (not for radio and playlists, which have owners, not
    artists; not for an artist, which is its own name), the type equal when
    given; a playlist on the provider the user named, when one was named."""
    hits = []
    for c in merged(cands, q.provider):
        for name, artist, mt in _readings(q, media_type):
            if mt and c.media_type != mt:
                continue
            if _name_key(c.name, c.media_type) != _name_key(name, c.media_type):
                continue
            if artist and c.media_type not in ("radio", "playlist", "artist") and fold(artist) not in _credits(c):
                continue
            if c.media_type == "playlist" and q.provider and q.provider not in c.providers:
                continue
            hits.append(c)
            break
    return hits


def exact_match(cands: list[Candidate], q: Query, media_type: str | None) -> "Candidate | None":
    """The one item the query names exactly, or None (none, or two or more
    distinct items: the model decides between them). `said` is never
    passed here: the user's own words add candidates, never veto."""
    hits = exact_matches(cands, q, media_type)
    return hits[0] if len(hits) == 1 else None


# ── resolving a named request (search, score, choose) ───────────────────────
# The body of main._resolve_named since sprint M11. The I/O is passed in:
# main hands over its Music Assistant search and library listing (pinned:
# tests/test_music_live_pin.py).

@dataclass
class Resolution:
    winner: "Candidate | None"        # the exact match to play, or None
    best: "Candidate | None"          # the top ranked candidate
    stage: int                        # 2 when "X by Y" also listed Y's works
    n: int                            # candidates scored
    ranked: list = field(default_factory=list)
    searched: bool = True             # False: Music Assistant could not be searched
    # No winner because two or more distinct items match the query exactly
    # (exact_matches): the same-named items the music agent chooses between
    # (M61-step2 fix round 1, F2: the sentence names them, never "couldn't
    # find").
    ties: list = field(default_factory=list)


async def resolve_named(nq: Query, media_type: str | None, also: list[Query] | None = None, *,
                        search_each, library_items, library_scored, all_types: list[str],
                        search_limit: int, artist_limit: int) -> Resolution:
    """Search, rank, and the exact rule: the winner is the one item the
    model's query names exactly (exact_match), else None, with every
    candidate ranked for the music agent (M61-step2). `also` (the name cut
    from the user's sentence) adds searches and candidates, never a
    winner."""
    types = [media_type] if media_type in all_types + ["radio"] else all_types
    variants = [nq.text] + ([nq.name] if nq.artist and nq.name and nq.name != nq.text else [])
    also = also or []
    variants += [q.text for q in also]
    # MA's search is literal: "90s" finds what "ninety's" can't
    variants += [d.text for q in (nq, *also) if (d := q.digits()) is not None]
    variants = list(dict.fromkeys(variants))
    results = await asyncio.gather(*(search_each(v, types, search_limit) for v in variants))
    if media_type in library_scored:
        results.append(await library_items(media_type))
    if all(r is None for r in results):
        return Resolution(None, None, 1, 0, [], searched=False)
    cands: dict[str, Candidate] = {}
    for r in results:
        for c in candidates_from_search(r):
            cands.setdefault(c.uri, c)
    typed = media_type if media_type in types else None
    ranked = rank(list(cands.values()), nq, typed, also)
    stage = 1
    winner = exact_match(ranked, nq, typed)
    if nq.artist and winner is None:
        # "X by Y" with no exact X by Y: Y's albums and tracks, where a
        # misspelled title usually is.
        stage = 2
        works = [t for t in types if t in ("album", "track")] or ["album", "track"]
        for c in candidates_from_search(await search_each(nq.artist, works, artist_limit)):
            cands.setdefault(c.uri, c)
        ranked = rank(list(cands.values()), nq, typed, also)
        winner = exact_match(ranked, nq, typed)
    best = ranked[0] if ranked else None
    ties = exact_matches(ranked, nq, typed) if winner is None else []
    return Resolution(winner, best, stage, len(cands), ranked, ties=ties if len(ties) > 1 else [])


# ── the sentence parser (sprint M11) ─────────────────────────────────────────
# Built for M11's decision path (retired in M61); /music's stripped-request
# guard (main._stripped_request, music.yaml stripped_request.refuse) still
# reads a sentence with it. parse_sentence() is pure: the sentence, the real
# player and room names (HA's players template), nothing else.
#
# Rooms and players are matched from the right-hand end of the sentence
# against real names, never with a greedy "(in|on) {room}" slot: the
# blueprint's slot cut "The Girl with the Sun in Her Head by Orbital" into
# a title "The Girl with the Sun" and a room "Her Head by Orbital"
# (voice-music-control.md, 2026-09-16). The parser does not trim messy
# transcripts (sprint M14 sends those to the coordinator); radio_name()
# keeps cutting a station at a full stop.

def parser_words() -> "config_loader.Parser":
    """The parser's words in effect: config/music.yaml parser."""
    return config_loader.current().music.parser


def room_key(s: str | None) -> str:
    """Case/punctuation-insensitive key: 'the Office speaker' → 'office'.
    (main.resolve_players compares names with this.)"""
    s = " ".join((s or "").lower().replace("-", " ").replace("_", " ").split())
    s = re.sub(r"^(the|my)\s+", "", s)
    s = re.sub(r"\s+(speakers?|players?|room)$", "", s)
    return s


# Lead-ins the request verb may follow: the routing pin's (_MUSIC_RE) and
# radio_name()'s ("okay nabu, ...").
_LEAD = (r"^\W*(?:(?:ok(?:ay)?|hey)\s+\w+[,\s]+)?"
         r"(?:(?:please|kronk,?|hey\s+kronk,?|tell\s+kronk\s+to|can\s+you|could\s+you)\s+)*")
_REQUEST_VERB_RE = re.compile(
    _LEAD + r"(?P<verb>play|put\s+on|throw\s+on|listen\s+to|shuffle|queue\s+up|start|turn\s+on)\b[\s,:]*(?P<rest>.*)$",
    re.IGNORECASE | re.DOTALL)
# What routing._MUSIC_RE excludes (criterion 3; tests/test_music_parse.py
# checks the lists against the routing pattern): the news anywhere; a game,
# video, movie or podcast after a bare "play" with no music noun.
NOT_MUSIC_ALWAYS = ("news",)
NOT_MUSIC_AFTER_PLAY = ("game", "games", "video", "videos", "movie", "movies", "podcast")
MUSIC_NOUNS = ("radio", "station", "music", "song", "songs", "track", "tracks", "album", "albums",
               "playlist", "playlists", "artist", "mix", "pandora", "youtube", "spotify", "atlas", "the nas")
# Verbs that only ever mean music; "play" may mean a game, "start" a timer.
_MUSIC_ONLY_VERBS = {"put on", "throw on", "listen to", "shuffle", "queue up"}
_PROVIDER_WORD = r"(?:youtube\s*music|you\s*tube\s*music|yt\s*music|youtube|you\s*tube|pandora|spotify|atlas|the\s+nas|nas)"
_DEVICE_NOUNS = {"speaker", "speakers", "player", "players", "group", "room"}
_ROOM_PREP_RE = re.compile(r"(?:^|[\s,])(?:in|on)\s+", re.IGNORECASE)
_TAIL_PUNCT = " \t\n,.!?;:"
# Words after the request that ask for nothing: "please", "to play it",
# "for me" ("start an orbital radio to play on YouTube music").
_PLEASE_RE = re.compile(r"[\s,]+(?:please|(?:and|to)\s+play(?:\s+it)?|for\s+(?:me|us))$", re.IGNORECASE)


def _has_word(text: str, words) -> bool:
    return any(re.search(rf"\b{re.escape(w)}\b", text, re.IGNORECASE) for w in words)


def _provider_of(word: str) -> str:
    return next(k for k, v in _PROVIDERS.items() if re.fullmatch(v, word.strip(), re.IGNORECASE))


@dataclass
class Parsed:
    """What a sentence says, before any reading is decided."""
    sentence: str
    music: bool = True
    reason: str | None = None          # why it is not a music request
    verb: str | None = None
    words: str = ""                    # the request: no verb, room, provider or type word
    type: str | None = None            # media type a type word named
    type_word: str | None = None
    style_marker: str | None = None
    name: str | None = None            # X of "X by Y", else the words
    artist: str | None = None          # Y of "X by Y"
    by_generic: bool = False           # "songs by Y", "music by Y": Y is the artist asked for
    shuffle: bool = False
    provider: str | None = None        # provider domain the sentence named
    room: str | None = None            # the real area or player name matched
    room_kind: str | None = None       # area | player | unknown
    room_said: str | None = None       # the words that named it
    radio_name: str | None = None      # radio_name(sentence), when it names a station

    def as_dict(self) -> dict:
        return {k: v for k, v in self.__dict__.items() if v not in (None, "", False) or k == "music"}


def match_room(said: str, players: list[dict], min_score: float) -> tuple[str, str] | None:
    """(real name, 'player' | 'area') for a room or speaker clause, or None.
    Exact name first, then exact area (the blueprint's order), then the
    clause as part of a name ("the sonos" → "Sonos Move Derp"), then a near
    match. Never a name inside the clause: "the kitchen tapes" is a title,
    not the Kitchen."""
    key = room_key(said)
    if not key:
        return None
    names = [(p["name"], "player") for p in players if p.get("name")]
    areas = sorted({(p["area"], "area") for p in players if p.get("area")})
    for pool in (names, areas):
        hit = [x for x in pool if room_key(x[0]) == key]
        if len(hit) == 1:
            return hit[0]
    for pool in (names, areas):
        hit = [x for x in pool if key in room_key(x[0])]
        if len(hit) == 1:
            return hit[0]
    scored = sorted(((similarity(key, room_key(n)), (n, k)) for n, k in names + areas), reverse=True)
    if scored and scored[0][0] >= min_score and (len(scored) == 1 or scored[1][0] < scored[0][0]):
        return scored[0][1]
    return None


def _strip_tail(text: str) -> str:
    text = text.strip(_TAIL_PUNCT + "\"“”")
    while (m := _PLEASE_RE.search(text)):
        text = text[:m.start()].strip(_TAIL_PUNCT)
    return text


def _room_clause(text: str, players: list[dict], min_score: float):
    """(text before the clause, real name, kind, words said) for a room or
    speaker named at the right-hand end, else None. Prepositions are tried
    from the right; each candidate clause runs to the end of the text."""
    for m in reversed(list(_ROOM_PREP_RE.finditer(text))):
        said = _strip_tail(text[m.end():])
        if not said:
            continue
        hit = match_room(said, players, min_score)
        if hit:
            return text[:m.start()], hit[0], hit[1], said
        words = room_key(re.sub(r"^(the|my)\s+", "", said.lower())).split()
        raw = said.lower().split()
        if raw and raw[-1] in _DEVICE_NOUNS and 1 <= len(words) <= 4 and not _has_word(said, ["by"]):
            # "on the blue group": a speaker that does not exist. Said as a
            # target, so it is one; resolution names what exists.
            return text[:m.start()], room_key(said), "unknown", said
    return None


_IN_PROVIDER_RE = re.compile(
    rf"^(?P<pre>(?:the|my|a|an)\s+)?(?P<prov>{_PROVIDER_WORD})\s+(?=(?:playlist|station|radio|album|track|song|artist)\b)",
    re.IGNORECASE)


def _type_word(text: str, type_words: dict[str, str]):
    """(type, word, text without it) for a type word that opens or closes
    the request ("the album X", "X radio", "the radio station X"), else None."""
    words = sorted(type_words, key=len, reverse=True)
    alt = "|".join(re.escape(w) for w in words)
    lead = re.match(rf"^(?:(?:the|my|a|an)\s+)?(?P<w>radio\s+station|{alt})\b[\s,:]*(?P<rest>.+)$", text, re.I)
    if lead and lead.group("rest").strip(_TAIL_PUNCT):
        w = lead.group("w").lower()
        return ("radio" if w.startswith("radio") else type_words[w]), w, lead.group("rest"), "lead"
    trail = re.match(rf"^(?P<rest>.+?)[\s,]+(?P<w>radio\s+station|{alt})$", text, re.I)
    if trail and trail.group("rest").strip(_TAIL_PUNCT):
        w = trail.group("w").lower()
        return ("radio" if w.startswith("radio") else type_words[w]), w, trail.group("rest"), "trail"
    return None


def strip_fillers(text: str, fillers: list[str]) -> str:
    """Leading filler words off: 'some good deep house' with 'good' → 'deep house'."""
    alt = "|".join(re.escape(f) for f in sorted(fillers, key=len, reverse=True))
    prev = None
    while prev != text:
        prev = text
        text = re.sub(rf"^(?:{alt})\s+", "", text, flags=re.IGNORECASE).strip()
    return text


_GENERIC_ITEMS = {"music", "songs", "song", "tracks", "stuff", "something", "anything", "hits"}


def parse_sentence(sentence: str, players: list[dict] | None = None,
                   words: "config_loader.Parser | None" = None) -> Parsed:
    """Read one sentence. Never raises; never calls anything."""
    w = words or parser_words()
    players = players or []
    p = Parsed(sentence=sentence or "")
    m = _REQUEST_VERB_RE.match(p.sentence)
    if not m:
        p.music, p.reason = False, "no request verb at the start"
        return p
    p.verb = " ".join(m.group("verb").lower().split())
    rest = m.group("rest")
    if _has_word(rest, NOT_MUSIC_ALWAYS):
        p.music, p.reason = False, "the news is not music"
        return p
    has_noun = _has_word(rest, MUSIC_NOUNS)
    if p.verb == "play" and not has_noun and _has_word(rest, NOT_MUSIC_AFTER_PLAY):
        p.music, p.reason = False, "a game, video, movie or podcast is not music"
        return p
    if p.verb in ("start", "turn on") and not has_noun:
        p.music, p.reason = False, f"'{p.verb}' without a music word is not a music request"
        return p
    p.shuffle = p.verb == "shuffle"
    p.radio_name = radio_name(p.sentence)

    # The right-hand end: a provider clause and a room clause, in either
    # order ("... from YouTube Music, in the kitchen").
    rest = _strip_tail(rest)
    for _ in range(2):
        hm = _HINT_RE.search(" " + rest)
        if hm and hm.start() > 0 and not p.provider:
            p.provider = next(k for k in _PROVIDERS if hm.group(k))
            rest = _strip_tail((" " + rest)[:hm.start()])
            continue
        if not p.room and (rc := _room_clause(rest, players, w.room_min_score)):
            rest, p.room, p.room_kind, p.room_said = _strip_tail(rc[0]), rc[1], rc[2], rc[3]
            continue
        break

    # A provider inside the request: "my YouTube playlist anime bangers".
    if (im := _IN_PROVIDER_RE.match(rest)):
        p.provider = p.provider or _provider_of(im.group("prov"))
        rest = rest[im.end():]
    lead_type = False
    if (tw := _type_word(rest, w.type_words)):
        p.type, p.type_word, rest, lead_type = tw[0], tw[1], tw[2], tw[3] == "lead"
    rest = _strip_tail(re.sub(r"^(?:(?:a|an|my)\s+)", "", rest.strip(), flags=re.I))
    if p.radio_name and p.type in (None, "radio") and not lead_type:
        # The station the sentence names (radio_name, the live path's own
        # reading): it stops at a full stop, so trailing speech is not part
        # of the name ("Play Anime Pop Radio. That's probably about it ...").
        p.type, p.type_word = "radio", p.type_word or "radio"
        rest = _strip_tail(re.sub(r"^(?:(?:a|an|my|the)\s+)", "", p.radio_name, flags=re.I))
    rest = re.sub(r"\s+", " ", re.sub(r"[\"“”]", "", rest)).strip()
    p.words = rest

    bm = _BY_RE.match(rest)
    if bm:
        x, y = bm.group("name").strip("\"“” ,"), bm.group("artist").strip("\"“” ,")
        if strip_fillers(fold(x), w.fillers) in _GENERIC_ITEMS:
            p.by_generic, p.name, p.type = True, y, p.type or "artist"
        else:
            p.name, p.artist = x, y
    else:
        p.name = rest or None
    if not p.type and not p.by_generic:
        first, last = (fold(rest).split() or [""])[0], (fold(rest).split() or [""])[-1]
        if first in ("some", "something") and first in w.style_markers:
            p.style_marker = first
        elif last in w.style_markers and last not in ("some", "something"):
            p.style_marker = last
    return p
