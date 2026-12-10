# Протокол модуля ZOTA LAN (ZOTA Lux) — рабочая документация

> Статус: **подтверждено и проверено на живом котле** (ZOTA Lux 9 кВт, ПО платы 0x0560,
> модуль ZOTA LAN 192.168.88.28:1977). Источник: реверс приложения ZOTA Net
> (`ru.vashkpi.zota` v2.11.4, jadx/androguard) + живые обмены (`tools/zota_probe.py`).

## 1. Транспорт

| Параметр | Значение |
|---|---|
| TCP-порт модуля | **1977** (единственный открытый) |
| Режим | чистый request-response, без баннера; мусор игнорируется |
| Авторизация | опциональна! Локальные GET/SET работают без авторизации; AUTH_REQUEST поддерживается |
| Облако | `control.zota.ru:81` (ASP.NET Core, Bearer-токен, `/api/Boilers/*`) — для fallback |
| Кадры | могут «склеиваться» в TCP-потоке — делить по Length |

## 2. Формат кадра

Все целые — **little-endian u16** (Helper.read16/write16 инвертируют байты на
LE-устройствах; Read32/Write32 — u32 LE).

| Смещение | Поле | Описание |
|---|---|---|
| 0 | link_type | 0 = FRM_AUTHORIZATION, 1 = FRM_BOILER, 2 = FRM_SERVER |
| 2 | request_op | 0 = FRM_REQUEST, 1 = FRM_REPLY, 2 = FRM_COMMAND, 3 = FRM_NOTIFICATION, 4 = FRM_NOP |
| 4 | length | длина payload, байт |
| 6 | payload | length байт |

Полная длина кадра = `length + 6` (поле `FRAME_HEADER.SIZE = 6`).

### 2.1. Запрос команды (payload)

```
u16 cmd_type | параметры...
```

| Код | Команда | Параметры запроса | Length |
|---|---|---|---|
| 0 | GET_BOILER_INFO | — | 2 |
| 1 | GET_BOILER_DATA | — | 2 |
| 2 | SET_AIR | u16 t воздуха (5..35 °C) | 4 |
| 3 | SET_WATER | u16 t теплоносителя (30..90 °C) | 4 |
| 4 | SET_POWER | u16 ступени (0..3) | 4 |
| 5 | SET_MISC_CFG | u8 битовая маска | 3 |
| 6 | SET_DATE_TIME | 6×u8: с, мин, ч, д, мес, год−2000 | 8 |
| 7 | SET_WEATHER_CFG | u8 coeff (0..60), u8 t воздуха (5..35) | 4 |
| 8 | SET_PUMP_TOUT | u16 минуты (0..60) | 4 |
| 9 | SET_TCORR | i8 корр. воздуха, i8 корр. улицы | 4 |
| 10 | SET_LOW_TWAT_WARN | u8 enable, u8 t (0..90) | 4 |
| 11 | GET_TMSTAT | — | 2 |
| 12 | SET_TMSTAT | структура LuxThermostat (10 байт) | 12 |

Пример: `SET_WATER 60` → `01 00 00 00 04 00 03 00 3c 00`.

### 2.2. Ответ на команду (payload)

```
u16 req_code | u16 rep_code | данные...
```

`rep_code` (`CMD_RESPONSE`): 0 = RES_OK, 1 = RES_INVALID_ARG, 2 = RES_UNSUP_CMD,
3 = RES_ACCESS_DENIED, 4 = RES_FAILED, 5 = RES_SENSLESS_CMD (100/101 — только клиентские
RES_TIMEOUT/RES_SOCKET_CLOSED).

Пример: `GET_BOILER_DATA` ответ → `01 00 01 00 29 00 | 01 00 00 00 | <37 байт Data>`.

### 2.3. Авторизация (опциональна)

Запрос (link=0, op=0, length=12):

