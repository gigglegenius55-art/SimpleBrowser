"""Dialogs for themes: the custom theme maker and the 'how to add a theme' help."""
import json
import os

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QApplication, QCheckBox, QColorDialog, QComboBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QSlider, QTextBrowser, QVBoxLayout,
)

import themes

EDIT_COLORS = (("window", "Window background"), ("surface", "Panels and menus"), ("input", "Text boxes"),
               ("text", "Text"), ("muted", "Quiet text"), ("accent", "Accent (buttons, highlights)"),
               ("border", "Borders"), ("toolbar", "Toolbar and tabs bar"))

HELP = """<h2>Add your own theme</h2>
<p>A theme is just files - nothing to program. Put one of these into a themes folder and it shows up in the
<b>Themes</b> menu by itself:</p>
<ul>
<li><b>A single file</b> <code>my-theme.json</code> - colours only.</li>
<li><b>A folder</b> <code>my-theme/</code> holding <code>theme.json</code> plus your pictures:
<code>wallpaper.jpg</code> (start screen), <code>logo.svg</code>, <code>icons/back.svg</code>,
<code>icons/forward.svg</code>, <code>reload</code>, <code>home</code>, <code>star</code>, <code>star_on</code>,
<code>downloads</code>, <code>new_tab</code> (svg or png), and optionally <code>style.qss</code> with your own
interface styling.</li>
<li><b>A .zip</b> of that folder (or renamed <code>.sbtheme</code>) - handy for sharing a theme with a friend.</li>
</ul>
<p>The <code>_template</code> folder in the themes folder is a ready-made example with every setting explained -
copy it, rename it, change what you like. Use <b>Themes - Reload themes</b> after editing files inside a theme.</p>
<p>Your own wallpapers: put any picture (jpg or png) in the folder and name it in <code>theme.json</code>.
Themes can only hold colours, pictures and a style sheet - they cannot run programs.</p>
<p>Or skip all of that: <b>Themes - Create your own theme...</b> lets you pick colours, a wallpaper and icons with buttons.</p>"""


