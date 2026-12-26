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

    async def set_coolant_setpoint(self, temp: int) -> None:
        self.calls.append(("water", temp))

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
    s1 = await m.pid_step(measurement=10.0)  # большая ошибка -> максимум спроса
    assert s1 == 3
    assert ("power", 3) in client.calls  # котёл включён
    assert ("water", 75) in client.calls  # уставка воды максимальная (75 °C)
    n = len(client.calls)
    s2 = await m.pid_step(measurement=10.0)  # без изменений
    assert s2 == 3
    assert len(client.calls) == n  # повторной записи нет


async def test_pid_step_modulates_water_setpoint(manager) -> None:
    """Спрос растёт -> уставка воды растёт (котёл держит её сам)."""
    m, client = manager
    m.apply_pid_options({"pid_kp": 1, "pid_ki": 0, "pid_kd": 0, "pid_setpoint": 22,
                         "pid_min_hold": 0, "pid_sensor": "sensor.test"})
    await m._apply_demand(3.0, 0.0)     # спрос 3 -> вода 75
    await m._apply_demand(1.0, 400.0)   # спрос 1 -> вода 55 (через паузу)
    waters = [c[1] for c in client.calls if c[0] == "water"]
    assert len(waters) == 2
    assert waters[0] > waters[1]  # чем меньше спрос, тем холоднее вода


async def test_pid_step_turns_boiler_off_without_demand(manager) -> None:
    m, client = manager
    m.apply_pid_options({"pid_kp": 1, "pid_ki": 0, "pid_kd": 0, "pid_setpoint": 22,
                         "pid_min_hold": 0, "pid_sensor": "sensor.test"})
    await m.pid_step(measurement=25.0)  # выше цели -> спроса нет
    assert ("power", 0) in client.calls


def test_demand_to_water_sp_mapping() -> None:
    from pid import WATER_SP_MAX, WATER_SP_MIN, demand_to_water_sp

    assert demand_to_water_sp(0) == WATER_SP_MIN
    assert demand_to_water_sp(3) == WATER_SP_MAX
    assert demand_to_water_sp(1.5) == round((WATER_SP_MIN + WATER_SP_MAX) / 2)
    assert demand_to_water_sp(-5) == WATER_SP_MIN  # ограничение снизу
    assert demand_to_water_sp(99) == WATER_SP_MAX  # ограничение сверху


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


async def test_autotune_refuses_wrong_mode(manager) -> None:
    """Без режима PID кнопка должна объяснять причину, а не молчать."""
    m, _ = manager
    m.mode = __import__("regulator").RegulationMode.COOLANT
    try:
        m.start_autotune()
        raise AssertionError("ожидалась ошибка")
    except RuntimeError as e:
        assert "PID" in str(e)


async def test_autotune_refuses_without_sensor(manager) -> None:
    m, _ = manager
    m.mode = __import__("regulator").RegulationMode.PID
    m.pid_sensor = None
    try:
        m.start_autotune()
        raise AssertionError("ожидалась ошибка")
    except RuntimeError as e:
        assert "датчик" in str(e)


async def test_autotune_reports_progress(manager) -> None:
    m, _ = manager
    m.mode = __import__("regulator").RegulationMode.PID
    m.pid_sensor = "sensor.test"
    m.start_autotune(22.0)
    info = m.tune_info
    assert info["статус"] == "running"
    assert info["цель_°C"] == 22.0
    assert info["фаза"] in ("нагрев", "пауза")
    m.stop_autotune()
    assert m.tune_info == {"статус": "off"}


def test_no_data_sentinel_255_filtered() -> None:
    """0xFF (255) от котла означает «нет данных», а не 255 °C."""
    from api import client as cl
    from api.model import BoilerInfo
    from api.protocol import LuxData

    d = LuxData()
    d.weather_ust = 255
    d.weather_air_ust = 255
    d.thermostat_air = 255
    st = cl._state_from_data(d, BoilerInfo())
    assert st.setpoints.weather is None
    assert st.setpoints.thermostat is None
    assert st.weather.air_ust is None  # «нет данных», а не 0
    assert st.weather.air_ust_raw == 255  # сырой байт сохраняется для записи
    # валидные значения сохраняются
    d.weather_ust = 47
    d.weather_air_ust = 21
    st = cl._state_from_data(d, BoilerInfo())
    assert st.setpoints.weather == 47
    assert st.weather.air_ust == 21
    assert st.weather.air_ust_raw == 21


def test_pid_water_range_options_roundtrip(manager) -> None:
    m, _ = manager
    m.apply_pid_options({"pid_water_sp_min": 30, "pid_water_sp_max": 45})
    assert m.pid.params.water_sp_min == 30
    assert m.pid.params.water_sp_max == 45


