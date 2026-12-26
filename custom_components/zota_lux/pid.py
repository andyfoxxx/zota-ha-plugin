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
    water_sp_min: float = 30.0  # мин. уставка воды при нулевом спросе, °C
    water_sp_max: float = 75.0  # макс. уставка воды при полном спросе, °C
    min_hold: float = 120.0  # мин. время между сменами ступени, с
    sp_write_interval: float = 600.0  # мин. пауза между записями уставки воды, с
    sp_write_min_interval: float = 300.0  # пауза для «больших» изменений уставки, с
    sp_write_min_delta: float = 2.0  # «большое» изменение уставки, °C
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
        deriv_term = 0.0
        if dt > 0 and s.last_measurement is not None:
            derivative = -(measurement - s.last_measurement) / dt
            # защита от квантования датчика: вклад производной ограничен
            # половиной диапазона выхода — иначе большой Kd превращает
            # шаг 0.1 °C в скачок на десятки «ступеней»
            deriv_term = p.kd * derivative
            limit = (p.output_max - p.output_min) * 0.5
            deriv_term = max(-limit, min(limit, deriv_term))

        u = p.kp * error + p.ki * s.integral + deriv_term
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


# Диапазон уставки теплоносителя, которым ПИД управляет котлом (по умолчанию).
# Настраивается сущностями «ПИД: мин./макс. уставка воды» — важно для систем
# с узлом подмеса: выше уставки термоклапана рост даёт прибавки в пол.
WATER_SP_MIN = 30
WATER_SP_MAX = 75


def demand_to_water_sp(
    demand: float,
    output_max: float = 3.0,
    sp_min: float = WATER_SP_MIN,
    sp_max: float = WATER_SP_MAX,
) -> int:
    """Спрос ПИД (в условных ступенях 0..output_max) -> уставка теплоносителя.

    Именно уставкой воды ПИД управляет котлом ZOTA Lux: у котла нет команды
    принудительного нагрева, но уставку воды он держит неукоснительно.
    """
    lo, hi = sorted((sp_min, sp_max))  # защита от вывернутого диапазона
    frac = max(0.0, min(1.0, demand / output_max))
    return round(lo + frac * (hi - lo))


# --- Самообучение: реле-метод (Åström–Hägglund / Зиглер–Никольс) ------------


