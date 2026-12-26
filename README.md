# ZOTA Lux (ZOTA LAN) for Home Assistant

**English** | [Русский](#zota-lux-zota-lan-для-home-assistant)

Local integration for **ZOTA Lux** electric boilers (and everything compatible with the
**ZOTA LAN** module) with full control and monitoring from Home Assistant.

- **Works directly over the local network** with the ZOTA LAN module (TCP 1977), no cloud.
- No authentication required (boiler ID + network password are supported if needed).
- The protocol was reverse-engineered from the official ZOTA Net app and verified on a real
  boiler — see [docs/PROTOCOL.md](docs/PROTOCOL.md) (in Russian).

## Features

| Platform | Entities |
|---|---|
| `climate` | Heating circuit: target/current coolant temperature, on/off |
| `number` | Power (kW, step = rated power/3), target coolant (30–90 °C) and room (5–35 °C) temperatures, weather-compensated control (coefficient, room temperature), air/outdoor sensor corrections, pump timeout, low-temperature threshold, thermostat schedules (temperature and weekday/weekend intervals) |
| `select` | Thermostat mode (off / working day / weekend / week / general), control mode (hard/soft) |
| `switch` | Boiler, weather-compensated control, low-temperature warning, permanent pump run, relay switch-on delay, water level sensor, operation below 0 °C, relay overheat control, GSM number registration |
| `button` | Sync the boiler clock with Home Assistant |
| `sensor` | Coolant temperature, room temperature, outdoor temperature, weather-compensated setpoint, current power (kW), firmware, rated power, boiler clock |
| `binary_sensor` | Fault, heating, pump, overheat, fuse break, sensors, weather-compensated control, external shutdown, fault relay |
| `event` | Fault and warning events (for automations/notifications) |

## Installation

### Marketplace (recommended)
1. *Settings → Marketplace* → **Add from link** in the top right corner.
2. Enter `andyfoxxx/zota-ha-plugin` (or the full URL `https://github.com/andyfoxxx/zota-ha-plugin`) → **Add**.
3. Open the added repository → **Install** and restart Home Assistant.

Integration updates arrive automatically through the Marketplace.

### Manual
Copy `custom_components/zota_lux` into `config/custom_components/` of your Home Assistant
and restart it.

### Two repositories
- **GitHub** (`andyfoxxx/zota-ha-plugin`) — public mirror for the Marketplace.
- **GitVerse** (`and_y/zota-ha-plugin`) — the main working repository.

## Configuration

1. *Settings → Devices & services → Add integration → ZOTA Lux (ZOTA LAN)*.
2. **The boiler is found automatically** — discovery scans the network for port 1977 and
   checks the module with the protocol (model/power). Pick it from the list.
3. If discovery finds nothing — enter the IP address manually (see the boiler menu
   "Network connection → Status"). The default port is `1977`.
4. Boiler ID and network password are **optional**: local reading and control work
   without them.

## PID controller step by step

The PID controller holds the temperature **with any Home Assistant sensor** (for example a
wireless room sensor) by controlling the boiler power. **All settings live on the boiler
device itself**, there are no separate menus:

1. On the "ZOTA Lux" device find the "PID: …" entities:
   - **"PID: temperature sensor"** — a dropdown with all HA temperature sensors, pick one;
   - **"PID: Kp / Ki / Kd"** and **"PID: on/off interval"** — can be left at their defaults
     (verified by simulation);
2. In the **"Temperature control mode"** entity select **"PID controller (HA sensor)"** —
   power control switches to the PID.
3. Set the target in **"Target temperature (PID)"**.

Every 30 seconds the PID recalculates the demand and drives the boiler with the **coolant
setpoint** (30–75 °C, proportional to the demand): ZOTA Lux boilers have no forced-heating
command, but they hold the water setpoint themselves by engaging the needed steps. With no
demand the boiler turns off, when demand appears — it turns on (on/off switching is limited
by the "PID: on/off interval").

The **"PID: required power"** sensor shows the controller demand and **"Current power"**
shows what is actually switched on.

To hand control back to the boiler — select "By coolant" (or another mode) in the same
"Temperature control mode" entity.

### Auto-tuning (self-learning)

The **"PID: auto-tune"** button starts a relay method (Åström–Hägglund / Ziegler–Nichols):
for 2–6 hours the controller gently oscillates the temperature around the target (±0.4 °C),
measures the period and amplitude of the oscillations and computes Kp/Ki/Kd for the heat
loss and thermal inertia of your house.

- **Start/cancel** — the same button (pressing it again cancels);
- **Status** — the "PID: auto-tune" sensor: `running` / `done` / `failed`;
- **Safety**: tuning stops when the temperature drifts more than 2 °C from the target or on
  timeout (6 h) — the parameters are not changed in that case;
- new Kp/Ki/Kd are applied and saved automatically (visible in the entities).

It is recommended to run tuning in stable weather and not to touch the settings while it is
oscillating.

> The integration setup wizard (⋮ → Configure) is kept as an alternative way to configure
> the PID — but all the same parameters are available as entities.

## Dashboard panel

A ready dashboard with "Control / Weather-compensated / Thermostat / PID" sections —
in [docs/dashboard_zota.md](docs/dashboard_zota.md) (YAML is pasted into a manually
editable dashboard).

## Developer tools

- `tools/zota_probe.py` — CLI for live polling of the boiler:

  ```bash
  python tools/zota_probe.py --host 192.168.88.28 --cmd all       # info + data
  python tools/zota_probe.py --host 192.168.88.28 --cmd tmstat    # schedules
  python tools/zota_probe.py --host 192.168.88.28 --cmd watch --watch 10
  python tools/zota_probe.py --host 192.168.88.28 --cmd set-water --value 60
  ```

- `tools/pcap_extract.py` — parses pcap captures from MikroTik/Wireshark (TCP segment
  payloads to the module).
- `tests/test_protocol.py` — codec tests on real frames from the boiler.

## How it was made

The ZOTA LAN module protocol is undocumented. It was reverse-engineered from the ZOTA Net
app (`ru.vashkpi.zota` v2.11.4) and confirmed by live exchanges with a boiler (ZOTA Lux
9 kW). The full frame specification, bit masks and control limits — in
[docs/PROTOCOL.md](docs/PROTOCOL.md) (in Russian).

## Compatibility

- **ZOTA Lux** boiler family (firmware v5.4+) and **MK** with the **ZOTA LAN** module.
- GSM/Wi-Fi modules speak the same protocol, but the transport in the integration is built
  for the LAN module.

## License

MIT

---

# ZOTA Lux (ZOTA LAN) для Home Assistant

**[English](#zota-lux-zota-lan-for-home-assistant)** | Русский

Локальная интеграция для электрокотлов **ZOTA Lux** (и совместимых с модулем
**ZOTA LAN**) с полным управлением и мониторингом через Home Assistant.

- **Работает напрямую по локальной сети** с модулем ZOTA LAN (TCP 1977), без облака.
- Авторизация не требуется (при желании поддерживается ID котла + сетевой пароль).
- Протокол восстановлен из официального приложения ZOTA Net и проверен на живом
  котле — см. [docs/PROTOCOL.md](docs/PROTOCOL.md).

## Возможности

| Платформа | Сущности |
|---|---|
| `climate` | Контур отопления: заданная/текущая t теплоносителя, вкл/выкл |
| `number` | Мощность (кВт, шаг = номинал/3), заданные t теплоносителя (30–90 °C) и помещения (5–35 °C), погодозависимое (коэффициент, t помещения), коррекции датчиков воздуха/улицы, таймаут насоса, порог низкой t, расписания термостата (t и интервалы рабочего дня/выходного) |
| `select` | Режим термостата (выкл / рабочий день / выходной / неделя / общий), режим регулирования (жёсткий/мягкий) |
| `switch` | Котёл, погодозависимое регулирование, предупреждение о низкой t, постоянная работа насоса, задержка включения реле, датчик уровня воды, работа при t<0, контроль перегрева реле, регистрация GSM-номеров |
| `button` | Синхронизация часов котла с Home Assistant |
| `sensor` | t теплоносителя, t помещения, t улицы, уставка по погоде, текущая мощность (кВт), прошивка, номинальная мощность, часы котла |
| `binary_sensor` | Авария, нагрев, насос, перегревы, обрыв предохранителя, датчики, погодозависимое, внешнее отключение, аварийное реле |
| `event` | События аварий и предупреждений (для автоматизаций/уведомлений) |

## Установка

### Marketplace (рекомендуется)
1. *Настройки → Marketplace* → в правом верхнем углу **Add from link**.
2. Введите `andyfoxxx/zota-ha-plugin` (или полный URL `https://github.com/andyfoxxx/zota-ha-plugin`) → **Add**.
3. Откройте добавленный репозиторий → **Install** и перезапустите Home Assistant.

Обновления интеграции будут приходить через Marketplace автоматически.

### Вручную
Скопируйте `custom_components/zota_lux` в `config/custom_components/` вашего
Home Assistant и перезапустите его.

### Два репозитория
- **GitHub** (`andyfoxxx/zota-ha-plugin`) — публичное зеркало для Marketplace.
- **GitVerse** (`and_y/zota-ha-plugin`) — основной рабочий репозиторий.

## Настройка

1. *Настройки → Устройства и службы → Добавить интеграцию → ZOTA Lux (ZOTA LAN)*.
2. **Котёл находится автоматически** — автопоиск сканирует сеть на порт 1977
   и проверяет модуль протоколом (модель/мощность). Выберите его из списка.
3. Если автопоиск ничего не нашёл — укажите IP-адрес вручную (виден в меню
   котла «Сетевое подключение → Статус»). Порт по умолчанию `1977`.
4. ID котла и сетевой пароль — **необязательны**: локальные чтение/управление
   работают без них.

## ПИД-регулятор пошагово

ПИД позволяет держать температуру **по любому датчику Home Assistant**
(например, беспроводному датчику в комнате), управляя мощностью котла.
**Все настройки — прямо в устройстве котла**, никаких отдельных меню:

1. В устройстве «ZOTA Lux» найдите сущности «ПИД: …»:
   - **«ПИД: датчик температуры»** — выпадающий список всех температурных
     датчиков HA, выберите нужный;
   - **«ПИД: Kp / Ki / Kd»** и **«ПИД: интервал вкл/выкл»** — можно
     оставить по умолчанию (проверены симуляцией);
2. В сущности **«Способ регулирования температуры»** выберите
   **«PID-регулятор (датчик HA)»** — управление мощностью перейдёт к ПИД.
3. Задайте цель в **«Заданная температура (ПИД)»**.

ПИД каждые 30 секунд пересчитывает спрос и управляет котлом **уставкой
теплоносителя** (30–75 °C пропорционально спросу): у котла ZOTA Lux нет команды
принудительного нагрева, но уставку воды он держит сам, набирая нужные ступени.
При отсутствии спроса котёл выключается, при появлении — включается (переключения
режима «вкл/выкл» ограничены интервалом «ПИД: интервал вкл/выкл»).

Датчик **«ПИД: требуемая мощность»** показывает запрос регулятора, а
**«Текущая мощность»** — что реально включено.

Записи уставки теплоносителя ограничены по частоте, чтобы не дёргать ступени
котла (отдельно от «ПИД: интервал вкл/выкл», который защищает силовое реле):

- **«ПИД: интервал записи уставки»** — минимальная пауза между записями
  (по умолчанию 600 с);
- **«ПИД: быстрый интервал записи»** — пауза для изменений ≥ порога
  (по умолчанию 300 с; равен обычному интервалу — быстрой полосы нет);
- **«ПИД: порог большого изменения»** — какое изменение уставки считать
  «большим» (по умолчанию 2 °C).

Обратите внимание: сущность «Заданная температура теплоносителя», записанная
вручную из HA (UI/автоматизация), троттлингом не ограничивается.

Чтобы вернуть управление котлу — выберите «По теплоносителю» (или другой режим)
в той же сущности «Способ регулирования температуры».

### Автоподбор (самообучение)

Кнопка **«ПИД: автоподбор»** запускает реле-метод (Åström–Hägglund /
Зиглер–Никольс): регулятор 2–6 часов мягко раскачивает температуру вокруг
цели (±0.4 °C), измеряет период и амплитуду колебаний и сам вычисляет
Kp/Ki/Kd под теплопотери и инерционность дома.

- **Запуск/отмена** — та же кнопка (повторное нажатие отменяет);
- **Статус** — датчик «ПИД: автоподбор»: `running` / `done` / `failed`;
- **Безопасность**: подбор останавливается при уходе от цели более чем на 2 °C
  или по таймауту (6 ч) — параметры при этом не меняются;
- новые Kp/Ki/Kd применяются и сохраняются автоматически (видны в сущностях).

Рекомендуется запускать подбор при устойчивой погоде и не трогать настройки
во время раскачки.

> Мастер настроек интеграции (⋮ → Настройки) оставлен как альтернативный
> способ настроить ПИД — но все те же параметры доступны сущностями.

### Погодная компенсация (feedforward)

Кроме обратной связи, ПИД умеет **заранее** учитывать погоду: перед
похолоданием дом прогревается сильнее, при потеплении — не перегревается.

- **«ПИД: погодная компенсация»** — вкл/выкл;
- **«ПИД: источник погоды»** — прогноз погоды (met.no, встроен в HA) или
  текущий уличный датчик котла;
- **«ПИД: горизонт прогноза»** — за сколько часов смотреть прогноз
  (2–4 ч — типичное упреждение для тёплых полов, 0 = текущая температура);
- **«ПИД: коэффициент погодной компенсации»** — сколько ступеней добавлять
  на каждый градус разницы с балансом (по умолчанию 0.15);
- **«ПИД: балансная температура»** — уличная температура, при которой
  компенсации нет (по умолчанию 18 °C).

Коррекция ограничена ±1 ступень — прогноз может ошибаться, а компенсация
является надстройкой над ПИД, а не заменой его. Штатное «Погодозависимое»
регулирование котла при этом не использовать — два регулятора будут спорить.

Источники прогноза — любые погодные сущности HA. Доступно несколько
провайдеров (ставятся отдельно, наша интеграция их только использует):

| Провайдер | Установка | Ключ | Прогноз |
|---|---|---|---|
| Open-Meteo | встроен в HA | не нужен | почасовой |
| Яндекс.Погода (официальная) | HACS «Yandex Pogoda» | бесплатный на yandex.ru/pogoda/b2b/smarthome | почасовой, день/ночь, дневной |
| Google Weather | HACS safepay/ha_google_weather | API-ключ Google Cloud | 240 ч почасовой + 10 дней |
| rp5 | HACS konstantinhidirov/ha-rp5-weather | не нужен | почасовой (шаг 3/6 ч) |
| met.no | встроен в HA | — | почасовой (может отвечать 403 на запросы HA) |

Настройки источников:

- **«ПИД: погодная сущность»** — «Авто (первая рабочая)» или конкретная
  сущность, если доверяете какому-то провайдеру больше;
- **«ПИД: объединение источников»** — «первый рабочий источник» (по умолчанию),
  «среднее» или **«медиана»** по нескольким: консенсус устойчив к ошибке
  одного провайдера (±2 °C) и трим не скачет;
- если у провайдера нет почасового прогноза — берётся дневной (оценка
  серединой диапазона мин..макс за сутки);
- если ни одна сущность прогноза не даёт — компенсация переходит на текущую
  уличную температуру с датчика котла (предупреждение пишется в лог).

Состояние компенсации видно в сенсоре **«ПИД: погодная компенсация»**
(диагностика): прогнозная температура на горизонт, использованные источники,
режим и текущий трим.

## Панель дашборда

Готовый дашборд с секциями «Управление / Погодозависимое / Термостат / ПИД» —
в [docs/dashboard_zota.md](docs/dashboard_zota.md) (YAML вставляется в
ручную редактируемый дашборд).

## Инструменты разработчика

- `tools/zota_probe.py` — CLI для живого опроса котла:

  ```bash
  python tools/zota_probe.py --host 192.168.88.28 --cmd all       # info + data
  python tools/zota_probe.py --host 192.168.88.28 --cmd tmstat    # расписания
  python tools/zota_probe.py --host 192.168.88.28 --cmd watch --watch 10
  python tools/zota_probe.py --host 192.168.88.28 --cmd set-water --value 60
  ```

- `tools/pcap_extract.py` — разбор pcap-захвата с MikroTik/Wireshark
  (тела TCP-сегментов к модулю).
- `tests/test_protocol.py` — тесты кодека на реальных кадрах с котла.

## Как это сделано

Протокол модуля ZOTA LAN не документирован. Он восстановлен реверсом приложения
ZOTA Net (`ru.vashkpi.zota` v2.11.4) и подтверждён живыми обменами с котлом
(ZOTA Lux 9 кВт). Полная спецификация фреймов, битовых масок и границ
регулирования — в [docs/PROTOCOL.md](docs/PROTOCOL.md).

## Совместимость

- Котлы семейства **ZOTA Lux** (ПО v5.4+) и **MK** с модулем **ZOTA LAN**.
- Модули GSM/Wi-Fi говорят тем же протоколом, но транспорт в интеграции
  рассчитан на LAN-модуль.

## Лицензия

MIT
