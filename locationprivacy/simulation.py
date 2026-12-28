"""The simulated position: a fixed point (optionally with a little random drift) or a moving one."""
import math
import random
import time
from dataclasses import dataclass
from typing import Optional

from .validator import CoordinateValidator


@dataclass
class Fix:
    latitude: float
    longitude: float
    accuracy: float
    heading: Optional[float] = None
    speed: Optional[float] = None
    timestamp: int = 0                      # milliseconds, like the web API

    def to_dict(self):
        return {"latitude": self.latitude, "longitude": self.longitude, "accuracy": self.accuracy,
                "heading": self.heading, "speed": self.speed, "timestamp": self.timestamp}


class SimulationEngine:
    def __init__(self, clock=time.time):
        self.clock = clock
        self.lat, self.lon, self.accuracy = 0.0, 0.0, 50.0
        self.jitter = 0.0                    # fraction of the accuracy radius a point may drift
        self.movement = None
        self._rng = random.Random()

    def set_static(self, lat, lon, accuracy=50):
        lat, lon, accuracy = CoordinateValidator.coords(lat, lon, accuracy)
        self.lat, self.lon, self.accuracy = lat, lon, accuracy

    def set_jitter(self, fraction):
        self.jitter = CoordinateValidator.fraction(fraction, "Jitter")

    def attach_movement(self, mv):
        self.movement = mv
        self.lat, self.lon = mv.position

    def detach_movement(self):
        self.movement = None

    def tick(self, dt):
        """Advance any movement; returns the new fix, or None when nothing is moving."""
        mv = self.movement
        if mv is None or mv.state != mv.RUNNING:
            return None
        mv.tick(dt)
        self.lat, self.lon = mv.position
        return self.current_fix()

    def current_fix(self):
        lat, lon = self.lat, self.lon
        if self.jitter > 0:
            r = self.jitter * self.accuracy * math.sqrt(self._rng.random())     # uniform inside the circle
            th = self._rng.random() * 2 * math.pi
            lat += r * math.cos(th) / 111_320.0
            lon += r * math.sin(th) / (111_320.0 * max(0.01, math.cos(math.radians(self.lat))))
            lat = max(-90.0, min(90.0, lat))
            lon = max(-180.0, min(180.0, lon))
        heading = speed = None
        mv = self.movement
        if mv is not None and mv.state == mv.RUNNING:
            heading, speed = mv.heading, mv.effective_speed
        return Fix(lat, lon, self.accuracy, heading, speed, int(self.clock() * 1000))
