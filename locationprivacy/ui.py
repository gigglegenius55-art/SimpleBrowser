"""Qt (PyQt6) layer for Location Privacy: settings page, map preview, toolbar popup, permission prompt.

Everything here talks to LocationPrivacyManager only; no location logic lives in this file, so a
mobile or other front-end can reuse the core package unchanged.
"""
import time

from PyQt6.QtCore import QObject, QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QAction, QActionGroup, QColor, QPainter, QPen, QPolygonF
from PyQt6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog,
    QFormLayout, QFrame, QGroupBox, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMenu, QMessageBox, QProgressBar, QPushButton, QTableWidget, QTableWidgetItem,
    QTabWidget, QVBoxLayout, QWidget,
)

from .database import flag
from .manager import MODE_LABELS, MODES, LocationError
from .movement import SPEED_PRESETS, haversine
from .validator import ACCURACY_CHOICES, ValidationError

ACCENT = "#7c5cff"
INDICATOR = {"real": ("\U0001F4CD \U0001F7E2", "Real"), "simulated": ("\U0001F4CD \U0001F7E3", "Simulated"),
             "blocked": ("\U0001F4CD \U0001F534", "Blocked")}
SITE_CHOICES = [("simulated", "Always use simulated location"), ("real", "Use real location"),
                ("ask", "Ask every time"), ("block", "Block location")]
HIDDEN = "\u2022\u2022\u2022\u2022\u2022\u2022"

STYLE = f"""
QLabel#title {{ font-size: 22px; font-weight: 600; }}
QLabel#sub {{ color: palette(mid); }}
QLabel#pill {{ border-radius: 10px; padding: 3px 12px; font-weight: 600; }}
QLabel#note {{ color: palette(mid); font-size: 11px; }}
QPushButton#primary {{ background: {ACCENT}; color: white; border: none; border-radius: 8px; padding: 8px 20px; font-weight: 600; }}
QPushButton#primary:hover {{ background: #6847f0; }}
QPushButton#danger {{ color: #d64545; }}
QGroupBox {{ border: 1px solid palette(mid); border-radius: 10px; margin-top: 10px; padding: 12px 10px 8px 10px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 12px; padding: 0 4px; }}
"""

# very coarse continent outlines (lon, lat) - an offline preview, not a survey map
CONTINENTS = [
    [(-168, 66), (-140, 70), (-95, 72), (-80, 70), (-62, 58), (-55, 50), (-67, 44), (-76, 35), (-81, 25), (-97, 26),
     (-97, 18), (-88, 16), (-83, 9), (-78, 8), (-92, 15), (-105, 20), (-118, 32), (-124, 40), (-125, 49), (-135, 58),
     (-152, 60), (-165, 60)],
    [(-78, 8), (-72, 12), (-60, 10), (-50, 0), (-35, -6), (-39, -14), (-48, -26), (-58, -38), (-66, -46), (-69, -55),
     (-74, -50), (-73, -37), (-71, -18), (-81, -6), (-80, 0)],
    [(-10, 36), (-9, 43), (-2, 48), (5, 53), (8, 57), (12, 56), (18, 60), (25, 65), (30, 70), (60, 69), (100, 77),
     (140, 72), (170, 68), (180, 65), (160, 58), (142, 52), (135, 43), (127, 38), (122, 30), (110, 20), (106, 10),
     (100, 2), (98, 16), (90, 22), (80, 13), (73, 20), (66, 25), (57, 25), (50, 30), (35, 28), (28, 36), (20, 40),
     (15, 38), (8, 44), (-5, 36)],
    [(-17, 21), (-10, 35), (10, 37), (32, 31), (35, 28), (43, 12), (51, 12), (40, -5), (40, -15), (33, -26),
     (20, -35), (12, -18), (9, -1), (-8, 4), (-17, 14)],
    [(114, -22), (130, -12), (142, -11), (153, -26), (147, -38), (135, -35), (115, -34)],
    [(-55, 60), (-20, 70), (-20, 82), (-60, 82), (-72, 76)],
]


def _msg(parent, text, title="Location Privacy"):
    QMessageBox.warning(parent, title, text)


