# Playlist sync: setup

A small web app at `https://playlists.nanda.biz` (any subdomain works) that:

1. **Checks every day** (08:00 Dublin time by default) whether a Spotify playlist and a YouTube Music playlist have the same songs, and sends you an ntfy notification when they differ. By default it only messages you when the list of differences changes, so you aren't nagged daily about the same song.
2. **Downloads all your music as a .zip** with yt-dlp, on a button press. It takes every song on the YouTube Music playlist, plus songs that are only on Spotify (found by searching YouTube Music). Each song is downloaded once and cached, so later zips only fetch new songs.

The page shows the differences with links to each song and a "find on ..." search link for the other service. An **Ignore** button hides a song that's never going to match (for example a Spotify exclusive).

Matching is by name, since the two services share no IDs. Titles are cleaned first, so `Song - 2011 Remaster`, `Song (feat. X)` and `Artist - Song (Official Video)` all match `Song`. Live versions, remixes and songs whose lengths differ a lot are kept apart.

---

## 1. DNS

Add an **A record** for `playlists.nanda.biz` pointing to **195.201.142.80**, the same way as the other subdomains. Check it with `nslookup playlists.nanda.biz`.

## 2. Spotify app

Spotify changed its API in February 2026. Two rules matter here:
- **The app owner needs Spotify Premium.** If Premium lapses, the check stops working until it's renewed.
- **The app can only read playlists you own or collaborate on.** If the playlist belongs to someone else, open it in Spotify and use **Add to other playlist** to copy it into one of your own, or ask the owner to make you a collaborator.

Steps:
1. Go to https://developer.spotify.com/dashboard, log in, and click **Create app**.
2. Name it "Playlist sync". Under **Redirect URIs**, add exactly `https://playlists.nanda.biz/spotify/callback`. Tick **Web API**, accept the terms and save.
3. Open the app's **Settings** and copy the **Client ID** and **Client secret**.
4. If you get a 403 later, go to **User Management** and add the email address of your own Spotify account.

## 3. YouTube Music playlist

Set the playlist to **Public** or **Unlisted** (in YouTube Music, open the playlist, choose **Edit**, then **Privacy**). The app can then read it with no login. Copy the share link for `YTM_PLAYLIST`.

To keep the playlist **Private** instead, the app needs your YouTube Music login headers, which ytmusicapi stores in a `browser.json` file. They last as long as you stay logged in to that browser (roughly two years):

1. On your laptop, run `pip install ytmusicapi`, then follow https://ytmusicapi.readthedocs.io/en/latest/setup/browser.html to make `browser.json`.
2. Copy it into the app's volume (see "Putting files into /data" below).

## 4. Notifications (ntfy)

Notifications go to your ntfy server at https://ntfy.nanda.biz. Tapping one opens the web page with the full list.

1. Pick a topic name, for example `playlists`, and subscribe to it in the ntfy app on your phone (**+**, then **Use another server**: `https://ntfy.nanda.biz`).
2. Set `NTFY_URL=https://ntfy.nanda.biz` and `NTFY_TOPIC=playlists`. Pasting the full topic link `https://ntfy.nanda.biz/playlists` into `NTFY_URL` also works.
3. If your server needs a login to publish (`auth-default-access` is `deny-all` or the topic is protected), make a token for the app. In the ntfy container's terminal run `ntfy token add <your-user>`, or use **Account > Access tokens** in the web app. Then put the `tk_...` value in `NTFY_TOKEN`. If anyone may publish, leave it empty.

A report lists up to 25 song names. A failed scheduled check (for example Spotify sign-in expired) is sent with high priority.

To test it, click **Check now** on the page. With the default `NOTIFY_ON=changes`, the first check always notifies you.

Discord (`DISCORD_WEBHOOK_URL`) and email (`SMTP_*`, `MAIL_TO`) still work as extra channels if you ever want them. Leave them empty to use ntfy alone.

## 5. Deploy on Dokploy

Dokploy builds it from a Git repository. Copy this whole `playlist-sync/` folder into a new private repo, for example `Nanda128/playlist-sync`, and push it yourself. Then:

