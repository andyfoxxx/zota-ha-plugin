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
    from .pid import (
        PidController,
        PidParams,
        RelayAutoTuner,
        TuningResult,
        demand_to_water_sp,
    )
except ImportError:  # standalone (локальные тесты)
    from api import ZotaClient, ZotaProtocolError  # type: ignore[no-redef]
    from pid import (  # type: ignore[no-redef]
        PidController,
        PidParams,
        RelayAutoTuner,
        TuningResult,
        demand_to_water_sp,
    )

_LOGGER = logging.getLogger(__name__)

DEFAULT_WEATHER_COEFF = 25

# Ограничение частоты записи уставки воды: каждая запись может сдвинуть
# пороги ступеней котла и вызвать лишнее переключение силовых реле.
# лимиты записей уставки воды теперь настраиваемые (pid.params.sp_write_*):
# интервал записи -> sp_write_interval, быстрая полоса -> sp_write_min_interval,
# порог «большого» изменения -> sp_write_min_delta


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
        self._last_sp_write: float | None = None
        # самообучение (реле-метод)
        self.autotuner: RelayAutoTuner | None = None
        self.tune_status: str = "off"  # off / running / done / failed
        self.last_tuning: TuningResult | None = None
        self.on_params_changed: callable | None = None  # сохранение в options
        self.on_tune_event: callable | None = None  # уведомления (title, message)
        # погодная компенсация (feedforward): заблаговременная коррекция спроса
        self.weather_enabled: bool = False
        self.weather_source: str = "forecast"  # forecast (прогноз) | outdoor (датчик котла)
        self.weather_horizon: float = 3.0  # горизонт прогноза, ч
        self.weather_coeff: float = 0.15  # ступени на °C разницы с балансом
        self.weather_balance: float = 18.0  # t улицы, при которой компенсация нулевая
        self.weather_entity: str = "auto"  # погодная сущность ("auto" = любая рабочая)
        self.weather_aggregation: str = "first"  # first | mean | median (консенсус)
        self.weather_diag: dict = {}  # диагностика для сенсора
        self.forecast_provider: callable | None = None  # (horizon_hours) -> temp | None

    # --- автоподбор --------------------------------------------------------

    @property
    def tune_info(self) -> dict:
        """Данные для отображения прогресса автоподбора."""
        tuner = self.autotuner
        if tuner is None or not tuner.running:
            info: dict = {"статус": self.tune_status}
            if tuner is not None and tuner.fail_reason:
                info["причина_сбоя"] = tuner.fail_reason
            elif self.last_tuning is not None and self.tune_status == "done":
                info["период_мин"] = round(self.last_tuning.period_s / 60)
                info["амплитуда_°C"] = self.last_tuning.amplitude
            return info
        started = tuner.started or 0.0
        info = {
            "статус": "running",
            "этап": tuner.phase,
            "фаза": "нагрев" if tuner._high_phase else "пауза",
            "цель_°C": tuner.target,
            "прошло_минут": round((time.monotonic() - started) / 60),
            "точек_замера": len(tuner.samples),
        }
        if tuner.analyze_note:
            info["прогресс"] = tuner.analyze_note
        return info

    def start_autotune(self, target: float | None = None) -> None:
        """Запуск реле-автоподбора.

        По умолчанию раскачка идёт вокруг ТЕКУЩЕЙ температуры — так подбор
        работает и на системах с большой инерцией (тёплый пол со стяжкой),
        где «доводка» до цели пользователя может занять часы.
        """
        if self.mode != RegulationMode.PID:
            raise RuntimeError(
                "Автоподбор работает только в режиме «PID-регулятор» — "
                "сначала выберите его в «Способе регулирования температуры»"
            )
        if not self.pid_sensor:
            raise RuntimeError(
                "Сначала выберите датчик в сущности «ПИД: датчик температуры»"
            )
        if self.autotuner is not None and self.autotuner.running:
            return
        self.autotuner = RelayAutoTuner(target)
        self.tune_status = "running"
        center = self.autotuner.target
        _LOGGER.info("ПИД: автоподбор запущен (центр %.1f °C)", center or -1)
        self._notify(
            "Автоподбор ПИД запущен",
            "Регулятор будет мягко раскачивать температуру вокруг текущего "
            "уровня (±0.4 °C), чтобы измерить инерционность системы. "
            "Не выключайте котёл и не меняйте настройки. Отменить — повторным "
            "нажатием кнопки.",
        )

    def stop_autotune(self, cancelled: bool = True) -> None:
        """Остановка автоподбора (без применения результатов)."""
        if self.autotuner is not None and self.autotuner.running:
            self.autotuner.status = "failed" if cancelled else self.autotuner.status
        self.autotuner = None
        self.tune_status = "off"
        _LOGGER.info("ПИД: автоподбор остановлен")
        if cancelled:
            self._notify("Автоподбор ПИД отменён", "Параметры Kp/Ki/Kd не изменялись.")

    def _notify(self, title: str, message: str) -> None:
        if self.on_tune_event is not None:
            self.on_tune_event(title, message)

    def _sanitize_params(self, source: str) -> None:
        """Ограничить параметры физически разумными границами.

        Формулы ЗН честно переносят измеренный период — а он может быть
        искажён суточной цикличностью (солнце/погода/уклад жизни). Без
        ограничений Kd выходит в тысячи и превращает квантование датчика
        в постоянное дёрганье котла.
        """
        p = self.pid.params
        raw = (p.kp, p.ki, p.kd)
        p.kp = round(min(max(p.kp, 0.1), 5.0), 2)
        p.ki = min(max(p.ki, 0.0001), 0.005)
        p.kd = min(max(p.kd, 0.0), 500.0)
        p.sp_write_interval = min(max(p.sp_write_interval, 60.0), 3600.0)
        p.sp_write_min_interval = min(max(p.sp_write_min_interval, 60.0), 3600.0)
        p.sp_write_min_delta = min(max(p.sp_write_min_delta, 0.1), 20.0)
        if raw != (p.kp, p.ki, p.kd):
            _LOGGER.warning(
                "ПИД: параметры приведены к разумным границам (%s): "
                "было Kp=%s Ki=%s Kd=%s -> стало Kp=%s Ki=%s Kd=%s",
                source, raw[0], raw[1], raw[2], p.kp, p.ki, p.kd,
            )

    def _apply_tuning(self, result: TuningResult) -> None:
        p = self.pid.params
        p.kp = result.kp
        p.ki = result.ki
        p.kd = result.kd
        self._sanitize_params("автоподбор")
        self.pid.reset()
        self.last_tuning = result
        self.tune_status = "done"
        self.autotuner = None
        if self.on_params_changed is not None:
            self.on_params_changed()
        _LOGGER.info(
            "ПИД: автоподбор завершён — Kp=%s Ki=%s Kd=%s (период %.0f с, амплитуда %.2f °C)",
            result.kp, result.ki, result.kd, result.period_s, result.amplitude,
        )
        self._notify(
            "Автоподбор ПИД завершён",
            f"Подобраны коэффициенты: Kp={result.kp}, Ki={result.ki}, Kd={result.kd} "
            f"(период колебаний {result.period_s / 60:.0f} мин, амплитуда {result.amplitude} °C). "
            f"Применены и сохранены автоматически.",
        )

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
        (чтобы переключение режима не затирало настройки пользователя).
        ``weather_air`` — сырой байт от котла (в т.ч. 0xFF = «нет данных»),
        он возвращается котлу без подмены значений.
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
            if self.autotuner is not None and self.autotuner.running:
                self.stop_autotune()
            self.pid.reset()
            self.last_pid_stage = None
            self._last_power_on = None
            self._last_power_change = None
            self._last_water_sp = None
            self._last_sp_write = None
        self.mode = mode

    async def _set_thermostat_mode(self, mode: int) -> None:
        tm = await self.client.get_tmstate()
        if tm.mode == mode:
            return
        tm.mode = mode
        await self.client.set_thermostat(tm)

    # --- погодная компенсация ----------------------------------------------

    async def _weather_trim(self) -> float:
        """Заблаговременная коррекция спроса по погоде, в условных ступенях.

        trim = g * (Tбаланса - Tпогоды); положительный — предпрогрев перед
        похолоданием, отрицательный — антиперегрев при потеплении.
        Ограничено ±1 ступень: прогноз ошибается, компенсация — надстройка.
        """
        if not self.weather_enabled or self.forecast_provider is None:
            self.weather_diag["enabled"] = self.weather_enabled
            self.weather_diag["trim"] = 0.0
            return 0.0
        horizon = self.weather_horizon if self.weather_source == "forecast" else 0.0
        try:
            temp = await self.forecast_provider(horizon)
        except Exception as err:  # noqa: BLE001 — компенсация не должна ломать ПИД
            _LOGGER.debug("ПИД: погодная компенсация недоступна: %s", err)
            self.weather_diag["trim"] = 0.0
            return 0.0
        if temp is None:
            self.weather_diag["trim"] = 0.0
            return 0.0
        trim = self.weather_coeff * (self.weather_balance - temp)
        trim = max(-1.0, min(1.0, trim))
        self.weather_diag["enabled"] = True
        self.weather_diag["trim"] = trim
        return trim

    # --- PID --------------------------------------------------------------

    def apply_pid_options(self, options: dict) -> None:
        """Load PID tuning from config entry options."""
        p = self.pid.params
        p.setpoint = float(options.get("pid_setpoint", p.setpoint))
        p.kp = float(options.get("pid_kp", p.kp))
        p.ki = float(options.get("pid_ki", p.ki))
        p.kd = float(options.get("pid_kd", p.kd))
        p.min_hold = float(options.get("pid_min_hold", p.min_hold))
        p.water_sp_min = float(options.get("pid_water_sp_min", p.water_sp_min))
        p.water_sp_max = float(options.get("pid_water_sp_max", p.water_sp_max))
        p.sp_write_interval = float(
            options.get("pid_sp_write_interval", p.sp_write_interval)
        )
        p.sp_write_min_interval = float(
            options.get("pid_sp_write_min_interval", p.sp_write_min_interval)
        )
        p.sp_write_min_delta = float(
            options.get("pid_sp_write_min_delta", p.sp_write_min_delta)
        )
        self.pid_sensor = options.get("pid_sensor") or None
        # погодная компенсация
        self.weather_enabled = bool(options.get("pid_weather_enabled", self.weather_enabled))
        self.weather_source = str(options.get("pid_weather_source", self.weather_source))
        self.weather_horizon = float(options.get("pid_weather_horizon", self.weather_horizon))
        self.weather_coeff = float(options.get("pid_weather_coeff", self.weather_coeff))
        self.weather_balance = float(options.get("pid_weather_balance", self.weather_balance))
        self.weather_entity = str(options.get("pid_weather_entity", self.weather_entity)) or "auto"
        agg = str(options.get("pid_weather_aggregation", self.weather_aggregation))
        self.weather_aggregation = agg if agg in ("first", "mean", "median") else "first"
        self._sanitize_params("загрузка настроек")

    async def pid_step(self, measurement: float) -> int:
        """Один шаг регулятора: спрос -> управление котлом.

        У ZOTA Lux нет команды принудительного нагрева — котёл сам держит
        уставку теплоносителя. Поэтому регулятор управляет именно уставкой
        воды (30..75 °C пропорционально спросу), а котёл включает/выключает
        (с защитой от частых переключений).

        Если запущен автоподбор — вместо ПИД работает реле-раскачка.
        """
        now = time.monotonic()
        tuner = self.autotuner
        if tuner is not None and tuner.running:
            demand = tuner.relay_output(measurement, now)
            await self._apply_demand(demand, now)
            result = tuner.try_finish(now)
            if result is not None:
                self._apply_tuning(result)
            elif not tuner.running:
                self.tune_status = tuner.status  # failed; сам объект сохраняем
                _LOGGER.warning(
                    "ПИД: автоподбор не удался: %s", tuner.fail_reason or tuner.status
                )
                self._notify(
                    "Автоподбор ПИД не удался",
                    f"Причина: {tuner.fail_reason or 'не удалось измерить колебания'}. "
                    f"Параметры Kp/Ki/Kd не изменялись — можно запустить повторно.",
                )
            return int(round(demand))

        demand = self.pid.compute(measurement)  # 0..3 условных ступени
        # погодная компенсация: предпрогрев/антиперегрев по прогнозу
        demand = max(0.0, min(self.pid.params.output_max, demand + await self._weather_trim()))
        await self._apply_demand(demand, now)
        stage = int(round(demand))
        self.last_pid_stage = stage
        return stage

    async def _apply_demand(self, demand: float, now: float) -> None:
        """Актуатор: вкл/выкл котла + уставка теплоносителя по спросу."""
        want_on = demand > 0.05

        # включение/выключение котла — не чаще min_hold
        if self._last_power_on is None or want_on != self._last_power_on:
            if (
                self._last_power_change is None
                or now - self._last_power_change >= self.pid.params.min_hold
            ):
                await self.client.set_power(3 if want_on else 0)
                self._last_power_on = want_on
                self._last_power_change = now

        # уставка теплоносителя — пропорционально спросу (диапазон настраиваемый),
        # но не чаще SP_WRITE_INTERVAL: частые записи дёргают ступени котла
        if want_on:
            p = self.pid.params
            water_sp = demand_to_water_sp(
                demand, p.output_max, p.water_sp_min, p.water_sp_max
            )
            changed = water_sp != self._last_water_sp
            elapsed = now - (self._last_sp_write or 0.0)
            big_change = (
                self._last_water_sp is None
                or abs(water_sp - self._last_water_sp) >= p.sp_write_min_delta
            )
            if changed and (
                self._last_sp_write is None
                or elapsed >= p.sp_write_interval
                or (big_change and elapsed >= p.sp_write_min_interval)
            ):
                await self.client.set_coolant_setpoint(water_sp)
                self._last_water_sp = water_sp
                self._last_sp_write = now
