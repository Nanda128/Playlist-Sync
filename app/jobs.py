"""The two jobs: compare the playlists, and download everything into a zip."""

import logging
import threading
import time
from datetime import datetime, timezone

from . import config, downloader, notify, spotify, state, ytmusic
from .compare import Report, compare
from .models import Track

log = logging.getLogger("playlist-sync")


def _track_dict(t: Track, missing_on: str) -> dict:
    return {"key": t.key, "label": t.label, "url": t.url,
            "search": notify._search_link(t, missing_on)}


def fetch_both() -> tuple[Report, list[Track]]:
    downloader.set_progress(current="Reading the YouTube Music playlist")
    yt_name, yt = ytmusic.fetch_playlist()
    if spotify.configured():
        downloader.set_progress(current="Reading the Spotify playlist")
        sp_name, sp = spotify.fetch_playlist()
    else:
        sp_name, sp = "(Spotify not set up)", []
    ignored = set(state.load().get("ignored", []))
    return compare(sp_name, sp, yt_name, yt, ignored), yt


def _save_report(report: Report) -> None:
    state.update(last_report={
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "spotify_name": report.spotify_name, "youtube_name": report.youtube_name,
        "spotify_count": report.spotify_count, "youtube_count": report.youtube_count,
        "matched": len(report.matched),
        "only_spotify": [_track_dict(t, "youtube") for t in report.only_spotify],
        "only_youtube": [_track_dict(t, "spotify") for t in report.only_youtube],
    }, last_error=None)


def check(scheduled: bool = False) -> None:
    report, yt = fetch_both()
    _save_report(report)
    log.info("Check done: %d matched, %d only on Spotify, %d only on YouTube Music",
             len(report.matched), len(report.only_spotify), len(report.only_youtube))
    s = state.load()
    changed = report.signature() != s.get("notified_signature")
    if config.NOTIFY_ON == "always" or (config.NOTIFY_ON == "changes" and changed):
        if notify.send(report):
            state.update(notified_signature=report.signature())
    if scheduled and config.AUTO_DOWNLOAD:
        downloader.download_all(_entries(report, yt))


def _entries(report: Report, yt: list[Track]) -> list[tuple[Track, str]]:
    entries = [(t, t.id) for t in yt]
    if config.INCLUDE_SPOTIFY_ONLY and report.only_spotify:
        have = {vid for _, vid in entries}
        entries += [(t, v) for t, v in downloader.resolve_spotify_only(report.only_spotify) if v not in have]
    return entries


def download_zip() -> None:
    report, yt = fetch_both()
    _save_report(report)
    try:
        results = downloader.download_all(_entries(report, yt))
    except downloader.BotBlocked as exc:
        if not any(r[2] for r in exc.results):
            raise  # nothing downloaded: show the error instead of an empty zip
        results = exc.results
        state.update(last_error=str(exc))
    path = downloader.build_zip(report.youtube_name, results)
    failed = sum(1 for r in results if not r[2])
    state.update(last_zip={"name": path.name, "songs": len(results) - failed, "failed": failed})
    log.info("Zip ready: %s (%d songs, %d failed)", path.name, len(results) - failed, failed)


def start(kind: str, scheduled: bool = False) -> bool:
    """Run a job in a background thread. Returns False if one is already running."""
    if not downloader.lock.acquire(blocking=False):
        return False
    target = check if kind == "check" else download_zip

    def run():
        downloader.progress.clear()
        downloader.set_progress(running=True, kind=kind, started=time.time(), done=0, total=0, current="")
        try:
            if kind == "check":
                target(scheduled=scheduled)
            else:
                target()
        except Exception as exc:
            log.exception("%s job failed", kind)
            state.update(last_error=f"{datetime.now():%Y-%m-%d %H:%M} {kind}: {exc}")
            if scheduled and config.NOTIFY_ON != "never":
                msg = f"Daily playlist check failed: {exc}"[:1500]
                notify.send_text("Playlist check failed", f"{msg}\n{config.PUBLIC_URL}",
                                 f"{msg}\n{config.PUBLIC_URL}", msg, tags=["warning"], priority=4)
        finally:
            downloader.set_progress(running=False)
            downloader.lock.release()

    threading.Thread(target=run, daemon=True, name=f"job-{kind}").start()
    return True