# ------------------------------------------------------------------ map preview
class MapPreview(QWidget):
    """Offline world preview (no map tiles are downloaded, so the chosen point never leaves the machine)."""
    picked = pyqtSignal(float, float)

    def __init__(self):
        super().__init__()
        self.setMinimumSize(360, 190)
        self.lat, self.lon, self.acc = 35.6762, 139.6503, 50.0
        self.route = []
        self.setToolTip("Click the map to pick a point")

    def set_point(self, lat, lon, acc=50.0):
        self.lat, self.lon, self.acc = lat, lon, acc
        self.update()

    def set_route(self, pts):
        self.route = list(pts)
        self.update()

    def _xy(self, lat, lon):
        r = self.rect().adjusted(6, 6, -6, -6)
        return QPointF(r.left() + (lon + 180) / 360 * r.width(), r.top() + (90 - lat) / 180 * r.height())

    def mousePressEvent(self, e):
        r = self.rect().adjusted(6, 6, -6, -6)
        lon = (e.position().x() - r.left()) / r.width() * 360 - 180
        lat = 90 - (e.position().y() - r.top()) / r.height() * 180
        if -90 <= lat <= 90 and -180 <= lon <= 180:
            self.picked.emit(round(lat, 4), round(lon, 4))

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = self.rect().adjusted(6, 6, -6, -6)
        p.setBrush(QColor(124, 92, 255, 22))
        p.setPen(QPen(QColor(124, 92, 255, 90), 1))
        p.drawRoundedRect(QRectF(r), 10, 10)
        p.setPen(QPen(QColor(128, 128, 128, 60), 1))
        for lon in range(-150, 181, 30):
            p.drawLine(self._xy(90, lon), self._xy(-90, lon))
        for lat in range(-60, 91, 30):
            p.drawLine(self._xy(lat, -180), self._xy(lat, 180))
        p.setBrush(QColor(128, 128, 128, 80))
        p.setPen(Qt.PenStyle.NoPen)
        for poly in CONTINENTS:
            p.drawPolygon(QPolygonF([self._xy(la, lo) for lo, la in poly]))
        if len(self.route) > 1:
            p.setPen(QPen(QColor(ACCENT), 2, Qt.PenStyle.DashLine))
            for a, b in zip(self.route, self.route[1:]):
                p.drawLine(self._xy(*a), self._xy(*b))
        c = self._xy(self.lat, self.lon)
        px = max(6.0, self.acc / 111_320.0 / 180 * r.height())
        p.setBrush(QColor(124, 92, 255, 60))
        p.setPen(QPen(QColor(ACCENT), 1))
        p.drawEllipse(c, px, px)
        p.setBrush(QColor(ACCENT))
        p.setPen(QPen(Qt.GlobalColor.white, 2))
        p.drawEllipse(c, 5, 5)
        p.setPen(QColor(128, 128, 128))
        p.drawText(r.adjusted(10, 0, 0, -6), Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignLeft,
                   "Offline preview")


