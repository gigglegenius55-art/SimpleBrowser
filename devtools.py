"""Developer Tools configuration & settings dialog for Simple Browser."""

ALLOWED_DOCK_MODES = ("tab", "window", "bottom", "right")
DEFAULT_CONFIG = {
    "enabled": True,
    "mode": "tab",                # "tab" | "window" | "bottom" | "right"
    "remote_debugging": False,    # off by default for security
    "remote_port": 9222,          # 1024..65535
    "js_enabled": True,
}


def clean_devtools_config(cfg):
    """Sanitize a devtools configuration dictionary into safe bounded values."""
    src = cfg if isinstance(cfg, dict) else {}
    mode = str(src.get("mode", "tab")).lower()
    if mode not in ALLOWED_DOCK_MODES:
        mode = "tab"
    try:
        port = int(src.get("remote_port", 9222))
    except (TypeError, ValueError):
        port = 9222
    port = max(1024, min(65535, port))
    return {
        "enabled": bool(src.get("enabled", True)),
        "mode": mode,
        "remote_debugging": bool(src.get("remote_debugging", False)),
        "remote_port": port,
        "js_enabled": bool(src.get("js_enabled", True)),
    }


def make_settings_dialog(browser):
    """Create the PyQt6 Developer Tools Settings dialog (lazy PyQt6 import)."""
    from PyQt6.QtWidgets import (
        QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
        QHBoxLayout, QLabel, QPushButton, QSpinBox, QVBoxLayout,
    )

    class DevToolsSettingsDialog(QDialog):
        def __init__(self, b):
            super().__init__(b)
            self.b = b
            cfg = b.devtools_config()
            self.setWindowTitle("Developer Tools Settings")
            self.resize(480, 320)
            lay = QVBoxLayout(self)
            form = QFormLayout()

            self.cb_enabled = QCheckBox("Enable Developer Tools (F12 / Ctrl+Shift+I)")
            self.cb_enabled.setChecked(cfg["enabled"])
            form.addRow(self.cb_enabled)

            self.cb_mode = QComboBox()
            for val, label in (
                ("tab", "Open in a new tab"),
                ("window", "Open in a separate window"),
                ("bottom", "Dock at the bottom"),
                ("right", "Dock on the right"),
            ):
                self.cb_mode.addItem(label, val)
            self.cb_mode.setCurrentIndex(max(0, self.cb_mode.findData(cfg["mode"])))
            form.addRow("Default DevTools layout:", self.cb_mode)

            self.cb_js = QCheckBox("Enable JavaScript in web pages")
            self.cb_js.setChecked(cfg["js_enabled"])
            form.addRow(self.cb_js)

            self.cb_remote = QCheckBox("Enable remote debugging port (restart required)")
            self.cb_remote.setChecked(cfg["remote_debugging"])
            form.addRow(self.cb_remote)

            self.sp_port = QSpinBox()
            self.sp_port.setRange(1024, 65535)
            self.sp_port.setValue(cfg["remote_port"])
            self.sp_port.setEnabled(cfg["remote_debugging"])
            self.cb_remote.toggled.connect(self.sp_port.setEnabled)
            form.addRow("Remote debugging port:", self.sp_port)

            lay.addLayout(form)

            hint = QLabel(
                "Security note: keep remote debugging OFF unless you are actively attaching a local "
                "debugger or Playwright/CDP tool to 127.0.0.1."
            )
            hint.setWordWrap(True)
            hint.setStyleSheet("color:palette(mid); margin:6px 0;")
            lay.addWidget(hint)

            quick = QHBoxLayout()
            for label, cb in (
                ("Open DevTools", lambda: (self.accept(), b.open_devtools())),
                ("Extensions…", lambda: (self.accept(), b.open_extensions())),
                ("Hard reload", lambda: (self.accept(), b.hard_reload())),
            ):
                btn = QPushButton(label)
                btn.clicked.connect(cb)
                quick.addWidget(btn)
            lay.addLayout(quick)

            btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
            btns.accepted.connect(self._save)
            btns.rejected.connect(self.reject)
            lay.addWidget(btns)

        def _save(self):
            self.b.save_devtools_config({
                "enabled": self.cb_enabled.isChecked(),
                "mode": self.cb_mode.currentData(),
                "js_enabled": self.cb_js.isChecked(),
                "remote_debugging": self.cb_remote.isChecked(),
                "remote_port": self.sp_port.value(),
            })
            self.accept()

    return DevToolsSettingsDialog(browser)
