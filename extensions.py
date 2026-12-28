"""Extension & UserScript manager for Simple Browser.

Supports three extension formats reliably in every PyQt6-WebEngine build (no external tools required):
  1. Manifest folders  - a folder containing manifest.json with content_scripts (js/css, matches, run_at)
  2. UserScripts       - *.user.js / *.js with optional Greasemonkey/Tampermonkey metadata (@name, @match, @run-at)
  3. UserStyles        - *.css with optional /* @match https://example.com/* */ header
  4. Archives          - *.zip / *.sbext containing a manifest folder or scripts (safe Zip-Slip protection)

Honest note: Binary Chrome Web Store (.crx) packages require Chrome's full proprietary extension APIs
and are not natively executable inside QtWebEngine. Content-script extensions, userscripts, and custom
CSS styles work out of the box.
"""
import fnmatch
import json
import os
import re
import shutil
import zipfile
from urllib.parse import urlsplit

STATE_FILE = "extensions_state.json"
ALLOWED_RUN_AT = ("document_start", "document_end", "document_idle")
META_RE = re.compile(r"^\s*(?://|/\*|\*)?\s*@([a-zA-Z0-9_-]+)\s+(.+?)\s*(?:\*/)?\s*$")


def _clean_run_at(val):
    v = str(val or "document_idle").strip().lower()
    if v in ("document-start", "document_start"):
        return "document_start"
    if v in ("document-end", "document_end"):
        return "document_end"
    return "document_idle"


def parse_metadata(text, fallback_name="Untitled"):
    """Parse @name, @version, @description, @match, @run-at headers from JS or CSS text."""
    meta = {
        "name": fallback_name,
        "version": "1.0",
        "description": "",
        "matches": [],
        "run_at": "document_idle",
    }
    in_block = True
    for line in (text or "").splitlines()[:80]:
        s = line.strip()
        if not s:
            continue
        if s.startswith("/*") or s.startswith("//") or s.startswith("*"):
            m = META_RE.match(s)
            if m:
                k = m.group(1).lower()
                v = m.group(2).strip()
                if k == "name":
                    meta["name"] = v[:80]
                elif k == "version":
                    meta["version"] = v[:32]
                elif k == "description":
                    meta["description"] = v[:240]
                elif k in ("match", "include"):
                    meta["matches"].append(v)
                elif k == "run-at":
                    meta["run_at"] = _clean_run_at(v)
        else:
            if in_block:
                break
    if not meta["matches"]:
        meta["matches"] = ["<all_urls>"]
    return meta


def match_url(pattern, url):
    """Match a WebExtension/UserScript pattern against a URL (no regex DoS, safe globbing)."""
    pat = str(pattern or "").strip()
    u = str(url or "").strip()
    if not pat or not u:
        return False
    if pat in ("<all_urls>", "*"):
        return u.startswith(("http://", "https://"))
    try:
        pu = urlsplit(u)
    except ValueError:
        return False
    if pu.scheme not in ("http", "https"):
        return False

    if "://" not in pat:
        return fnmatch.fnmatchcase(u.lower(), pat.lower())

    pscheme, rest = pat.split("://", 1)
    pscheme = pscheme.lower()
    if pscheme != "*" and pscheme != pu.scheme:
        return False
    if "/" in rest:
        phost, ppath = rest.split("/", 1)
        ppath = "/" + ppath
    else:
        phost, ppath = rest, "/*"
    phost = phost.lower()
    host = (pu.hostname or "").lower()
    if phost == "*":
        host_ok = True
    elif phost.startswith("*."):
        suffix = phost[2:]
        host_ok = host == suffix or host.endswith("." + suffix)
    else:
        host_ok = host == phost
    if not host_ok:
        return False
    upath = (pu.path or "/") + (("?" + pu.query) if pu.query else "")
    return fnmatch.fnmatchcase(upath, ppath)


def _safe_extract_zip(zip_path, dest_dir):
    """Extract a zip archive while strictly blocking path-traversal ('Zip Slip') entries."""
    dest_real = os.path.realpath(dest_dir)
    with zipfile.ZipFile(zip_path, "r") as zf:
        for member in zf.infolist():
            name = member.filename.replace("\\", "/")
            if name.startswith("/") or ".." in name.split("/"):
                raise ValueError(f"Unsafe archive entry blocked: {member.filename}")
            target = os.path.realpath(os.path.join(dest_real, name))
            if not (target == dest_real or target.startswith(dest_real + os.sep)):
                raise ValueError(f"Unsafe archive entry blocked: {member.filename}")
        zf.extractall(dest_real)


