"""Ingenium intrusion scene (ActivaIntrusion / DesactivaIntrusion) as a switch.

Not supported by ingeniumpy. Derived on 2026-12-05 by observing the bus while running the
scenes from the official app. Validated on ONE installation only:
  arm     gateway writes address 253, register 100 = 2; ~20 s later (exit delay) the security
          unit (19) writes register 1 = 1 to each detector zone (9, 10, 11)
  disarm  address 253, register 100 = 3; the security unit writes register 1 = 0 at once
The app also writes register 35 = 0 to the climate units before each scene; its meaning is
unknown, so it is not replicated. Until a package is seen, the last state known to HA is restored.
"""
from __future__ import annotations

from typing import Callable

import asyncio

import aiohttp

from ingeniumpy import IngeniumAPI
from ingeniumpy.objects import Package

SCENE_ADDRESS, SCENE_REGISTER = 253, 100
ARM, DISARM = 2, 3
SECURITY_UNIT, ZONES, ZONE_REGISTER = 19, (9, 10, 11), 1
ARM_CONFIRM_TIMEOUT = 45  # s; exit delay observed ~20 s


class IntrusionScene:
    """Plugged into the ingeniumpy object list so it sees every bus package."""

    def __init__(self, api: IngeniumAPI):
        self.api = api
        self.address = SCENE_ADDRESS
        self.available = True
        self.armed: bool | None = None  # zones report armed (after the exit delay)
        self.arming = False  # scene requested, exit delay running
        self.components = [self]
        self._listeners: list[Callable[[], None]] = []
        self._arm_timer: asyncio.TimerHandle | None = None

    def add_update_notify(self, cb: Callable[[], None]) -> Callable[[], None]:
        self._listeners.append(cb)
        return lambda: self._listeners.remove(cb)

    def update_notify(self) -> None:
        for cb in self._listeners:
            cb()

    async def update_state(self, p: Package) -> bool:
        if p.command != 4:
            return False
        if p.target == SCENE_ADDRESS and p.data1 == SCENE_REGISTER and p.data2 in (ARM, DISARM):
            old = (self.armed, self.arming)
            self._set_arming(p.data2 == ARM)
            if p.data2 == DISARM:
                self.armed = False
            return old != (self.armed, self.arming)
        if p.source == SECURITY_UNIT and p.target in ZONES and p.data1 == ZONE_REGISTER:
            old = (self.armed, self.arming)
            self._set_arming(False)
            self.armed = p.data2 == 1
            return old != (self.armed, self.arming)
        return False

    def _set_arming(self, arming: bool) -> None:
        """While arming, wait for the zones; if they never confirm, fall back to unknown."""
        self.arming = arming
        if self._arm_timer is not None:
            self._arm_timer.cancel()
            self._arm_timer = None
        if arming:
            self._arm_timer = asyncio.get_running_loop().call_later(ARM_CONFIRM_TIMEOUT, self._arm_unconfirmed)

    def _arm_unconfirmed(self) -> None:
        self._arm_timer = None
        if self.arming:
            # Already armed: the unit may not rewrite the zones, keep it. Otherwise unknown.
            self.arming = False
            if self.armed is not True:
                self.armed = None
            self.update_notify()

    def cancel_timer(self) -> None:
        if self._arm_timer is not None:
            self._arm_timer.cancel()
            self._arm_timer = None

    async def set_armed(self, arm: bool) -> None:
        ws = getattr(self.api.connection, "_ws_resp", None)
        if ws is None or ws.closed:  # ingeniumpy drops packages silently when disconnected
            raise ConnectionError("Ingenium gateway not connected")
        await self.api.send(Package(0xFFFF, SCENE_ADDRESS, 4, SCENE_REGISTER, ARM if arm else DISARM))
        # Our own writes are not echoed back to this connection: reflect them at once.
        self._set_arming(arm)
        if not arm:
            self.armed = False
        self.update_notify()


async def register(api: IngeniumAPI, host: str, session: aiohttp.ClientSession) -> IntrusionScene | None:
    """Only installations whose gateway defines the ActivaIntrusion scene get the switch."""
    async with session.get(f"http://{host}:8000/Escenas.h", timeout=aiohttp.ClientTimeout(total=15)) as rsp:
        rsp.raise_for_status()
        if b"ActivaIntrusion" not in await rsp.read():
            return None
    scene = IntrusionScene(api)
    api._objects.append(scene)
    return scene
