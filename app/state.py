"""A small JSON file in /data holds the Spotify token, the last report and the ignore list."""

import json
import os
import threading

from . import config

_lock = threading.Lock()


def load() -> dict:
    with _lock:
        try:
            return json.loads(config.STATE_FILE.read_text())
        except (FileNotFoundError, json.JSONDecodeError):
            return {}


def update(**values) -> dict:
    with _lock:
        try:
            data = json.loads(config.STATE_FILE.read_text())
        except (FileNotFoundError, json.JSONDecodeError):
            data = {}
        data.update(values)
        config.STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = config.STATE_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2))
        os.replace(tmp, config.STATE_FILE)
        return data