@dataclass(slots=True)
class RelayConfig:
    """Параметры автоподбора.

    Нижняя фаза — котёл ВЫКЛЮЧЕН (спрос 0): в утеплённом доме «минимальное
    тепло» (уставка воды ~36 °C) не даёт остывания, и колебание не возникает.
    """

    hysteresis: float = 0.4  # полуколебание вокруг цели, °C
    relay_high: float = 2.4  # спрос в верхней фазе (условные ступени)
    relay_low: float = 0.0  # нижняя фаза: котёл выключен
    warmup_timeout: float = 6 * 3600  # лимит доводки (для явной цели), с
    min_duration: float = 1.0 * 3600  # минимум данных раскачки для расчёта, с
    max_duration: float = 24 * 3600  # предел раскачки (инерционные полы!), с
    abort_delta: float = 2.5  # отклонение от цели -> аварийный стоп, °C
    min_amplitude: float = 0.02  # ниже — колебания не измерить, °C
    max_amplitude: float = 2.5  # выше — небезопасно, °C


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

    def __init__(self, target: float | None, config: RelayConfig | None = None) -> None:
        self.config = config or RelayConfig()
        # цель подбора: если не задана — центрируемся по текущей температуре
        # (для тёплых полов с массивной стяжкой «доводка» до цели пользователя
        # может занимать часы и не нужна: динамика системы везде одинакова)
        self.target = target
        self.status = "running"
        self.phase = PHASE_WARMUP
        self.fail_reason: str | None = None
        self.analyze_note: str = ""  # диагностика прогресса
        self.started: float | None = None
        self.osc_started: float | None = None  # начало этапа раскачки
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
        if self.target is None:
            # автотюн вокруг текущей температуры: стартуем сразу с раскачки
            self.target = round(temp * 2) / 2
            self.phase = PHASE_OSCILLATING
            self.osc_started = now
        self.samples.append((now, temp))
        dev = temp - self.target

        if self.phase == PHASE_WARMUP:
            if abs(dev) > cfg.abort_delta * 2:
                self._fail(f"температура слишком далеко от цели ({temp:.1f} °C)")
                return cfg.relay_low
            if now - self.started > cfg.warmup_timeout:
                self._fail(
                    f"за {cfg.warmup_timeout / 3600:.0f} ч температура не "
                    f"приблизилась к цели (сейчас {temp:.1f} °C)"
                )
                return cfg.relay_low
            if abs(dev) <= cfg.hysteresis:
                self.phase = PHASE_OSCILLATING
                self.osc_started = now
            else:
                # жарче цели -> котёл ВЫКЛ (иначе утеплённый дом не остывает)
                return cfg.relay_low if dev > 0 else cfg.relay_high

        # этап раскачки
        if abs(dev) > cfg.abort_delta:
            self._fail(f"уход от цели более {cfg.abort_delta} °C ({temp:.1f} °C)")
            return cfg.relay_low

        if temp < self.target - cfg.hysteresis:
            self._high_phase = True
        elif temp > self.target + cfg.hysteresis:
            self._high_phase = False

        osc_started = self.osc_started
        osc_now = (now - osc_started) if osc_started is not None else 0.0
        if osc_now > cfg.max_duration:
            self._fail(
                f"за {cfg.max_duration / 3600:.0f} ч раскачки колебание не "
                f"измерено: {self.analyze_note or 'нет данных'}"
            )
        return cfg.relay_high if self._high_phase else cfg.relay_low

    def _fail(self, reason: str) -> None:
        self.status = "failed"
        self.fail_reason = reason

    def try_finish(self, now: float) -> TuningResult | None:
        """Попытка рассчитать параметры; None — данных ещё мало."""
        if self.status != "running" or self.osc_started is None:
            return None
        if now - self.osc_started < self.config.min_duration:
            return None
        result = self._analyze()
        if result is not None:
            self.status = "done"
        return result

    def _analyze(self) -> TuningResult | None:
        """Период и амплитуда по пересечениям цели — устойчиво к «плоским»
        участкам кривой (датчик с разрешением 0.1 °C).

        Достаточно 1.5 периода колебания: пересечения цели делят его на
        полупериоды, амплитуда берётся по размаху за последние полтора
        периода.
        """
        cfg = self.config
        osc_start = self.osc_started
        osc = (
            [(t, v) for t, v in self.samples if osc_start is not None and t >= osc_start]
            if osc_start is not None
            else []
        )
        if len(osc) < 20:
            self.analyze_note = f"точек раскачки: {len(osc)}"
            return None

        # моменты пересечения цели (знак отклонения меняется; нули
        # не рвут последовательность — устойчиво к плато)
        crossings: list[float] = []
        prev_sign = 0
        for t, v in osc:
            dev = v - self.target
            sign = 1 if dev > 0 else (-1 if dev < 0 else 0)
            if sign != 0:
                if prev_sign != 0 and sign != prev_sign:
                    crossings.append(t)
                prev_sign = sign

        if len(crossings) < 2:
            self.analyze_note = f"пересечений цели: {len(crossings)} из 2"
            return None

        half_periods = [b - a for a, b in zip(crossings, crossings[1:])]
        used = half_periods[-4:]
        half = sum(used) / len(used)
        period = 2 * half

        window = [v for t, v in osc if t >= crossings[-1] - 1.5 * period]
        if len(window) < 10:
            window = [v for _, v in osc]
        amplitude = (max(window) - min(window)) / 2

        if not (cfg.min_amplitude <= amplitude <= cfg.max_amplitude):
            self.analyze_note = f"амплитуда {amplitude:.2f} °C вне допустимых {cfg.min_amplitude}..{cfg.max_amplitude}"
            return None
        if period < 300:
            self.analyze_note = f"период {period:.0f} с подозрительно короткий"
            return None

        basis = "по полупериоду" if len(crossings) == 2 else f"пересечений {len(crossings)}"
        self.analyze_note = f"{basis}, период {period / 60:.0f} мин, амплитуда {amplitude:.2f} °C"
        d = (cfg.relay_high - cfg.relay_low) / 2
        # период длиннее 8 ч почти наверняка «суточная наводка» (солнце,
        # погода, жизненный уклад) — ограничиваем для формул ЗН
        zn_period = min(period, 8 * 3600.0)
        ku = 4 * d / (3.14159265 * amplitude)
        kp = 0.6 * ku
        ti = 0.5 * zn_period  # сек
        td = 0.125 * zn_period
        if zn_period < period:
            self.analyze_note += " (период ограничен 8 ч для расчёта)"
        return TuningResult(
            kp=round(kp, 2),
            ki=round(kp / ti, 6),
            kd=round(kp * td, 1),
            period_s=period,
            amplitude=round(amplitude, 3),
            ku=round(ku, 2),
        )