# ------------------------------------------------------------------ country / city / coordinates picker
class LocationPicker(QWidget):
    changed = pyqtSignal()

    def __init__(self, db, show_accuracy=True):
        super().__init__()
        self.db, self._busy = db, False
        self.country = QComboBox()
        self.city = QComboBox()
        for cb in (self.country, self.city):
            cb.setEditable(True)
            cb.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
            cb.completer().setFilterMode(Qt.MatchFlag.MatchContains)
            cb.completer().setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.lat, self.lon = QDoubleSpinBox(), QDoubleSpinBox()
        for sb, lo, hi in ((self.lat, -90, 90), (self.lon, -180, 180)):
            sb.setDecimals(6)
            sb.setRange(lo, hi)
            sb.setSingleStep(0.01)
            sb.setKeyboardTracking(False)
        self.acc = QComboBox()
        self.acc.setEditable(True)
        self.acc.addItems([f"{a} m" for a in ACCURACY_CHOICES])
        self.acc.setCurrentText("50 m")

        form = QFormLayout(self)
        form.setContentsMargins(0, 0, 0, 0)
        form.addRow("Country", self.country)
        form.addRow("City / region", self.city)
        row = QHBoxLayout()
        row.addWidget(QLabel("Lat"))
        row.addWidget(self.lat)
        row.addWidget(QLabel("Lon"))
        row.addWidget(self.lon)
        form.addRow("Coordinates", row)
        if show_accuracy:
            form.addRow("Accuracy", self.acc)
        else:
            self.acc.hide()

        for c in self.db.countries():
            self.country.addItem(c.label(), c.code)
        self.country.setCurrentIndex(-1)
        self.country.activated.connect(lambda _=0: self._country_chosen())
        self.country.lineEdit().editingFinished.connect(self._country_typed)
        self.city.activated.connect(lambda _=0: self._city_chosen())
        self.city.lineEdit().editingFinished.connect(self._city_typed)
        self.lat.valueChanged.connect(self._manual)
        self.lon.valueChanged.connect(self._manual)
        self.acc.currentTextChanged.connect(lambda _=None: self.changed.emit())

    # ---- helpers
    def country_code(self):
        i = self.country.currentIndex()
        if i >= 0 and self.country.currentText() == self.country.itemText(i):
            return self.country.itemData(i)
        c = self.db.get_country(self.country.currentText().split(" ", 1)[-1])
        return c.code if c else ""

    def _fill_cities(self, code):
        self.city.clear()
        for c in self.db.cities(code):
            self.city.addItem(c.label(), c.name)
        self.city.setCurrentIndex(-1)

    def _country_chosen(self):
        code = self.country_code()
        if code:
            self._fill_cities(code)
            if self.city.count():
                self.city.setCurrentIndex(0)
                self._city_chosen()

    def _country_typed(self):
        code = self.country_code()
        if code and self.city.count() == 0:
            self._country_chosen()

    def _city_chosen(self):
        i = self.city.currentIndex()
        name = self.city.itemData(i) if i >= 0 else None
        c = self.db.get_city(self.country_code(), name) if name else None
        if c:
            self._busy = True
            self.lat.setValue(c.lat)
            self.lon.setValue(c.lon)
            self._busy = False
            self.changed.emit()

    def _city_typed(self):
        c = self.db.get_city(self.country_code(), self.city.currentText().split(",")[0])
        if c:
            self._busy = True
            self.lat.setValue(c.lat)
            self.lon.setValue(c.lon)
            self._busy = False
            self.changed.emit()

    def _manual(self, _=None):
        if not self._busy:
            self.changed.emit()

    # ---- public
    def set_values(self, country="", city="", lat=0.0, lon=0.0, acc=50.0):
        self._busy = True
        i = self.country.findData(country) if country else -1
        self.country.setCurrentIndex(i)
        if i < 0:
            self.country.setEditText("")
            self.city.clear()
        else:
            self._fill_cities(country)
            j = self.city.findData(city)
            self.city.setCurrentIndex(j)
            if j < 0:
                self.city.setEditText(city)
        self.lat.setValue(lat)
        self.lon.setValue(lon)
        self.acc.setCurrentText(f"{acc:g} m")
        self._busy = False
        self.changed.emit()

    def values(self):
        """dict ready for LocationPrivacyManager.apply_location (validated there)."""
        code = self.country_code()
        name = self.city.currentText().split(",")[0].strip()
        c = self.db.get_city(code, name) if code and name else None
        on_city = c and abs(c.lat - self.lat.value()) < 1e-4 and abs(c.lon - self.lon.value()) < 1e-4
        return {"latitude": self.lat.value(), "longitude": self.lon.value(),
                "accuracy": self.acc.currentText().lower().replace("m", "").strip() or "0",
                "country": code if on_city else "", "region": c.region if on_city else "",
                "city": c.name if on_city else "Custom location"}


class ProfileDialog(QDialog):
    def __init__(self, parent, db, profile=None):
        super().__init__(parent)
        self.setWindowTitle("Edit location profile" if profile else "New location profile")
        lay = QVBoxLayout(self)
        self.name = QLineEdit(profile.name if profile else "")
        self.name.setPlaceholderText("Home, Work, Travel...")
        form = QFormLayout()
        form.addRow("Name", self.name)
        lay.addLayout(form)
        self.picker = LocationPicker(db)
        lay.addWidget(self.picker)
        if profile:
            self.picker.set_values(profile.country, profile.city, profile.latitude, profile.longitude,
                                   profile.accuracy)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)


