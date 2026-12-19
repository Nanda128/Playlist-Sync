import os
import tempfile
import zipfile
from pathlib import Path

os.environ.update(DATA_DIR=tempfile.mkdtemp(), SECRET_KEY="k", ACCESS_CODE="letmein", SPOTIFY_CLIENT_ID="id",
                  SPOTIFY_CLIENT_SECRET="sec",
                  SPOTIFY_PLAYLIST="https://open.spotify.com/playlist/37i9dQZF1DX?si=abc",
                  YTM_PLAYLIST="https://music.youtube.com/playlist?list=PLxyz&si=1")

from app import compare, config, downloader, jobs, notify, spotify, state, ytmusic  # noqa: E402
from app.models import Track  # noqa: E402


def sp(title, artists, dur=200, id=None):
    return Track("spotify", id or title, title, artists, dur)


def yt(title, artists, dur=200, id=None):
    return Track("youtube", id or title, title, artists, dur)


def test_playlist_ids():
    assert config.SPOTIFY_PLAYLIST == "37i9dQZF1DX"
    assert config.YTM_PLAYLIST == "PLxyz"
    assert config.playlist_id("spotify:playlist:abc") == "abc"


def test_clean_title():
    assert compare.clean_title("Mr. Brightside - 2011 Remaster") == "mr brightside"
    assert compare.clean_title("Song (feat. Someone)") == "song"
    assert compare.clean_title("Song [Official Music Video]") == "song"
    assert compare.clean_title("Song (Live at Wembley)") == "song live at wembley"
    assert compare.clean_title("In the Navy - Original Version 1979") == "in the navy"
    assert compare.clean_title("Song - Live") == "song live"
    assert compare.clean_title("Beyoncé feat. X") == "beyonce"


def test_matching_variants():
    pairs = [
        (sp("Mr. Brightside", ["The Killers"]), yt("Mr. Brightside", ["The Killers"])),
        (sp("Song - Remastered 2009", ["Band"]), yt("Song", ["Band"], 203)),
        (sp("Halo", ["Beyoncé"]), yt("Beyoncé - Halo (Official Video)", ["BeyonceVEVO"], 230)),
        (sp("Rock & Roll", ["Led Zeppelin"]), yt("Rock and Roll", ["Led Zeppelin - Topic"])),
        (sp("Get Lucky (feat. Pharrell Williams)", ["Daft Punk", "Pharrell Williams"]),
         yt("Get Lucky", ["Daft Punk"])),
        (sp("In the Navy - Original Version 1979", ["Village People"], 345),
         yt("In The Navy", ["Village People"], 340)),
        (sp("In the Navy", ["Village People"]), yt("Village People - In the Navy (1979)", ["Village People VEVO"])),
        (sp("Song - Radio Edit", ["Band"]), yt("Song", ["Band"], 210)),
        (sp("Song - 2009 Version", ["Band"]), yt("Song (Deluxe Edition Bonus)", ["Band"])),
        (sp("Song", ["Band"]), yt("Song 1979 Version", ["Band"])),
    ]
    for a, b in pairs:
        assert compare.same_song(a, b), (a.title, b.title, compare.score(a, b))


def test_non_matches():
    assert not compare.same_song(sp("Hello", ["Adele"]), yt("Hello", ["Lionel Richie"], 250))
    assert not compare.same_song(sp("Yellow", ["Coldplay"]), yt("Clocks", ["Coldplay"]))
    assert not compare.same_song(sp("Song", ["Band"], 200), yt("Song (Live at Wembley)", ["Band"], 420))
    assert not compare.same_song(sp("Song - Live", ["Band"]), yt("Song", ["Band"]))
    assert not compare.same_song(sp("Song - Remix", ["Band"]), yt("Song", ["Band"]))
    assert not compare.same_song(sp("Song", ["Band"]), yt("Song Remix", ["Band"]))
    assert not compare.same_song(sp("Love", ["Band"]), yt("Love Story", ["Band"]))


def test_compare_report_and_ignore():
    s = [sp("A", ["X"]), sp("B", ["X"]), sp("C", ["Y"])]
    y = [yt("A", ["X"]), yt("B (Official Video)", ["X"]), yt("D", ["Z"])]
    r = compare.compare("S", s, "Y", y)
    assert [t.title for t in r.only_spotify] == ["C"]
    assert [t.title for t in r.only_youtube] == ["D"]
    assert len(r.matched) == 2 and not r.in_sync
    r2 = compare.compare("S", s, "Y", y, ignored={"spotify:C", "youtube:D"})
    assert r2.in_sync and r2.signature() == ""


def test_duplicates_each_matched_once():
    r = compare.compare("S", [sp("A", ["X"], id="1"), sp("A", ["X"], id="2")], "Y", [yt("A", ["X"])])
    assert len(r.matched) == 1 and len(r.only_spotify) == 1


def test_spotify_row_shapes():
    new = {"track": True, "item": {"type": "track", "id": "t1", "name": "N", "duration_ms": 201500,
                                   "artists": [{"name": "A"}], "album": {"name": "Al"}}}
    old = {"track": {"type": "track", "id": "t2", "name": "M", "artists": []}}
    episode = {"item": {"type": "episode", "id": "e"}}
    assert spotify.parse_row(new) == Track("spotify", "t1", "N", ["A"], 202, "Al")
    assert spotify.parse_row(old).id == "t2"
    assert spotify.parse_row(episode) is None
    assert spotify.parse_row({"item": None, "track": None}) is None


