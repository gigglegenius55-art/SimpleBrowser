"""Saved places ('Home', 'Work', 'Travel...'): create, edit, duplicate, activate, delete, persist."""
import uuid
from dataclasses import dataclass, field

from .jsonstore import load_json, save_json
from .validator import CoordinateValidator, ValidationError

SEEDS = (("JP", "Tokyo"), ("GB", "London"), ("US", "New York"))


@dataclass
class Profile:
    id: str
    name: str
    latitude: float
    longitude: float
    accuracy: float = 50.0
    country: str = ""
    region: str = ""
    city: str = ""
    movement: dict = field(default_factory=dict)

    def to_dict(self):
        return dict(self.__dict__)

    @staticmethod
    def from_dict(d):
        lat, lon, acc = CoordinateValidator.coords(d["latitude"], d["longitude"], d.get("accuracy", 50))
        return Profile(str(d["id"]), str(d["name"]), lat, lon, acc, str(d.get("country", "")),
                       str(d.get("region", "")), str(d.get("city", "")), dict(d.get("movement") or {}))


def _clean_name(name):
    name = str(name or "").strip()
    if not name:
        raise ValidationError("A profile needs a name.")
    return name[:60]


class LocationProfileManager:
    def __init__(self, path, db, on_change=None):
        self.path, self.db, self.on_change = path, db, on_change
        self.profiles, self.active_id = [], None
        data = load_json(path, None)
        if data is None:
            for code, city in SEEDS:                       # first run: a few examples
                c = db.get_city(code, city)
                if c:
                    self.profiles.append(Profile(uuid.uuid4().hex[:8], c.name, c.lat, c.lon, 50.0, code, c.region, c.name))
            self._save(notify=False)
        else:
            for d in data.get("profiles", []):
                try:
                    self.profiles.append(Profile.from_dict(d))
                except (KeyError, ValidationError, TypeError):
                    pass                                    # skip a damaged entry rather than fail to start
            self.active_id = data.get("active") if self.get(data.get("active")) else None

    def _save(self, notify=True):
        try:
            save_json(self.path, {"profiles": [p.to_dict() for p in self.profiles], "active": self.active_id})
        except OSError:
            pass
        if notify and self.on_change:
            self.on_change()

    def get(self, pid):
        return next((p for p in self.profiles if p.id == pid), None) if pid else None

    def create(self, name, latitude, longitude, accuracy=50, country="", region="", city="", movement=None):
        name = _clean_name(name)
        lat, lon, acc = CoordinateValidator.coords(latitude, longitude, accuracy)
        p = Profile(uuid.uuid4().hex[:8], name, lat, lon, acc, str(country or ""), str(region or ""),
                    str(city or ""), dict(movement or {}))
        self.profiles.append(p)
        self._save()
        return p

    def update(self, pid, **fields):
        p = self.get(pid)
        if p is None:
            raise KeyError(pid)
        new = Profile.from_dict(dict(p.to_dict(), **{k: v for k, v in fields.items() if k != "id"}))
        new.name = _clean_name(new.name)                    # everything is validated before anything changes
        for k, v in new.to_dict().items():
            setattr(p, k, v)
        self._save()
        return p

    def duplicate(self, pid):
        p = self.get(pid)
        if p is None:
            raise KeyError(pid)
        return self.create(f"{p.name} (copy)", p.latitude, p.longitude, p.accuracy, p.country, p.region, p.city,
                           dict(p.movement))

    def activate(self, pid):
        p = self.get(pid)
        if p is None:
            raise KeyError(pid)
        self.active_id = pid
        self._save()
        return p

    def delete(self, pid):
        p = self.get(pid)
        if p is None:
            return False
        self.profiles.remove(p)
        if self.active_id == pid:
            self.active_id = None
        self._save()
        return True