| Поле | Тип | Значение |
|---|---|---|
| AuthType | u16 | 0 = AUTH_WITH_NUM |
| DevType | u16 | тип клиента: 0 Android, 1 iOS, 2 Windows, 3 Desktop, 4 Web |
| Serial | u32 | ID котла (меню «Информация») |
| Password | u32 | сетевой пароль (меню «Задать пароль») |

Ответ (link=0, op=1, length=4): `u16 AuthType, u16 AuthResult`
(0 = AUTH_OK, 1 = AUTH_FAILED).

### 2.4. Прочие кадры

- **NOP** (link=1, op=4, length=0) — keepalive, игнорировать.
- **NOTIFICATION** (link=1, op=3, length=12) — события котла:
  `u16 notify_type (0/1), u16 errors, u16 warnings, 6×u8 datetime`.
- **SERVER NOTIFY** (link=2, op=3) — уведомления облачного релея
  (`SRV_NOTIFY`: 0 DEVICE_ONLINE, 1 DEVICE_OFFLINE, 2 DEVICE_BUSY, 3 ACCESS_DENIED).

## 3. GET_BOILER_INFO — данные (5 байт для Lux)

| Поле | Тип | Значение |
|---|---|---|
| model_code | u8 | код модели |
| power | u16 | номинальная мощность × 2 (18 → 9.0 кВт) |
| version_main_board | u16 | версия ПО основной платы (0x0560 и т.п.) |
| *(+version_power_board u16 — в других семействах, всего 7 байт)* | | |

## 4. GET_BOILER_DATA — структура `frames.Data` (37 байт)

| # | Поле | Тип | Пример | Описание |
|---|---|---|---|---|
| 0 | version | u8 | 2 | версия структуры |
| 1 | t_water | i16 | 48 | t теплоносителя, °C |
| 3 | t_air | i16 | 22 | t помещения, °C |
| 5 | t_o_air | i16 | −11 | t улицы, °C |
| 7 | errors | u16 | 0 | маска ошибок |
| 9 | warnings | u16 | 0 | маска предупреждений |
| 11 | power_cur | u8 | 1 | активных ступеней |
| 12 | power_ust | u8 | 3 | задано ступеней (0..3) |
| 13 | water_ust | u8 | 60 | заданная t теплоносителя, °C |
| 14 | air_ust | u8 | 27 | заданная t помещения, °C |
| 15 | weather_ust | u8 | 51 | расчётная t по погоде, °C |
| 16 | week_day | u8 | 5 | день недели (1 = вс) |
| 17 | datetime | 6×u8 | | с, мин, ч, д, мес, год−2000 |
| 23 | limits | u8 | 5 | граница коррекции tCorr |
| 24 | pump_off_tout | u8 | 0 | таймаут насоса, мин |
| 25 | weather_coeff | u8 | 11 | коэффициент погодозависимого |
| 26 | weather_air_ust | u8 | 26 | уставка t воздуха для погоды |
| 27 | water_warn_enable | u8 | 1 | порог низкой t включён |
| 28 | water_warn_low | u8 | 18 | порог низкой t, °C |
| 29 | tcorr_air | i8 | 1 | коррекция датчика воздуха |
| 30 | tcorr_o_air | i8 | −5 | коррекция датчика улицы |
| 31 | outputs | u8 | 0x05 | выходы (см. маски) |
| 32 | states | u8 | 0x02 | состояния |
| 33 | misc | u8 | 0x39 | настройки |
| 34 | thermo_mode | u8 | 0 | режим термостата |
| 35 | thermo_active | u8 | 0 | термостат активен |
| 36 | thermo_air | u8 | 255 | t по термостату (255 = нет) |

### Маски битов

**errors (u16):** 0x01 перегрев теплоносителя · 0x02 обрыв предохранителя ·
0x04 неисправность датчика воды · 0x08 низкий уровень воды · 0x10 перегрев реле ·
0x20 критический перегрев

**warnings (u16):** 0x01 низкая t воды · 0x02 неисправность датчика улицы

**outputs (u8):** 0x01 насос · 0x02 ТЭН1 · 0x04 ТЭН2 · 0x08 ТЭН3 · 0x10 аварийное реле

