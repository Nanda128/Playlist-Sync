"""Read a YouTube Music playlist with ytmusicapi.

Public and unlisted playlists need no login. For a private playlist, put a ytmusicapi
browser.json in /data (see SETUP.md).
"""

from ytmusicapi import YTMusic

from . import config
from .models import Track


def client() -> YTMusic:
    if config.YTM_AUTH_FILE.exists():
        return YTMusic(str(config.YTM_AUTH_FILE))
    return YTMusic()


def parse_item(item: dict) -> Track | None:
    video_id = item.get("videoId")
    if not video_id:
        return None  # deleted or unplayable entry
    return Track(
        source="youtube",
        id=video_id,
        title=item.get("title") or "",
        # Auto-generated channels are named "Artist - Topic".
        artists=[a["name"].removesuffix(" - Topic") for a in item.get("artists") or [] if a.get("name")],
        duration=item.get("duration_seconds"),
        album=(item.get("album") or {}).get("name", "") if item.get("album") else "",
    )


def fetch_playlist() -> tuple[str, list[Track]]:
    data = client().get_playlist(config.YTM_PLAYLIST, limit=None)
    tracks = [t for t in (parse_item(i) for i in data.get("tracks") or []) if t]
    return data.get("title") or config.YTM_PLAYLIST, tracks


def find_song(track: Track) -> str | None:
    """Search YouTube Music for a Spotify track and return the best videoId."""
    query = f"{' '.join(track.artists[:2])} {track.title}".strip()
    results = YTMusic().search(query, filter="songs", limit=5)
    from .compare import same_song  # avoid a circular import at module load

    for r in results:
        candidate = parse_item(r)
        if candidate and same_song(track, candidate):
            return candidate.id
    return results[0]["videoId"] if results and results[0].get("videoId") else None
