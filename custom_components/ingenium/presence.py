"""Ingenium presence detectors (scenes "ON" / "OFF") and motion binary sensors.

Not supported by ingeniumpy. Derived on 2026-12-05..2026-12-11 by observing the bus and
reading the gateway's /Escenas.h and /Alarmas.dat. Validated on ONE installation only:
  - Writing address 253, register 100 = N runs scene N (its index in Escenas.h).
  - Escenas.h: 1562-byte records; name at the start, actions from byte 26 in 6-byte entries
    (address lo, address hi, command, data1, data2, 0xFF). Address 255 / command 200 is a
    delay of data1 seconds.
  - Scene "ON" waits ~20 s and writes register 1 = 1 to the detectors; "OFF" writes 0.
  - While armed, a detector at address A reports motion on A -> A, command 4, register 2 = 1/0,
    and fires the gateway alarm notification via A -> 253, command 4, register 10 = alarm_idx
    (0-based line index in optional /Alarmas.dat, UTF-8 with latin-1 fallback).
  - Both scene "ON" and direct register 1 = 1 writes arm detectors and trigger native
    Ingenium notifications; while disarmed ("OFF"), detectors emit nothing.
The entities are created only when both scenes exist; detectors are read from scene "ON".
The app also writes register 35 = 0 to the climate units before scenes; its meaning is
unknown, so it is not replicated. Until a package is seen, the last switch state is restored.
"""
from __future__ import annotations

import asyncio
from typing import Callable

import aiohttp
from ingeniumpy import IngeniumAPI
from ingeniumpy.objects import Package

SCENE_ADDRESS, SCENE_REGISTER = 253, 100
GATEWAY = 0xFEFE  # 65278, polls and reports from the gateway itself
RECORD, ACTIONS_AT, ENTRY = 1562, 26, 6
DETECTOR_REGISTER = 1
MOTION_REGISTER = 2
ALARM_REGISTER = 10
ARM_CONFIRM_TIMEOUT = 45  # s; the "ON" scene delay is ~20 s


def parse_alarms(raw: bytes) -> dict[int, str]:
    """0-based line index -> alarm name from /Alarmas.dat (empty lines skipped)."""
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = raw.decode("latin-1")
    return {i: name for i, line in enumerate(text.splitlines()) if (name := line.strip())}


