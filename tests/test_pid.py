"""Tests for the PID regulator (pure logic + thermal simulation)."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / "custom_components" / "zota_lux")
)

from pid import PidController, PidParams, ThermalModel  # noqa: E402


def test_output_clamped_to_limits() -> None:
    pid = PidController(PidParams(kp=100, ki=0, kd=0, setpoint=30, deadband=0))
    assert pid.compute(measurement=0.0, now=0.0) == 3.0  # максимум 3 ступени
    pid.reset()
    pid = PidController(
        PidParams(kp=100, ki=0, kd=0, setpoint=0, output_max=3, deadband=0)
    )
    assert pid.compute(measurement=30.0, now=0.0) == 0.0  # минимум


def test_deadband_suppresses_small_error() -> None:
    pid = PidController(PidParams(kp=5, ki=0, kd=0, setpoint=22, deadband=0.2))
    assert pid.compute(measurement=21.95, now=0.0) == 0.0  # ошибка в зоне deadband


def test_integral_anti_windup() -> None:
    params = PidParams(kp=0, ki=0.1, kd=0, setpoint=30, output_max=3, deadband=0)
    pid = PidController(params)
    # долго держим большую ошибку — интеграл должен упереться в предел выхода
    for i in range(1, 1000):
        pid.compute(measurement=10.0, now=float(i))
    assert pid.state.integral * params.ki <= params.output_max + 1e-9
    assert pid.compute(measurement=10.0, now=2000.0) == params.output_max


def test_derivative_on_measurement_no_setpoint_kick() -> None:
    """Скачок уставки не должен вызывать скачок производной."""
    pid = PidController(PidParams(kp=0, ki=0, kd=50, setpoint=22, deadband=0))
    pid.compute(measurement=22.0, now=0.0)
    # измерение не менялось — производная нулевая даже при новой уставке
    pid.params.setpoint = 25.0
    assert pid.compute(measurement=22.0, now=1.0) == 0.0


def test_stage_min_hold_time() -> None:
    pid = PidController(
        PidParams(kp=1, ki=0, kd=0, setpoint=30, min_hold=60, deadband=0)
    )
    first = pid.stage(measurement=10.0, now=0.0)
    assert first == 3  # требование высокое — сразу максимум
    # тут же другое измерение — ступень не меняется до истечения min_hold
    assert pid.stage(measurement=29.9, now=30.0) == first
    assert pid.stage(measurement=29.9, now=61.0) != first


def test_pid_converges_in_simulation() -> None:
    """ПИД доводит модель помещения до уставки и держит её."""
    params = PidParams(
        kp=1.0, ki=0.0008, kd=30.0, setpoint=22.0, min_hold=120, deadband=0.1
    )
    pid = PidController(params)
    model = ThermalModel(temp=17.0, outdoor=-10.0)

    dt = 30.0  # шаг регулирования 30 секунд
    now = 0.0
    temps = []
    for _ in range(60 * 24):  # сутки по 30 секунд
        now += dt
        stages = pid.stage(model.temp, now)
        model.step(stages, dt)
        temps.append(model.temp)

    # последний час температура держится около уставки
    last_hour = temps[-120:]
    avg = sum(last_hour) / len(last_hour)
    assert abs(avg - params.setpoint) < 0.8, f"средняя за час: {avg}"
    assert abs(model.temp - params.setpoint) < 1.2, f"итог: {model.temp}"


def test_pid_respects_stage_bounds_in_simulation() -> None:
    params = PidParams(kp=1.0, ki=0.002, kd=20.0, setpoint=24.0, min_hold=30)
    pid = PidController(params)
    model = ThermalModel(temp=10.0, outdoor=-20.0)
    now = 0.0
    for _ in range(400):
        now += 30.0
        stages = pid.stage(model.temp, now)
        assert 0 <= stages <= 3
        model.step(stages, 30.0)


def test_demand_to_water_sp_custom_range() -> None:
    """Диапазон уставки воды настраиваемый — важно для узла подмеса:
    полезный диапазон упирается в уставку термоклапана."""
    from pid import demand_to_water_sp

    # дефолт
    assert demand_to_water_sp(0) == 30
    assert demand_to_water_sp(3) == 75
    # узел подмеса на ~35 C: полезный диапазон 30..45
    assert demand_to_water_sp(0, 3.0, 30, 45) == 30
    assert demand_to_water_sp(3, 3.0, 30, 45) == 45
    assert demand_to_water_sp(1.5, 3.0, 30, 45) == 38  # середина
    # защита от вывернутого диапазона
    assert demand_to_water_sp(3, 3.0, 45, 35) == 45


def test_derivative_clamped_against_sensor_quantization() -> None:
    """Огромный Kd не должен превращать шаг датчика 0.1 C в скачок выхода."""
    pid = PidController(PidParams(kp=1.8, ki=0.000044, kd=18472.0, setpoint=24.0, deadband=0.1))
    pid.compute(23.0, 0.0)
    u1 = pid.compute(23.1, 30.0)   # шаг +0.1 C за 30 с = квантование датчика
    u2 = pid.compute(23.0, 60.0)   # и обратно
    # вклад производной ограничен половиной диапазона (1.5 ступени)
    base = 1.8 * (24.0 - 23.0)
    assert abs(u1 - base) <= 3.0
    assert abs(u2 - 1.8 * (24.0 - 23.0)) <= 3.0