async def test_params_sanitized_on_load(manager) -> None:
    """Безумные значения из старого автоподбора приводятся к разумным."""
    m, _ = manager
    m.apply_pid_options({"pid_kp": 1.8, "pid_ki": 0.000044, "pid_kd": 18472.2})
    assert m.pid.params.kp == 1.8       # в пределах нормы
    assert m.pid.params.ki >= 0.0001    # поднято до минимума
    assert m.pid.params.kd <= 500.0     # обрезано


async def test_water_sp_writes_throttled(manager) -> None:
    """Частые мелкие смены уставки воды не пишутся в котёл — бережём реле ступеней."""
    m, client = manager
    m.apply_pid_options({"pid_kp": 1, "pid_ki": 0, "pid_kd": 0, "pid_setpoint": 22,
                         "pid_min_hold": 0, "pid_sensor": "s",
                         "pid_water_sp_min": 30, "pid_water_sp_max": 60})
    waters = lambda: [c for c in client.calls if c[0] == "water"]

    await m._apply_demand(3.0, 100.0)    # первая запись: sp=60
    assert waters() == [("water", 60)]
    await m._apply_demand(2.9, 130.0)    # мелкое изменение (sp=59) через 30 с
    assert len(waters()) == 1            # не записано
    await m._apply_demand(1.5, 500.0)    # большое изменение (sp=45) через ~6 мин
    assert waters()[-1] == ("water", 45)
    n = len(waters())
    await m._apply_demand(1.4, 530.0)    # ещё мелкое сразу после записи
    assert len(waters()) == n            # снова пропущено


async def test_weather_trim_feedforward(manager) -> None:
    """Погодная компенсация: предпрогрев на морозе, антиперегрев на потеплении."""
    m, _ = manager
    m.weather_enabled = True
    m.weather_coeff = 0.15
    m.weather_balance = 18.0
    async def fake_forecast(horizon):  # noqa: ANN001, ANN202
        return -10.0 if horizon > 0 else 15.0
    m.forecast_provider = fake_forecast

    m.weather_source = "forecast"
    trim = await m._weather_trim()
    assert trim == 1.0  # 0.15*(18-(-10))=4.2 -> ограничено +1 ступень

    async def warm(horizon):  # noqa: ANN001, ANN202
        return 25.0
    m.forecast_provider = warm
    trim = await m._weather_trim()
    assert abs(trim - (-1.0)) < 1e-9  # потепление -> -1 ступень (тоже ограничение)

    m.weather_enabled = False
    assert await m._weather_trim() == 0.0


async def test_weather_trim_zero_near_balance(manager) -> None:
    m, _ = manager
    m.weather_enabled = True
    m.weather_coeff = 0.15
    m.weather_balance = 18.0
    async def mild(horizon):  # noqa: ANN001, ANN202
        return 18.0
    m.forecast_provider = mild
    assert await m._weather_trim() == 0.0  # у баланса компенсации нет


def test_weather_entity_and_aggregation_options(manager) -> None:
    """Настройки источников прогноза: загрузка и отбрасывание мусора."""
    m, _ = manager
    m.apply_pid_options({
        "pid_weather_entity": "weather.yandex_pogoda",
        "pid_weather_aggregation": "median",
    })
    assert m.weather_entity == "weather.yandex_pogoda"
    assert m.weather_aggregation == "median"
    m.apply_pid_options({"pid_weather_aggregation": "мусор", "pid_weather_entity": ""})
    assert m.weather_aggregation == "first"  # неизвестное значение отброшено
    assert m.weather_entity == "auto"  # пустое значение -> авто


async def test_water_sp_throttle_configurable(manager) -> None:
    """Интервалы записи уставки настраиваются — быструю полосу можно выключить."""
    m, client = manager
    m.apply_pid_options({"pid_kp": 1, "pid_ki": 0, "pid_kd": 0, "pid_setpoint": 22,
                         "pid_min_hold": 0, "pid_sensor": "s",
                         "pid_water_sp_min": 30, "pid_water_sp_max": 60,
                         "pid_sp_write_interval": 600,
                         "pid_sp_write_min_interval": 600,
                         "pid_sp_write_min_delta": 2})
    waters = lambda: [c for c in client.calls if c[0] == "water"]

    await m._apply_demand(3.0, 100.0)    # первая запись: sp=60
    assert waters() == [("water", 60)]
    await m._apply_demand(1.5, 400.0)    # большое изменение (sp=45) через 5 мин
    assert len(waters()) == 1            # быстрый интервал 600 -> ещё ждём
    await m._apply_demand(1.5, 800.0)    # через 11.7 мин от первой записи
    assert waters()[-1] == ("water", 45)


def test_sp_write_params_sanitize(manager) -> None:
    """Параметры троттлинга приводятся к разумным границам."""
    m, _ = manager
    m.apply_pid_options({"pid_sp_write_interval": 5,
                         "pid_sp_write_min_interval": 99999,
                         "pid_sp_write_min_delta": 0})
    assert m.pid.params.sp_write_interval == 60.0
    assert m.pid.params.sp_write_min_interval == 3600.0
    assert m.pid.params.sp_write_min_delta == 0.1
