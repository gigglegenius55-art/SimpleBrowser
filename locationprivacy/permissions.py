"""Decides what one website gets: simulated, real, blocked - or 'prompt' (ask the person first).

Order of precedence:  explicit site rule  >  global mode  >  answer given for this page.
Location Privacy OFF behaves like a normal browser: ask, and then the real location.
"""
from dataclasses import dataclass
from typing import Optional

from .sites import normalize_host


@dataclass
class Resolution:
    mode: str                                # "simulated" | "real" | "block" | "prompt"
    profile: Optional[str] = None            # profile id for a per-site simulated place
    reason: str = ""


class PermissionManager:
    def __init__(self, sites, state_fn):
        self.sites = sites
        self._state = state_fn                # -> (enabled, global_mode)
        self.session = {}                     # (page key, host) -> True/False, forgotten when the page moves on

    def global_mode(self):
        enabled, mode = self._state()
        return mode if enabled else "real"

    # ---- answers given for one page only
    def remember(self, page_key, host, allowed):
        self.session[(page_key, normalize_host(host))] = bool(allowed)

    def forget_page(self, page_key):
        for k in [k for k in self.session if k[0] == page_key]:
            del self.session[k]

    def clear(self):
        self.session = {}

    # ---- the decision
    def resolve(self, host, page_key):
        enabled, _ = self._state()
        g = self.global_mode()
        host = normalize_host(host)
        rule = self.sites.get(host) if (enabled and host) else None
        if rule:
            m = rule["mode"]
            if m == "simulated":
                return Resolution("simulated", rule.get("profile"), "your rule for this site: simulated location")
            if m == "real":
                return Resolution("real", None, "your rule for this site: real location")
            if m == "block":
                return Resolution("block", None, "your rule for this site: blocked")
            # "ask": fall through to asking
        elif g == "block":
            return Resolution("block", None, "global mode: location blocked")
        answer = self.session.get((page_key, host)) if page_key is not None else None
        if answer is True:
            return Resolution("simulated" if g == "simulated" else "real", None, "allowed for this page")
        if answer is False:
            return Resolution("block", None, "refused for this page")
        return Resolution("prompt", None, "asks you first")
