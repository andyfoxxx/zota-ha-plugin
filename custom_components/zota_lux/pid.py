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


# --- Самообучение: реле-метод (Åström–Hägglund / Зиглер–Никольс) ------------


@dataclass(slots=True)
class RelayConfig:
    """Параметры автоподбора."""

    hysteresis: float = 0.4  # полуколебание вокруг цели, °C
    relay_high: float = 2.4  # спрос в верхней фазе (условные ступени)
    relay_low: float = 0.4  # спрос в нижней фазе
    min_duration: float = 2 * 3600  # минимум данных для расчёта, с
    max_duration: float = 6 * 3600  # предел времени раскачки, с
    abort_delta: float = 2.0  # отклонение от цели -> аварийный стоп, °C
    min_amplitude: float = 0.05  # ниже — колебания не измерить, °C
    max_amplitude: float = 1.5  # выше — небезопасно, °C


@dataclass(slots=True)
class TuningResult:
    """Итог автоподбора."""

    kp: float
    ki: float
    kd: float
    period_s: float
    amplitude: float
    ku: float


# этапы автоподбора
PHASE_WARMUP = "нагрев к цели"  # доводим температуру к цели
PHASE_OSCILLATING = "раскачка"  # измеряем колебание


class RelayAutoTuner:
    """Раскачивает систему реле-воздействием и вычисляет ПИД-параметры.

    Два этапа:
      1) доводка — мягко подводит температуру к цели (без ограничения
         abort_delta, иначе старт «не с той» температуры убивал подбор);
      2) раскачка — реле-воздействие в полосе ±hysteresis, по вершинам
         колебания измеряются период Tu и амплитуда a, затем по
         Зиглеру–Никольсу:  Ku = 4*d/(pi*a),  Kp = 0.6*Ku,
         Ki = Kp/(0.5*Tu),  Kd = Kp*(0.125*Tu).
    """

    def __init__(self, target: float, config: RelayConfig | None = None) -> None:
        self.config = config or RelayConfig()
        self.target = target
        self.status = "running"
        self.phase = PHASE_WARMUP
        self.fail_reason: str | None = None
        self.started: float | None = None
        self._high_phase = False
        self.samples: list[tuple[float, float]] = []  # (time, temp)

    @property
    def running(self) -> bool:
        return self.status == "running"

    def relay_output(self, temp: float, now: float) -> float:
        """Спрос с гистерезисом; фиксирует точки колебания."""
        cfg = self.config
        if self.started is None:
            self.started = now
        self.samples.append((now, temp))
        dev = temp - self.target

        if self.phase == PHASE_WARMUP:
            # страховка: совсем улетели от цели — стоп
            if abs(dev) > cfg.abort_delta * 2:
                self._fail(f"температура слишком далеко от цели ({temp:.1f} °C)")
                return cfg.relay_low
            # цель достигнута — начинаем раскачку
            if abs(dev) <= cfg.hysteresis:
                self.phase = PHASE_OSCILLATING
            else:
                return cfg.relay_high if dev < 0 else cfg.relay_low

        # этап раскачки
        if abs(dev) > cfg.abort_delta:
            self._fail(f"уход от цели более {cfg.abort_delta} °C")
            return cfg.relay_low

        if temp < self.target - cfg.hysteresis:
            self._high_phase = True
        elif temp > self.target + cfg.hysteresis:
            self._high_phase = False

        if self.started is not None and now - self.started > cfg.max_duration:
            self._fail(f"таймаут {cfg.max_duration / 3600:.0f} ч без измеримого колебания")
        return cfg.relay_high if self._high_phase else cfg.relay_low

    def _fail(self, reason: str) -> None:
        self.status = "failed"
        self.fail_reason = reason

    def try_finish(self, now: float) -> TuningResult | None:
        """Попытка рассчитать параметры; None — данных ещё мало."""
        if self.status != "running" or self.started is None:
            return None
        if now - self.started < self.config.min_duration:
            return None
        if self.phase != PHASE_OSCILLATING:
            return None
        result = self._analyze()
        if result is not None:
            self.status = "done"
        return result

    def _analyze(self) -> TuningResult | None:
        """Период и амплитуда по вершинам колебаний (последние 2+ цикла)."""
        cfg = self.config
        temps = [t for _, t in self.samples]
        if len(temps) < 40:
            return None

        # вершины: локальные максимумы/минимумы
        peaks_hi: list[tuple[float, float]] = []
        peaks_lo: list[tuple[float, float]] = []
        for i in range(2, len(temps) - 2):
            t, v = self.samples[i]
            if temps[i - 2] < temps[i - 1] <= v > temps[i + 1] >= temps[i + 2]:
                peaks_hi.append((t, v))
            if temps[i - 2] > temps[i - 1] >= v < temps[i + 1] <= temps[i + 2]:
                peaks_lo.append((t, v))
        if len(peaks_hi) < 2 or len(peaks_lo) < 2:
            return None

        hi = peaks_hi[-2:]
        lo = peaks_lo[-2:]
        amplitude = (sum(v for _, v in hi) / len(hi) - sum(v for _, v in lo) / len(lo)) / 2
        if not (cfg.min_amplitude <= amplitude <= cfg.max_amplitude):
            return None

        # период — по интервалам между однотипными вершинами
        periods = [hi[1][0] - hi[0][0], lo[1][0] - lo[0][0]]
        period = sum(periods) / len(periods)
        if period < 300:  # подозрительно быстро — шум, не колебание
            return None

        d = (cfg.relay_high - cfg.relay_low) / 2
        ku = 4 * d / (3.14159265 * amplitude)
        kp = 0.6 * ku
        ti = 0.5 * period  # сек
        td = 0.125 * period
        return TuningResult(
            kp=round(kp, 2),
            ki=round(kp / ti, 6),
            kd=round(kp * td, 1),
            period_s=period,
            amplitude=round(amplitude, 3),
            ku=round(ku, 2),
        )
