"""Tests for the self-learning (relay) PID autotuner."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / "custom_components" / "zota_lux")
)

from pid import (  # noqa: E402
    PidController,
    PidParams,
    RelayAutoTuner,
    RelayConfig,
    demand_to_water_sp,
)


class House:
    """Дом из теплоблоков: инерция + потери."""

    def __init__(self, temp: float = 20.0, outdoor: float = -10.0) -> None:
        self.t = temp
        self.outdoor = outdoor

    def step(self, boiler_on: bool, water_sp: int, dt: float) -> float:
        heat = 0.0
        if boiler_on:
            stages = max(0.25, (water_sp - 30) / 45 * 3)
            heat = stages * 3.0 * 0.00012
        cool = (self.t - self.outdoor) * 1.64e-5
        self.t += (heat - cool) * dt
        return self.t


def test_autotuner_requires_minimum_duration() -> None:
    tuner = RelayAutoTuner(22.0, RelayConfig(min_duration=3600, max_duration=7200))
    now = 0.0
    for i in range(30):
        now += 30.0
        tuner.relay_output(21.0 + (i % 3) * 0.5, now)
        assert tuner.try_finish(now) is None  # данных ещё мало
    assert tuner.running


def test_autotuner_aborts_on_big_deviation() -> None:
    tuner = RelayAutoTuner(22.0, RelayConfig(abort_delta=2.0))
    tuner.relay_output(30.0, 0.0)  # слишком горячо — аварийный стоп
    assert tuner.status == "failed"
    assert not tuner.running


def test_autotuner_times_out() -> None:
    tuner = RelayAutoTuner(22.0, RelayConfig(min_duration=3600, max_duration=7200))
    tuner.relay_output(22.0, 0.0)      # цель достигнута -> раскачка
    tuner.relay_output(22.0, 5000.0)   # ещё в пределах лимита
    assert tuner.status == "running"
    tuner.relay_output(22.0, 9000.0)   # за пределом max_duration
    assert tuner.status == "failed"
    assert tuner.fail_reason is not None


def test_autotuner_tunes_and_pid_converges() -> None:
    """Полный цикл: раскачка -> подбор -> проверка качества регулирования."""
    tuner = RelayAutoTuner(
        22.0,
        RelayConfig(min_duration=2 * 3600, max_duration=8 * 3600, hysteresis=0.4),
    )
    house = House(temp=20.5)
    dt = 30.0
    now = 0.0
    result = None
    for _ in range(int(8 * 3600 / dt)):  # до 8 часов раскачки
        now += dt
        demand = tuner.relay_output(house.t, now)
        house.step(demand > 0.05, demand_to_water_sp(demand), dt)
        result = tuner.try_finish(now)
        if result is not None:
            break

    assert result is not None, f"автоподбор не завершился: {tuner.status}"
    assert tuner.status == "done"
    # параметры должны быть осмысленными
    assert 0.1 <= result.kp <= 5
    assert result.ki > 0
    assert result.kd > 0
    assert result.period_s > 300

    # теперь ПИД с подобранными параметрами должен держать температуру
    pid = PidController(
        PidParams(kp=result.kp, ki=result.ki, kd=result.kd, setpoint=22.0, min_hold=300)
    )
    house.t = 19.0
    now = 0.0
    tail = []
    steps = int(24 * 3600 / dt)
    for i in range(steps):
        now += dt
        demand = pid.compute(house.t, now)
        house.step(demand > 0.05, demand_to_water_sp(demand), dt)
        if i > steps // 2:
            tail.append(house.t)
    avg = sum(tail) / len(tail)
    assert abs(avg - 22.0) < 0.6, f"средняя за вторые сутки: {avg}"
    assert max(tail) - min(tail) < 1.5, f"размах: {max(tail) - min(tail)}"


def test_relay_hysteresis_switching() -> None:
    tuner = RelayAutoTuner(22.0, RelayConfig(hysteresis=0.4))
    # холодно -> верхняя фаза
    assert tuner.relay_output(21.0, 0.0) == tuner.config.relay_high
    # нагрелись выше цели+гистерезиса -> нижняя фаза
    assert tuner.relay_output(22.5, 30.0) == tuner.config.relay_low
    # в зоне гистерезиса состояние сохраняется
    assert tuner.relay_output(22.1, 60.0) == tuner.config.relay_low


def test_autotune_survives_start_far_from_target() -> None:
    """Старт при температуре вне ±2 °C от цели не должен убивать подбор:
    сначала идёт этап доводки к цели."""
    tuner = RelayAutoTuner(22.0, RelayConfig(hysteresis=0.4, abort_delta=2.0))
    # в комнате 24.5 °C, цель 22 — раньше это мгновенно давало failed
    out = tuner.relay_output(24.5, 0.0)
    assert tuner.status == "running"
    assert tuner.phase == "нагрев к цели"
    assert out == tuner.config.relay_low  # остужаем
    # приблизились к цели -> этап раскачки
    tuner.relay_output(22.2, 30.0)
    assert tuner.phase == "раскачка"


def test_autotune_abort_reason_is_reported() -> None:
    tuner = RelayAutoTuner(22.0, RelayConfig(abort_delta=2.0))
    tuner.relay_output(30.0, 0.0)  # улетели > 4 °C — страховка
    assert tuner.status == "failed"
    assert tuner.fail_reason is not None


def test_autotuner_measures_plateau_signal() -> None:
    """Медленный дом + датчик с шагом 0.1 °C: кривая с «плоскими» вершинами.
    Анализ по пересечениям цели должен справиться за 1.5 периода."""
    tuner = RelayAutoTuner(22.0, RelayConfig(min_duration=1800, max_duration=43200))
    now = 0.0
    result = None
    period = 3600.0  # час на полный цикл
    for i in range(400):
        now += 30.0
        # колебание 22 ± 0.5 °C, квантованное до 0.1 (плато по 3-5 точек)
        import math
        raw = 22.0 + 0.5 * math.sin(2 * math.pi * now / period)
        temp = round(raw * 10) / 10
        tuner.relay_output(temp, now)
        result = tuner.try_finish(now)
        if result is not None:
            break
    assert result is not None, tuner.analyze_note
    assert result.period_s > 500
    assert 0.1 <= result.kp <= 20


def test_warmup_cools_with_boiler_off() -> None:
    """Если жарче цели — котёл должен выключаться, а не греть на минимуме."""
    tuner = RelayAutoTuner(22.0, RelayConfig(hysteresis=0.4))
    out = tuner.relay_output(24.5, 0.0)
    assert out == 0.0  # котёл ВЫКЛ
    out = tuner.relay_output(20.0, 30.0)
    assert out == tuner.config.relay_high  # холодно — греем


def test_analysis_by_half_period() -> None:
    """Медленный дом: достаточно одного полупериода (2 пересечения цели)."""
    tuner = RelayAutoTuner(22.0, RelayConfig(min_duration=1800, max_duration=43200))
    now = 0.0
    # простое треугольное колебание: 2 пересечения = полупериод 2 ч
    seq = [21.5 + i * 0.05 for i in range(25)] + [22.5 - i * 0.05 for i in range(25)]
    result = None
    for i in range(48):
        now += 300.0
        tuner.relay_output(seq[min(i, len(seq) - 1)], now)
        result = tuner.try_finish(now)
        if result is not None:
            break
    assert result is not None, tuner.analyze_note
    assert result.period_s > 300


def test_autotune_without_target_centers_on_current_temp() -> None:
    """Без явной цели подбор стартует вокруг текущей температуры:
    никакой «доводки» — важно для тёплых полов с массивной стяжкой."""
    tuner = RelayAutoTuner(None)
    out = tuner.relay_output(24.7, 0.0)
    assert tuner.target == 24.5  # центр округлён до 0.5 °C
    assert tuner.phase == "раскачка"  # сразу раскачка, без доводки
    assert tuner.osc_started == 0.0
