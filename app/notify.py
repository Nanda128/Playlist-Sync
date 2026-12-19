"""Send the daily report to ntfy, a Discord webhook and/or by email."""

import logging
import smtplib
from email.message import EmailMessage
from urllib.parse import quote_plus

import requests

from . import config
from .compare import Report
from .models import Track

log = logging.getLogger("playlist-sync")
MAX_LINES = 25


def _search_link(track: Track, on: str) -> str:
    q = quote_plus(f"{' '.join(track.artists[:2])} {track.title}")
    if on == "youtube":
        return f"https://music.youtube.com/search?q={q}"
    return f"https://open.spotify.com/search/{q}"


def _lines(tracks: list[Track], missing_on: str, markdown: bool | None) -> list[str]:
    """markdown=None gives bare song names (for ntfy, where a tap opens the web page)."""
    out = []
    for t in tracks[:MAX_LINES]:
        if markdown is None:
            out.append(f"- {t.label}")
        elif markdown:
            out.append(f"- [{t.label}]({t.url}) ([find]({_search_link(t, missing_on)}))")
        else:
            out.append(f"- {t.label}  {t.url}")
    if len(tracks) > MAX_LINES:
        out.append(f"- ...and {len(tracks) - MAX_LINES} more (see {config.PUBLIC_URL})")
    return out


def render(report: Report, markdown: bool | None) -> tuple[str, str]:
    if report.in_sync:
        subject = f"Playlists in sync ({report.spotify_count} songs)"
        return subject, f"{subject}: {report.spotify_name} and {report.youtube_name} match."
    subject = (f"Playlists differ: {len(report.only_spotify)} only on Spotify, "
               f"{len(report.only_youtube)} only on YouTube Music")
    parts = [subject, ""]
    if report.only_spotify:
        parts.append(f"Missing from YouTube Music ({report.youtube_name}):")
        parts += _lines(report.only_spotify, "youtube", markdown)
        parts.append("")
    if report.only_youtube:
        parts.append(f"Missing from Spotify ({report.spotify_name}):")
        parts += _lines(report.only_youtube, "spotify", markdown)
        parts.append("")
    if markdown is not None:
        parts.append(f"Details: {config.PUBLIC_URL}")
    return subject, "\n".join(parts).strip()


def send(report: Report) -> list[str]:
    subject, text = render(report, markdown=False)
    _, md = render(report, markdown=True)
    _, short = render(report, markdown=None)
    return send_text(subject, md, text, short, tags=["white_check_mark" if report.in_sync else "notes"])


def send_ntfy(title: str, message: str, tags: list[str], priority: int = 3) -> bool:
    headers = {}
    if config.NTFY_TOKEN:
        headers["Authorization"] = f"Bearer {config.NTFY_TOKEN}"
    if len(message) > 3900:  # ntfy turns longer messages into attachments
        message = message[:3900] + "\n..."
    try:
        r = requests.post(config.NTFY_URL, headers=headers, timeout=20, json={
            "topic": config.NTFY_TOPIC, "title": title, "message": message,
            "tags": tags, "priority": priority, "click": config.PUBLIC_URL,
            "actions": [{"action": "view", "label": "Open", "url": config.PUBLIC_URL}]})
        r.raise_for_status()
        return True
    except requests.RequestException as exc:
        log.error("ntfy failed: %s", exc)
        return False


def send_text(subject: str, md: str, text: str, short: str | None = None,
              tags: list[str] | None = None, priority: int = 3) -> list[str]:
    """Returns the channels that were sent to."""
    sent = []
    if config.NTFY_URL and config.NTFY_TOPIC:
        if send_ntfy(subject, short if short is not None else text, tags or [], priority):
            sent.append("ntfy")
    if config.DISCORD_WEBHOOK_URL:
        body = md
        if len(body) > 1900:
            body = body[:1900] + f"\n...\nFull list: {config.PUBLIC_URL}"
        try:
            r = requests.post(config.DISCORD_WEBHOOK_URL, timeout=20, json={
                "content": body, "flags": 4,  # 4 = suppress link previews
                "allowed_mentions": {"parse": []}})
            r.raise_for_status()
            sent.append("discord")
        except requests.RequestException as exc:
            log.error("Discord webhook failed: %s", exc)
    if config.SMTP_HOST and config.MAIL_TO:
        body = text
        msg = EmailMessage()
        msg["Subject"], msg["From"], msg["To"] = subject, config.MAIL_FROM, config.MAIL_TO
        msg.set_content(body)
        try:
            with smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT, timeout=30) as smtp:
                smtp.starttls()
                if config.SMTP_USER:
                    smtp.login(config.SMTP_USER, config.SMTP_PASSWORD)
                smtp.send_message(msg)
            sent.append("email")
        except (smtplib.SMTPException, OSError) as exc:
            log.error("Email failed: %s", exc)
    return sent
