# settings.py - small persistent preferences store
#
# SPDX-License-Identifier: GPL-3.0-or-later

import json
import os

from gi.repository import GLib

DEFAULTS = {
    "tempo": 100,          # percent
    "metronome": False,
    "count-in": True,
    "click-volume": 70,    # percent
    "zoom": 100,           # percent of the automatic notation size
    "follow": True,
}


class Settings(dict):
    def __init__(self):
        super().__init__(DEFAULTS)
        self._path = os.path.join(GLib.get_user_config_dir(), "stave", "settings.json")
        try:
            with open(self._path) as f:
                stored = json.load(f)
            self.update({k: v for k, v in stored.items() if k in DEFAULTS})
        except (OSError, ValueError):
            pass

    def save(self):
        try:
            os.makedirs(os.path.dirname(self._path), exist_ok=True)
            tmp = self._path + ".tmp"
            with open(tmp, "w") as f:
                json.dump(self, f, indent=1)
            os.replace(tmp, self._path)
        except OSError:
            pass
