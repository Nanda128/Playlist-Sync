"""Download songs with yt-dlp into a library cache, then pack them into a zip.

Each song is downloaded once, to /data/library/<videoId>.<ext>, so later zips only
fetch new songs. Only one job (check or download) runs at a time.
"""

import logging
import re
import threading
import time
import zipfile
from datetime import datetime
from pathlib import Path

import yt_dlp

from . import config, state
from .models import Track

log = logging.getLogger("playlist-sync")
AUDIO_EXTS = {".mp3", ".m4a", ".opus", ".ogg", ".webm", ".flac", ".aac", ".wav"}

BLOCK_LIMIT = 3  # stop after this many "confirm you're not a bot" failures in a row
lock = threading.Lock()
progress: dict = {"running": False}


def set_progress(**values) -> None:
    progress.update(values)


def cached_file(video_id: str) -> Path | None:
    for p in config.LIBRARY_DIR.glob(f"{glob_escape(video_id)}.*"):
        if p.suffix.lower() in AUDIO_EXTS:
            return p
    return None


def glob_escape(s: str) -> str:
    return re.sub(r"([\[\]\*\?])", r"[\1]", s)


def _ydl_options() -> dict:
    codec = None if config.AUDIO_FORMAT == "best" else config.AUDIO_FORMAT
    opts = {
        "format": "bestaudio/best",
        "outtmpl": str(config.LIBRARY_DIR / "%(id)s.%(ext)s"),
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "writethumbnail": True,
        # Be gentle: YouTube flags fast bulk downloads from datacenter IPs as bots.
        "sleep_interval": 3,
        "max_sleep_interval": 8,
        "retries": 5,
        "postprocessors": [
            {"key": "FFmpegExtractAudio", "preferredcodec": codec or "best", "preferredquality": "0"},
            {"key": "FFmpegMetadata", "add_metadata": True},
            {"key": "EmbedThumbnail"},
        ],
    }
    if config.YTDLP_COOKIES.exists():
        opts["cookiefile"] = str(config.YTDLP_COOKIES)
    return opts


def download(video_id: str) -> Path:
    found = cached_file(video_id)
    if found:
        return found
    config.LIBRARY_DIR.mkdir(parents=True, exist_ok=True)
    with yt_dlp.YoutubeDL(_ydl_options()) as ydl:
        ydl.download([f"https://music.youtube.com/watch?v={video_id}"])
    found = cached_file(video_id)
    if not found:
        raise RuntimeError("yt-dlp finished but no audio file was written")
    return found


def safe_name(s: str) -> str:
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", s).strip(" .")
    return s[:150] or "untitled"


def download_all(entries: list[tuple[Track, str]]) -> list[tuple[Track, str, Path | None, str]]:
    """entries: (track to name the file after, YouTube videoId). Returns per-song results."""
    results = []
    seen: set[str] = set()
    entries = [e for e in entries if not (e[1] in seen or seen.add(e[1]))]  # drop duplicates
    total = len(entries)
    blocked_in_a_row = 0
    for i, (track, video_id) in enumerate(entries, 1):
        set_progress(done=i - 1, total=total, current=track.label)
        if blocked_in_a_row >= BLOCK_LIMIT:
            # Retrying every song only makes YouTube trust the server's IP even less.
            results.append((track, video_id, None, "skipped: YouTube is blocking this server (see SETUP.md, cookies)"))
            continue
        try:
            results.append((track, video_id, download(video_id), ""))
            blocked_in_a_row = 0
        except Exception as exc:  # yt-dlp raises many types; keep going with the rest
            msg = re.sub(r"\x1b\[[0-9;]*m", "", str(exc))[:300]
            log.warning("Download failed for %s (%s): %s", track.label, video_id, msg)
            results.append((track, video_id, None, msg))
            blocked_in_a_row = blocked_in_a_row + 1 if "not a bot" in msg else 0
    set_progress(done=total, total=total, current="")
    if blocked_in_a_row >= BLOCK_LIMIT:
        raise BotBlocked(results)
    return results


class BotBlocked(Exception):
    """YouTube asked the server to sign in; carries the partial results."""

    def __init__(self, results):
        super().__init__(
            "YouTube is asking this server to confirm it's not a bot, so downloads stopped. "
            + ("Your cookies.txt has probably expired: export a fresh one. "
               if config.YTDLP_COOKIES.exists() else "Add a cookies.txt to /data. ")
            + "See SETUP.md, 'If YouTube blocks the server'.")
        self.results = results


def build_zip(name: str, results: list[tuple[Track, str, Path | None, str]]) -> Path:
    config.ZIP_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M")
    path = config.ZIP_DIR / f"{safe_name(name)}_{stamp}.zip"
    tmp = path.with_suffix(".zip.part")
    width = max(3, len(str(len(results))))
    failed = []
    set_progress(current="Packing the zip")
    # Audio is already compressed, so store it as is; deflating would only cost CPU.
    with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_STORED, allowZip64=True) as zf:
        for n, (track, video_id, file, error) in enumerate(results, 1):
            if file:
                zf.write(file, f"{n:0{width}d} {safe_name(track.label)}{file.suffix}")
            else:
                failed.append(f"{track.label}  https://music.youtube.com/watch?v={video_id}  {error}")
        if failed:
            zf.writestr("FAILED.txt", "These songs could not be downloaded:\n\n" + "\n".join(failed) + "\n")
    tmp.rename(path)
    for old in list_zips()[config.KEEP_ZIPS:]:
        old.unlink(missing_ok=True)
    return path


def list_zips() -> list[Path]:
    if not config.ZIP_DIR.exists():
        return []
    return sorted(config.ZIP_DIR.glob("*.zip"), key=lambda p: p.stat().st_mtime, reverse=True)


def resolve_spotify_only(tracks: list[Track]) -> list[tuple[Track, str]]:
    """Find a YouTube Music videoId for each Spotify-only song; cached in state.json."""
    from . import ytmusic

    cache: dict = state.load().get("resolved", {})
    out = []
    for t in tracks:
        set_progress(current=f"Searching YouTube Music for {t.label}")
        vid = cache.get(t.id)
        if not vid:
            try:
                vid = ytmusic.find_song(t)
            except Exception as exc:
                log.warning("Search failed for %s: %s", t.label, exc)
                vid = None
            if vid:
                cache[t.id] = vid
            time.sleep(1)
        if vid:
            out.append((t, vid))
    state.update(resolved=cache)
    return out