def _read_text(path):
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        return f.read()


def load_extension_from_folder(folder, ext_id=None):
    """Load a manifest.json extension folder into a normalized dict, or None if invalid."""
    manifest_path = os.path.join(folder, "manifest.json")
    if not os.path.isfile(manifest_path):
        return None
    try:
        data = json.loads(_read_text(manifest_path))
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    scripts = []
    for cs in data.get("content_scripts") or []:
        if not isinstance(cs, dict):
            continue
        matches = [str(m) for m in (cs.get("matches") or ["<all_urls>"])]
        run_at = _clean_run_at(cs.get("run_at", "document_idle"))
        js_code = []
        for rel in cs.get("js") or []:
            jp = os.path.join(folder, str(rel))
            if os.path.isfile(jp):
                js_code.append(_read_text(jp))
        css_code = []
        for rel in cs.get("css") or []:
            cp = os.path.join(folder, str(rel))
            if os.path.isfile(cp):
                css_code.append(_read_text(cp))
        if js_code or css_code:
            scripts.append({"matches": matches, "run_at": run_at, "js": js_code, "css": css_code})
    if not scripts:
        return None
    eid = ext_id or os.path.basename(folder)
    return {
        "id": eid,
        "name": str(data.get("name") or eid)[:80],
        "version": str(data.get("version") or "1.0")[:32],
        "description": str(data.get("description") or "")[:240],
        "kind": "manifest",
        "path": folder,
        "enabled": True,
        "scripts": scripts,
    }


def load_extension_from_file(path, ext_id=None):
    """Load a single .user.js, .js, or .css file as a normalized extension dict."""
    if not os.path.isfile(path):
        return None
    fname = os.path.basename(path)
    low = fname.lower()
    if not (low.endswith(".js") or low.endswith(".css")):
        return None
    text = _read_text(path)
    meta = parse_metadata(text, fallback_name=fname)
    is_css = low.endswith(".css")
    return {
        "id": ext_id or fname,
        "name": meta["name"],
        "version": meta["version"],
        "description": meta["description"],
        "kind": "userstyle" if is_css else "userscript",
        "path": path,
        "enabled": True,
        "scripts": [{
            "matches": meta["matches"],
            "run_at": meta["run_at"],
            "js": [] if is_css else [text],
            "css": [text] if is_css else [],
        }],
    }


def build_injection_script(ext):
    """Build a self-contained JS wrapper for one extension that checks URL patterns before executing."""
    chunks = []
    for idx, block in enumerate(ext.get("scripts") or []):
        matches_json = json.dumps(block.get("matches") or ["<all_urls>"])
        css_blob = "\n".join(block.get("css") or [])
        js_blob = "\n;\n".join(block.get("js") or [])
        css_js = ""
        if css_blob:
            css_js = (
                "try { var _s = document.createElement('style'); "
                f"_s.setAttribute('data-sb-ext', {json.dumps(ext['id'] + ':' + str(idx))}); "
                f"_s.textContent = {json.dumps(css_blob)}; "
                "(document.head || document.documentElement).appendChild(_s); } catch (_e) {}\n"
            )
        inner_js = f"try {{\n{js_blob}\n}} catch (_e) {{ console.error('SimpleBrowser ext error:', {json.dumps(ext['name'])}, _e); }}\n" if js_blob else ""
        chunks.append(
            "(function(){\n"
            f"  var _pats = {matches_json};\n"
            "  var _u = String(location.href || '');\n"
            "  if (!/^https?:\\/\\//i.test(_u)) return;\n"
            "  function _match(p, u) {\n"
            "    if (!p || p === '<all_urls>' || p === '*') return true;\n"
            "    try {\n"
            "      var re = '^' + String(p).replace(/[.+^${}()|[\\]\\\\]/g, '\\\\$&').replace(/\\*/g, '.*') + '$';\n"
            "      return new RegExp(re, 'i').test(u);\n"
            "    } catch (_e) { return false; }\n"
            "  }\n"
            "  var _ok = false; for (var _i = 0; _i < _pats.length; _i++) { if (_match(_pats[_i], _u)) { _ok = true; break; } }\n"
            "  if (!_ok) return;\n"
            f"  {css_js}{inner_js}"
            "})();"
        )
    return "\n".join(chunks)