**states (u8):** 0x01 внешнее отключение · 0x02 погодозависимое активно

**misc (u8):** 0x01 use_on_delay · 0x02 тонкая регулировка (SOFT) · 0x04 add/del номеров ·
0x08 датчик уровня · 0x10 работа при t<0 · 0x20 контроль перегрева реле

## 5. GET_TMSTAT — структура `frames.LuxThermostat` (10 байт)

| Поле | Тип | Описание |
|---|---|---|
| version | u8 | версия структуры |
| mode | u8 | 0 NU (выкл), 1 WORKDAY, 2 HOLIDAY, 3 WEEK, 4 TOTAL |
| программа «рабочий день» | 2 × (u8 begin, u8 end) + u8 tAir | интервалы в часах |
| программа «выходной» | 1 × (u8 begin, u8 end) + u8 tAir | интервалы в часах |

Пример: `01 00 | 09 10 17 06 18 | 17 06 18` → версия 1, режим NU,
рабочий день: 24 °C в 9–16 и 23–6; выходной: 24 °C в 23–6.

## 6. Границы регулирования (`frames.Define$TempDef` / `TimeDef`)

| Параметр | Мин | Шаг | Макс |
|---|---|---|---|
| t помещения (AIR) | 5 | 1 | 35 |
| t теплоносителя (WATER) | 30 | 1 | 90 |
| мощность (POWER, ступени) | 0 | 1 | 3 |
| таймаут насоса, мин | 0 | 1 | 60 |
| порог низкой t, °C | 0 | 1 | 90 |
| coeff погодозависимого | 0 | 1 | 60 |
| уставка воздуха погоды | 5 | 1 | 35 |

## 7. Живой пример обмена

```
-> GET_BOILER_DATA  01 00 00 00 02 00 01 00
<- ответ            01 00 01 00 29 00 01 00 00 00 02 30 00 16 00 f5 ff ...
                    link=1 op=1 len=41, req=1 rep=0 (RES_OK), Data: tводы=48 tвозд=22 tул=-11

-> SET_WATER 60     01 00 00 00 04 00 03 00 3c 00
<- ответ            01 00 01 00 04 00 03 00 00 00   (req=3 rep=0 OK)
```

## 8. Коды аварий (таблица 4 паспорта модуля LAN)

Паспорт перечисляет ~20 push-уведомлений; в протоколе Lux они кодируются
битовыми масками `errors`/`warnings` (см. §4) плюс события уведомлений
(link=1, op=3). Сопоставление push-сообщений приложения и битов:

| Push (паспорт) | Бит |
|---|---|
| Критический перегрев теплоносителя | errors 0x20 |
| Перегрев теплоносителя | errors 0x01 |
| Перегрев силовых реле | errors 0x10 |
| Обрыв термопредохранителя/предохранителя | errors 0x02 |
| Отсутствие теплоносителя / низкий уровень | errors 0x08 |
| Низкая температура теплоносителя | warnings 0x01 |
| Неисправен датчик теплоносителя | errors 0x04 |
| Неисправен датчик уличной температуры | warnings 0x02 |
| Отключение/подключение электричества, отключение насоса | события NOTIFICATION |

## 9. Облачный API (fallback)

```
POST http://control.zota.ru:81/Token          (grant_type=password → Bearer)
GET  /api/Boilers/GetBoilers                  GET  /api/Boilers/GetBoilerData
GET  /api/Boilers/GetBoilerHistory            GET  /api/Boilers/GetBoilerServer
POST /api/Boilers/Edit                        POST /api/Boilers/Delete
/api/Account/{Register,RegisterExternal,ForgotPassword,ResetPassword,
              RemoveAccount,UpdateDeviceToken,SendSupportEmail,ObtainLocalAccessToken}
```

Ответы: `{"Result": <код>, "Messages": [...]}`, сервер — Kestrel (ASP.NET Core),
`www-authenticate: Bearer`.
