"""Redirect and pop-up guard decisions - no Qt in this file (testable anywhere).

A page may send you somewhere else only if YOU asked for it: you clicked, pressed a key, or used the address bar / a bookmark.
The browser keeps a 'last gesture' time for each tab and these functions decide from it. Same-site moves, back/forward/reload,
sign-in and payment providers, and sites you allowed are always fine.
"""
import re
from urllib.parse import urlsplit

import trackdata

GESTURE_SECONDS = 3.0           # a click / key press authorises a navigation for this long (and while that page is still loading)
TRUSTED = ("accounts.google.com", "google.com", "login.microsoftonline.com", "microsoftonline.com", "login.live.com", "live.com",
           "appleid.apple.com", "apple.com", "github.com", "facebook.com", "auth0.com", "okta.com", "oktapreview.com", "paypal.com",
           "stripe.com", "adyen.com", "braintreegateway.com", "cloudflare.com", "twitter.com", "x.com", "linkedin.com", "amazon.com",
           "id.me", "login.gov", "steampowered.com", "discord.com", "slack.com", "zoom.us", "dropbox.com", "yahoo.com", "orcid.org")
ALWAYS_OK_TYPES = ("Typed", "BackForward", "Reload")


def nav_kind(nav_type):
    """'NavigationTypeTyped' / 'TypedNavigation' / 'Typed' -> 'Typed'."""
    n = str(nav_type).split(".")[-1]
    return n.replace("NavigationType", "").replace("Navigation", "")


def _host(url):
    try:
        return (urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""


def _is_web(url):
    try:
        return urlsplit(url).scheme in ("http", "https")
    except ValueError:
        return False


def trusted_host(host, extra=()):
    reg = trackdata.registrable(host)
    return any(reg == trackdata.registrable(t) or host == t or host.endswith("." + t) for t in TRUSTED + tuple(extra))


def redirect_decision(current_url, target_url, nav_type, gesture_age, allowed_hosts=(), enabled=True):
    """Main-frame navigation of a tab. -> ('allow' | 'block', reason).
    gesture_age: seconds since the user last acted on this tab (None = never / since its page finished loading)."""
    if not enabled:
        return "allow", "redirect blocking is off"
    if not _is_web(target_url):
        return "allow", "not a web address"
    if nav_kind(nav_type) in ALWAYS_OK_TYPES:
        return "allow", "you navigated"
    if not _is_web(current_url):
        return "allow", "first page of this tab"
    th, ch = _host(target_url), _host(current_url)
    if trackdata.registrable(th) == trackdata.registrable(ch):
        return "allow", "same site"
    if trusted_host(th, allowed_hosts) or trusted_host(ch, allowed_hosts):
        return "allow", "trusted or allowed site"
    if gesture_age is not None and gesture_age <= GESTURE_SECONDS:
        return "allow", "you clicked"
    return "block", f"{th} was opened by the page, not by you"


def popup_decision(opener_gesture_age, same_site, rule_blocked, mode="standard", opener_url=""):
    """A page opened a new tab / window. mode: 'off' | 'standard' | 'strict'. -> ('allow' | 'block', reason)."""
    if mode == "off":
        return "allow", "pop-up blocking is off"
    if rule_blocked:
        return "block", "the address is on a pop-up filter list"
    if opener_gesture_age is None or opener_gesture_age > GESTURE_SECONDS:
        return "block", "no click opened it"
    if mode == "strict" and not same_site:
        return "block", "strict mode: new windows of other sites are always blocked"
    return "allow", "you clicked"
