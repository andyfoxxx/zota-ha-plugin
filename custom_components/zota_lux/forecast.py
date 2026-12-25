"""Работа с прогнозом погоды для погодной компенсации ПИД (feedforward)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import logging

_LOGGER = logging.getLogger(__name__)

# маркеры «почасовых» погодных сущностей в entity_id (met.no, Open-Meteo и т.п.)
_FORECAST_HINTS = ("met_no", "met.no", "open_meteo", "openmeteo")


def order_weather_entities(
    entity_ids: list[str], states: dict[str, str] | None = None
) -> list[str]:
    """Кандидаты для прогноза: доступные и «почасовые» источники вперёд.

    Порядок: доступные раньше недоступных, сущности с почасовым прогнозом
    раньше прочих, далее по алфавиту.
    """
    states = states or {}

    def _key(entity_id: str) -> tuple[int, int, str]:
        state = states.get(entity_id, "")
        available = 1 if state in ("unavailable", "unknown", "") else 0
        hinted = 0 if any(h in entity_id for h in _FORECAST_HINTS) else 1
        return (available, hinted, entity_id)

    return sorted(entity_ids, key=_key)


def forecast_temp(
    entries: list[dict], horizon_hours: float, now: datetime | None = None
) -> float | None:
    """Температура из прогноза, ближайшая к моменту now + horizon.

    Возвращает None, если в прогнозе нет ни одной пригодной точки.
    """
    if not entries:
        return None
    now = now or datetime.now(timezone.utc)
    target = now + timedelta(hours=horizon_hours)
    best: dict | None = None
    best_delta: float | None = None
    for item in entries:
        try:
            when = datetime.fromisoformat(str(item.get("datetime")))
        except (TypeError, ValueError):
            continue
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        delta = abs((when - target).total_seconds())
        if best_delta is None or delta < best_delta:
            best, best_delta = item, delta
    if best is None:
        return None
    temp = best.get("temperature")
    if temp is None:
        return None
    try:
        return float(temp)
    except (TypeError, ValueError):
        return None
