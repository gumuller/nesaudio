"""Private workstation preferences; headless sessions can use an in-memory library."""

import json
from pathlib import Path
from tempfile import NamedTemporaryFile


class Preferences:
    def __init__(self, path: Path | None = None):
        self.path = path
        self.settings: dict = {}
        self.favorites: set[str] = set()
        self.playlists: dict[str, list[str]] = {"Mixtape": []}
        self.active = "Mixtape"
        if not path or not path.is_file():
            return
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(data, dict):
            return
        if isinstance(data.get("settings"), dict):
            self.settings = data["settings"]
        if isinstance(data.get("favorites"), list):
            self.favorites = {s for s in data["favorites"] if isinstance(s, str)}
        if isinstance(data.get("playlists"), dict):
            for name, files in data["playlists"].items():
                if name.strip() and isinstance(files, list):
                    self.playlists[name] = [s for s in files if isinstance(s, str)]
        if isinstance(data.get("active"), str) and data["active"] in self.playlists:
            self.active = data["active"]

    @property
    def queue(self) -> list[str]:
        return self.playlists[self.active]

    def save(self) -> None:
        if not self.path:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps({
            "settings": self.settings, "favorites": sorted(self.favorites),
            "playlists": self.playlists, "active": self.active,
        }, ensure_ascii=False, indent=2)
        with NamedTemporaryFile(dir=self.path.parent, delete=False) as tmp:
            temp = Path(tmp.name)
        try:
            temp.write_text(payload, encoding="utf-8")
            temp.replace(self.path)
        finally:
            temp.unlink(missing_ok=True)