class HelpDialog(QDialog):
    def __init__(self, manager, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Themes - how to add your own")
        self.resize(560, 520)
        lay = QVBoxLayout(self)
        view = QTextBrowser()
        view.setHtml(HELP)
        lay.addWidget(view)
        if manager.problems:
            lay.addWidget(QLabel("Problems found in your themes:"))
            box = QTextBrowser()
            box.setMaximumHeight(110)
            box.setPlainText("\n".join(manager.problems))
            lay.addWidget(box)
        row = QHBoxLayout()
        b_open, b_reload, b_close = QPushButton("Open themes folder"), QPushButton("Reload themes"), QPushButton("Close")
        b_open.clicked.connect(manager.open_folder)
        b_reload.clicked.connect(lambda: (manager.reload(), manager.apply(QApplication.instance())))
        b_close.clicked.connect(self.accept)
        for b in (b_open, b_reload):
            row.addWidget(b)
        row.addStretch(1)
        row.addWidget(b_close)
        lay.addLayout(row)


def _contrast(hex_color):
    c = QColor(hex_color)
    lum = (0.299 * c.red() + 0.587 * c.green() + 0.114 * c.blue()) / 255
    return "#111111" if lum > 0.62 else "#ffffff"


class ThemeEditor(QDialog):
    def __init__(self, manager, parent=None):
        super().__init__(parent)
        self.m = manager
        self.setWindowTitle("Create your own theme")
        self.setMinimumWidth(480)
        self.wall, self.icons = "", ""
        self.colors = dict(manager.current().colors)
        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.name = QLineEdit("My theme")
        self.base = QComboBox()
        for t in manager.ordered():
            self.base.addItem(t.name, t.id)
        self.base.setCurrentIndex(max(0, self.base.findData(manager.current_id)))
        self.base.currentIndexChanged.connect(self._copy_base)
        self.mode = QComboBox()
        self.mode.addItems(["Dark", "Light"])
        self.mode.setCurrentIndex(0 if manager.current().mode == "dark" else 1)
        form.addRow("Name:", self.name)
        form.addRow("Start from:", self.base)
        form.addRow("Style:", self.mode)
        self.buttons = {}
        for key, label in EDIT_COLORS:
            b = QPushButton()
            b.setFixedWidth(120)
            b.clicked.connect(lambda _=False, k=key: self.pick(k))
            self.buttons[key] = b
            form.addRow(label + ":", b)
        self.title = QLineEdit(manager.current().start.get("title", ""))
        form.addRow("Start screen title:", self.title)
        wrow = QHBoxLayout()
        self.b_wall = QPushButton("Choose picture…")
        self.b_wall.clicked.connect(self.pick_wall)
        self.dim = QSlider(Qt.Orientation.Horizontal)
        self.dim.setRange(0, 90)
        self.dim.setValue(int(manager.current().wallpaper_dim * 100))
        wrow.addWidget(self.b_wall)
        wrow.addWidget(QLabel("Darken:"))
        wrow.addWidget(self.dim)
        form.addRow("Start screen wallpaper:", wrow)
        irow = QHBoxLayout()
        self.b_icons = QPushButton("Choose icon folder…")
        self.b_icons.setToolTip("A folder with files named back.svg, forward.svg, reload.svg, home.svg, star.svg, "
                                "star_on.svg, downloads.svg, new_tab.svg (png works too). Missing ones are skipped.")
        self.b_icons.clicked.connect(self.pick_icons)
        irow.addWidget(self.b_icons)
        form.addRow("Toolbar icons:", irow)
        self.dark_web = QCheckBox("Darken web pages with this theme")
        form.addRow("", self.dark_web)
        lay.addLayout(form)
        self.note = QLabel("Colours preview live. The wallpaper and icons appear after you save.")
        self.note.setStyleSheet("color:gray;")
        lay.addWidget(self.note)
        row = QHBoxLayout()
        b_save, b_cancel = QPushButton("Save and use"), QPushButton("Cancel")
        b_save.clicked.connect(self.save)
        b_cancel.clicked.connect(self.reject)
        row.addStretch(1)
        row.addWidget(b_save)
        row.addWidget(b_cancel)
        lay.addLayout(row)
        self.mode.currentIndexChanged.connect(self._mode_changed)
        self._paint_buttons()

    def _paint_buttons(self):
        for k, b in self.buttons.items():
            b.setText(self.colors[k])
            b.setStyleSheet(f"background:{self.colors[k]};color:{_contrast(self.colors[k])};border:1px solid #888;")

    def _copy_base(self):
        t = self.m.themes.get(self.base.currentData())
        if t:
            self.colors = dict(t.colors)
            self.mode.blockSignals(True)
            self.mode.setCurrentIndex(0 if t.mode == "dark" else 1)
            self.mode.blockSignals(False)
            self._paint_buttons()
            self.preview()

    def _mode_changed(self):
        self.colors = dict(themes.BASE["dark" if self.mode.currentIndex() == 0 else "light"])
        self._paint_buttons()
        self.preview()

    def pick(self, key):
        c = QColorDialog.getColor(QColor(self.colors[key]), self, "Choose a colour")
        if c.isValid():
            self.colors[key] = c.name()
            self._paint_buttons()
            self.preview()

    def pick_wall(self):
        path, _ = QFileDialog.getOpenFileName(self, "Choose a wallpaper", "", "Pictures (*.jpg *.jpeg *.png *.webp *.bmp)")
        if path:
            self.wall = path
            self.b_wall.setText(os.path.basename(path)[:26])

    def pick_icons(self):
        d = QFileDialog.getExistingDirectory(self, "Choose the folder with your icons")
        if d:
            self.icons = d
            self.b_icons.setText(os.path.basename(d)[:26])

    def spec(self):
        c = dict(self.colors)
        c["accent_text"] = _contrast(c["accent"])
        c["link"] = c["accent"]
        c["tab_active"] = c["surface"]
        c["tab_inactive"] = themes._mix(c["toolbar"], c["window"], 0.5)
        c["selection"] = themes._mix(c["surface"], c["accent"], 0.55)
        return {"name": self.name.text().strip() or "My theme", "mode": "dark" if self.mode.currentIndex() == 0 else "light",
                "colors": c, "dark_web": "on" if self.dark_web.isChecked() else "off", "wallpaper_dim": self.dim.value() / 100,
                "start_page": {"title": self.title.text().strip(), "subtitle": "", "show_clock": True}}

    def preview(self):
        t, _ = themes.parse_theme(self.spec(), "", "editor")
        if t:
            self.m.preview(t)

    def save(self):
        tid = self.m.save_theme(self.spec(), self.wall, self.icons)
        self.m.end_preview()
        self.m.select(tid)
        self.accept()

    def reject(self):
        self.m.end_preview()
        super().reject()

    def done(self, r):
        if getattr(self.m, "_before_preview", None):
            self.m.end_preview()
        super().done(r)
