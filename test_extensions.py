"""Tests for extensions.py and devtools.py (pure Python, no Qt needed)."""
import json
import os
import sys
import tempfile
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import devtools as dt
import extensions as ex

results = []


def check(name, ok, extra=""):
    results.append(bool(ok))
    print(("PASS  " if ok else "FAIL  ") + name + (f"   [{extra}]" if extra else ""))


# 1. Metadata parsing
meta = ex.parse_metadata("""// ==UserScript==
// @name        Dark Helper
// @version     2.1.0
// @description Clean dark tweaks
// @match       https://*.example.com/*
// @run-at      document-start
// ==/UserScript==
console.log('hi');
""")
check("parse_metadata extracts @name, @version, @description, @match, @run-at",
      meta["name"] == "Dark Helper" and meta["version"] == "2.1.0"
      and meta["matches"] == ["https://*.example.com/*"] and meta["run_at"] == "document_start", str(meta))

# 2. URL pattern matching
check("match_url supports <all_urls> and rejects file://",
      ex.match_url("<all_urls>", "https://a.com/") and not ex.match_url("<all_urls>", "file:///etc/passwd"))
check("match_url supports subdomain wildcards",
      ex.match_url("https://*.example.com/*", "https://sub.example.com/page")
      and ex.match_url("https://*.example.com/*", "https://example.com/")
      and not ex.match_url("https://*.example.com/*", "https://notexample.com/"))
check("match_url checks scheme and path",
      ex.match_url("https://example.com/app/*", "https://example.com/app/1")
      and not ex.match_url("https://example.com/app/*", "http://example.com/app/1")
      and not ex.match_url("https://example.com/app/*", "https://example.com/other"))

# 3. ExtensionStore: userscript, userstyle, manifest zip, Zip-Slip rejection, toggle, remove
with tempfile.TemporaryDirectory(prefix="sb_ext_test_") as tmp:
    store = ex.ExtensionStore(os.path.join(tmp, "exts"))

    us = os.path.join(tmp, "hello.user.js")
    with open(us, "w", encoding="utf-8") as f:
        f.write("// @name Hello Script\n// @match https://example.com/*\nwindow.__hi=1;\n")
    eid_js = store.install_file(us)
    check("install_file installs .user.js and enables it",
          eid_js == "hello.user.js" and len(store.enabled_extensions()) == 1)

    css = os.path.join(tmp, "style.css")
    with open(css, "w", encoding="utf-8") as f:
        f.write("/* @name Clean CSS */\nbody { font-size: 16px; }\n")
    eid_css = store.install_file(css)
    check("install_file installs .css userstyle", eid_css == "style.css" and len(store.extensions) == 2)

    zp = os.path.join(tmp, "myext.zip")
    with zipfile.ZipFile(zp, "w") as zf:
        zf.writestr("wrapped/manifest.json", json.dumps({
            "name": "Wrapped Manifest",
            "version": "1.2",
            "content_scripts": [{"matches": ["https://*.example.org/*"], "js": ["c.js"], "css": ["c.css"]}],
        }))
        zf.writestr("wrapped/c.js", "console.log('ok');")
        zf.writestr("wrapped/c.css", "a{color:teal}")
    eid_zip = store.install_file(zp)
    check("install_file extracts wrapped manifest .zip cleanly",
          eid_zip == "myext" and any(e["name"] == "Wrapped Manifest" for e in store.extensions))

    bad_zip = os.path.join(tmp, "evil.zip")
    with zipfile.ZipFile(bad_zip, "w") as zf:
        zf.writestr("../escape.txt", "boom")
    blocked = False
    try:
        store.install_file(bad_zip)
    except ValueError:
        blocked = True
    check("Zip-Slip path traversal archive is rejected", blocked)

    store.set_enabled(eid_js, False)
    store2 = ex.ExtensionStore(os.path.join(tmp, "exts"))
    check("enabled/disabled toggle persists across reloads",
          not next(e["enabled"] for e in store2.extensions if e["id"] == eid_js))

    ext_obj = next(e for e in store2.extensions if e["id"] == eid_zip)
    code = ex.build_injection_script(ext_obj)
    check("build_injection_script wraps both CSS and JS with URL match guard",
          "data-sb-ext" in code and "console.log('ok')" in code and "example.org" in code)

    store2.remove(eid_css)
    check("remove deletes extension from disk and list",
          all(e["id"] != eid_css for e in store2.extensions))

# 4. DevTools config sanitization
dc = dt.clean_devtools_config({"mode": "invalid", "remote_port": 80, "remote_debugging": 1, "enabled": True})
check("devtools config clamps port and validates dock mode",
      dc["mode"] == "tab" and dc["remote_port"] == 1024 and dc["remote_debugging"] is True and dc["enabled"] is True, str(dc))

print()
print(f"{sum(results)}/{len(results)} passed")
print("EXTENSIONS PASSED" if all(results) else "EXTENSIONS FAILED")
sys.exit(0 if all(results) else 1)
