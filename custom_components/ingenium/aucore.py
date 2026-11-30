"""Support for Ingenium climate units of type COD_UNIT_AUCORE (ctype 49).

Not supported by ingeniumpy (0.8.15 / 0.9.8). Register map derived on 2026-11-30 by
observing the bus while operating the official app. Validated on ONE installation only.
Each unit serves up to N zones; zone `n` uses registers n*4 + {0..3}:
  +0 power     3 = on, 2 = off
  +1 mode      2 = heat, 1 = cool
  +2 setpoint  degC * 2
  +3 temp      raw, 0.4 degC per step, inverse (118 = 22.0 degC)
Writes use command 4 (write register), the same as the app.
"""
from __future__ import annotations

import logging
from typing import Callable

import aiohttp
from ingeniumpy import IngeniumAPI
from ingeniumpy.objects import Package

_LOGGER = logging.getLogger(__name__)

AUCORE_CTYPE = 49
POWER_ON, POWER_OFF = 3, 2
MODE_HEAT, MODE_COOL = 2, 1
MIN_SETPOINT, MAX_SETPOINT = 17.0, 26.0  # conservative safety bounds


def raw_to_temp(raw: int) -> float:
    return round(22.0 + (118 - raw) * 0.4, 1)


class AucoreZone:
    """One climate zone of an AUCORE unit, plugged into the ingeniumpy object list."""

    def __init__(self, api: IngeniumAPI, address: int, output: int, label: str):
        self.api = api
        self.address = address
        self.output = output
        self.label = label
        self.available = True
        self.power: int | None = None
        self.mode: int | None = None
        self.set_point: float | None = None
        self.temp: float | None = None
        self.components = [self]  # ingeniumpy calls update_notify() on each component
        self._listeners: list[Callable[[], None]] = []

    @property
    def unique_id(self) -> str:
        return f"aucore_{self.address}_{self.output}"

    def add_update_notify(self, cb: Callable[[], None]) -> Callable[[], None]:
        self._listeners.append(cb)
        return lambda: self._listeners.remove(cb)

    def update_notify(self) -> None:
        for cb in self._listeners:
            cb()

    async def update_state(self, p: Package) -> bool:
        # Only trust reports from the unit itself (polls from the gateway carry data2 = 0).
        if p.source != self.address or p.target != self.address:
            return False
        if p.data1 // 4 != self.output:
            return False
        reg = p.data1 % 4
        if reg == 0:
            new, attr = p.data2, "power"
        elif reg == 1:
            new, attr = p.data2, "mode"
        elif reg == 2:
            new, attr = p.data2 / 2, "set_point"
        else:
            new, attr = raw_to_temp(p.data2), "temp"
        changed = getattr(self, attr) != new
        setattr(self, attr, new)
        return changed

    async def _write(self, reg: int, value: int) -> None:
        await self.api.send(Package(0xFFFF, self.address, 4, self.output * 4 + reg, value))

    async def set_temp(self, temp: float) -> None:
        temp = min(max(float(temp), MIN_SETPOINT), MAX_SETPOINT)
        await self._write(2, int(round(temp * 2)))
        self.set_point = round(temp * 2) / 2

    async def set_power(self, on: bool) -> None:
        value = POWER_ON if on else POWER_OFF
        await self._write(0, value)
        self.power = value

    async def set_mode(self, mode: int) -> None:
        assert mode in (MODE_HEAT, MODE_COOL)
        await self._write(1, mode)
        self.mode = mode


async def discover_zones(api: IngeniumAPI, host: str, session: aiohttp.ClientSession) -> list[AucoreZone]:
    """Read /Instal.dat (the same file the app loads) and register AUCORE zones with the API."""
    async with session.get(f"http://{host}:8000/Instal.dat", timeout=aiohttp.ClientTimeout(total=15)) as rsp:
        rsp.raise_for_status()
        lines = (await rsp.text(encoding="latin-1")).splitlines()

    zones = []
    for i in range(0, len(lines) - 7, 8):
        rec = [x.strip() for x in lines[i : i + 8]]
        try:
            ctype, address, output = int(rec[6]), int(rec[4]), int(rec[5])
        except ValueError:
            continue
        if ctype == AUCORE_CTYPE:
            zones.append(AucoreZone(api, address, output, rec[1]))

    api._objects.extend(zones)  # so ingeniumpy routes bus packages to update_state()
    _LOGGER.info("Ingenium AUCORE: %d climate zones found", len(zones))
    return zones
