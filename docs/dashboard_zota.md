# Панель котельной ZOTA

Готовый дашборд (вид «Секции») с панелями: Управление / Погодозависимое /
Термостат / PID-регулятор.

## Как добавить

1. В Home Assistant: **Дашборды → + → Создать дашборд** (или откройте существующий).
2. На дашборде: **⋮ → Редактировать дашборд → ⋮ → Редактировать вручную (Raw)**.
3. Вставьте содержимое файла `dashboard_zota.yaml` (ниже) и сохраните.

Если какая-то сущность не найдена (имена могли измениться при переименовании
устройства) — замените её ID, выбрав нужную сущность в редакторе.

---

```yaml
type: sections
max_columns: 4
title: Котельная ZOTA
sections:
  - type: grid
    title: Управление
    cards:
      - type: thermostat
        entity: climate.zota_lux_otoplenie
      - type: entities
        entities:
          - entity: select.boilernaia_zota_lux_sposob_regulirovaniia_temperatury
            name: Способ регулирования
          - entity: number.zota_lux_zadannaia_temperatura_teplonositelia
          - entity: number.zota_lux_zadannaia_temperatura_pomeshcheniia
          - entity: number.boilernaia_zota_lux_moshchnost
          - entity: switch.boilernaia_zota_lux_kotel
        title: Параметры
  - type: grid
    title: Погодозависимое регулирование
    cards:
      - type: entities
        entities:
          - entity: switch.boilernaia_zota_lux_pogodozavisimoe_regulirovanie
            name: Включено
          - entity: number.boilernaia_zota_lux_pogodozavisimoe_koeffitsient
          - entity: number.boilernaia_zota_lux_pogodozavisimoe_zadannaia_t_pomeshcheniia
          - entity: binary_sensor.zota_lux_pogodozavisimoe_regulirovanie
            name: Активно сейчас
          - entity: sensor.zota_lux_ustavka_po_pogode
  - type: grid
    title: Термостат
    cards:
      - type: entities
        entities:
          - entity: select.zota_lux_rezhim_termostata
            name: Режим
          - entity: number.boilernaia_zota_lux_termostat_rabochii_den_temperatura
          - entity: number.boilernaia_zota_lux_termostat_rabochii_den_nachalo_1
          - entity: number.boilernaia_zota_lux_termostat_rabochii_den_konets_1
          - entity: number.boilernaia_zota_lux_termostat_rabochii_den_nachalo_2
          - entity: number.boilernaia_zota_lux_termostat_rabochii_den_konets_2
          - entity: number.boilernaia_zota_lux_termostat_vykhodnoi_temperatura
          - entity: number.boilernaia_zota_lux_termostat_vykhodnoi_nachalo
          - entity: number.boilernaia_zota_lux_termostat_vykhodnoi_konets
        title: Расписание
  - type: grid
    title: PID-регулятор
    cards:
      - type: entities
        entities:
          - entity: number.pid_reguliator_zadannaia_temperatura_pid
            name: Заданная температура
          - entity: sensor.pid_reguliator_pid_trebuemaia_moshchnost
            name: Требуемая мощность
          - entity: sensor.boilernaia_zota_lux_tekushchaia_moshchnost
            name: Текущая мощность
        title: ПИД
      - type: markdown
        content: >
          Настройка: **Настройки → Устройства и службы → ZOTA Lux → ⋮ →
          Настройки** — выбор датчика температуры и коэффициентов Kp/Ki/Kd.
          Активация: «Способ регулирования» → «PID-регулятор (датчик HA)».
```
