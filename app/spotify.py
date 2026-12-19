"""Read a Spotify playlist through the Web API, as the signed-in owner.

Since February 2026, apps in Development Mode can only read the items of playlists
the signed-in user owns or collaborates on, and the app owner needs Spotify Premium.
The tracks endpoint is now /playlists/{id}/items and each row keeps the track under "item".
"""

import base64
import secrets
import time
from urllib.parse import urlencode

import requests

from . import config, state
from .models import Track

AUTH_URL = "https://accounts.spotify.com/authorize"
TOKEN_URL = "https://accounts.spotify.com/api/token"
API = "https://api.spotify.com/v1"
SCOPES = "playlist-read-private playlist-read-collaborative"


class SpotifyError(Exception):
    pass


def configured() -> bool:
    return bool(config.SPOTIFY_CLIENT_ID and config.SPOTIFY_CLIENT_SECRET and config.SPOTIFY_PLAYLIST)


def connected() -> bool:
    return bool(state.load().get("spotify_refresh_token"))


def login_url() -> tuple[str, str]:
    nonce = secrets.token_urlsafe(16)
    query = urlencode({
        "client_id": config.SPOTIFY_CLIENT_ID,
        "response_type": "code",
        "redirect_uri": config.SPOTIFY_REDIRECT_URI,
        "scope": SCOPES,
        "state": nonce,
    })
    return f"{AUTH_URL}?{query}", nonce


def _basic() -> str:
    raw = f"{config.SPOTIFY_CLIENT_ID}:{config.SPOTIFY_CLIENT_SECRET}".encode()
    return "Basic " + base64.b64encode(raw).decode()


def _token_request(data: dict) -> dict:
    r = requests.post(TOKEN_URL, data=data, headers={"Authorization": _basic()}, timeout=20)
    if r.status_code != 200:
        raise SpotifyError(f"Spotify token request failed ({r.status_code}): {r.text[:200]}")
    tok = r.json()
    values = {
        "spotify_access_token": tok["access_token"],
        "spotify_expires_at": time.time() + tok.get("expires_in", 3600) - 60,
    }
    if tok.get("refresh_token"):  # Spotify may or may not rotate it
        values["spotify_refresh_token"] = tok["refresh_token"]
    state.update(**values)
    return tok


def exchange_code(code: str) -> None:
    _token_request({"grant_type": "authorization_code", "code": code,
                    "redirect_uri": config.SPOTIFY_REDIRECT_URI})


def _access_token() -> str:
    s = state.load()
    if s.get("spotify_access_token") and s.get("spotify_expires_at", 0) > time.time():
        return s["spotify_access_token"]
    if not s.get("spotify_refresh_token"):
        raise SpotifyError("Spotify is not connected yet. Open the web page and click Connect Spotify.")
    return _token_request({"grant_type": "refresh_token",
                           "refresh_token": s["spotify_refresh_token"]})["access_token"]


def _get(client: requests.Session, url: str, params: dict | None = None) -> dict:
    for _ in range(5):
        r = client.get(url, params=params, timeout=30,
                       headers={"Authorization": f"Bearer {_access_token()}"})
        if r.status_code == 429:
            time.sleep(min(int(r.headers.get("Retry-After", "5")), 60))
            continue
        if r.status_code == 401:
            state.update(spotify_expires_at=0)
            continue
        if r.status_code != 200:
            raise SpotifyError(f"Spotify API {r.status_code} for {url}: {r.text[:200]}")
        return r.json()
    raise SpotifyError("Spotify API kept rate limiting or rejecting the token")


def parse_row(row: dict) -> Track | None:
    # New shape: row["item"] is the track and row["track"] is a boolean. Old shape: row["track"].
    t = row.get("item")
    if not isinstance(t, dict):
        t = row.get("track")
    if not isinstance(t, dict) or t.get("type", "track") != "track":
        return None  # podcast episode, removed track, etc.
    track_id = t.get("id") or t.get("uri") or t.get("name")  # local files have no id
    if not track_id:
        return None
    return Track(
        source="spotify",
        id=track_id,
        title=t.get("name") or "",
        artists=[a.get("name", "") for a in t.get("artists") or [] if a.get("name")],
        duration=round(t["duration_ms"] / 1000) if t.get("duration_ms") else None,
        album=(t.get("album") or {}).get("name", ""),
    )


def fetch_playlist() -> tuple[str, list[Track]]:
    pid = config.SPOTIFY_PLAYLIST
    with requests.Session() as client:
        meta = _get(client, f"{API}/playlists/{pid}", {"fields": "name"})
        tracks: list[Track] = []
        url: str | None = f"{API}/playlists/{pid}/items"
        params: dict | None = {"limit": 50, "additional_types": "track"}
        while url:
            page = _get(client, url, params)
            params = None  # "next" already carries the query
            for row in page.get("items") or []:
                track = parse_row(row)
                if track:
                    tracks.append(track)
            url = page.get("next")
    return meta.get("name", pid), tracks
