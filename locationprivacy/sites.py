"""Per-website location rules (e.g. 'maps.example: always simulated', 'google.com: block')."""
from urllib.parse import urlsplit

from .jsonstore import load_json, save_json

SITE_MODES = ("simulated", "real", "ask", "block")


def normalize_host(value):
    """'https://Example.com:8443/path' -> 'example.com'."""
    text = str(value or "").strip().lower()
    if not text:
        return ""
    if "://" not in text:
        text = "//" + text
    try:
        host = urlsplit(text).hostname or ""
    except ValueError:
        return ""
    return host.rstrip(".")


class SitePermissionManager:
    def __init__(self, path, on_change=None):
        self.path, self.on_change = path, on_change
        data = load_json(path, {}) or {}
        self.rules = {}
        for host, rule in (data.get("rules") or {}).items():
            if isinstance(rule, dict) and rule.get("mode") in SITE_MODES and normalize_host(host):
                self.rules[normalize_host(host)] = {"mode": rule["mode"], "profile": rule.get("profile")}

    def _save(self):
        try:
            save_json(self.path, {"rules": self.rules})
        except OSError:
            pass
        if self.on_change:
            self.on_change()

    def get(self, host):
        return self.rules.get(normalize_host(host))

    def set(self, host, mode, profile=None):
        h = normalize_host(host)
        if not h:
            raise ValueError("Enter a website name, for example example.com.")
        if mode not in SITE_MODES:
            raise ValueError(f"Unknown site mode: {mode!r}")
        self.rules[h] = {"mode": mode, "profile": profile if mode == "simulated" else None}
        self._save()

    def remove(self, host):
        h = normalize_host(host)
        if h in self.rules:
            del self.rules[h]
            self._save()
            return True
        return False

    def items(self):
        return sorted(self.rules.items())