class ExtensionStore:
    """Manages installed extensions on disk and persists enabled/disabled toggles."""

    def __init__(self, base_dir):
        self.dir = os.path.abspath(base_dir)
        os.makedirs(self.dir, exist_ok=True)
        self.state_path = os.path.join(self.dir, STATE_FILE)
        self.state = self._load_state()
        self.extensions = []
        self.reload()

    def _load_state(self):
        try:
            with open(self.state_path, "r", encoding="utf-8") as f:
                data = json.load(f)
                return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save_state(self):
        with open(self.state_path, "w", encoding="utf-8") as f:
            json.dump(self.state, f, indent=2)

    def reload(self):
        items = []
        for entry in sorted(os.listdir(self.dir)):
            if entry == STATE_FILE or entry.startswith("."):
                continue
            full = os.path.join(self.dir, entry)
            ext = None
            if os.path.isdir(full):
                ext = load_extension_from_folder(full, ext_id=entry)
            elif os.path.isfile(full):
                ext = load_extension_from_file(full, ext_id=entry)
            if ext:
                ext["enabled"] = bool(self.state.get(ext["id"], True))
                items.append(ext)
        self.extensions = items
        return items

    def set_enabled(self, ext_id, enabled):
        self.state[ext_id] = bool(enabled)
        self._save_state()
        for ext in self.extensions:
            if ext["id"] == ext_id:
                ext["enabled"] = bool(enabled)
                break

    def install_file(self, src_path):
        """Install a .user.js, .js, .css, or .zip/.sbext file into the extensions directory."""
        if not os.path.isfile(src_path):
            raise FileNotFoundError(src_path)
        fname = os.path.basename(src_path)
        low = fname.lower()
        if low.endswith((".zip", ".sbext")):
            stem = re.sub(r"[^a-zA-Z0-9._-]+", "_", os.path.splitext(fname)[0]).strip("_") or "extension"
            dest = os.path.join(self.dir, stem)
            if os.path.exists(dest):
                shutil.rmtree(dest)
            os.makedirs(dest, exist_ok=True)
            try:
                _safe_extract_zip(src_path, dest)
                # Handle archives that wrap everything in a single top-level folder
                entries = [e for e in os.listdir(dest) if not e.startswith(".")]
                if not os.path.isfile(os.path.join(dest, "manifest.json")) and len(entries) == 1:
                    inner = os.path.join(dest, entries[0])
                    if os.path.isdir(inner) and os.path.isfile(os.path.join(inner, "manifest.json")):
                        for item in os.listdir(inner):
                            shutil.move(os.path.join(inner, item), os.path.join(dest, item))
                        os.rmdir(inner)
            except Exception:
                shutil.rmtree(dest, ignore_errors=True)
                raise
            self.state[stem] = True
            self._save_state()
            self.reload()
            return stem
        if low.endswith((".js", ".css")):
            dest = os.path.join(self.dir, fname)
            shutil.copy2(src_path, dest)
            self.state[fname] = True
            self._save_state()
            self.reload()
            return fname
        raise ValueError("Unsupported extension file. Use .user.js, .js, .css, .zip, or .sbext.")

    def install_folder(self, src_dir):
        """Copy an unpacked manifest extension folder into the extensions directory."""
        if not os.path.isfile(os.path.join(src_dir, "manifest.json")):
            raise ValueError("Selected folder does not contain a manifest.json file.")
        name = re.sub(r"[^a-zA-Z0-9._-]+", "_", os.path.basename(os.path.normpath(src_dir))).strip("_") or "extension"
        dest = os.path.join(self.dir, name)
        if os.path.exists(dest):
            shutil.rmtree(dest)
        shutil.copytree(src_dir, dest)
        self.state[name] = True
        self._save_state()
        self.reload()
        return name

    def remove(self, ext_id):
        target = os.path.join(self.dir, ext_id)
        if os.path.isdir(target):
            shutil.rmtree(target, ignore_errors=True)
        elif os.path.isfile(target):
            os.remove(target)
        self.state.pop(ext_id, None)
        self._save_state()
        self.reload()

    def enabled_extensions(self):
        return [e for e in self.extensions if e.get("enabled")]


