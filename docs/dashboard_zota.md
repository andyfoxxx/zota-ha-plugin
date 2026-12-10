# Панель котельной ZOTA

Единая панель управления (вид «Секции»): **все регулировки в одном месте** —
режим регулирования, ПИД, погодозависимое, термостат и настройки котла.

> Страница устройства в Home Assistant жёстко типизирована — собрать
> произвольные карточки «внутри устройства» нельзя. Поэтому панель сделана
> дашбордом, привязанным к устройству.

## Как добавить

1. **Дашборды → + → Создать дашборд** (например, «Котельная»).
2. **⋮ → Редактировать дашборд → ⋮ → Редактировать вручную (Raw)**.
3. Вставьте YAML ниже → Сохранить.

---

```yaml
type: sections
max_columns: 3
title: Котельная ZOTA
sections:
  - type: grid
    title: Регулирование
    cards:
      - type: entities
        title: Способ регулирования температуры
        entities:
          - entity: select.boilernaia_zota_lux_sposob_regulirovaniia_temperatury
            name: Режим
      - type: thermostat
        entity: climate.zota_lux_otoplenie
      - type: entities
        title: Уставки
        entities:
          - entity: number.zota_lux_zadannaia_temperatura_teplonositelia
            name: Теплоноситель
          - entity: number.zota_lux_zadannaia_temperatura_pomeshcheniia
            name: Помещение
          - entity: number.boilernaia_zota_lux_moshchnost
            name: Мощность
          - entity: switch.boilernaia_zota_lux_kotel
            name: Котёл
  - type: grid
    title: PID-регулятор
    cards:
      - type: entities
        entities:
          - entity: number.pid_reguliator_zadannaia_temperatura_pid
            name: Заданная температура
          - entity: select.boilernaia_zota_lux_pid_datchik_temperatury
            name: Датчик
          - entity: sensor.pid_reguliator_pid_trebuemaia_moshchnost
            name: Требуемая мощность
          - entity: sensor.boilernaia_zota_lux_tekushchaia_moshchnost
            name: Текущая мощность
      - type: entities
        title: Настройки ПИД
        entities:
          - entity: number.boilernaia_zota_lux_pid_kp_proportsionalnaia
            name: Kp
          - entity: number.boilernaia_zota_lux_pid_ki_integralnaia
            name: Ki
          - entity: number.boilernaia_zota_lux_pid_kd_proizvodnaia
            name: Kd
          - entity: number.boilernaia_zota_lux_pid_interval_smeny_stupeni
            name: Интервал смены ступени
  - type: grid
    title: Погодозависимое
    cards:
      - type: entities
        entities:
          - entity: switch.boilernaia_zota_lux_pogodozavisimoe_regulirovanie
            name: Включено (через режим)
          - entity: number.boilernaia_zota_lux_pogodozavisimoe_koeffitsient
            name: Коэффициент
          - entity: number.boilernaia_zota_lux_pogodozavisimoe_zadannaia_t_pomeshcheniia
            name: Заданная t помещения
          - entity: sensor.zota_lux_ustavka_po_pogode
            name: Уставка по погоде
  - type: grid
    title: Термостат
    cards:
      - type: entities
        title: Расписание
        entities:
          - entity: select.zota_lux_rezhim_termostata
            name: Режим
          - entity: number.boilernaia_zota_lux_termostat_rabochii_den_temperatura
            name: Рабочий день: t
          - entity: number.boilernaia_zota_lux_termostat_rabochii_den_nachalo_1
            name: Начало 1
          - entity: number.boilernaia_zota_lux_termostat_rabochii_den_konets_1
            name: Конец 1
          - entity: number.boilernaia_zota_lux_termostat_rabochii_den_nachalo_2
            name: Начало 2
          - entity: number.boilernaia_zota_lux_termostat_rabochii_den_konets_2
            name: Конец 2
          - entity: number.boilernaia_zota_lux_termostat_vykhodnoi_temperatura
            name: Выходной: t
          - entity: number.boilernaia_zota_lux_termostat_vykhodnoi_nachalo
            name: Начало
          - entity: number.boilernaia_zota_lux_termostat_vykhodnoi_konets
            name: Конец
  - type: grid
    title: Настройки котла
    cards:
      - type: entities
        title: Насос и защита
        entities:
          - entity: switch.boilernaia_zota_lux_nasos_postoiannaia_rabota
            name: Насос: постоянная работа
          - entity: number.zota_lux_taimaut_nasosa
            name: Таймаут насоса
          - entity: switch.boilernaia_zota_lux_preduprezhdenie_o_nizkoi_temperature
            name: Предупреждение о низкой t
          - entity: number.zota_lux_porog_nizkoi_temperatury
            name: Порог низкой t
          - entity: select.boilernaia_zota_lux_rezhim_regulirovaniia
            name: Режим регулирования (жёсткий/мягкий)
      - type: entities
        title: Датчики и прочее
        entities:
          - entity: number.boilernaia_zota_lux_korrektsiia_datchika_vozdukha
            name: Коррекция датчика воздуха
          - entity: number.boilernaia_zota_lux_korrektsiia_datchika_ulitsy
            name: Коррекция датчика улицы
          - entity: switch.boilernaia_zota_lux_zaderzhka_vkliucheniia_rele
            name: Задержка включения реле
          - entity: switch.boilernaia_zota_lux_datchik_urovnia_vody
            name: Датчик уровня воды
          - entity: switch.boilernaia_zota_lux_rabota_pri_t_teplonositelia_nizhe_0
            name: Работа при t < 0
          - entity: switch.boilernaia_zota_lux_kontrol_peregreva_rele
            name: Контроль перегрева реле
          - entity: button.boilernaia_zota_lux_sinkhronizirovat_vremia
            name: Синхронизировать время
```
