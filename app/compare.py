"""Match songs across Spotify and YouTube Music by title, artist and length.

The two services never share IDs, so matching is by name. Titles are cleaned first:
"Song (feat. X) - 2011 Remaster" and "Song [Official Video]" both become "song".
"""

import re
import unicodedata
from dataclasses import dataclass, field
from difflib import SequenceMatcher

from .models import Track

# Bracketed or dashed suffixes that don't change which song it is.
NOISE = (
    r"feat|ft|featuring|with|remaster|remastered|official|video|audio|lyric|lyrics|visualizer|"
    r"explicit|clean|hd|hq|4k|mv|m/v|radio edit|single version|album version|original mix|mono|stereo"
)
BRACKET_RE = re.compile(r"[\(\[\{]([^\)\]\}]*)[\)\]\}]")
DASH_SUFFIX_RE = re.compile(rf"\s+-\s+.*\b({NOISE})\b.*$", re.I)
FEAT_RE = re.compile(r"\s+(feat\.?|ft\.?|featuring)\s+.*$", re.I)
NOISE_RE = re.compile(rf"\b({NOISE})\b", re.I)
ARTIST_SUFFIX_RE = re.compile(r"(vevo|\s*-\s*topic|\s+official)$", re.I)


def _plain(s: str) -> str:
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    s = s.replace("&", " and ")
    s = re.sub(r"[^\w\s]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def clean_title(title: str) -> str:
    t = BRACKET_RE.sub(lambda m: "" if NOISE_RE.search(m.group(1)) else m.group(0), title)
    t = DASH_SUFFIX_RE.sub("", t)
    t = FEAT_RE.sub("", t)
    return _plain(t)


def clean_artist(name: str) -> str:
    return _plain(ARTIST_SUFFIX_RE.sub("", name.strip()))


def title_variants(track: Track) -> set[str]:
    """YouTube uploads are often titled "Artist - Song", so also try the part after the dash."""
    variants = {clean_title(track.title)}
    if track.source == "youtube" and " - " in track.title:
        head, tail = track.title.split(" - ", 1)
        variants.add(clean_title(tail))
        variants.add(clean_title(head))
    return {v for v in variants if v}


def _artists(track: Track) -> set[str]:
    names = {clean_artist(a) for a in track.artists}
    if track.source == "youtube" and " - " in track.title:  # "Artist - Song" upload with a channel name as the artist
        names.add(clean_artist(track.title.split(" - ", 1)[0]))
    return {n for n in names if n}


def _artists_overlap(a: Track, b: Track) -> bool:
    aa, bb = _artists(a), _artists(b)
    if not aa or not bb:
        return True  # nothing to compare against
    for x in aa:
        for y in bb:
            if x == y or x in y or y in x:
                return True
    return False


def _length_ok(a: Track, b: Track, slack: int = 15) -> bool:
    if not a.duration or not b.duration:
        return True
    return abs(a.duration - b.duration) <= max(slack, 0.1 * max(a.duration, b.duration))


def score(a: Track, b: Track) -> float:
    """0 to 1: how likely a and b are the same song."""
    ta, tb = title_variants(a), title_variants(b)
    if ta & tb and _artists_overlap(a, b):
        return 1.0 if _length_ok(a, b, 30) else 0.8
    best = max((SequenceMatcher(None, x, y).ratio() for x in ta for y in tb), default=0)
    if not _artists_overlap(a, b):
        best *= 0.75
    if not _length_ok(a, b):
        best *= 0.8
    return best


def same_song(a: Track, b: Track, threshold: float = 0.86) -> bool:
    return score(a, b) >= threshold


@dataclass
class Report:
    spotify_name: str
    youtube_name: str
    spotify_count: int
    youtube_count: int
    matched: list[tuple[Track, Track]] = field(default_factory=list)
    only_spotify: list[Track] = field(default_factory=list)
    only_youtube: list[Track] = field(default_factory=list)

    @property
    def in_sync(self) -> bool:
        return not self.only_spotify and not self.only_youtube

    def signature(self) -> str:
        """Changes when the set of differences changes; used to avoid repeat notifications."""
        keys = sorted(t.key for t in self.only_spotify + self.only_youtube)
        return "|".join(keys)


def compare(spotify_name: str, sp: list[Track], youtube_name: str, yt: list[Track],
            ignored: set[str] | None = None, threshold: float = 0.86) -> Report:
    ignored = ignored or set()
    report = Report(spotify_name, youtube_name, len(sp), len(yt))
    remaining = [t for t in yt if t.key not in ignored]
    # Pass 1: exact cleaned-title matches. Pass 2: fuzzy best match above the threshold.
    unmatched: list[Track] = []
    for s in sp:
        if s.key in ignored:
            continue
        hit = next((y for y in remaining if score(s, y) == 1.0), None)
        if hit:
            report.matched.append((s, hit))
            remaining.remove(hit)
        else:
            unmatched.append(s)
    for s in unmatched:
        best, best_score = None, threshold
        for y in remaining:
            sc = score(s, y)
            if sc >= best_score:
                best, best_score = y, sc
        if best:
            report.matched.append((s, best))
            remaining.remove(best)
        else:
            report.only_spotify.append(s)
    report.only_youtube = remaining
    return report
