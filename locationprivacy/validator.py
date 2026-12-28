"""Input checking for coordinates, accuracy, speed and update interval."""
import math


class ValidationError(ValueError):
    """Raised when a value the person typed (or a file contained) is not usable."""


ACCURACY_CHOICES = [5, 10, 25, 50, 100, 250, 500, 1000, 5000]
MAX_ACCURACY_M = 100_000.0
MAX_SPEED_MPS = 400.0           # about 1440 km/h
MIN_SPEED_MPS = 0.1


def _number(value, label):
    if isinstance(value, bool) or value is None:
        raise ValidationError(f"{label} must be a number.")
    try:
        x = float(str(value).strip()) if isinstance(value, str) else float(value)
    except (TypeError, ValueError):
        raise ValidationError(f"{label} must be a number.") from None
    if math.isnan(x) or math.isinf(x):
        raise ValidationError(f"{label} must be a finite number.")
    return x


class CoordinateValidator:
    @staticmethod
    def latitude(value):
        x = _number(value, "Latitude")
        if not -90.0 <= x <= 90.0:
            raise ValidationError("Latitude must be between -90 and 90.")
        return x

    @staticmethod
    def longitude(value):
        x = _number(value, "Longitude")
        if not -180.0 <= x <= 180.0:
            raise ValidationError("Longitude must be between -180 and 180.")
        return x

    @staticmethod
    def accuracy(value):
        x = _number(value, "Accuracy")
        if not 0.0 < x <= MAX_ACCURACY_M:
            raise ValidationError(f"Accuracy must be more than 0 and at most {MAX_ACCURACY_M:g} metres.")
        return x

    @classmethod
    def coords(cls, lat, lon, acc=50):
        return cls.latitude(lat), cls.longitude(lon), cls.accuracy(acc)

    @staticmethod
    def speed(value):
        x = _number(value, "Speed")
        if not MIN_SPEED_MPS <= x <= MAX_SPEED_MPS:
            raise ValidationError(f"Speed must be between {MIN_SPEED_MPS:g} and {MAX_SPEED_MPS:g} metres per second.")
        return x

    @staticmethod
    def interval(value):
        x = _number(value, "Update interval")
        if not 0.1 <= x <= 3600.0:
            raise ValidationError("Update interval must be between 0.1 and 3600 seconds.")
        return x

    @staticmethod
    def time_scale(value):
        x = _number(value, "Time scale")
        if not 1.0 <= x <= 100_000.0:
            raise ValidationError("Time scale must be between 1 and 100000.")
        return x

    @staticmethod
    def fraction(value, label="Value"):
        x = _number(value, label)
        if not 0.0 <= x <= 1.0:
            raise ValidationError(f"{label} must be between 0 and 1.")
        return x