1. In Dokploy, choose **Create Service > Compose**, set the provider to **GitHub**, pick the repo and branch, and leave the compose path as `./docker-compose.yml`.
2. In the **Environment** tab, paste `.env.example` and fill it in. Generate `SECRET_KEY` with `openssl rand -hex 32`, and pick an `ACCESS_CODE`, which is the password for the page.
3. Open **Domains** and set the host to `playlists.nanda.biz`, service `playlist-sync`, port `8000`, HTTPS on, certificate Let's Encrypt.
4. Click **Deploy**. The first build takes a few minutes because it installs ffmpeg.
5. Open https://playlists.nanda.biz, type the access code, click **Connect Spotify**, and approve. Then click **Check now**.

## 6. Downloading

Click **Build a new zip**. The page shows progress and refreshes itself. When it's done, a download link appears. Songs that failed are listed in `FAILED.txt` inside the zip.

- **Speed:** the app waits 3 to 8 seconds between songs so YouTube doesn't flag the server as a bot. A 300-song playlist takes about an hour the first time, and seconds after that, since songs are cached. Set `AUTO_DOWNLOAD=true` to fetch new songs during the daily check, so the zip is always quick.
- **Format:** `AUDIO_FORMAT=mp3` (the default, plays everywhere), `m4a`, `opus`, or `best` (no re-encoding). Files get the title, artist and cover art embedded.
- **Disk:** about 5 to 10 MB per song for the library, plus the same again for the zip. `KEEP_ZIPS=1` keeps only the newest zip. Check free space with `df -h /`.
- **Spotify-only songs** are matched by searching YouTube Music for the artist and title. Check those files: a wrong version (a live or cover recording) is possible. Set `INCLUDE_SPOTIFY_ONLY=false` to skip them.

### If YouTube blocks the server

YouTube sometimes asks datacenter IPs (Hetzner included) to "sign in to confirm you're not a bot", and every download then fails with that message. The fix is a cookies file from a logged-in browser:

1. Use a **separate Google account**, not your main one. YouTube can suspend accounts it sees downloading in bulk.
2. In a private browser window, log in to YouTube with that account, then export cookies for youtube.com in Netscape format, as described at https://github.com/yt-dlp/yt-dlp/wiki/Extractors#exporting-youtube-cookies. Close the window afterwards without logging out.
3. Save the export as `cookies.txt` and put it in /data (below). The Setup section of the page shows "cookies.txt in use" once it's picked up.

yt-dlp updates itself each time the container starts, because YouTube changes often. If downloads start failing, **Redeploy** in Dokploy first. Set `YTDLP_AUTO_UPDATE=false` to turn that off.

### Putting files into /data

From your laptop:

```sh
scp browser.json cookies.txt nanda@195.201.142.80:/tmp/
ssh nanda@195.201.142.80
chmod 644 /tmp/browser.json /tmp/cookies.txt
C=$(sudo docker ps -qf name=playlist-sync)
sudo docker cp /tmp/browser.json $C:/data/browser.json   # only for a private playlist
sudo docker cp /tmp/cookies.txt  $C:/data/cookies.txt    # only if YouTube blocks the server
rm /tmp/browser.json /tmp/cookies.txt
```

No restart is needed. Files in /data survive redeploys.

## Why yt-dlp and not cobalt

cobalt (cobalt.tools) is a nice front end for one link at a time, but it doesn't fit here:
- The public instance at cobalt.tools is for its own website only. Its API needs an API key or a bot check, and isn't open to scripts like this one.
- Self-hosting cobalt adds a second container, and it downloads single videos only, with no playlists. For YouTube it has the same bot-check problem as yt-dlp and needs the same kind of cookies.
- yt-dlp handles playlists, metadata and cover art, and is updated within days when YouTube changes.

## A note on the rules

Downloading from YouTube goes against YouTube's terms of service, and keeping copies of music you don't own may break copyright law, depending on where you are. Personal backups of a playlist you listen to are a common use, but treat the zip as yours alone and don't share it. If you want files you clearly own, buying from Bandcamp or similar stores is the clean route.

## Notes

- **Data:** the `playlist_sync_data` volume holds `state.json` (Spotify token, last report, ignore list), `library/` (cached songs) and `zips/`.
- **Memory:** about 100 MB while idle, more while ffmpeg converts a song.
- **Tests:** `pip install -r requirements.txt pytest` and then `pytest tests` (no network needed).
