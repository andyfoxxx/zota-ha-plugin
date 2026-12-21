"""Data model of a ZOTA Lux boiler (matches the wire structures in protocol.py)."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class Temperatures:
    """Текущие температуры, °C (целые, как отдаёт котёл)."""

    coolant: int | None = None  # теплоноситель
    room: int | None = None  # воздух в помещении
    outdoor: int | None = None  # уличная


@dataclass(slots=True)
class Setpoints:
    """Заданные температуры, °C."""

    coolant: int | None = None  # заданная t теплоносителя (30..90)
    room: int | None = None  # заданная t помещения (5..35)
    weather: int | None = None  # расчётная t по погодозависимому
    thermostat: int | None = None  # заданная t по термостату (255 = нет данных)


@dataclass(slots=True)
class States:
    """Состояния и выходы котла."""

    heating: bool = False  # идёт нагрев (хотя бы одна ступень)
    pump: bool = False  # насос отопления
    heater1: bool = False
    heater2: bool = False
    heater3: bool = False
    crash_relay: bool = False  # аварийное реле
    external_off: bool = False  # внешнее отключение
    weather_active: bool = False  # погодозависимое регулирование активно
    power_stage: int = 0  # активных ступеней (0..3)
    power_set: int = 0  # задано ступеней (0..3)
    power_stages_total: int = 3
    thermostat_mode: int = 0  # Define$ThermostatMode
    thermostat_active: bool = False


@dataclass(slots=True)
class Alarms:
    """Ошибки и предупреждения (битовые маски errors/warnings)."""

    error_flags: int = 0
    warning_flags: int = 0
    overheat: bool = False
    fuse_break: bool = False
    water_sensor: bool = False
    level_sensor: bool = False
    relay_overheat: bool = False
    critical_overheat: bool = False
    low_t_water: bool = False
    o_air_sensor: bool = False

    @property
    def any_error(self) -> bool:
        return bool(self.error_flags)


@dataclass(slots=True)
class WeatherConfig:
    """Погодозависимое регулирование.

    Включение кодируется коэффициентом: coeff == 0 — выключено (как в ZOTA Net).
    """

    enabled: bool = False  # coeff > 0
    active: bool = False  # котёл реально использует погоду (states.weather_active)
    coeff: int = 0  # коэффициент (0..60), 0 = выключено
    air_ust: int | None = None  # заданная t воздуха (5..35), None = «нет данных» (0xFF)
    air_ust_raw: int = 0xFF  # сырой байт от котла — возвращается как есть при записи


@dataclass(slots=True)
class MiscConfig:
    """Настройки (MiscCfg + порог низкой t + коррекции)."""

    use_on_delay: bool = False
    fine_regulation: bool = False  # SOFT
    add_del_num_allow: bool = False
    use_level_sensor: bool = False
    use_at_neg_t_water: bool = False
    use_relay_overheat: bool = False
    low_water_warn_enabled: bool = False
    low_water_warn: int = 0  # °C
    tcorr_room: int = 0  # коррекция датчика воздуха, °C
    tcorr_outdoor: int = 0  # коррекция датчика улицы, °C
    tcorr_limit: int = 5  # допустимая коррекция ±, °C (поле limits)
    pump_timeout: int = 0  # таймаут насоса, мин (0 = постоянная работа)


@dataclass(slots=True)
class BoilerInfo:
    """Информация о котле (GET_BOILER_INFO)."""

    model_code: int = 0
    power_kw: float = 0.0
    firmware: str = ""
    name: str = ""
    serial: str = ""


@dataclass(slots=True)
class ThermostatSchedule:
    """Расписание термостата (GET_TMSTAT)."""

    version: int = 0
    mode: int = 0  # 0 NU, 1 WORKDAY, 2 HOLIDAY, 3 WEEK, 4 TOTAL
    periods_workday: list[tuple[int, int]] = field(default_factory=list)
    t_air_workday: int = 30
    periods_holiday: list[tuple[int, int]] = field(default_factory=list)
    t_air_holiday: int = 30
    available: bool = False  # данные получены


@dataclass(slots=True)
class DateTime:
    year: int = 2000
    month: int = 1
    day: int = 1
    hour: int = 0
    minute: int = 0
    second: int = 0
    week_day: int = 0


@dataclass(slots=True)
class ZotaState:
    """Полный снимок состояния котла."""

    info: BoilerInfo = field(default_factory=BoilerInfo)
    temperatures: Temperatures = field(default_factory=Temperatures)
    setpoints: Setpoints = field(default_factory=Setpoints)
    states: States = field(default_factory=States)
    alarms: Alarms = field(default_factory=Alarms)
    weather: WeatherConfig = field(default_factory=WeatherConfig)
    misc: MiscConfig = field(default_factory=MiscConfig)
    thermostat: ThermostatSchedule = field(default_factory=ThermostatSchedule)
    datetime: DateTime = field(default_factory=DateTime)
    connected: bool = False
