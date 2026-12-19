#!/bin/sh
# YouTube changes often and yt-dlp ships fixes within days, so update it on every start.
# A failed update (no network) is not fatal: the version baked into the image still runs.
if [ "${YTDLP_AUTO_UPDATE:-true}" = "true" ]; then
  pip install --no-cache-dir --user --upgrade --quiet "yt-dlp[default]" 2>&1 | tail -n 2 || true
fi
exec "$@"
