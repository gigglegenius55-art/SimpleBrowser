"""Straight-line (great-circle) movement between points, with pause / resume / loop / time scale."""
import math

EARTH_R = 6_371_000.0

SPEED_PRESETS = {
    "Walking (5 km/h)": 1.39,
    "Running (10 km/h)": 2.78,
    "Cycling (20 km/h)": 5.56,
    "Driving - city (50 km/h)": 13.9,
    "Driving - highway (100 km/h)": 27.8,
    "Train (150 km/h)": 41.7,
    "Plane (800 km/h)": 222.0,
}


def haversine(a, b):
    """Distance in metres between (lat, lon) pairs."""
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * EARTH_R * math.asin(min(1.0, math.sqrt(h)))


def bearing(a, b):
    """Initial compass bearing in degrees (0-360) from a to b."""
    la1, la2 = math.radians(a[0]), math.radians(b[0])
    dlo = math.radians(b[1] - a[1])
    y = math.sin(dlo) * math.cos(la2)
    x = math.cos(la1) * math.sin(la2) - math.sin(la1) * math.cos(la2) * math.cos(dlo)
    return (math.degrees(math.atan2(y, x)) + 360.0) % 360.0


def interpolate(a, b, f):
    """Point a fraction f (0-1) of the way along the great circle from a to b."""
    if f <= 0:
        return a
    if f >= 1:
        return b
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    d = haversine(a, b) / EARTH_R
    if d < 1e-12:
        return a
    s = math.sin(d)
    k1, k2 = math.sin((1 - f) * d) / s, math.sin(f * d) / s
    x = k1 * math.cos(la1) * math.cos(lo1) + k2 * math.cos(la2) * math.cos(lo2)
    y = k1 * math.cos(la1) * math.sin(lo1) + k2 * math.cos(la2) * math.sin(lo2)
    z = k1 * math.sin(la1) + k2 * math.sin(la2)
    return (math.degrees(math.atan2(z, math.hypot(x, y))), math.degrees(math.atan2(y, x)))


class MovementEngine:
    IDLE, RUNNING, PAUSED, FINISHED = "idle", "running", "paused", "finished"

    def __init__(self, points, speed_mps, time_scale=1.0, loop=False):
        pts = [(float(p[0]), float(p[1])) for p in points]
        if len(pts) < 2:
            raise ValueError("Movement needs at least two points.")
        if not speed_mps or speed_mps <= 0:
            raise ValueError("Speed must be positive.")
        self.points = pts
        self.speed_mps = float(speed_mps)
        self.time_scale = float(time_scale)
        self.loop = bool(loop)
        self.path = pts + ([pts[0]] if loop else [])            # a circuit returns to its start
        self.legs = [haversine(a, b) for a, b in zip(self.path, self.path[1:])]
        self.total = sum(self.legs)
        self.travelled = 0.0
        self.state = self.IDLE

    # ---- control
    def start(self):
        if self.state == self.FINISHED:
            self.travelled = 0.0
        if self.state in (self.IDLE, self.PAUSED, self.FINISHED):
            self.state = self.RUNNING

    def pause(self):
        if self.state == self.RUNNING:
            self.state = self.PAUSED

    def stop(self):
        self.state = self.IDLE
        self.travelled = 0.0

    def tick(self, dt):
        if self.state != self.RUNNING or dt <= 0 or self.total <= 0:
            return
        self.travelled += self.effective_speed * dt
        if not self.loop and self.travelled >= self.total:
            self.travelled = self.total
            self.state = self.FINISHED

    # ---- readings
    @property
    def effective_speed(self):
        return self.speed_mps * self.time_scale

    @property
    def laps(self):
        return int(self.travelled // self.total) if self.loop and self.total else 0

    def _along(self):
        return self.travelled % self.total if self.loop and self.total else min(self.travelled, self.total)

    def _locate(self):
        d = self._along()
        for i, leg in enumerate(self.legs):
            if d <= leg or i == len(self.legs) - 1:
                f = d / leg if leg > 0 else 1.0
                return i, min(f, 1.0)
        return 0, 0.0

    @property
    def position(self):
        if self.state == self.IDLE or self._along() <= 0:
            return self.path[0]
        if not self.loop and self.travelled >= self.total:
            return self.path[-1]
        i, f = self._locate()
        return interpolate(self.path[i], self.path[i + 1], f)

    @property
    def heading(self):
        i, _ = self._locate()
        return bearing(self.path[i], self.path[i + 1])

    @property
    def progress(self):
        if not self.total:
            return 0.0
        return self._along() / self.total if self.loop else min(1.0, self.travelled / self.total)

    @property
    def eta_seconds(self):
        speed = self.effective_speed
        if self.loop:
            left = self.total - self._along()
        else:
            left = max(0.0, self.total - self.travelled)
        return left / speed if speed > 0 else 0.0
