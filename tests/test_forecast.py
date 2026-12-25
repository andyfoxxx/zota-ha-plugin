"""Тесты подбора погодной сущности и чтения прогноза (feedforward ПИД)."""

from datetime import datetime, timedelta, timezone
import sys
from pathlib import Path

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / "custom_components" / "zota_lux")
)

from forecast import forecast_temp, order_weather_entities  # noqa: E402


def test_order_prefers_available_and_forecast_sources() -> None:
    """Доступные и «почасовые» источники (met.no, Open-Meteo) впереди."""
    ids = [
        "weather.forecast_home",
        "weather.met_no_56_92",
        "weather.open_meteo_x",
        "weather.other",
    ]
    states = {
        "weather.forecast_home": "unavailable",
        "weather.met_no_56_92": "sunny",
        "weather.open_meteo_x": "unknown",
        "weather.other": "rainy",
    }
    ordered = order_weather_entities(ids, states)
    assert ordered[0] == "weather.met_no_56_92"  # доступен и hint
    assert ordered[1] == "weather.other"  # доступен, без hint
    assert ordered[2] == "weather.open_meteo_x"  # hint, но unknown
    assert ordered[3] == "weather.forecast_home"


def test_order_without_states() -> None:
    """Без карты состояний — просто hint, затем алфавит."""
    ids = ["weather.b", "weather.open_meteo_a"]
    assert order_weather_entities(ids) == ["weather.open_meteo_a", "weather.b"]


def test_forecast_temp_picks_nearest_horizon() -> None:
    now = datetime(2026, 12, 25, 0, 0, tzinfo=timezone.utc)
    entries = [
        {"datetime": (now + timedelta(hours=1)).isoformat(), "temperature": -5},
        {"datetime": (now + timedelta(hours=3)).isoformat(), "temperature": -9},
        {"datetime": (now + timedelta(hours=6)).isoformat(), "temperature": -12},
    ]
    assert forecast_temp(entries, 3.0, now) == -9.0
    assert forecast_temp(entries, 0.5, now) == -5.0
    assert forecast_temp(entries, 5.5, now) == -12.0


def test_forecast_temp_naive_datetime_is_utc() -> None:
    now = datetime(2026, 12, 25, 0, 0, tzinfo=timezone.utc)
    entries = [{"datetime": "2026-12-25T03:00:00", "temperature": -7}]
    assert forecast_temp(entries, 3.0, now) == -7.0


def test_forecast_temp_empty_or_bad_entries() -> None:
    now = datetime(2026, 12, 25, 0, 0, tzinfo=timezone.utc)
    assert forecast_temp([], 3.0, now) is None
    assert forecast_temp([{"datetime": "не дата", "temperature": 1}], 3.0, now) is None
    assert forecast_temp([{"datetime": "2026-12-25T03:00:00"}], 3.0, now) is None
    assert (
        forecast_temp([{"datetime": "2026-12-25T03:00:00", "temperature": "x"}], 3.0, now)
        is None
    )