def make_manager_dialog(browser):
    """Create the PyQt6 Extensions Manager dialog (lazy PyQt6 import so core module stays headless-testable)."""
    from PyQt6.QtCore import Qt, QUrl
    from PyQt6.QtGui import QDesktopServices
    from PyQt6.QtWidgets import (
        QDialog, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QMessageBox,
        QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
    )

    class ExtensionManagerDialog(QDialog):
        def __init__(self, b):
            super().__init__(b)
            self.b = b
            self.store = b.ext_store
            self.setWindowTitle("Extensions Manager")
            self.resize(740, 440)
            lay = QVBoxLayout(self)

            note = QLabel(
                "Install manifest content-script folders, .zip/.sbext archives, .user.js scripts, or .css styles.\n"
                "Note: binary Chrome Web Store (.crx) extensions require Chrome's full APIs and are not supported in QtWebEngine."
            )
            note.setWordWrap(True)
            note.setStyleSheet("color:palette(mid); margin-bottom:6px;")
            lay.addWidget(note)

            self.table = QTableWidget(0, 5)
            self.table.setHorizontalHeaderLabels(["Name", "Type", "Version", "Matches", "Status"])
            self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
            self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
            self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
            lay.addWidget(self.table, 1)

            row = QHBoxLayout()
            for label, cb in (
                ("Install file…", self._install_file),
                ("Install folder…", self._install_folder),
                ("Toggle On/Off", self._toggle),
                ("Reload", self._reload),
                ("Remove", self._remove),
                ("Open folder", self._open_folder),
            ):
                btn = QPushButton(label)
                btn.clicked.connect(cb)
                row.addWidget(btn)
            row.addStretch(1)
            close_btn = QPushButton("Close")
            close_btn.clicked.connect(self.accept)
            row.addWidget(close_btn)
            lay.addLayout(row)

            self._refresh()

        def _selected_id(self):
            items = self.table.selectedItems()
            if not items:
                return None
            return self.table.item(items[0].row(), 0).data(Qt.ItemDataRole.UserRole)

        def _refresh(self):
            self.store.reload()
            exts = self.store.extensions
            self.table.setRowCount(len(exts))
            for r, ext in enumerate(exts):
                it = QTableWidgetItem(ext["name"])
                it.setData(Qt.ItemDataRole.UserRole, ext["id"])
                it.setToolTip(ext.get("description") or ext["path"])
                self.table.setItem(r, 0, it)
                self.table.setItem(r, 1, QTableWidgetItem(ext["kind"]))
                self.table.setItem(r, 2, QTableWidgetItem(ext["version"]))
                pats = ", ".join(m for s in ext["scripts"] for m in s["matches"])
                self.table.setItem(r, 3, QTableWidgetItem(pats[:60]))
                self.table.setItem(r, 4, QTableWidgetItem("Enabled" if ext["enabled"] else "Disabled"))

        def _apply(self):
            self._refresh()
            self.b.reload_extensions()

        def _install_file(self):
            path, _ = QFileDialog.getOpenFileName(
                self, "Install Extension", "",
                "Extensions (*.user.js *.js *.css *.zip *.sbext);;All files (*)"
            )
            if not path:
                return
            try:
                self.store.install_file(path)
                self._apply()
            except Exception as e:
                QMessageBox.warning(self, "Extension install failed", str(e))

        def _install_folder(self):
            folder = QFileDialog.getExistingDirectory(self, "Select unpacked extension folder")
            if not folder:
                return
            try:
                self.store.install_folder(folder)
                self._apply()
            except Exception as e:
                QMessageBox.warning(self, "Extension install failed", str(e))

        def _toggle(self):
            eid = self._selected_id()
            if not eid:
                return
            cur = next((e["enabled"] for e in self.store.extensions if e["id"] == eid), True)
            self.store.set_enabled(eid, not cur)
            self._apply()

        def _reload(self):
            self._apply()

        def _remove(self):
            eid = self._selected_id()
            if not eid:
                return
            if QMessageBox.question(self, "Remove extension", f"Delete '{eid}' from Simple Browser?") == QMessageBox.StandardButton.Yes:
                self.store.remove(eid)
                self._apply()

        def _open_folder(self):
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.store.dir))

    return ExtensionManagerDialog(browser)
