"""Dialogs for the VPN / proxy settings and the pop-up allowed-sites list."""
import threading

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QComboBox, QDialog, QFormLayout, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget, QPushButton,
    QRadioButton, QSpinBox, QVBoxLayout,
)

import netproxy

TYPES = [("HTTP proxy", "http"), ("HTTPS proxy", "https"), ("SOCKS5 server (Tor, many VPNs)", "socks5")]


class ProxyDialog(QDialog):
    checked = pyqtSignal(bool, str)

    def __init__(self, cfg, parent=None):
        super().__init__(parent)
        self.setWindowTitle("VPN / Proxy")
        self.setMinimumWidth(520)
        lay = QVBoxLayout(self)
        intro = QLabel("Send all of this browser's traffic - pages, images, downloads - through a server you choose, "
                       "for example the proxy or SOCKS5 server from your VPN provider, or Tor.\n"
                       "This covers the browser only, not other programs. Use a provider you trust: free proxy lists "
                       "can read and change what you do.")
        intro.setWordWrap(True)
        intro.setStyleSheet("color:gray;")
        lay.addWidget(intro)
        self.r_off = QRadioButton("Direct connection (no VPN / proxy)")
        self.r_sys = QRadioButton("Use the Windows proxy settings")
        self.r_man = QRadioButton("Use this server:")
        for r in (self.r_off, self.r_sys, self.r_man):
            lay.addWidget(r)
        form = QFormLayout()
        self.preset = QComboBox()
        self.preset.addItem("Choose a ready-made setup…")
        for name in netproxy.PRESETS:
            self.preset.addItem(name)
        self.preset.currentIndexChanged.connect(self._preset)
        self.type = QComboBox()
        for label, _ in TYPES:
            self.type.addItem(label)
        self.host = QLineEdit()
        self.host.setPlaceholderText("127.0.0.1 or proxy.example.com")
        self.port = QSpinBox()
        self.port.setRange(0, 65535)
        self.user = QLineEdit()
        self.user.setPlaceholderText("only if your server needs a sign-in (HTTP proxies); the password is asked for when needed")
        self.bypass = QLineEdit()
        self.bypass.setPlaceholderText("optional - addresses that skip the server, e.g. localhost;*.lan")
        for label, w in (("Ready-made:", self.preset), ("Server type:", self.type), ("Address:", self.host),
                         ("Port:", self.port), ("User name:", self.user), ("Skip for:", self.bypass)):
            form.addRow(label, w)
        lay.addLayout(form)
        self.result = QLabel("")
        self.result.setWordWrap(True)
        lay.addWidget(self.result)
        row = QHBoxLayout()
        self.b_check = QPushButton("Check my address")
        self.b_check.setToolTip("Asks api.ipify.org which address it sees when connecting the way these settings say")
        b_save, b_cancel = QPushButton("Save"), QPushButton("Cancel")
        self.b_check.clicked.connect(self.check)
        b_save.clicked.connect(self.accept)
        b_cancel.clicked.connect(self.reject)
        for w in (self.b_check, None, b_save, b_cancel):
            row.addStretch(1) if w is None else row.addWidget(w)
        lay.addLayout(row)
        self.checked.connect(self._show_check)
        {"off": self.r_off, "system": self.r_sys, "manual": self.r_man}[cfg.mode].setChecked(True)
        self.type.setCurrentIndex([v for _, v in TYPES].index(cfg.scheme))
        self.host.setText(cfg.host)
        self.port.setValue(cfg.port)
        self.user.setText(cfg.user)
        self.bypass.setText(cfg.bypass)

    def _preset(self, i):
        if i > 0:
            scheme, host, port = list(netproxy.PRESETS.values())[i - 1]
            self.r_man.setChecked(True)
            self.type.setCurrentIndex([v for _, v in TYPES].index(scheme))
            self.host.setText(host)
            self.port.setValue(port)
            self.user.clear()

    def config(self):
        mode = "manual" if self.r_man.isChecked() else "system" if self.r_sys.isChecked() else "off"
        return netproxy.ProxyConfig(mode, TYPES[self.type.currentIndex()][1], self.host.text().strip(),
                                    self.port.value(), self.user.text().strip(), self.bypass.text().strip())

    def check(self):
        cfg = self.config()
        problem = cfg.validate()
        if problem:
            self.result.setText("⚠ " + problem)
            return
        password = ""
        if cfg.active and cfg.user and cfg.scheme != "socks5":
            from PyQt6.QtWidgets import QLineEdit as LE
            password, ok = QInputDialog.getText(self, "Proxy password", f"Password for {cfg.user}:", LE.EchoMode.Password)
            if not ok:
                return
        self.b_check.setEnabled(False)
        self.result.setText("Checking…")
        threading.Thread(target=lambda: self.checked.emit(*netproxy.check_ip(cfg, password)), daemon=True).start()

    def _show_check(self, ok, text):
        self.b_check.setEnabled(True)
        self.result.setText(f"✔ The internet sees you as {text}" if ok else f"✖ Could not connect: {text}")

    def accept(self):
        problem = self.config().validate()
        if problem:
            self.result.setText("⚠ " + problem)
            return
        super().accept()


class AllowedSitesDialog(QDialog):
    def __init__(self, guard, parent=None):
        super().__init__(parent)
        self.guard = guard
        self.setWindowTitle("Sites allowed to open pop-ups")
        self.setMinimumWidth(380)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Pop-up blocking is off for these sites:"))
        self.list = QListWidget()
        lay.addWidget(self.list)
        row = QHBoxLayout()
        b_add, b_del, b_close = QPushButton("Add…"), QPushButton("Remove selected"), QPushButton("Close")
        b_add.clicked.connect(self.add)
        b_del.clicked.connect(self.remove)
        b_close.clicked.connect(self.accept)
        for b in (b_add, b_del):
            row.addWidget(b)
        row.addStretch(1)
        row.addWidget(b_close)
        lay.addLayout(row)
        self.fill()

    def fill(self):
        self.list.clear()
        self.list.addItems(sorted(self.guard.allow))

    def add(self):
        host, ok = QInputDialog.getText(self, "Allow pop-ups", "Website (for example example.com):")
        if ok and host.strip():
            self.guard.allow_site(host.strip().lower().removeprefix("https://").removeprefix("http://").split("/")[0])
            self.fill()

    def remove(self):
        for it in self.list.selectedItems():
            self.guard.forget_site(it.text())
        self.fill()
