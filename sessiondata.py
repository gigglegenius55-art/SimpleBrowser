"""Anonymous sessions - the logic that needs no Qt (so it is easy to test).

session_state()  decides whether a session is fine, about to end, or over (time limit / inactivity)
make_report()    builds the cleanup report that is kept (in memory only) when a session ends
report_text()    turns a report into the sentence shown in the Sessions page
"""
import math


def fmt_dur(sec):
    sec = max(0, int(sec))
    h, r = divmod(sec, 3600)
    m, s = divmod(r, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def session_state(now, started, last_active, expire_min, idle_min, extra_sec=0, warn_sec=60):
    """-> (state, reason, seconds_left). state: 'ok' | 'warn' | 'expired'. No limits set -> ('ok', '', None).
    The time limit counts from the start (plus any 'extend' time); inactivity counts from the last click/key/scroll."""
    cands = []
    if expire_min and expire_min > 0:
        cands.append((started + expire_min * 60 + extra_sec - now, "time limit"))
    if idle_min and idle_min > 0:
        cands.append((last_active + idle_min * 60 - now, "inactivity"))
    if not cands:
        return "ok", "", None
    left, reason = min(cands)
    if left <= 0:
        return "expired", reason, 0
    return ("warn" if left <= warn_sec else "ok"), reason, int(math.ceil(left))


def make_report(name, started, ended, reason, pages, cookies, files_erased, files_left, off_record):
    return {"name": name, "started": started, "ended": ended, "reason": reason, "pages": int(pages),
            "cookies": int(cookies), "files_erased": int(files_erased), "files_left": int(files_left),
            "off_record": bool(off_record), "destroyed": None}      # destroyed: filled in later by the check


def report_text(r):
    bits = [f"{r['name']} ended ({r['reason']}) after {fmt_dur(r['ended'] - r['started'])}",
            f"{r['pages']} page(s) loaded", f"{r['cookies']} cookie(s) discarded"]
    if r["files_erased"] or r["files_left"]:
        bits.append(f"{r['files_erased']} temporary download(s) erased" +
                    (f", {r['files_left']} could not be erased" if r["files_left"] else ""))
    bits.append("off-the-record profile: nothing written to disk" if r["off_record"]
                else "WARNING: profile was not off-the-record")
    d = r["destroyed"]
    bits.append("profile destroyed: confirmed" if d is True else "profile destroyed: NOT confirmed" if d is False
                else "profile destruction: checking...")
    return " - ".join(bits)