def parse_scenes(raw: bytes) -> dict[str, tuple[int, list[tuple[int, int, int, int]]]]:
    """Name -> (index, [(address, command, data1, data2), ...]). Repeated names map to None."""
    scenes: dict = {}
    for i in range(len(raw) // RECORD):
        rec = raw[i * RECORD : (i + 1) * RECORD]
        if rec[0] == 0xFF:
            continue
        name = rec[:ACTIONS_AT].split(b"\x00")[0].split(b"\xff")[0].decode("latin-1").strip()
        actions = []
        for j in range(ACTIONS_AT, RECORD - ENTRY + 1, ENTRY):
            e = rec[j : j + ENTRY]
            if e[:2] == b"\xff\xff":
                break
            actions.append((e[0] | e[1] << 8, e[2], e[3], e[4]))
        scenes[name] = None if name in scenes else (i, actions)
    return scenes


class PresenceDetectors:
    """Plugged into the ingeniumpy object list so it sees every bus package."""

    def __init__(
        self,
        api: IngeniumAPI,
        scene_on: int,
        scene_off: int,
        detectors: tuple[int, ...],
        alarm_names: dict[int, str] | None = None,
    ):
        self.api = api
        self.address = SCENE_ADDRESS
        self.available = True
        self.scene_on, self.scene_off, self.detectors = scene_on, scene_off, detectors
        self.armed: bool | None = None  # detectors report active (after the scene delay)
        self.arming = False  # "ON" requested, delay running
        self.motion: dict[int, bool] = {a: False for a in detectors}
        self.alarm_names: dict[int, str] = dict(alarm_names or {})
        self.detector_alarms: dict[int, int] = {}
        self.components = [self]
        self._listeners: list[Callable[[], None]] = []
        self._arm_timer: asyncio.TimerHandle | None = None

    def alarm_name(self, address: int) -> str | None:
        """Return the gateway /Alarmas.dat name resolved for `address`, if observed."""
        idx = self.detector_alarms.get(address)
        return self.alarm_names.get(idx) if idx is not None else None

    def _clear_motion(self, address: int | None = None) -> bool:
        changed = False
        targets = self.detectors if address is None else (address,)
        for addr in targets:
            if self.motion.get(addr):
                self.motion[addr] = False
                changed = True
        return changed

    def add_update_notify(self, cb: Callable[[], None]) -> Callable[[], None]:
        self._listeners.append(cb)
        return lambda: self._listeners.remove(cb)

    def update_notify(self) -> None:
        for cb in self._listeners:
            cb()

    async def update_state(self, p: Package) -> bool:
        if p.command != 4:
            return False
        changed = False
        if p.target == SCENE_ADDRESS and p.data1 == SCENE_REGISTER and p.data2 in (self.scene_on, self.scene_off):
            old = (self.armed, self.arming)
            self._set_arming(p.data2 == self.scene_on)
            if p.data2 == self.scene_off:
                self.armed = False
                changed |= self._clear_motion()
            changed |= old != (self.armed, self.arming)
        elif (p.target in self.detectors and p.data1 == DETECTOR_REGISTER
              and p.source not in (SCENE_ADDRESS, GATEWAY, p.target)):  # observed: scene engine 19 -> detector
            old = (self.armed, self.arming)
            self._set_arming(False)
            self.armed = p.data2 == 1
            if not self.armed:
                changed |= self._clear_motion(p.target)
            changed |= old != (self.armed, self.arming)
        elif p.source in self.detectors and p.target == p.source and p.data1 == MOTION_REGISTER and p.data2 in (0, 1):
            new_motion = p.data2 == 1
            if self.motion.get(p.source) != new_motion:
                self.motion[p.source] = new_motion
                changed = True
        elif p.source in self.detectors and p.target == SCENE_ADDRESS and p.data1 == ALARM_REGISTER:
            if self.detector_alarms.get(p.source) != p.data2:
                self.detector_alarms[p.source] = p.data2
                changed = True
        else:
            return False
        return changed

    def _set_arming(self, arming: bool) -> None:
        """While arming, wait for the detectors; if they never confirm, fall back to unknown."""
        self.arming = arming
        self.cancel_timer()
        if arming:
            self._arm_timer = asyncio.get_running_loop().call_later(ARM_CONFIRM_TIMEOUT, self._arm_unconfirmed)

    def _arm_unconfirmed(self) -> None:
        self._arm_timer = None
        if self.arming:
            # Already on: the scene may not rewrite the detectors, keep it. Otherwise unknown.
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
        await self.api.send(Package(0xFFFF, SCENE_ADDRESS, 4, SCENE_REGISTER, self.scene_on if arm else self.scene_off))
        # Our own writes are not echoed back to this connection: reflect them at once.
        self._set_arming(arm)
        if not arm:
            self.armed = False
            self._clear_motion()
        self.update_notify()


async def register(api: IngeniumAPI, host: str, session: aiohttp.ClientSession) -> PresenceDetectors | None:
    """Only installations whose gateway defines scenes "ON" and "OFF" that drive detectors get the switch."""
    async with session.get(f"http://{host}:8000/Escenas.h", timeout=aiohttp.ClientTimeout(total=15)) as rsp:
        rsp.raise_for_status()
        scenes = parse_scenes(await rsp.read())
    if not scenes.get("ON") or not scenes.get("OFF"):  # missing or ambiguous (repeated name)
        return None
    on_idx, on_actions = scenes["ON"]
    detectors = tuple(dict.fromkeys(a for a, cmd, d1, d2 in on_actions if cmd == 4 and d1 == DETECTOR_REGISTER and d2 == 1))
    if not detectors:
        return None
    alarm_names: dict[int, str] = {}
    try:
        async with session.get(f"http://{host}:8000/Alarmas.dat", timeout=aiohttp.ClientTimeout(total=10)) as rsp:
            if rsp.status == 200:
                alarm_names = parse_alarms(await rsp.read())
    except (aiohttp.ClientError, TimeoutError):
        pass
    obj = PresenceDetectors(api, on_idx, scenes["OFF"][0], detectors, alarm_names)
    api._objects.append(obj)
    return obj
