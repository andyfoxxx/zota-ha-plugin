"""Tests for the regulation mode manager (with a fake boiler client)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / "custom_components" / "zota_lux")
)


class FakeClient:
    """Records protocol calls."""

    def __init__(self) -> None:
        self.calls: list[tuple] = []
        self.tm_mode = 1  # допустим, термостат был включён

    async def set_weather_cfg(self, coeff: int, air: int) -> None:
        self.calls.append(("weather", coeff, air))

    async def set_power(self, stages: int) -> None:
        self.calls.append(("power", stages))

    async def get_tmstate(self):
        class TM:
            mode = self.tm_mode

        return TM()

    async def set_thermostat(self, tm) -> None:  # noqa: ANN001
        self.tm_mode = tm.mode
        self.calls.append(("thermostat", tm.mode))


@pytest.fixture()
def manager():
    from regulator import RegulationManager

    client = FakeClient()
    return RegulationManager(client), client


async def test_mode_weather_enables_weather_and_disables_thermostat(manager) -> None:
    m, client = manager
    await m.set_mode(
        __import__("regulator").RegulationMode.WEATHER,
        weather_coeff=11,
        weather_air=26,
    )
    assert ("weather", 11, 26) in client.calls  # погода включена с нашими значениями
    assert ("thermostat", 0) in client.calls  # термостат выключен
    assert m.mode == "weather"


async def test_mode_pid_disables_weather_and_thermostat(manager) -> None:
    m, client = manager
    await m.set_mode(__import__("regulator").RegulationMode.PID, weather_coeff=11)
    assert ("weather", 0, 0) in client.calls or ("weather", 0, 22) in client.calls
    assert ("thermostat", 0) in client.calls


async def test_mode_thermostat_keeps_thermostat_on(manager) -> None:
    m, client = manager
    client.tm_mode = 1
    await m.set_mode(__import__("regulator").RegulationMode.THERMOSTAT)
    # термостат не трогаем (режим задаётся отдельной сущностью)
    assert not any(c[0] == "thermostat" and c[1] == 0 for c in client.calls)


async def test_pid_step_applies_power_only_on_change(manager) -> None:
    m, client = manager
    m.apply_pid_options({"pid_kp": 1, "pid_ki": 0, "pid_kd": 0, "pid_setpoint": 30,
                         "pid_min_hold": 0, "pid_sensor": "sensor.test"})
    s1 = await m.pid_step(measurement=10.0)  # большая ошибка -> максимум
    assert s1 == 3
    assert ("power", 3) in client.calls
    n = len(client.calls)
    s2 = await m.pid_step(measurement=10.0)  # без изменений
    assert s2 == 3
    assert len(client.calls) == n  # повторной записи нет


async def test_pid_options_roundtrip(manager) -> None:
    m, _ = manager
    m.apply_pid_options(
        {
            "pid_sensor": "sensor.room",
            "pid_setpoint": 23.5,
            "pid_kp": 2,
            "pid_ki": 0.01,
            "pid_kd": 40,
            "pid_min_hold": 300,
        }
    )
    assert m.pid_sensor == "sensor.room"
    assert m.pid.params.setpoint == 23.5
    assert m.pid.params.kp == 2
    assert m.pid.params.min_hold == 300