def test_ytmusic_item():
    item = {"videoId": "v1", "title": "T", "artists": [{"name": "A", "id": "x"}],
            "album": None, "duration_seconds": 180}
    assert ytmusic.parse_item(item) == Track("youtube", "v1", "T", ["A"], 180, "")
    assert ytmusic.parse_item({"videoId": None, "title": "gone"}) is None


def test_notify_render():
    r = compare.compare("S", [sp("C", ["Y"])], "Y", [yt("D", ["Z"])])
    subject, body = notify.render(r, markdown=True)
    assert "1 only on Spotify" in subject and "music.youtube.com/search?q=Y+C" in body
    assert notify.render(compare.compare("S", [], "Y", []), markdown=False)[0].startswith("Playlists in sync")


def test_zip(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "ZIP_DIR", tmp_path / "zips")
    f = tmp_path / "v1.mp3"
    f.write_bytes(b"ID3fake")
    results = [(yt("A/B?", ["X"]), "v1", f, ""), (yt("Gone", ["X"]), "v2", None, "Video unavailable")]
    path = downloader.build_zip("My Playlist", results)
    with zipfile.ZipFile(path) as z:
        assert z.namelist() == ["001 X - A_B_.mp3", "FAILED.txt"]
        assert "Video unavailable" in z.read("FAILED.txt").decode()
    assert not list((tmp_path / "zips").glob("*.part"))


def test_check_job_notifies_only_on_change(monkeypatch):
    sent = []
    monkeypatch.setattr(ytmusic, "fetch_playlist", lambda: ("Y", [yt("A", ["X"]), yt("D", ["Z"])]))
    monkeypatch.setattr(spotify, "fetch_playlist", lambda: ("S", [sp("A", ["X"])]))
    monkeypatch.setattr(notify, "send", lambda r: sent.append(r) or ["discord"])
    jobs.check()
    jobs.check()
    assert len(sent) == 1
    assert state.load()["last_report"]["only_youtube"][0]["key"] == "youtube:D"


def test_web(monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app, next_run

    started = []
    monkeypatch.setattr(jobs, "start", lambda kind, scheduled=False: started.append(kind) or True)
    with TestClient(app) as c:
        assert c.get("/", follow_redirects=False).headers["location"] == "/login"
        assert "didn" in c.post("/login", data={"code": "nope"}).text
        page = c.post("/login", data={"code": "letmein"})
        assert "Only on YouTube Music" in page.text and "Connect Spotify" in page.text
        c.post("/ignore", data={"key": "youtube:D"})
        assert "Both playlists have the same songs" in c.get("/").text
        c.post("/run/download")
        assert started == ["download"]
        assert c.get("/zips/../state.json").status_code == 404
        r = c.get("/spotify/login", follow_redirects=False)
        assert r.headers["location"].startswith("https://accounts.spotify.com/authorize?")
        r = c.get("/spotify/callback?code=x&state=wrong", follow_redirects=False)
        assert "state mismatch" in state.load()["last_error"]

    from datetime import datetime
    assert next_run(datetime(2026, 12, 8, 9, 0)).day == 9
    assert next_run(datetime(2026, 12, 8, 7, 0)).hour == 8


def test_ntfy(monkeypatch):
    calls = []

    class Resp:
        def raise_for_status(self):
            pass

    monkeypatch.setattr(config, "NTFY_URL", "https://ntfy.example")
    monkeypatch.setattr(config, "NTFY_TOPIC", "playlists")
    monkeypatch.setattr(config, "NTFY_TOKEN", "tk_abc")
    monkeypatch.setattr(config, "DISCORD_WEBHOOK_URL", "")
    monkeypatch.setattr(notify.requests, "post", lambda url, **kw: calls.append((url, kw)) or Resp())
    r = compare.compare("S", [sp("C", ["Y"])], "Y", [yt("D", ["Z"])])
    assert notify.send(r) == ["ntfy"]
    url, kw = calls[0]
    assert url == "https://ntfy.example" and kw["headers"]["Authorization"] == "Bearer tk_abc"
    body = kw["json"]
    assert body["topic"] == "playlists" and body["click"] == config.PUBLIC_URL
    assert "- Y - C" in body["message"] and "http" not in body["message"]


def test_stops_when_youtube_blocks(monkeypatch):
    calls = []

    def fake(video_id):
        calls.append(video_id)
        raise RuntimeError("ERROR: [youtube] x: Sign in to confirm you\u2019re not a bot.")

    monkeypatch.setattr(downloader, "download", fake)
    entries = [(yt(str(i), ["X"]), f"v{i}") for i in range(10)] + [(yt("dup", ["X"]), "v0")]
    try:
        downloader.download_all(entries)
        raise AssertionError("expected BotBlocked")
    except downloader.BotBlocked as exc:
        assert len(calls) == downloader.BLOCK_LIMIT
        assert len(exc.results) == 10 and "cookies" in str(exc)


def test_topic_suffix_removed():
    t = ytmusic.parse_item({"videoId": "v", "title": "Baggy Trousers", "artists": [{"name": "Madness - Topic"}]})
    assert t.label == "Madness - Baggy Trousers"
