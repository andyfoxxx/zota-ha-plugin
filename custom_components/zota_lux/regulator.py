"""Temperature regulation manager for ZOTA Lux.

Chooses what drives the heating:
- ``coolant``   — заданная t теплоносителя (классическое регулирование котла)
- ``room``      — заданная t помещения по датчику, подключённому к котлу
- ``weather``   — погодозависимое регулирование котла
- ``thermostat``— расписание термостата котла
- ``pid``       — ПИД-регулятор Home Assistant по любому датчику HA
"""

from __future__ import annotations

import logging
import time
from enum import StrEnum

try:  # в составе пакета интеграции
    from .api import ZotaClient, ZotaProtocolError
    from .pid import PidController, PidParams, demand_to_water_sp
except ImportError:  # standalone (локальные тесты)
    from api import ZotaClient, ZotaProtocolError  # type: ignore[no-redef]
    from pid import PidController, PidParams, demand_to_water_sp  # type: ignore[no-redef]

_LOGGER = logging.getLogger(__name__)

DEFAULT_WEATHER_COEFF = 25


class RegulationMode(StrEnum):
    COOLANT = "coolant"
    ROOM = "room"
    WEATHER = "weather"
    THERMOSTAT = "thermostat"
    PID = "pid"


MODE_LABELS = {
    RegulationMode.COOLANT: "По теплоносителю",
    RegulationMode.ROOM: "По датчику помещения (котёл)",
    RegulationMode.WEATHER: "Погодозависимое",
    RegulationMode.THERMOSTAT: "По термостату",
    RegulationMode.PID: "PID-регулятор (датчик HA)",
}


class RegulationManager:
    """Holds the current regulation mode and the PID instance."""

    def __init__(self, client: ZotaClient, mode: RegulationMode = RegulationMode.COOLANT) -> None:
        self.client = client
        self.mode = mode
        self.pid = PidController(PidParams())
        self.pid_sensor: str | None = None  # entity_id датчика в HA
        self.last_pid_stage: int | None = None
        self._last_power_on: bool | None = None
        self._last_power_change: float | None = None
        self._last_water_sp: int | None = None

    # --- режим ------------------------------------------------------------

    async def set_mode(
        self,
        mode: RegulationMode,
        *,
        weather_coeff: int = DEFAULT_WEATHER_COEFF,
        weather_air: int = 22,
        thermostat_mode: int = 0,
    ) -> None:
        """Switch the regulation mode and configure the boiler accordingly.

        ``weather_coeff``/``weather_air`` — текущие значения погодозависимого
        (чтобы выключение не затирало настройки пользователя).
        """
        _LOGGER.info("Переключение способа регулирования: %s -> %s", self.mode, mode)
        try:
            if mode == RegulationMode.WEATHER:
                await self.client.set_weather_cfg(
                    weather_coeff or DEFAULT_WEATHER_COEFF, weather_air
                )
                await self._set_thermostat_mode(0)
            else:
                await self.client.set_weather_cfg(0, weather_air)  # coeff=0 => выкл
                if mode != RegulationMode.THERMOSTAT:
                    await self._set_thermostat_mode(0)
        except ZotaProtocolError as err:
            _LOGGER.warning("Не удалось применить режим: %s", err)
        if mode != RegulationMode.PID:
            self.pid.reset()
            self.last_pid_stage = None
            self._last_power_on = None
            self._last_power_change = None
            self._last_water_sp = None
        self.mode = mode

    async def _set_thermostat_mode(self, mode: int) -> None:
        tm = await self.client.get_tmstate()
        if tm.mode == mode:
            return
        tm.mode = mode
        await self.client.set_thermostat(tm)

    # --- PID --------------------------------------------------------------

    def apply_pid_options(self, options: dict) -> None:
        """Load PID tuning from config entry options."""
        p = self.pid.params
        p.setpoint = float(options.get("pid_setpoint", p.setpoint))
        p.kp = float(options.get("pid_kp", p.kp))
        p.ki = float(options.get("pid_ki", p.ki))
        p.kd = float(options.get("pid_kd", p.kd))
        p.min_hold = float(options.get("pid_min_hold", p.min_hold))
        self.pid_sensor = options.get("pid_sensor") or None

    async def pid_step(self, measurement: float) -> int:
        """Один шаг ПИД: спрос -> управление котлом.

        У ZOTA Lux нет команды принудительного нагрева — котёл сам держит
        уставку теплоносителя. Поэтому ПИД управляет именно уставкой воды
        (30..75 °C пропорционально спросу), а мощность котла держит
        включённой/выключённой (с защитой от частых переключений).
        """
        demand = self.pid.compute(measurement)  # 0..3 условных ступени
        want_on = demand > 0.05
        now = time.monotonic()

        # включение/выключение котла — не чаще min_hold
        if self._last_power_on is None or want_on != self._last_power_on:
            if (
                self._last_power_change is None
                or now - self._last_power_change >= self.pid.params.min_hold
            ):
                await self.client.set_power(3 if want_on else 0)
                self._last_power_on = want_on
                self._last_power_change = now

        # уставка теплоносителя — пропорционально спросу
        if want_on:
            water_sp = demand_to_water_sp(demand, self.pid.params.output_max)
            if water_sp != self._last_water_sp:
                await self.client.set_coolant_setpoint(water_sp)
                self._last_water_sp = water_sp

        stage = int(round(demand))
        self.last_pid_stage = stage
        return stage
