"""PID temperature regulator for ZOTA Lux.

Pure-Python controller (no HA dependencies) so it can be unit-tested and
simulated offline. The output is a heating power demand in *stages* (0..3 for
a ZOTA Lux), optionally smoothed by a minimum hold time between stage changes.

Algorithm: positional PID with clamped integral (anti-windup) and derivative
on measurement.

    u(t) = Kp*e(t) + Ki*∫e dt + Kd*de/dt

where e(t) = setpoint - measurement.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field


@dataclass(slots=True)
class PidParams:
    """Tuning parameters of the regulator."""

    kp: float = 1.0  # ступени на °C ошибки (пропорциональная составляющая)
    ki: float = 0.0008  # ступени на °C·с интегральной составляющей (за секунду)
    kd: float = 30.0  # ступени на °C/с производной составляющей
    setpoint: float = 22.0  # заданная температура, °C
    output_min: float = 0.0  # минимум выхода (ступени)
    output_max: float = 3.0  # максимум выхода (ступени)
    min_hold: float = 120.0  # мин. время между сменами ступени, с
    deadband: float = 0.1  # зона нечувствительности, °C


@dataclass(slots=True)
class PidState:
    """Runtime state of the regulator."""

    integral: float = 0.0
    last_measurement: float | None = None
    last_time: float | None = None
    output: float = 0.0  # требуемая мощность в ступенях (float)
    last_applied: float = 0.0  # последняя применённая ступень (целая)
    last_change: float | None = None  # время последней смены ступени


class PidController:
    """Positional PID with anti-windup and stage-change hold."""

    def __init__(self, params: PidParams | None = None) -> None:
        self.params = params or PidParams()
        self.state = PidState()

    def reset(self) -> None:
        self.state = PidState()

    def compute(self, measurement: float, now: float | None = None) -> float:
        """Return the demanded power in stages (float, clamped to min..max)."""
        p = self.params
        now = time.monotonic() if now is None else now
        s = self.state

        error = p.setpoint - measurement
        if abs(error) < p.deadband:
            error = 0.0

        dt = 0.0 if s.last_time is None else max(0.0, now - s.last_time)

        # интегральная составляющая с ограничением (anti-windup)
        if dt > 0:
            candidate = s.integral + error * dt
            lo = p.output_min / p.ki if p.ki > 0 else p.output_min
            hi = p.output_max / p.ki if p.ki > 0 else p.output_max
            s.integral = max(lo, min(hi, candidate))

        # производная по измерению (не по ошибке — без скачка при смене уставки)
        derivative = 0.0
        if dt > 0 and s.last_measurement is not None:
            derivative = -(measurement - s.last_measurement) / dt

        u = p.kp * error + p.ki * s.integral + p.kd * derivative
        u = max(p.output_min, min(p.output_max, u))

        s.last_measurement = measurement
        s.last_time = now
        s.output = u
        return u

    def stage(self, measurement: float, now: float | None = None) -> int:
        """Return the power stage to apply (integer, respects min-hold time)."""
        p = self.params
        s = self.state
        now = time.monotonic() if now is None else now

        demand = self.compute(measurement, now)
        wanted = int(round(demand))

        if wanted == int(s.last_applied):
            return int(s.last_applied)
        if s.last_change is not None and (now - s.last_change) < p.min_hold:
            return int(s.last_applied)

        s.last_applied = float(wanted)
        s.last_change = now
        return wanted


@dataclass(slots=True)
class ThermalModel:
    """Простейшая модель помещения для симуляции/тестов.

    T' = (T_outdoor - T)/R + P*gain - losses, дискретная реализация.
    """

    temp: float = 18.0
    outdoor: float = -10.0
    r: float = 0.0012  # °C/(с·кВт) — скорость нагрева от мощности
    loss: float = 0.00012  # °C/с на градус разницы с улицей
    stage_kw: float = 3.0  # кВт на ступень

    def step(self, stages: float, dt: float) -> float:
        heat = stages * self.stage_kw * self.r
        cool = (self.temp - self.outdoor) * self.loss
        self.temp += (heat - cool) * dt
        return self.temp


# Диапазон уставки теплоносителя, которым ПИД управляет котлом.
# Котёл сам держит эту уставку и набирает/сбрасывает ступени.
WATER_SP_MIN = 30
WATER_SP_MAX = 75


def demand_to_water_sp(demand: float, output_max: float = 3.0) -> int:
    """Спрос ПИД (в условных ступенях 0..output_max) -> уставка теплоносителя.

    Именно уставкой воды ПИД управляет котлом ZOTA Lux: у котла нет команды
    принудительного нагрева, но уставку воды он держит неукоснительно.
    """
    frac = max(0.0, min(1.0, demand / output_max))
    return round(WATER_SP_MIN + frac * (WATER_SP_MAX - WATER_SP_MIN))
