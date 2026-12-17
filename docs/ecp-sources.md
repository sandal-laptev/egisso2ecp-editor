# Источники ЕЦП на сайте СФР

Официальный раздел: https://sfr.gov.ru/projects/edinaya_centralizovannaya_cifrovaya_platforma_v_socialnoj_sfere/

Локальная копия: `data/reference/sfr-ecp/files/` (38 файлов), тексты PDF: `data/reference/sfr-ecp/text/`, опись: `data/reference/sfr-ecp/inventory.json`.

## Кабинет поставщика информации
- Алгоритм формирования csv-файлов сведений о решениях — `Algoritmformirovaniyacsv-faylovsvedeniyoresheniyah1.pdf`
- Шаблон csv (пакет сведений о решениях) — `SHabloncsvpaketsosvedeniyamioresheniyah.csv` (107 колонок; совпадает с нашей схемой по составу и порядку)
- Пример заполнения шаблона — `Primerzapolneniyashablonacsvpaketasvedeniyoresheniyah1.csv` / `.xlsx`
- Руководство пользователя РСМСЗ для регионов — `RukovodstvopolzovatelyaRSMSZdlyaregionov.pdf`
- Методические рекомендации по работе в ЛК — `Met_rek_LK_RSMSZ.pdf`
- Методические рекомендации по размещению сведений через СМЭВ — `Met_rek_RSMSZSMEV.pdf`

## Классификатор МСЗ (КМСЗ)
- Классификатор мер социальной поддержки на 12.12.2026 — `Klassifikatormersotsialnoypodderjkina12-12-2026.xlsx`
- Методические рекомендации по формированию и ведению элементов КМСЗ — `Metodicheskie_rekomendatsii_KMSZ_11-2026.docx`
- Справочник параметров — `prilojeniekmetodicheskimrekomendatsiyamspravochnikparametrov.xlsx`
- Роли: «Поставщик информации КМСЗ», «Куратор ПИ», «Заявитель ТМСЗ»

## Реестр участников взаимодействия
- Руководство пользователя РУВ — `ruv19.pdf`

## Пять региональных мер
- Руководство по загрузке архивных назначений — `Zagruzka_arhivnyih_naznacheniyvGIS_ETSP_4-12.docx`
- Шаблон загрузки 5 мер — `SHablonzagruzki_5mer_tek-4-12.xlsx`
- Клиентское обслуживание ОНМСЗ — `RP_KO_dlya_promyishlennoy_ekspluatatsii_Reg_Meryi.pdf`
- Компонент назначения локальных мер — `RukovodstvopolzovatelyaAPSO4kv-2026_4-12.zip`
- Выплаты ОНМСЗ — `RPVyiplatyiONMSZ_V-5.pdf`

## Социальный контракт, банки данных, соцобслуживание
- `RP_SK.pdf`, `Vyinesenie_reshenie_napredostavlenie_SK.pdf`
- Банки данных: ВОВ, ветеранов труда, радиация, узники, сироты, многодетные
- `RP_SDU.pdf`, `RP_LK_SDU.pdf`, `RP_KO_SDU.pdf`, `RP_VSSO_25-09.pdf`, `RP_Akkreditatsiya.pdf`
- Шаблон загрузки фактов СО — `SHablonzagruzkifaktovSO_v1-1.xlsx`

## Что выяснилось из методички СМЭВ (важное для наших полей)
- `КодМСЗ` — код типовой МСЗ по КМСЗ ЕЦП, 6 знаков; ТМСЗ должна быть зарегистрирована у ОНМСЗ в РУВ.
- `КодЛМСЗ` — UUID локальной меры в информационной системе ОНМСЗ.
- `КатегорияПолучателяЛокальная` — код локальной категории по КМСЗ, **19 знаков**.
- `ОснованиеРешения` — справочник «Тип назначения услуги»: `1` по заявлению, `2` проактивно, `3` беззаявительно. Для `1` обязателен `ИДЗаявления` (кроме исторических сведений с `ПризнакИсторическихДанных=true`).
- XML для СМЭВ: структура `ЭДСФР → МСЗСЗ (заявления) / МСЗСР (решения) / МСЗСФВ (факты выплат)`.
- Отдельные рекомендации по заполнению полей: раздел 5.1.1 (решение о назначении), 5.5.1 (исторические сведения), 6.1.1 (факт выплаты).

**Расхождение для проверки:** в ЕСНСИ-справочнике 23751 сейчас только `1` и `3`, а методичка СМЭВ допускает ещё `2 - Проактивно`.
