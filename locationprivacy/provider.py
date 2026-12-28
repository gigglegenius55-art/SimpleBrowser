"""Where a position comes from. There is deliberately NO provider that reads the device's real
position: 'real' mode simply hands the page's request back to the browser's own geolocation."""
from dataclasses import dataclass
from typing import Optional

from .simulation import Fix


@dataclass
class ProviderResult:
    status: str                              # "ok" | "denied" | "delegated"
    fix: Optional[Fix] = None
    message: str = ""


class SimulatedProvider:
    name = "simulated"

    def __init__(self, sim):
        self.sim = sim

    def request(self):
        return ProviderResult("ok", self.sim.current_fix())


class BlockedProvider:
    name = "block"

    def request(self):
        return ProviderResult("denied", None, "Location is blocked")


class RealProvider:
    """Marker only: the browser itself answers, so nothing is read or stored here."""
    name = "real"

    def request(self):
        return ProviderResult("delegated", None, "Handled by the browser")
