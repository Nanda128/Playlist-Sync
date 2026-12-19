"""Settings, all read from environment variables (set them in Dokploy's Environment tab)."""

import os
from pathlib import Path


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _bool(name: str, default: bool) -> bool:
    value = _env(name)
    if not value:
        return default
    return value.lower() in {"1", "true", "yes", "on"}


def playlist_id(value: str) -> str:
    """Accept either a bare ID or a full share link and return the ID."""
    value = value.strip()
    if "list=" in value:  # https://music.youtube.com/playlist?list=PL...
        value = value.split("list=", 1)[1]
    elif "/playlist/" in value:  # https://open.spotify.com/playlist/37i9...?si=...
        value = value.split("/playlist/", 1)[1]
    elif value.startswith("spotify:playlist:"):
        value = value.rsplit(":", 1)[1]
    return value.split("&", 1)[0].split("?", 1)[0].split("/", 1)[0]


PUBLIC_URL = _env("PUBLIC_URL", "http://localhost:8000").rstrip("/")
SECRET_KEY = _env("SECRET_KEY")
ACCESS_CODE = _env("ACCESS_CODE")
DATA_DIR = Path(_env("DATA_DIR", "/data"))

SPOTIFY_CLIENT_ID = _env("SPOTIFY_CLIENT_ID")
SPOTIFY_CLIENT_SECRET = _env("SPOTIFY_CLIENT_SECRET")
SPOTIFY_PLAYLIST = playlist_id(_env("SPOTIFY_PLAYLIST"))
SPOTIFY_REDIRECT_URI = f"{PUBLIC_URL}/spotify/callback"

YTM_PLAYLIST = playlist_id(_env("YTM_PLAYLIST"))
# Optional: ytmusicapi browser.json, only needed for a private YouTube Music playlist.
YTM_AUTH_FILE = DATA_DIR / "browser.json"
# Optional: Netscape cookies.txt for yt-dlp, if YouTube asks the server to sign in.
YTDLP_COOKIES = DATA_DIR / "cookies.txt"

CHECK_TIME = _env("CHECK_TIME", "08:00")  # HH:MM, in TZ
TZ = _env("TZ", "Europe/Dublin")
NOTIFY_ON = _env("NOTIFY_ON", "changes")  # changes | always | never

# ntfy: the server's base URL (not the topic URL), the topic, and an access token if the topic is protected.
NTFY_URL = _env("NTFY_URL").rstrip("/")
NTFY_TOPIC = _env("NTFY_TOPIC")
NTFY_TOKEN = _env("NTFY_TOKEN")
if NTFY_URL.count("/") > 2 and not NTFY_TOPIC:  # a topic URL like https://ntfy.nanda.biz/playlists
    NTFY_URL, NTFY_TOPIC = NTFY_URL.rsplit("/", 1)

DISCORD_WEBHOOK_URL = _env("DISCORD_WEBHOOK_URL")
SMTP_HOST = _env("SMTP_HOST")
SMTP_PORT = int(_env("SMTP_PORT", "587"))
SMTP_USER = _env("SMTP_USER")
SMTP_PASSWORD = _env("SMTP_PASSWORD")
MAIL_FROM = _env("MAIL_FROM", SMTP_USER)
MAIL_TO = _env("MAIL_TO")

AUDIO_FORMAT = _env("AUDIO_FORMAT", "mp3")  # mp3 | m4a | opus | best
# Download new songs into the library during the daily check, so a zip is quick to build.
AUTO_DOWNLOAD = _bool("AUTO_DOWNLOAD", False)
# Also fetch songs that are only on Spotify, by searching YouTube Music for them.
INCLUDE_SPOTIFY_ONLY = _bool("INCLUDE_SPOTIFY_ONLY", True)
KEEP_ZIPS = int(_env("KEEP_ZIPS", "1"))

LIBRARY_DIR = DATA_DIR / "library"
ZIP_DIR = DATA_DIR / "zips"
STATE_FILE = DATA_DIR / "state.json"
