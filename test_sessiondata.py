"""Anonymous sessions, no window needed: time-limit / inactivity decisions and report text."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sessiondata as S
results = []
def check(name, ok, extra=""):
    results.append(bool(ok)); print(("PASS  " if ok else "FAIL  ") + name + (f"   [{extra}]" if extra else ""))
T0 = 1_000_000.0
check("no limits -> always ok", S.session_state(T0 + 99999, T0, T0, 0, 0) == ("ok", "", None))
check("time limit: well inside", S.session_state(T0 + 100, T0, T0 + 100, 30, 0) == ("ok", "time limit", 1700))
check("time limit: warning in the last minute", S.session_state(T0 + 30 * 60 - 45, T0, T0, 30, 0)[:2] == ("warn", "time limit"))
check("time limit: expired exactly at the limit", S.session_state(T0 + 30 * 60, T0, T0, 30, 0) == ("expired", "time limit", 0))
check("inactivity: counted from the last activity, not the start", S.session_state(T0 + 3600, T0, T0 + 3500, 0, 5)[0] == "ok")
check("inactivity: expired after idle period", S.session_state(T0 + 3600, T0, T0 + 3000, 0, 5) == ("expired", "inactivity", 0))
check("whichever deadline is nearer wins", S.session_state(T0 + 100, T0, T0 + 100, 60, 2)[1] == "inactivity" and S.session_state(T0 + 100, T0, T0 + 100, 3, 60)[1] == "time limit")
check("extend adds time to the time limit", S.session_state(T0 + 30 * 60, T0, T0 + 30 * 60, 30, 0, extra_sec=900)[0] == "ok")
check("warning at 60s is configurable", S.session_state(T0 + 540, T0, T0, 10, 0, warn_sec=30)[0] == "ok" and S.session_state(T0 + 580, T0, T0, 10, 0, warn_sec=30)[0] == "warn")
check("fmt_dur: mm:ss and h:mm:ss", S.fmt_dur(65) == "01:05" and S.fmt_dur(3725) == "1:02:05" and S.fmt_dur(-5) == "00:00")
r = S.make_report("Session 2", T0, T0 + 1865, "inactivity", 14, 23, 2, 0, True)
t = S.report_text(r)
check("report: pending verification wording", "checking" in t and "14 page(s)" in t and "23 cookie(s)" in t and "31:05" in t and "nothing written to disk" in t, t)
r["destroyed"] = True; check("report: confirmed", "profile destroyed: confirmed" in S.report_text(r))
r["destroyed"] = False; check("report: failure is NOT hidden", "NOT confirmed" in S.report_text(r))
r2 = S.make_report("S", T0, T0 + 5, "ended by you", 0, 0, 1, 1, False)
check("report: leftover files and a non-private profile are flagged", "1 could not be erased" in S.report_text(r2) and "WARNING" in S.report_text(r2))
print(); print(f"{sum(results)}/{len(results)} passed"); print("SESSIONDATA PASSED" if all(results) else "SESSIONDATA FAILED")
sys.exit(0 if all(results) else 1)