# ------------------------------------------------------------------ the settings page
class LocationPage(QWidget):
    def __init__(self, ctl):
        super().__init__()
        self.ctl, self.m = ctl, ctl.manager
        self.setStyleSheet(STYLE)
        self._loading = False
        root = QVBoxLayout(self)
        head = QHBoxLayout()
        box = QVBoxLayout()
        t = QLabel("Location Privacy")
        t.setObjectName("title")
        s = QLabel("Choose what websites learn through the browser's geolocation API.")
        s.setObjectName("sub")
        box.addWidget(t)
        box.addWidget(s)
        head.addLayout(box, 1)
        self.pill = QLabel()
        self.pill.setObjectName("pill")
        head.addWidget(self.pill, 0, Qt.AlignmentFlag.AlignTop)
        root.addLayout(head)
        self.tabs = QTabWidget()
        root.addWidget(self.tabs, 1)
        self._overview()
        self._profiles()
        self._sites()
        self._movement()
        self._dashboard()
        ctl.changed.connect(self.refresh)
        self.refresh()

    # ---- overview
    def _overview(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        self.on_box = QCheckBox("Location Privacy: ON")
        self.on_box.toggled.connect(self._toggle_on)
        lay.addWidget(self.on_box)
        form = QFormLayout()
        self.mode = QComboBox()
        for k in MODES:
            self.mode.addItem(MODE_LABELS[k], k)
        form.addRow("Mode", self.mode)
        lay.addLayout(form)
        self.picker = LocationPicker(self.m.db)
        lay.addWidget(self.picker)
        self.map = MapPreview()
        lay.addWidget(self.map, 1)
        self.map.picked.connect(self._map_picked)
        self.picker.changed.connect(lambda: self.map.set_point(self.picker.lat.value(), self.picker.lon.value(),
                                                               self._acc_guess()))
        row = QHBoxLayout()
        self.apply_btn = QPushButton("Apply Location")
        self.apply_btn.setObjectName("primary")
        self.apply_btn.clicked.connect(self.apply)
        save = QPushButton("Save as profile\u2026")
        save.clicked.connect(self._save_profile)
        row.addWidget(self.apply_btn)
        row.addWidget(save)
        row.addStretch(1)
        lay.addLayout(row)
        self.status = QLabel()
        lay.addWidget(self.status)
        note = QLabel("This controls the browser's geolocation API only. It does not change your IP-based location, "
                      "Wi-Fi/cell positioning, your device's GPS, or what a VPN/proxy shows.")
        note.setObjectName("note")
        note.setWordWrap(True)
        lay.addWidget(note)

        adv = QGroupBox("Advanced")
        adv.setCheckable(True)
        adv.setChecked(False)
        inner = QWidget()
        al = QFormLayout(inner)
        self.jitter = QDoubleSpinBox()
        self.jitter.setRange(0, 100)
        self.jitter.setSuffix(" % of accuracy radius")
        self.jitter.setToolTip("Makes repeated readings wander slightly, like a real receiver. 0 = exact point.")
        self.jitter.valueChanged.connect(lambda v: None if self._loading else self.m.set_jitter(v / 100))
        al.addRow("Natural jitter", self.jitter)
        b1 = QPushButton("Import GeoNames city file\u2026")
        b1.clicked.connect(self._import_geonames)
        b2 = QPushButton("Clear temporary location data")
        b2.clicked.connect(self._clear_temp)
        b3 = QPushButton("Delete all location data\u2026")
        b3.setObjectName("danger")
        b3.clicked.connect(self._delete_all)
        for b in (b1, b2, b3):
            al.addRow(b)
        gl = QVBoxLayout(adv)
        gl.addWidget(inner)
        inner.setVisible(False)
        adv.toggled.connect(inner.setVisible)
        lay.addWidget(adv)
        self.tabs.addTab(w, "Overview")

    def _acc_guess(self):
        try:
            return float(self.picker.acc.currentText().lower().replace("m", "").strip())
        except ValueError:
            return 50.0

    def _map_picked(self, lat, lon):
        self.picker.set_values("", "", lat, lon, self._acc_guess())

    def _toggle_on(self, on):
        if not self._loading:
            self.m.set_enabled(on)

    def apply(self):
        try:
            self.m.set_mode(self.mode.currentData())
            v = self.picker.values()
            self.m.apply_location(**v)
        except (ValidationError, LocationError) as e:
            _msg(self, str(e))
        self.refresh()

    def _save_profile(self):
        name, ok = QInputDialog.getText(self, "Save profile", "Profile name (Home, Work, Travel...):")
        if not ok or not name.strip():
            return
        v = self.picker.values()
        try:
            self.m.profiles.create(name, v["latitude"], v["longitude"], v["accuracy"], v["country"],
                                   v["region"], v["city"])
        except ValidationError as e:
            _msg(self, str(e))
        self.refresh()

    def _import_geonames(self):
        path, _ = QFileDialog.getOpenFileName(self, "GeoNames cities file", "", "Text files (*.txt *.tsv)")
        if path:
            n = self.m.db.load_geonames(path)
            QMessageBox.information(self, "Location Privacy", f"Added {n} cities. Re-open this page to search them.")

    def _clear_temp(self):
        self.m.clear_temporary()
        self.refresh()

    def _delete_all(self):
        if QMessageBox.question(self, "Delete all location data",
                                "Delete every profile, site rule and saved location setting from this computer?",
                                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes:
            self.m.delete_all_data()
            self.refresh()

    # ---- profiles
    def _profiles(self):
        w = QWidget()
        lay = QHBoxLayout(w)
        self.plist = QListWidget()
        lay.addWidget(self.plist, 1)
        col = QVBoxLayout()
        for text, fn in (("New\u2026", self._p_new), ("Edit\u2026", self._p_edit), ("Duplicate", self._p_dup),
                         ("Activate", self._p_activate), ("Delete", self._p_delete)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            col.addWidget(b)
        col.addStretch(1)
        lay.addLayout(col)
        self.plist.itemDoubleClicked.connect(lambda _: self._p_activate())
        self.tabs.addTab(w, "Profiles")

    def _sel_profile(self):
        it = self.plist.currentItem()
        return self.m.profiles.get(it.data(Qt.ItemDataRole.UserRole)) if it else None

    def _p_new(self):
        d = ProfileDialog(self, self.m.db)
        if d.exec() and d.name.text().strip():
            v = d.picker.values()
            try:
                self.m.profiles.create(d.name.text(), v["latitude"], v["longitude"], v["accuracy"], v["country"],
                                       v["region"], v["city"])
            except ValidationError as e:
                _msg(self, str(e))
        self.refresh()

    def _p_edit(self):
        p = self._sel_profile()
        if not p:
            return
        d = ProfileDialog(self, self.m.db, p)
        if d.exec():
            v = d.picker.values()
            try:
                self.m.profiles.update(p.id, name=d.name.text(), latitude=v["latitude"], longitude=v["longitude"],
                                       accuracy=v["accuracy"], country=v["country"], region=v["region"], city=v["city"])
            except ValidationError as e:
                _msg(self, str(e))
        self.refresh()

    def _p_dup(self):
        p = self._sel_profile()
        if p:
            self.m.profiles.duplicate(p.id)
            self.refresh()

    def _p_activate(self):
        p = self._sel_profile()
        if p:
            self.m.apply_profile(p.id)
            self.refresh()

    def _p_delete(self):
        p = self._sel_profile()
        if p and QMessageBox.question(self, "Delete profile", f"Delete \u201c{p.name}\u201d?",
                                      QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                      QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes:
            self.m.profiles.delete(p.id)
            self.refresh()

    # ---- sites
    def _sites(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        self.stable = QTableWidget(0, 3)
        self.stable.setHorizontalHeaderLabels(["Website", "Location", "Profile"])
        self.stable.horizontalHeader().setStretchLastSection(True)
        self.stable.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.stable.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        lay.addWidget(self.stable, 1)
        row = QHBoxLayout()
        self.s_host = QLineEdit()
        self.s_host.setPlaceholderText("example.com")
        self.s_mode = QComboBox()
        for k, label in SITE_CHOICES:
            self.s_mode.addItem(label, k)
        self.s_prof = QComboBox()
        add = QPushButton("Add / update")
        add.clicked.connect(self._s_add)
        rem = QPushButton("Remove")
        rem.clicked.connect(self._s_remove)
        for x in (self.s_host, self.s_mode, self.s_prof, add, rem):
            row.addWidget(x)
        lay.addLayout(row)
        self.s_note = QLabel("Sites without a rule follow the global mode and ask you first.")
        self.s_note.setObjectName("note")
        lay.addWidget(self.s_note)
        self.site_keys = []
        self.tabs.addTab(w, "Websites")

    def _s_add(self):
        try:
            self.m.sites.set(self.s_host.text(), self.s_mode.currentData(), self.s_prof.currentData())
            self.s_host.clear()
        except ValueError as e:
            _msg(self, str(e))

    def _s_remove(self):
        r = self.stable.currentRow()
        if 0 <= r < len(self.site_keys):
            self.m.sites.remove(self.site_keys[r])

    # ---- movement
    def _movement(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        g1 = QGroupBox("Start")
        l1 = QVBoxLayout(g1)
        self.mv_start = LocationPicker(self.m.db, show_accuracy=False)
        l1.addWidget(self.mv_start)
        g2 = QGroupBox("Destination")
        l2 = QVBoxLayout(g2)
        self.mv_end = LocationPicker(self.m.db, show_accuracy=False)
        l2.addWidget(self.mv_end)
        two = QHBoxLayout()
        two.addWidget(g1)
        two.addWidget(g2)
        lay.addLayout(two)
        form = QFormLayout()
        self.mv_speed = QComboBox()
        for k, v in SPEED_PRESETS.items():
            self.mv_speed.addItem(k, v)
        self.mv_speed.addItem("Custom\u2026", None)
        self.mv_custom = QDoubleSpinBox()
        self.mv_custom.setRange(0.4, 1440)
        self.mv_custom.setValue(50)
        self.mv_custom.setSuffix(" km/h")
        self.mv_custom.setEnabled(False)
        self.mv_speed.currentIndexChanged.connect(lambda: self.mv_custom.setEnabled(self.mv_speed.currentData() is None))
        self.mv_scale = QComboBox()
        for x in (1, 10, 60, 300, 1000):
            self.mv_scale.addItem(f"{x}\u00d7 real time" if x > 1 else "Real time (1\u00d7)", float(x))
        self.mv_interval = QDoubleSpinBox()
        self.mv_interval.setRange(0.2, 60)
        self.mv_interval.setValue(1.0)
        self.mv_interval.setSuffix(" s")
        self.mv_loop = QCheckBox("Repeat as a circuit")
        form.addRow("Speed", self.mv_speed)
        form.addRow("", self.mv_custom)
        form.addRow("Time scale", self.mv_scale)
        form.addRow("Update every", self.mv_interval)
        form.addRow("", self.mv_loop)
        lay.addLayout(form)
        row = QHBoxLayout()
        self.mv_start_b = QPushButton("Start")
        self.mv_start_b.setObjectName("primary")
        self.mv_pause_b = QPushButton("Pause")
        self.mv_stop_b = QPushButton("Stop")
        self.mv_start_b.clicked.connect(self._mv_start)
        self.mv_pause_b.clicked.connect(self._mv_pause)
        self.mv_stop_b.clicked.connect(self.m.stop_movement)
        for b in (self.mv_start_b, self.mv_pause_b, self.mv_stop_b):
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        self.mv_bar = QProgressBar()
        self.mv_bar.setRange(0, 1000)
        lay.addWidget(self.mv_bar)
        self.mv_status = QLabel()
        lay.addWidget(self.mv_status)
        n = QLabel("Straight great-circle path between the two points. Road routing would need an online routing "
                   "service, which this feature does not contact. Needs Simulated Location mode.")
        n.setObjectName("note")
        n.setWordWrap(True)
        lay.addWidget(n)
        lay.addStretch(1)
        self.tabs.addTab(w, "Movement")

    def _mv_start(self):
        try:
            a, b = self.mv_start.values(), self.mv_end.values()
            speed = self.mv_speed.currentData()
            speed = speed if speed is not None else self.mv_custom.value() / 3.6
            self.m.start_movement([(a["latitude"], a["longitude"]), (b["latitude"], b["longitude"])], speed,
                                  self.mv_scale.currentData(), self.mv_interval.value(), self.mv_loop.isChecked())
        except (ValidationError, LocationError) as e:
            _msg(self, str(e))

    def _mv_pause(self):
        mv = self.m.movement
        if mv and mv.state == "paused":
            self.m.resume_movement()
        else:
            self.m.pause_movement()

    # ---- dashboard
    def _dashboard(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        self.dash = QLabel()
        self.dash.setTextFormat(Qt.TextFormat.RichText)
        self.dash.setWordWrap(True)
        self.dash.setAlignment(Qt.AlignmentFlag.AlignTop)
        lay.addWidget(self.dash, 1)
        self.tabs.addTab(w, "Dashboard")

    # ---- refresh from manager state
    def refresh(self, ev=""):
        m = self.m
        self._loading = True
        full = ev in ("", "settings", "profiles")
        g = m.permissions.global_mode()
        color = {"real": "#2e9e5b", "simulated": ACCENT, "block": "#d64545"}[g]
        self.pill.setText({"real": "\u25CF Real", "simulated": "\u25CF Simulated", "block": "\u25CF Blocked"}[g]
                          if m.enabled else "\u25CB Off")
        self.pill.setStyleSheet(f"background:{color if m.enabled else '#888'}; color:white;")
        if full:
            self.on_box.setChecked(m.enabled)
            self.on_box.setText("Location Privacy: " + ("ON" if m.enabled else "OFF"))
            self.mode.setCurrentIndex(self.mode.findData(m.mode))
            self.jitter.setValue(m.jitter * 100)
            c = m.current or {}
            self.picker.set_values(c.get("country", ""), c.get("city", ""), c.get("latitude", 0.0),
                                   c.get("longitude", 0.0), c.get("accuracy", 50.0))
        c = m.current or {}
        self.status.setText(f"<b>Status:</b> sites receive {m.preview_text(g)}"
                            + (f" \u00b1{c.get('accuracy', 50):g} m" if g == "simulated" else ""))
        self.map.set_route([])
        # profiles
        self.plist.clear()
        for p in m.profiles.profiles:
            star = "\u2605 " if p.id == m.profiles.active_id else ""
            it = QListWidgetItem(f"{star}{flag(p.country)} {p.name}   \u2014   {p.latitude:.4f}, {p.longitude:.4f} "
                                 f"(\u00b1{p.accuracy:g} m)")
            it.setData(Qt.ItemDataRole.UserRole, p.id)
            self.plist.addItem(it)
        self.s_prof.clear()
        self.s_prof.addItem("(current location)", None)
        for p in m.profiles.profiles:
            self.s_prof.addItem(p.name, p.id)
        # sites
        items = m.sites.items()
        self.site_keys = [h for h, _ in items]
        self.stable.setRowCount(len(items))
        labels = dict(SITE_CHOICES)
        for r, (host, rule) in enumerate(items):
            prof = m.profiles.get(rule.get("profile")) if rule.get("profile") else None
            for col, text in enumerate((self.ctl.show_host(host), labels[rule["mode"]], prof.name if prof else "")):
                self.stable.setItem(r, col, QTableWidgetItem(text))
        self.s_note.setText("Website names are hidden while Invisible mode is on." if self.ctl.is_private()
                            else "Sites without a rule follow the global mode and ask you first.")
        # movement
        mv = m.movement
        running = bool(mv) and mv.state in ("running", "paused")
        self.mv_pause_b.setText("Resume" if mv and mv.state == "paused" else "Pause")
        self.mv_pause_b.setEnabled(running)
        self.mv_stop_b.setEnabled(bool(mv))
        self.mv_start_b.setEnabled(not running)
        if mv:
            self.mv_bar.setValue(int(mv.progress * 1000))
            self.mv_status.setText(f"{mv.state.capitalize()} \u2014 {mv.travelled / 1000:.1f} of {mv.total / 1000:.1f} km, "
                                   f"about {int(mv.eta_seconds // 60)} min {int(mv.eta_seconds % 60)} s left")
            self.map.set_route([mv.points[0], *mv.points[1:]])
            self.map.set_point(*mv.position, self._acc_guess())
        else:
            self.mv_bar.setValue(0)
            self.mv_status.setText("Not running")
        # dashboard
        d = m.dashboard()
        dot = {"Simulated": "\U0001F7E3", "Real": "\U0001F7E2", "Blocked": "\U0001F534"}[d["browser_location"]]
        sites = "".join(f"<li>{self.ctl.show_host(h)}</li>" for h in d["requesting_sites"]) or "<li><i>none right now</i></li>"
        scope = "".join(f"<li>{s}</li>" for s in d["scope"])
        self.dash.setText(
            f"<h3>Location Privacy</h3><p><b>Browser Location</b><br>{dot} {d['browser_location']}</p>"
            f"<p><b>Selected Location</b><br>{d['selected_location']}</p>"
            f"<p><b>Real GPS Exposure</b><br>\U0001F512 {d['real_gps_exposure']}</p>"
            f"<p><b>IP Location</b><br>\u2139\uFE0F {d['ip_location']}</p>"
            f"<p><b>Websites currently requesting location</b></p><ul>{sites}</ul>"
            f"<p><b>What this feature does and does not control</b></p><ul>{scope}</ul>")
        self._loading = False


# ------------------------------------------------------------------ controller (timer, prompts, toolbar popup)
class LocationController(QObject):
    changed = pyqtSignal(str)

    def __init__(self, window, manager, is_private=lambda: False):
        super().__init__(window)
        self.window, self.manager, self.is_private = window, manager, is_private
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self._last = time.monotonic()
        manager.prompter = self.prompt
        manager.add_listener(self._on_event)

    def show_host(self, host):
        return HIDDEN if self.is_private() else host

    # ---- movement timer
    def _on_event(self, ev):
        if ev == "movement":
            mv = self.manager.movement
            if mv and mv.state == "running":
                ms = int(self.manager.movement_interval * 1000)
                if not self.timer.isActive() or self.timer.interval() != ms:
                    self._last = time.monotonic()
                    self.timer.start(ms)
            else:
                self.timer.stop()
        self.changed.emit(ev)

    def _tick(self):
        now = time.monotonic()
        dt, self._last = now - self._last, now
        self.manager.tick(dt)

    # ---- permission prompt (asynchronous: the page keeps running while it is open)
    def prompt(self, host, preview, callback):
        QTimer.singleShot(0, lambda: self._ask(host, preview, callback))

    def _ask(self, host, preview, callback):
        box = QMessageBox(self.window)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle("Location request")
        who = "A website" if self.is_private() else host
        box.setText(f"<b>{who}</b> wants to know your location.")
        box.setInformativeText(f"If you allow it, it will receive {preview}.\n\n"
                               "This is the browser's location only. Your IP address is not affected.")
        once = box.addButton("Allow once", QMessageBox.ButtonRole.AcceptRole)
        always = box.addButton("Always allow this site", QMessageBox.ButtonRole.AcceptRole)
        deny = box.addButton("Don't allow", QMessageBox.ButtonRole.RejectRole)
        never = box.addButton("Block this site", QMessageBox.ButtonRole.DestructiveRole)
        box.setDefaultButton(deny)
        box.exec()
        b = box.clickedButton()
        callback({once: "allow_once", always: "allow_always", never: "block_always"}.get(b, "deny_once"))

    # ---- toolbar indicator + popup
    def indicator(self, host):
        state = self.manager.indicator(host)
        text, label = INDICATOR[state]
        if not self.manager.enabled:
            text, label = INDICATOR["real"][0], "Real (Location Privacy is off)"
        return text, f"Location: {label}" + ("" if self.is_private() or not host else f" \u2014 {host}")

    def popup(self, anchor, host, open_settings):
        menu = QMenu(anchor)
        m = self.manager
        site = self.show_host(host) if host else "this page"
        head = QAction(f"\U0001F4CD  Location \u2014 {site}", menu)
        head.setEnabled(False)
        menu.addAction(head)
        state, why = m.site_state(host) if host else (m.indicator(), "")
        info = QAction({"real": "\U0001F7E2 Real location (after your permission)",
                        "simulated": f"\U0001F7E3 Simulated: {m.current_label()}",
                        "blocked": "\U0001F534 Blocked", "ask": "\u2753 Asks you first"}.get(state, state), menu)
        info.setEnabled(False)
        menu.addAction(info)
        if host:
            menu.addSeparator()
            group = QActionGroup(menu)
            rule = m.sites.get(host)
            for key, label in SITE_CHOICES:
                a = QAction(label, menu, checkable=True)
                a.setChecked(bool(rule) and rule["mode"] == key)
                a.triggered.connect(lambda _=False, k=key: m.sites.set(host, k))
                group.addAction(a)
                menu.addAction(a)
            reset = QAction("Use the global setting", menu)
            reset.setEnabled(bool(rule))
            reset.triggered.connect(lambda: m.sites.remove(host))
            menu.addAction(reset)
        menu.addSeparator()
        sub = menu.addMenu("Global mode")
        g = QActionGroup(sub)
        for k in MODES:
            a = QAction(MODE_LABELS[k], sub, checkable=True)
            a.setChecked(m.mode == k)
            a.triggered.connect(lambda _=False, k=k: m.set_mode(k))
            g.addAction(a)
            sub.addAction(a)
        menu.addAction("Location Privacy settings\u2026", open_settings)
        menu.exec(anchor.mapToGlobal(anchor.rect().bottomLeft()))
