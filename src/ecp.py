"""ЕЦП СФР — подготовка csv-пакета сведений о решениях.

Схема и правила взяты из методички `Met_rek_LK_RSMSZ.pdf` (раздел 8.1.5–8.1.7)
и `Algoritmformirovaniyacsv-faylovsvedeniyoresheniyah1.pdf`.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import uuid
import xml.etree.ElementTree as ET
from datetime import datetime, date
from pathlib import Path

from src import classifiers, kmsz_rules, storage

BASE_DIR = Path(__file__).resolve().parent.parent  # корень проекта (src/..)
SCHEMA_PATH = BASE_DIR / "ecp_schema.json"
DICT_PATH = BASE_DIR / "ecp_dictionaries.json"
STORE_PATH = Path(
    os.environ.get("WEBFIOSPLIT_ECP_STORE", str(BASE_DIR / "data" / "ecp_store.json"))
)

GUID_RE = re.compile(
    r"^(\{)?[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}(\})?$"
)
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
DATETIME_RE = re.compile(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2})?$")
INT_RE = re.compile(r"^-?\d+$")
DEC_RE = re.compile(r"^-?\d+(?:\.\d+)?$")
SNILS_RE = re.compile(r"^\d{3}-\d{3}-\d{3} \d{2}$")

TYPE_BLOCKS = {
    "3": "3.11.1",
    "4": "3.11.2",
    "5": "3.11.3",
    "6": "3.11.3",
    "7": "3.11.4",
    "8": "3.11.5",
    "9": "3.11.5",
    "10": "3.11.6",
    "11": "3.11.7",
    "12": "3.11.8",
    "1": "3.11.9",
}

TYPE_PERIOD_GROUP = {
    "3": "3.11.1.6",
    "8": "3.11.5.4",
    "9": "3.11.5.4",
    "10": "3.11.6.2",
    "11": "3.11.7.2",
}

TYPE_REQUIRED = {
    "3": [
        "Решение_СведенияОНазначении_ОснованиеРешения",
        "Решение_СведенияОНазначении_ФормаПредоставления",
        "Решение_СведенияОНазначении_ПериодичностьПредоставления",
        "Решение_СведенияОНазначении_ИсточникФинансирования",
        "Решение_СведенияОНазначении_КодРегиона",
        "Решение_СведенияОНазначении_ЛМСЗ",
        "Решение_СведенияОНазначении_КатегорияПолучателяЛокальная",
    ],
    "4": ["Решение_СведенияОбОтказе_ПричинаОтказа"],
    "5": [
        "Решение_СведенияОПриостПрекращ_ИДМеры",
        "Решение_СведенияОПриостПрекращ_ДатаПриостПрекращ",
    ],
    "6": [
        "Решение_СведенияОПриостПрекращ_ИДМеры",
        "Решение_СведенияОПриостПрекращ_ДатаПриостПрекращ",
    ],
    "7": [
        "Решение_СведенияОбАннулировании_ИДМеры",
        "Решение_СведенияОбАннулировании_ПричинаОтмены",
    ],
    "8": [
        "Решение_СведенияОВозобновлении_ИДМеры",
        "Решение_СведенияОВозобновлении_ДатаПриостПрекращ",
        "Решение_СведенияОВозобновлении_ДатаВозобновления",
    ],
    "9": [
        "Решение_СведенияОВозобновлении_ИДМеры",
        "Решение_СведенияОВозобновлении_ДатаПриостПрекращ",
        "Решение_СведенияОВозобновлении_ДатаВозобновления",
    ],
    "10": ["Решение_СведенияОбИндексации_ИДМеры"],
    "11": ["Решение_СведенияОбИзменении_ИДМеры"],
    "12": ["Решение_СведенияОПродлении_ИДМеры"],
    "1": ["Решение_СведенияОбОтсутствииРешения_БезРешения"],
}

# Обязательные поля внутри повторяющихся групп (проверяются по вхождениям повтора,
# а не по верхнему уровню).
REPEAT_REQUIRED = {
    "5": {"3.11.3.3": ["Решение_СведенияОПриостПрекращ_ПричинаПрекращПриост"]},
    "6": {"3.11.3.3": ["Решение_СведенияОПриостПрекращ_ПричинаПрекращПриост"]},
}

REPEAT_TITLES = {
    "3.11.1.6": "Периоды назначения",
    "3.11.1.7": "Связанные лица",
    "3.11.3.3": "Причины приостановки/прекращения",
    "3.11.5.4": "Периоды возобновления/восстановления",
    "3.11.6.2": "Периоды индексации",
    "3.11.7.2": "Периоды изменения",
    "3.11.7.3": "Ошибочные периоды при изменении",
    "3.13.10": "Перечень ТРУ",
}

BASE_REQUIRED = [
    "ПоставщикИнформации",
    "Решение_ТипДокумента",
    "Решение_Получатель_СНИЛС",
    "Решение_РеквизитыРешения_НомерРешения",
    "Решение_РеквизитыРешения_ДатаРешения",
    "Решение_КодМСЗ",
    "Решение_ТипДействия",
]

GROUP_SETTING_COLUMNS = [
    "ПоставщикИнформации",
    "Решение_ОНМСЗ_ИдентификаторОНМСЗ",
    "Решение_ОНМСЗ_РеквизитыОНМСЗ_ИНН",
    "Решение_ОНМСЗ_РеквизитыОНМСЗ_КПП",
    "Решение_ОНМСЗ_РеквизитыОНМСЗ_ОГРН",
    "Решение_КодМСЗ",
    "Решение_ТипДействия",
    "Решение_СведенияОНазначении_ОснованиеРешения",
    "Решение_СведенияОНазначении_ФормаПредоставления",
    "Решение_СведенияОНазначении_ПериодичностьПредоставления",
    "Решение_СведенияОНазначении_ИсточникФинансирования",
    "Решение_СведенияОНазначении_КодРегиона",
    "Решение_СведенияОНазначении_ОКТМО",
    "Решение_СведенияОНазначении_ЛМСЗ",
    "Решение_СведенияОНазначении_КатегорияПолучателяЛокальная",
    "Решение_СведенияОНазначении_КодЛокальнойКатегории",
    "Решение_КодЛМСЗ",
]

SCENARIO_TEMPLATES = {
    "opeka": {
        "kind": "money",
        "doc_type": "3",
        "settings": {
            "Решение_ТипДействия": "1",
            "Решение_СведенияОНазначении_ОснованиеРешения": "1",
            "Решение_СведенияОНазначении_ФормаПредоставления": "1",
            "Решение_СведенияОНазначении_ПериодичностьПредоставления": "2",
        },
    },
    "pensii": {
        "kind": "money",
        "doc_type": "3",
        "settings": {
            "Решение_ТипДействия": "1",
            "Решение_СведенияОНазначении_ОснованиеРешения": "1",
            "Решение_СведенияОНазначении_ФормаПредоставления": "1",
            "Решение_СведенияОНазначении_ПериодичностьПредоставления": "2",
        },
    },
    "izmenenie-indeksaciya-prodlenie": {
        "kind": "money",
        "doc_type": "11",
        "settings": {"Решение_ТипДействия": "9"},
    },
    "priostanovka-prekrashenie": {
        "kind": "money",
        "doc_type": "6",
        "settings": {"Решение_ТипДействия": "4"},
    },
    "otkaz": {
        "kind": "money",
        "doc_type": "4",
        "settings": {"Решение_ТипДействия": "2"},
    },
    "certifikat-es": {
        "kind": "certificate",
        "doc_type": "3",
        "settings": {
            "Решение_ТипДействия": "1",
            "Решение_СведенияОНазначении_ФормаПредоставления": "7",
        },
    },
    "naturalnaya-usluga": {
        "kind": "natural",
        "doc_type": "3",
        "settings": {
            "Решение_ТипДействия": "1",
            "Решение_СведенияОНазначении_ФормаПредоставления": "2",
        },
    },
    "istoricheskie-svedeniya": {
        "kind": "money",
        "doc_type": "3",
        "historical": True,
        "settings": {
            "Решение_ТипДействия": "1",
            "Решение_СведенияОНазначении_ФормаПредоставления": "1",
        },
    },
    "zayavleniya": {
        "kind": "money",
        "doc_type": "3",
        "settings": {"Решение_ТипДействия": "1"},
    },
    "fakty-vyplat": {
        "kind": "money",
        "doc_type": "3",
        "settings": {"Решение_ТипДействия": "1"},
    },
}


MEASURE_KINDS = [
    ("money", "Денежная"),
    ("service", "Услуга"),
    ("natural", "Натуральная"),
    ("certificate", "Сертификат"),
    ("benefit", "Льгота"),
]
NON_MONEY_KINDS = {"service", "natural", "certificate", "benefit"}

CERT_REQUIRED = [
    "Решение_СведенияОбЭлектронныхСертификатах_ВыпускСертификата_ДатаНачалаДействияЭС",
    "Решение_СведенияОбЭлектронныхСертификатах_ВыпускСертификата_НомерКартыМИР",
    "Решение_СведенияОбЭлектронныхСертификатах_ВыпускСертификата_ТипCертификата",
    "Решение_СведенияОбЭлектронныхСертификатах_ВыпускСертификата_КодПрограммыЭС",
    "Решение_СведенияОбЭлектронныхСертификатах_ВыпускСертификата_КодБюджетнойКлассификации",
    "Решение_СведенияОбЭлектронныхСертификатах_ВыпускСертификата_НомерЛицевогоСчетаОНМСЗ",
]

COMMON_PREFIXES = ("3.2", "3.3", "3.4", "3.5", "3.6", "3.7", "3.8", "3.9", "3.10", "3.12")

AUTO_COLUMNS = {
    "ИДПакета",
    "КоличествоЗаписей",
    "Решение_ИДЗаписи",
    "Решение_РеквизитыРешения_ТехническиеДатаВремя",
}


def load_schema():
    data = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    elements = data["elements"]
    by_num = {e["num"]: e for e in elements}
    by_csv = {e["csv"]: e for e in elements if e["csv"]}
    leaves = [e for e in elements if e["csv"]]
    columns = [e["csv"] for e in leaves]
    repeats = data.get("repeats", [])
    return {
        "elements": elements,
        "by_num": by_num,
        "by_csv": by_csv,
        "leaves": leaves,
        "columns": columns,
        "repeats": repeats,
    }


def load_dictionaries():
    try:
        data = json.loads(DICT_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {"options": {}, "classifiers": {}}
    # Типы документов всегда берём из актуального классификатора, если он загружен.
    live = classifiers.options("Решение_ТипДокумента")
    if live:
        data.setdefault("options", {})["Решение_ТипДокумента"] = [
            {"value": item["value"], "label": item["label"]} for item in live
        ]
    return data


def new_guid() -> str:
    return str(uuid.uuid4())


def clean_cell(value) -> str:
    text = "" if value is None else str(value)
    text = text.strip()
    if text.startswith("=") and '"' in text:
        text = text[1:].strip().strip('"')
    return text


def normalize_snils(value) -> str:
    text = clean_cell(value)
    if not text:
        return ""
    digits = re.sub(r"\D", "", text)
    if 0 < len(digits) < 11:
        digits = digits.zfill(11)
    if len(digits) == 11:
        return f"{digits[:3]}-{digits[3:6]}-{digits[6:9]} {digits[9:11]}"
    return text


def fix_snils_in_store(store: dict) -> bool:
    """Нормализует СНИЛС в уже накопленных записях (добивает ведущие нули)."""
    fields = (
        "Решение_Получатель_СНИЛС",
        "Решение_СведенияОНазначении_СвязанноеЛицо_СНИЛС",
    )
    changed = False
    for _code, group in (store.get("groups") or {}).items():
        for rec in group.get("records") or []:
            rec_fields = rec.get("fields") or {}
            for col in fields:
                old_val = rec_fields.get(col)
                if not old_val:
                    continue
                new_val = normalize_snils(old_val)
                if new_val and new_val != old_val:
                    rec_fields[col] = new_val
                    changed = True
            for occs in (rec.get("repeats") or {}).values():
                for occ in occs:
                    for col in fields:
                        old_val = occ.get(col)
                        if not old_val:
                            continue
                        new_val = normalize_snils(old_val)
                        if new_val and new_val != old_val:
                            occ[col] = new_val
                            changed = True
    return changed


def parse_date(value) -> str:
    """Приводит дату из выгрузки к ГГГГ-ММ-ДД; несуществующие даты → пусто."""
    text = clean_cell(value)
    if not text:
        return ""
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})(?:[ T].*)?$", text)
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        try:
            date(y, mo, d)
        except ValueError:
            return ""
        return f"{y:04d}-{mo:02d}-{d:02d}"
    m = re.match(r"^(\d{1,2})[.\-/](\d{1,2})[.\-/](\d{4})(?:[ T].*)?$", text)
    if m:
        dd, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        try:
            date(y, mo, dd)
        except ValueError:
            return ""
        return f"{y:04d}-{mo:02d}-{dd:02d}"
    m = re.match(r"^(\d{4})(\d{2})(\d{2})$", text)
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        try:
            date(y, mo, d)
        except ValueError:
            return ""
        return f"{y:04d}-{mo:02d}-{d:02d}"
    return ""


def parse_datetime(value) -> str:
    """Приводит дату/дату-время из выгрузки к формату ГГГГ-ММ-ДДTЧЧ:ММ:СС.

    Несуществующие даты и недопустимое время → пусто.
    """
    text = clean_cell(value)
    if not text:
        return ""
    # уже ISO: 2025-08-18T19:16:54 / 2025-08-18 19:16 / 2025-08-18
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})(?:[ T](\d{1,2}):(\d{2})(?::(\d{2}))?)?$", text)
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        hh = int(m.group(4) or 0)
        mm = int(m.group(5) or 0)
        ss = int(m.group(6) or 0)
        try:
            datetime(y, mo, d, hh, mm, ss)
        except ValueError:
            return ""
        return f"{y:04d}-{mo:02d}-{d:02d}T{hh:02d}:{mm:02d}:{ss:02d}"
    # 18.08.2025 19:16:54 / 18-08-2025 19:16 / 18/08/2025 19:16
    m = re.match(
        r"^(\d{1,2})[.\-/](\d{1,2})[.\-/](\d{4})(?:[ T](\d{1,2}):(\d{2})(?::(\d{2}))?)?$",
        text,
    )
    if m:
        dd, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        hh = int(m.group(4) or 0)
        mm = int(m.group(5) or 0)
        ss = int(m.group(6) or 0)
        try:
            datetime(y, mo, dd, hh, mm, ss)
        except ValueError:
            return ""
        return f"{y:04d}-{mo:02d}-{dd:02d}T{hh:02d}:{mm:02d}:{ss:02d}"
    return ""


def split_fio(value) -> tuple[str, str, str]:
    text = re.sub(r"\s+", " ", clean_cell(value)).strip()
    if not text:
        return "", "", ""
    parts = text.split(" ")
    last = parts[0]
    first = parts[1] if len(parts) > 1 else ""
    middle = " ".join(parts[2:]) if len(parts) > 2 else ""
    return last, first, middle


def decode_csv(raw: bytes) -> tuple[str, str]:
    text = None
    for enc in ("utf-8-sig", "cp1251", "utf-8"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        text = raw.decode("utf-8", errors="replace")
    first = text.splitlines()[0] if text.splitlines() else ""
    delim = ";" if first.count(";") >= first.count(",") else ","
    return text, delim


def read_source_rows(raw: bytes) -> list[dict[str, str]]:
    text, delim = decode_csv(raw)
    rows = list(csv.reader(io.StringIO(text), delimiter=delim))
    if not rows:
        return []
    header = [clean_cell(h) for h in rows[0]]
    idx = {h: i for i, h in enumerate(header) if h}
    out = []
    for row in rows[1:]:
        if not any(clean_cell(c) for c in row):
            continue
        canon = {}
        for h, i in idx.items():
            canon[h] = clean_cell(row[i]) if i < len(row) else ""
        out.append(canon)
    return out


def _get(row: dict[str, str], *names: str) -> str:
    for name in names:
        if name in row and row[name]:
            return row[name]
    return ""


def make_job(source_name: str, rows: list[dict[str, str]]) -> dict:
    groups: dict[str, dict] = {}
    for row in rows:
        code = _get(row, "Код ЛМСЗ") or "—"
        group = groups.setdefault(
            code,
            {
                "code": code,
                "settings": {
                    "Решение_СведенияОНазначении_КодРегиона": "78",
                },
                "records": [],
            },
        )

        fio = _get(row, "ФИО получателя МСЗ(П)", "ФИО получателя")
        last = _get(row, "Фамилия получателя МСЗ(П)")
        first = _get(row, "Имя получателя МСЗ(П)")
        middle = _get(row, "Отчество получателя МСЗ(П)")
        if not (last or first or middle):
            last, first, middle = split_fio(fio)

        osn_fio = _get(row, "ФИО лица-основания")
        o_last, o_first, o_middle = split_fio(osn_fio)
        # в исходной выгрузке ФИО основания иногда уже разбито
        o_last = _get(row, "Фамилия лица-основания") or o_last
        o_first = _get(row, "Имя лица-основания") or o_first
        o_middle = _get(row, "Отчество лица-основания") or o_middle

        fact_uuid = _get(row, "Внешний UUID факта назначения", "UUID")
        fields = {
            "Решение_ТипДокумента": "3",
            "Решение_Получатель_СНИЛС": normalize_snils(
                _get(row, "СНИЛС получателя МСЗ(П)", "СНИЛС получателя")
            ),
            "Решение_Получатель_ФИО_Фамилия": last,
            "Решение_Получатель_ФИО_Имя": first,
            "Решение_Получатель_ФИО_Отчество": middle,
            "Решение_РеквизитыРешения_ДатаРешения": parse_date(
                _get(row, "Дата решения")
            ),
            "Решение_РеквизитыРешения_ТехническиеДатаВремя": parse_datetime(
                _get(row, "Дата загрузки")
            ),
            "Решение_СведенияОНазначении_ПризнакИсторическихДанных": "true",
        }
        if fact_uuid:
            fields["Решение_СведенияОНазначении_ИДМеры"] = fact_uuid
        if not fields.get("Решение_ИДЗаписи"):
            fields["Решение_ИДЗаписи"] = (
                fact_uuid if GUID_RE.match(fact_uuid) else new_guid()
            )

        amount = _get(row, "Размер назначения")
        eq = _get(row, "Сумма-эквивалент")
        date_from = parse_date(_get(row, "Дата начала"))
        date_to = parse_date(_get(row, "Дата окончания"))
        periods = []
        if any([amount, eq, date_from, date_to]):
            period = {
                "Решение_СведенияОНазначении_ПериодыНазначения_СуммаКоличество": amount,
                "Решение_СведенияОНазначении_ПериодыНазначения_ЕдИзмерения": "383",
                "Решение_СведенияОНазначении_ПериодыНазначения_ДатаС": date_from,
                "Решение_СведенияОНазначении_ПериодыНазначения_ДатаПо": date_to,
            }
            if eq:
                period[
                    "Решение_СведенияОНазначении_ПериодыНазначения_ДенежныйЭквивалент"
                ] = eq
            periods.append(period)

        related = []
        osn_snils = normalize_snils(_get(row, "СНИЛС лица-основания"))
        if any([osn_snils, o_last, o_first, o_middle]):
            rel = {
                "Решение_СведенияОНазначении_СвязанноеЛицо_СНИЛС": osn_snils,
                "Решение_СведенияОНазначении_СвязанноеЛицо_ФИО_Фамилия": o_last,
                "Решение_СведенияОНазначении_СвязанноеЛицо_ФИО_Имя": o_first,
                "Решение_СведенияОНазначении_СвязанноеЛицо_ФИО_Отчество": o_middle,
            }
            related.append(rel)

        group["records"].append(
            {
                "key": source_key(row),
                "source_package": _get(row, "Внешний UUID пакета"),
                "id": uuid.uuid4().hex[:12],
                "source": row,
                "doc_type": "3",
                "fields": fields,
                "repeats": {
                    "3.11.1.6": periods,
                    "3.11.1.7": related,
                },
            }
        )

    return {
        "version": 1,
        "source_name": source_name,
        "groups": groups,
    }


def effective_fields(record: dict, group: dict) -> dict[str, str]:
    eff = {k: v for k, v in (group.get("settings") or {}).items() if v}
    eff.update(
        {k: v for k, v in (record.get("fields") or {}).items() if v not in (None, "")}
    )
    return eff


def record_label(record: dict) -> str:
    f = record.get("fields") or {}
    fio = " ".join(
        part
        for part in (
            f.get("Решение_Получатель_ФИО_Фамилия", ""),
            f.get("Решение_Получатель_ФИО_Имя", ""),
            f.get("Решение_Получатель_ФИО_Отчество", ""),
        )
        if part
    )
    return fio or record.get("id", "?")


def valid_inn(value: str) -> bool:
    v = (value or "").strip()
    if not v.isdigit() or len(v) not in (10, 12):
        return False
    d = [int(x) for x in v]
    if len(v) == 10:
        weights = (2, 4, 10, 3, 5, 9, 4, 6, 8)
        return sum(a * b for a, b in zip(d[:9], weights)) % 11 % 10 == d[9]
    w1 = (7, 2, 4, 10, 3, 5, 9, 4, 6, 8)
    w2 = (3, 7, 2, 4, 10, 3, 5, 9, 4, 6, 8)
    return (
        sum(a * b for a, b in zip(d[:10], w1)) % 11 % 10 == d[10]
        and sum(a * b for a, b in zip(d[:11], w2)) % 11 % 10 == d[11]
    )


def valid_kpp(value: str) -> bool:
    return bool(re.fullmatch(r"\d{4}[0-9A-Z]{2}\d{3}", (value or "").strip()))


def valid_ogrn(value: str) -> bool:
    v = (value or "").strip()
    if not v.isdigit() or len(v) != 13:
        return False
    return int(v[:12]) % 11 % 10 == int(v[12])


def valid_snils(value: str) -> bool:
    v = re.sub(r"\D", "", value or "")
    if len(v) != 11:
        return False
    total = sum(int(d) * (9 - i) for i, d in enumerate(v[:9]))
    if total < 100:
        check = total
    elif total in (100, 101):
        check = 0
    else:
        check = total % 101
    if check in (100, 101):
        check = 0
    return check == int(v[9:])


def _is_real_date(s: str) -> bool:
    try:
        date.fromisoformat(s)
        return True
    except ValueError:
        return False


def _value_errors(col: str, value, meta: dict, prefix: str = "") -> list[str]:
    """Проверка типа/формата/календарной корректности одного значения колонки."""
    value = str(value)
    typ = (meta.get("type") or "").lower()
    desc = meta.get("desc") or col
    errs: list[str] = []

    def add(msg: str) -> None:
        errs.append(f"{prefix}{msg}")

    if typ.startswith("string (guid)") or col in ("Решение_ИДЗаписи", "ИДПакета"):
        if not GUID_RE.match(value):
            add(f"{desc}: ожидается GUID")
    elif typ.startswith("date") and not typ.startswith("datetime"):
        if not DATE_RE.match(value):
            add(f"{desc}: ожидается дата ГГГГ-ММ-ДД")
        elif not _is_real_date(value):
            add(f"{desc}: несуществующая дата «{value}»")
    elif typ.startswith("datetime"):
        if not (DATETIME_RE.match(value) or DATE_RE.match(value)):
            add(
                f"{desc}: ожидается дата-время в формате ГГГГ-ММ-ДДTЧЧ:ММ:СС ({col})"
            )
        else:
            try:
                datetime.fromisoformat(value)
            except ValueError:
                add(f"{desc}: несуществующая дата-время «{value}»")
    elif typ.startswith("integer") or typ.startswith("long"):
        if not INT_RE.match(value):
            add(f"{desc}: ожидается целое число")
        elif int(value) < 0:
            add(f"{desc}: значение не может быть отрицательным")
    elif typ.startswith("decimal"):
        if not DEC_RE.match(value):
            add(f"{desc}: ожидается число")
        elif float(value) < 0:
            add(f"{desc}: значение не может быть отрицательным")
    elif typ.startswith("boolean"):
        if value not in ("true", "false"):
            add(f"{desc}: ожидается true/false")
    return errs


def _classifier_errors(col: str, value, schema: dict, prefix: str = "") -> list[str]:
    value = str(value)
    ok, title = classifiers.validate_value(col, value)
    if ok:
        return []
    label = schema["by_csv"].get(col, {}).get("desc", col)
    if col == "Решение_КодМСЗ":
        return [
            f"{prefix}Код типовой МСЗ: значение {value!r} не найдено в классификаторе КМСЗ ЕЦП — выберите код из списка"
        ]
    return [f"{prefix}{label}: значение {value!r} отсутствует в справочнике «{title}»"]


def validate_record(record: dict, group: dict, schema: dict, today: date | None = None) -> list[str]:
    errors: list[str] = []
    eff = effective_fields(record, group)
    doc_type = eff.get("Решение_ТипДокумента") or "3"
    if doc_type not in {e["value"] for e in load_dictionaries().get("options", {}).get("Решение_ТипДокумента", [])}:
        # справочник может быть неполным; проверяем только формат
        if not re.fullmatch(r"\d+", doc_type):
            errors.append(f"Некорректный тип документа: {doc_type!r}")

    # обязательные базовые поля
    for col in BASE_REQUIRED:
        if not eff.get(col):
            label = schema["by_csv"].get(col, {}).get("desc", col)
            errors.append(f"Не заполнено: {label} ({col})")

    # ОНМСЗ: идентификатор ИЛИ реквизиты
    if not eff.get("Решение_ОНМСЗ_ИдентификаторОНМСЗ"):
        if not all(
            eff.get(c)
            for c in (
                "Решение_ОНМСЗ_РеквизитыОНМСЗ_ИНН",
                "Решение_ОНМСЗ_РеквизитыОНМСЗ_КПП",
                "Решение_ОНМСЗ_РеквизитыОНМСЗ_ОГРН",
            )
        ):
            errors.append(
                "Не заполнен ОНМСЗ: нужен идентификатор или реквизиты ИНН+КПП+ОГРН"
            )

    # обязательные поля для выбранного типа документа
    for col in TYPE_REQUIRED.get(doc_type, []):
        if not eff.get(col):
            label = schema["by_csv"].get(col, {}).get("desc", col)
            errors.append(f"Для типа {doc_type} не заполнено: {label} ({col})")

    # обязательные поля повторов типов 5/6 (в контексте вхождений повтора)
    for rg, cols in (REPEAT_REQUIRED.get(doc_type) or {}).items():
        title = REPEAT_TITLES.get(rg, rg)
        occs = (record.get("repeats") or {}).get(rg) or []
        if not occs:
            for col in cols:
                label = schema["by_csv"].get(col, {}).get("desc", col)
                errors.append(f"Для типа {doc_type} не заполнено: {label} ({col})")
            continue
        for i, occ in enumerate(occs, 1):
            for col in cols:
                if not occ.get(col):
                    label = schema["by_csv"].get(col, {}).get("desc", col)
                    errors.append(f"{title}, строка {i}: не заполнено {label} ({col})")

    # требования, зависящие от вида МСЗ(П)
    kind = (group.get("kind") or "").strip()
    if kind and doc_type not in allowed_doc_types(kind):
        errors.append(
            f"Тип документа {doc_type} не предусмотрен для вида МСЗ(П) «{dict(MEASURE_KINDS).get(kind, kind)}»"
            f" (допустимые: {', '.join(allowed_doc_types(kind))})"
        )
    if kind == "certificate" and doc_type == "3":
        for col in CERT_REQUIRED:
            if not eff.get(col):
                label = schema["by_csv"].get(col, {}).get("desc", col)
                errors.append(f"Для сертификата не заполнено: {label} ({col})")
    if kind in NON_MONEY_KINDS and doc_type == "3":
        for i, period in enumerate(
            (record.get("repeats") or {}).get("3.11.1.6") or [], 1
        ):
            if period and not period.get(
                "Решение_СведенияОНазначении_ПериодыНазначения_ДенежныйЭквивалент"
            ):
                errors.append(
                    f"Период {i}: для неденежной МСЗ(П) обязателен «Денежный эквивалент»"
                )

    if doc_type == "12":
        if not (
            eff.get("Решение_СведенияОПродлении_ДатаПо")
            or eff.get("Решение_СведенияОПродлении_ПризнакБессрочногоПериода")
        ):
            errors.append(
                "Для продления нужна дата «по» или признак бессрочного периода"
            )

    # периоды назначения
    pgroup = TYPE_PERIOD_GROUP.get(doc_type)
    if pgroup:
        periods = (record.get("repeats") or {}).get(pgroup) or []
        if not periods:
            errors.append("Не добавлен ни один период назначения")
        else:
            for i, period in enumerate(periods, 1):
                if pgroup == "3.11.1.6":
                    need = (
                        "Решение_СведенияОНазначении_ПериодыНазначения_ДатаС",
                        "Решение_СведенияОНазначении_ПериодыНазначения_СуммаКоличество",
                    )
                else:
                    need = tuple(
                        col
                        for col in period
                        if col.endswith("_ДатаС") or col.endswith("_СуммаКоличество")
                    )
                for col in need:
                    if not period.get(col):
                        errors.append(f"Период {i}: не заполнено {col}")

    # связанные лица
    for i, rel in enumerate((record.get("repeats") or {}).get("3.11.1.7") or [], 1):
        if not any(rel.values()):
            continue
        rel_snils = rel.get("Решение_СведенияОНазначении_СвязанноеЛицо_СНИЛС")
        if not rel_snils:
            errors.append(
                f"Связанное лицо {i}: не заполнен СНИЛС (Решение_СведенияОНазначении_СвязанноеЛицо_СНИЛС)"
            )
        elif not SNILS_RE.match(str(rel_snils)) or not valid_snils(str(rel_snils)):
            errors.append(
                f"Связанное лицо {i}: СНИЛС должен быть в формате XXX-XXX-XXX YY с корректной контрольной суммой (Решение_СведенияОНазначении_СвязанноеЛицо_СНИЛС)"
            )
        dob = rel.get("ИЛИРешение_СведенияОНазначении_СвязанноеЛицо_ДатаРождения")
        dob = rel.get("Решение_СведенияОНазначении_СвязанноеЛицо_ДатаРождения") or dob
        year = rel.get(
            "Решение_СведенияОНазначении_СвязанноеЛицо_ДатаРожденияОсобая_Год"
        )
        if not (dob or year):
            errors.append(
                f"Связанное лицо {i}: не заполнена дата рождения (Решение_СведенияОНазначении_СвязанноеЛицо_ДатаРождения)"
            )

    # форматы и допустимые значения по типам столбцов — верхний уровень
    for col, value in eff.items():
        if value in (None, ""):
            continue
        meta = schema["by_csv"].get(col)
        if not meta:
            continue
        errors.extend(_value_errors(col, value, meta))

    # форматы и допустимые значения по типам столбцов — повторяющиеся группы
    for rg, occs in (record.get("repeats") or {}).items():
        title = REPEAT_TITLES.get(rg, rg)
        for i, occ in enumerate(occs or [], 1):
            for col, value in occ.items():
                if value in (None, ""):
                    continue
                meta = schema["by_csv"].get(col)
                if not meta:
                    continue
                errors.extend(
                    _value_errors(col, value, meta, prefix=f"{title}, строка {i}: ")
                )

    # порядок дат в повторяющихся блоках
    for rg, occs in (record.get("repeats") or {}).items():
        for i, occ in enumerate(occs or [], 1):
            start_col = next((c for c in occ if c.endswith("_ДатаС")), "")
            end_col = next((c for c in occ if c.endswith("_ДатаПо")), "")
            if not start_col or not end_col:
                continue
            start = str(occ.get(start_col) or "").strip()
            end = str(occ.get(end_col) or "").strip()
            if (
                DATE_RE.match(start)
                and DATE_RE.match(end)
                and _is_real_date(start)
                and _is_real_date(end)
                and start > end
            ):
                errors.append(
                    f"Период {i}: дата начала {start} больше даты окончания {end} ({start_col})"
                )

    # проверка кодов по хранилищу классификаторов — верхний уровень
    for col in classifiers.FIELD_MAP:
        value = eff.get(col)
        if not value:
            continue
        errors.extend(_classifier_errors(col, value, schema))

    # проверка кодов по хранилищу классификаторов — повторяющиеся группы
    for rg, occs in (record.get("repeats") or {}).items():
        title = REPEAT_TITLES.get(rg, rg)
        for i, occ in enumerate(occs or [], 1):
            for col, value in occ.items():
                if not value or col not in classifiers.FIELD_MAP:
                    continue
                errors.extend(
                    _classifier_errors(col, value, schema, prefix=f"{title}, строка {i}: ")
                )

    # локальные коды ЕЦП (задаются в общих данных, из ЕГИССО не берутся)
    local_uuid_fields = (
        "Решение_КодЛМСЗ",
        "Решение_СведенияОНазначении_КодЛокальнойКатегории",
    )
    for col in local_uuid_fields:
        value = eff.get(col)
        if value and not GUID_RE.match(str(value).strip()):
            label = schema["by_csv"].get(col, {}).get("desc", col)
            errors.append(
                f"{label}: ожидается UUID из ЕЦП (карточка локальной МСЗ / «Локальные категории») ({col})"
            )
    local_num_fields = ("Решение_СведенияОНазначении_ЛМСЗ",)
    for col in local_num_fields:
        value = eff.get(col)
        if value and not re.fullmatch(r"\d+", str(value).strip()):
            label = schema["by_csv"].get(col, {}).get("desc", col)
            errors.append(f"{label}: ожидается числовой код из ЕЦП ({col})")
    local_cat = eff.get("Решение_СведенияОНазначении_КатегорияПолучателяЛокальная")
    if local_cat and not re.fullmatch(r"\d{19}", str(local_cat).strip()):
        errors.append(
            "Категория получателя (локальная): ожидается 19-значный код локальной категории по КМСЗ (Решение_СведенияОНазначении_КатегорияПолучателяЛокальная)"
        )

    # реквизиты ОНМСЗ и коды территории
    inn = eff.get("Решение_ОНМСЗ_РеквизитыОНМСЗ_ИНН")
    if inn and not valid_inn(str(inn)):
        errors.append("ИНН ОНМСЗ: ожидается 10 или 12 цифр с корректной контрольной суммой (Решение_ОНМСЗ_РеквизитыОНМСЗ_ИНН)")
    kpp = eff.get("Решение_ОНМСЗ_РеквизитыОНМСЗ_КПП")
    if kpp and not valid_kpp(str(kpp)):
        errors.append("КПП ОНМСЗ: ожидается 9 символов в формате 4 цифры + 2 цифры/буквы + 3 цифры (Решение_ОНМСЗ_РеквизитыОНМСЗ_КПП)")
    ogrn = eff.get("Решение_ОНМСЗ_РеквизитыОНМСЗ_ОГРН")
    if ogrn and not valid_ogrn(str(ogrn)):
        errors.append("ОГРН ОНМСЗ: ожидается 13 цифр с корректной контрольной суммой (Решение_ОНМСЗ_РеквизитыОНМСЗ_ОГРН)")
    oktmo = eff.get("Решение_СведенияОНазначении_ОКТМО")
    if oktmo and not re.fullmatch(r"\d{8}|\d{11}", str(oktmo).strip()):
        errors.append("Код ОКТМО: ожидается 8 или 11 цифр (Решение_СведенияОНазначении_ОКТМО)")

    # основание «по заявлению» требует ИДЗаявления, кроме исторических сведений
    # (поле ОснованиеРешения существует только в блоке назначения — тип 3)
    if doc_type == "3" and str(eff.get("Решение_СведенияОНазначении_ОснованиеРешения") or "").strip() == "1":
        historical = str(eff.get("Решение_СведенияОНазначении_ПризнакИсторическихДанных") or "").strip().lower()
        if historical not in ("true", "1") and not eff.get("Решение_СведенияОНазначении_ИДЗаявления"):
            errors.append(
                "Для основания «По заявлению» обязателен номер заявления в ЕЦП (Решение_СведенияОНазначении_ИДЗаявления)"
            )

    # соответствие формы, источника и периодичности правилам выбранной типовой МСЗ
    msz_code = eff.get("Решение_КодМСЗ")
    if msz_code:
        for col, msg in kmsz_rules.check_selection(
            str(msz_code),
            form=str(eff.get("Решение_СведенияОНазначении_ФормаПредоставления") or ""),
            finance=str(eff.get("Решение_СведенияОНазначении_ИсточникФинансирования") or ""),
            periodicity=str(eff.get("Решение_СведенияОНазначении_ПериодичностьПредоставления") or ""),
        ):
            errors.append(f"{msg} ({col})")

    snils = eff.get("Решение_Получатель_СНИЛС")
    if snils and (not SNILS_RE.match(str(snils)) or not valid_snils(str(snils))):
        errors.append(
            "СНИЛС получателя: ожидается формат XXX-XXX-XXX YY с корректной контрольной суммой (Решение_Получатель_СНИЛС)"
        )

    dates = eff.get("Решение_РеквизитыРешения_ДатаРешения")
    if dates and DATE_RE.match(dates):
        today = today or date.today()
        try:
            if datetime.strptime(dates, "%Y-%m-%d").date() > today:
                errors.append("Дата решения не может быть больше текущей даты")
        except ValueError:
            errors.append("Некорректная дата решения")

    # дубликаты ошибок сохраняем порядок
    seen = set()
    uniq = []
    for e in errors:
        if e not in seen:
            seen.add(e)
            uniq.append(e)
    return uniq


def source_key(row: dict[str, str]) -> str:
    fact = _get(row, "Внешний UUID факта назначения", "UUID")
    if fact:
        return fact.strip().lower()
    parts = [
        _get(row, "Код ЛМСЗ"),
        _get(row, "Фамилия получателя МСЗ(П)"),
        _get(row, "Имя получателя МСЗ(П)"),
        _get(row, "Отчество получателя МСЗ(П)"),
        _get(row, "ФИО получателя МСЗ(П)", "ФИО получателя"),
        _get(row, "СНИЛС получателя МСЗ(П)", "СНИЛС получателя"),
        _get(row, "Дата решения"),
        _get(row, "Дата начала"),
        _get(row, "Дата окончания"),
        _get(row, "Размер назначения"),
        _get(row, "СНИЛС лица-основания"),
        _get(row, "ФИО лица-основания"),
    ]
    return hashlib.sha1("|".join(parts).encode("utf-8")).hexdigest()


def source_package(record: dict) -> str:
    pkg = (record.get("source_package") or "").strip()
    if pkg:
        return pkg
    return str((record.get("source") or {}).get("Внешний UUID пакета") or "").strip()


def package_gaps(store: dict, selected_ids: set[str]) -> list[dict]:
    """Пакеты, из которых в выборку попала только часть записей."""
    by_pkg: dict[str, list[dict]] = {}
    for code, group in (store.get("groups") or {}).items():
        for rec in group.get("records") or []:
            pkg = source_package(rec)
            if pkg:
                by_pkg.setdefault(pkg, []).append(rec)
    gaps = []
    for pkg, recs in by_pkg.items():
        total = len(recs)
        if total < 2:
            continue
        chosen = sum(1 for r in recs if r.get("id") in selected_ids)
        if 0 < chosen < total:
            gaps.append(
                {
                    "package": pkg,
                    "total": total,
                    "selected": chosen,
                    "skipped": total - chosen,
                    "skipped_labels": [record_label(r) for r in recs if r.get("id") not in selected_ids],
                }
            )
    return gaps


# --- постоянное хранилище -------------------------------------------------

def empty_store() -> dict:
    return {"version": 1, "groups": {}, "imports": []}


def load_store(path: Path | None = None) -> dict:
    p = Path(path or STORE_PATH)
    if not p.is_file():
        return empty_store()
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise storage.StoreCorruptedError(
            f"файл хранилища {p} повреждён или не читается: {exc}"
        ) from exc
    data.setdefault("version", 1)
    data.setdefault("groups", {})
    data.setdefault("imports", [])
    return data


def save_store(store: dict, path: Path | None = None) -> None:
    p = Path(path or STORE_PATH)
    storage.atomic_write_text(
        p, json.dumps(store, ensure_ascii=False, indent=1)
    )


def merge_job(store: dict, source_name: str, rows: list[dict[str, str]], now: datetime | None = None) -> dict:
    """Добавляет строки из очередной выгрузки ЕГИССО, не затирая введённые данные.

    Дубли ключей внутри одного файла объединяются. Счётчики: `added` — новая
    запись, `matched` — ключ найден и данные не изменились, `updated` — ключ
    найден и данные изменились.
    """
    job = make_job(source_name, rows)
    added = matched = updated = 0
    updated_ids: list[str] = []
    for code, new_group in job["groups"].items():
        group = store["groups"].setdefault(
            code,
            {
                "code": code,
                "kind": "",
                "settings": dict(new_group.get("settings") or {}),
                "records": [],
            },
        )
        for key, value in (new_group.get("settings") or {}).items():
            if value and not group.setdefault("settings", {}).get(key):
                group["settings"][key] = value
        existing = {
            (rec.get("key") or rec.get("id")): rec for rec in group.get("records") or []
        }
        for rec in new_group.get("records") or []:
            cur = existing.get(rec.get("key"))
            if cur is None:
                group["records"].append(rec)
                existing[rec.get("key")] = rec
                added += 1
                continue
            before = json.dumps(cur, ensure_ascii=False, sort_keys=True)
            cur["source"] = rec.get("source") or cur.get("source") or {}
            fields = cur.setdefault("fields", {})
            for col, value in (rec.get("fields") or {}).items():
                if value and not fields.get(col):
                    fields[col] = value
            repeats = cur.setdefault("repeats", {})
            for rg, occs in (rec.get("repeats") or {}).items():
                if occs and not repeats.get(rg):
                    repeats[rg] = occs
            after = json.dumps(cur, ensure_ascii=False, sort_keys=True)
            if before != after:
                updated += 1
                if cur.get("id"):
                    updated_ids.append(cur["id"])
            else:
                matched += 1
    summary = {
        "name": source_name,
        "at": (now or datetime.now()).isoformat(timespec="seconds"),
        "rows": len(rows),
        "added": added,
        "matched": matched,
        "updated": updated,
        "updated_ids": updated_ids,
    }
    store.setdefault("imports", []).append(summary)
    return summary


def add_template_record(store: dict, scenario_slug: str, group_code: str = "—") -> dict:
    """Создаёт одну пустую запись по шаблону сценария."""
    tpl = SCENARIO_TEMPLATES.get(scenario_slug or "") or {
        "kind": "money",
        "doc_type": "3",
        "settings": {},
    }
    code = (group_code or "—").strip() or "—"
    group = store.setdefault("groups", {}).setdefault(
        code,
        {"code": code, "kind": tpl.get("kind", ""), "settings": {}, "records": []},
    )
    if not group.get("kind"):
        group["kind"] = tpl.get("kind", "")
    defaults = dict(tpl.get("settings") or {})
    for key, value in defaults.items():
        if value and not (group.setdefault("settings", {})).get(key):
            group["settings"][key] = value
    fields = {
        "Решение_ИДЗаписи": new_guid(),
        "Решение_ТипДокумента": str(tpl.get("doc_type") or "3"),
    }
    if tpl.get("historical"):
        fields["Решение_СведенияОНазначении_ПризнакИсторическихДанных"] = "true"
    repeats = {}
    period_group = TYPE_PERIOD_GROUP.get(fields["Решение_ТипДокумента"])
    if period_group:
        repeats[period_group] = [{}]
    rec = {
        "key": "template-" + uuid.uuid4().hex,
        "source_package": "",
        "id": uuid.uuid4().hex[:12],
        "source": {},
        "doc_type": fields["Решение_ТипДокумента"],
        "fields": fields,
        "repeats": repeats,
    }
    group.setdefault("records", []).append(rec)
    return rec


# --- проверка и выгрузка --------------------------------------------------

def validate_job(
    job: dict,
    schema: dict,
    group_codes: list[str] | None = None,
    record_ids: set[str] | None = None,
) -> list[dict]:
    today = date.today()
    report = []
    groups = job.get("groups") or {}
    for code, group in groups.items():
        if group_codes and code not in group_codes:
            continue
        for rec in group.get("records") or []:
            if record_ids is not None and rec.get("id") not in record_ids:
                continue
            errs = validate_record(rec, group, schema, today)
            report.append(
                {
                    "group": code,
                    "record_id": rec.get("id"),
                    "label": record_label(rec),
                    "errors": errs,
                }
            )
    return report


class ExportError(Exception):
    def __init__(self, errors):
        super().__init__("validation failed")
        self.errors = errors


def _select_records(
    store: dict,
    schema: dict,
    group_codes: list[str] | None = None,
    record_ids: set[str] | None = None,
):
    selected = []
    for code, group in (store.get("groups") or {}).items():
        if group_codes and code not in group_codes:
            continue
        for rec in group.get("records") or []:
            if record_ids is not None and rec.get("id") not in record_ids:
                continue
            selected.append((code, group, rec))
    if not selected:
        raise ExportError([{"errors": ["Не выбрано ни одной записи"]}])
    bad = []
    for code, group, rec in selected:
        errs = validate_record(rec, group, schema)
        if errs:
            bad.append(
                {
                    "group": code,
                    "record_id": rec.get("id"),
                    "label": record_label(rec),
                    "errors": errs,
                }
            )
    if bad:
        raise ExportError(bad)
    suppliers = {effective_fields(rec, group).get("ПоставщикИнформации", "") for _, group, rec in selected}
    if len(suppliers) != 1:
        raise ExportError(
            [{"errors": ["В выбранных записях должен быть один ПоставщикИнформации"]}]
        )
    return selected, next(iter(suppliers))


def _prepared_eff(rec: dict, group: dict, stamp: str) -> dict[str, str]:
    eff = effective_fields(rec, group)
    if not eff.get("Решение_ИДЗаписи"):
        eff["Решение_ИДЗаписи"] = new_guid()
    if not eff.get("Решение_РеквизитыРешения_ТехническиеДатаВремя"):
        eff["Решение_РеквизитыРешения_ТехническиеДатаВремя"] = stamp
    if not eff.get("Решение_ТипДокумента"):
        eff["Решение_ТипДокумента"] = "3"
    return eff


def _fmt_export_date(value: str) -> str:
    """ГГГГ-ММ-ДД → ДД.ММ.ГГГГ 0:00 (формат официального примера)."""
    s = str(value).strip()
    if DATE_RE.match(s) and _is_real_date(s):
        return date.fromisoformat(s).strftime("%d.%m.%Y 0:00")
    return s


def _fmt_export_datetime(value: str) -> str:
    """ISO → ДД.ММ.ГГГГ Ч:ММ (формат официального примера)."""
    s = str(value).strip()
    if DATETIME_RE.match(s) or DATE_RE.match(s):
        try:
            dt = datetime.fromisoformat(s)
        except ValueError:
            return s
        return dt.strftime("%d.%m.%Y %H:%M")
    return s


def _fmt_export_boolean(value) -> str:
    if isinstance(value, bool):
        value = "true" if value else "false"
    s = str(value).strip().lower()
    if s in ("true", "1"):
        return "ИСТИНА"
    if s in ("false", "0"):
        return "ЛОЖЬ"
    return str(value)


def _fmt_export_value(meta: dict, value) -> str:
    """Приводит значение колонки к формату официального примера CSV."""
    if isinstance(value, bool):
        value = "true" if value else "false"
    s = str(value)
    typ = (meta.get("type") or "").lower()
    if typ.startswith("datetime"):
        return _fmt_export_datetime(s)
    if typ.startswith("date"):
        return _fmt_export_date(s)
    if typ.startswith("boolean"):
        return _fmt_export_boolean(s)
    return s


def build_export(
    job: dict,
    group_codes: list[str] | None = None,
    record_ids: set[str] | None = None,
    now: datetime | None = None,
) -> tuple[bytes, dict]:
    schema = load_schema()
    columns = schema["columns"]
    index = {c: i for i, c in enumerate(columns)}
    repeats_order = schema["repeats"]
    selected, supplier = _select_records(job, schema, group_codes, record_ids)

    now = now or datetime.now()
    stamp = now.strftime("%Y-%m-%dT%H:%M:%S")
    package_guid = new_guid()
    records_count = len(selected)

    def blank_row():
        return [""] * len(columns)

    rows: list[list[str]] = []
    base = blank_row()
    base[index["ПоставщикИнформации"]] = str(supplier)
    base[index["ИДПакета"]] = package_guid
    base[index["КоличествоЗаписей"]] = str(records_count)
    rows.append(base)

    def set_cell(row, col, value):
        if col in index and value not in (None, ""):
            row[index[col]] = str(value)

    for code, group, rec in selected:
        eff = _prepared_eff(rec, group, stamp)
        kind = (group.get("kind") or "").strip()
        dt = eff.get("Решение_ТипДокумента") or "3"
        visible = visible_columns(schema, kind, dt)
        rrow = blank_row()
        for meta in schema["leaves"]:
            col = meta["csv"]
            if meta.get("repeat_group") or col in (
                "ПоставщикИнформации",
                "ИДПакета",
                "КоличествоЗаписей",
            ):
                continue
            if col not in visible:
                continue
            value = eff.get(col, "")
            set_cell(rrow, col, _fmt_export_value(meta, value))
        rows.append(rrow)

        rep = rec.get("repeats") or {}
        for rg in repeats_order:
            occurrences = rep.get(rg) or []
            if not occurrences:
                continue
            rg_cols = [
                m["csv"]
                for m in schema["leaves"]
                if m.get("repeat_group") == rg and m["csv"] in visible
            ]
            if not rg_cols:
                continue
            for occ in occurrences:
                if not any(occ.get(c) for c in rg_cols):
                    continue
                orow = blank_row()
                for col in rg_cols:
                    set_cell(
                        orow,
                        col,
                        _fmt_export_value(schema["by_csv"][col], occ.get(col, "")),
                    )
                rows.append(orow)

    out = io.StringIO()
    writer = csv.writer(out, delimiter=";", quotechar='"', quoting=csv.QUOTE_MINIMAL, lineterminator="\r\n")
    writer.writerow(columns)
    writer.writerows(rows)
    data = out.getvalue().encode("utf-8-sig")
    return data, {
        "records": records_count,
        "rows": len(rows),
        "columns": len(columns),
        "package_id": package_guid,
    }


def _col_tokens(col: str) -> list[str]:
    name = col[len("Решение_"):] if col.startswith("Решение_") else col
    return [t for t in name.split("_") if t]


def _repeat_tokens(schema: dict, rg: str):
    leaves = [m for m in schema["leaves"] if m.get("repeat_group") == rg]
    paths = [_col_tokens(m["csv"]) for m in leaves]
    common = os.path.commonprefix(paths)
    if not common:
        return "", [], leaves
    return common[-1], common[:-1], leaves


NS_SFR = "http://пф.рф/МСЗСР/2026-06-01"
NS_UT8 = "http://пф.рф/УТ/2025-01-01"
# «ns0» — зарезервированный префикс ElementTree; он назначается автоматически
# для пространства имён МСЗСР при сериализации.
ET.register_namespace("УТ8", NS_UT8)


def _q(prefix: str, tag: str) -> str:
    uri = NS_UT8 if prefix == "УТ8" else NS_SFR
    return f"{{{uri}}}{tag}"


def _ensure_child(parent: ET.Element, qtag: str) -> ET.Element:
    for child in parent:
        if child.tag == qtag:
            return child
    return ET.SubElement(parent, qtag)


def _ensure_path(parent: ET.Element, tokens: list[str], prefix: str = "ns0") -> ET.Element:
    el = parent
    for token in tokens:
        el = _ensure_child(el, _q(prefix, token))
    return el


def _add_leaf(parent: ET.Element, tokens: list[str], value: str, prefix: str = "ns0") -> None:
    if not tokens:
        return
    el = parent
    for i, token in enumerate(tokens):
        if i == len(tokens) - 1:
            child = ET.SubElement(el, _q(prefix, token))
            child.text = str(value)
        else:
            el = _ensure_child(el, _q(prefix, token))


def build_xml(
    job: dict,
    group_codes: list[str] | None = None,
    record_ids: set[str] | None = None,
    now: datetime | None = None,
) -> tuple[bytes, dict]:
    """XML вида сведений МСЗСР: ЭДСФР/МСЗСР с пространствами имён СМЭВ."""
    schema = load_schema()
    selected, supplier = _select_records(job, schema, group_codes, record_ids)
    now = now or datetime.now()
    stamp = now.strftime("%Y-%m-%dT%H:%M:%S")
    package_guid = new_guid()

    root = ET.Element(_q("ns0", "ЭДСФР"))
    mszsr = ET.SubElement(root, _q("ns0", "МСЗСР"))
    ET.SubElement(mszsr, _q("ns0", "ПоставщикИнформации")).text = str(supplier)
    ET.SubElement(mszsr, _q("ns0", "ИДПакета")).text = package_guid

    context_cols = {"ПоставщикИнформации", "ИДПакета", "КоличествоЗаписей"}
    for code, group, rec in selected:
        eff = _prepared_eff(rec, group, stamp)
        kind = (group.get("kind") or "").strip()
        dt = eff.get("Решение_ТипДокумента") or "3"
        visible = visible_columns(schema, kind, dt)
        rec_el = ET.SubElement(mszsr, _q("ns0", "Решение"))
        ET.SubElement(rec_el, _q("ns0", "ИДЗаписи")).text = str(
            eff.get("Решение_ИДЗаписи") or ""
        )
        ET.SubElement(rec_el, _q("ns0", "ТипДокумента")).text = str(
            eff.get("Решение_ТипДокумента") or ""
        )
        emitted: set[str] = set()
        for meta in schema["elements"]:
            rg = meta.get("repeat_group") or ""
            if rg:
                if rg in emitted or meta["num"] != rg:
                    continue
                emitted.add(rg)
                rep_tok, parent_toks, leaves = _repeat_tokens(schema, rg)
                if not rep_tok:
                    continue
                leaves = [m for m in leaves if m["csv"] in visible]
                if not leaves:
                    continue
                parent_el = _ensure_path(rec_el, parent_toks, "ns0")
                for occ in (rec.get("repeats") or {}).get(rg) or []:
                    if not any(occ.get(m["csv"]) for m in leaves):
                        continue
                    block_el = ET.SubElement(parent_el, _q("ns0", rep_tok))
                    for m in leaves:
                        value = occ.get(m["csv"], "")
                        if value in (None, ""):
                            continue
                        toks = _col_tokens(m["csv"])
                        idx = len(parent_toks) + 1
                        remainder = toks[idx:]
                        if remainder:
                            _add_leaf(block_el, remainder, value, "ns0")
                        else:
                            block_el.text = str(value)
                continue
            col = meta["csv"]
            if not col or col in context_cols or col in (
                "Решение_ИДЗаписи",
                "Решение_ТипДокумента",
            ):
                continue
            if col not in visible:
                continue
            value = eff.get(col, "")
            if value in (None, ""):
                continue
            if isinstance(value, bool):
                value = "true" if value else "false"
            toks = _col_tokens(col)
            if toks and toks[0] == "Получатель":
                recv = _ensure_child(rec_el, _q("ns0", "Получатель"))
                rest = toks[1:]
                for i, t in enumerate(rest):
                    if i == len(rest) - 1:
                        child = ET.SubElement(recv, _q("УТ8", t))
                        child.text = str(value)
                    else:
                        recv = _ensure_child(recv, _q("УТ8", t))
            else:
                _add_leaf(rec_el, toks, value, "ns0")

    ET.SubElement(mszsr, _q("ns0", "КоличествоЗаписей")).text = str(len(selected))
    ET.indent(root, space="  ")
    body = ET.tostring(root, encoding="unicode")
    data = ('<?xml version="1.0" encoding="UTF-8"?>\n' + body + "\n").encode("utf-8")
    return data, {
        "records": len(selected),
        "package_id": package_guid,
    }


# --- отображение ---------------------------------------------------------

def _sections_for_ui_raw(schema: dict) -> list[dict]:
    elements = schema["elements"]
    leaves = schema["leaves"]

    def nums_by_prefix(prefixes):
        return [
            m
            for m in leaves
            if not m.get("repeat_group")
            and any(m["num"] == p or m["num"].startswith(p + ".") for p in prefixes)
        ]

    def by_repeat(rg):
        return [m for m in leaves if m.get("repeat_group") == rg]

    return [
        {
            "title": "Получатель",
            "fields": nums_by_prefix(["3.3"]),
            "repeat": None,
            "open": True,
        },
        {
            "title": "Тип документа и реквизиты",
            "fields": nums_by_prefix(["3.2", "3.4", "3.5", "3.6", "3.8", "3.9", "3.10", "3.12"]),
            "repeat": None,
            "open": True,
        },
        {
            "title": "ОНМСЗ",
            "fields": nums_by_prefix(["3.7"]),
            "repeat": None,
            "open": True,
        },
        {
            "title": "Решение о назначении (3.11.1)",
            "fields": [
                m
                for m in nums_by_prefix(["3.11.1"])
                if m.get("repeat_group") not in ("3.11.1.6", "3.11.1.7")
            ],
            "repeat": None,
            "open": True,
        },
        {
            "title": "Периоды назначения",
            "fields": by_repeat("3.11.1.6"),
            "repeat": "3.11.1.6",
            "open": True,
        },
        {
            "title": "Связанные лица",
            "fields": by_repeat("3.11.1.7"),
            "repeat": "3.11.1.7",
            "open": True,
        },
        {
            "title": "Другие типы решений (отказ, приостановка, ...)",
            "fields": nums_by_prefix(["3.11.2", "3.11.3", "3.11.4", "3.11.5", "3.11.6", "3.11.7", "3.11.8", "3.11.9"]),
            "repeat": None,
            "open": False,
        },
        {
            "title": "Причины приостановки/прекращения",
            "fields": by_repeat("3.11.3.3"),
            "repeat": "3.11.3.3",
            "open": False,
        },
        {
            "title": "Периоды возобновления/восстановления",
            "fields": by_repeat("3.11.5.4"),
            "repeat": "3.11.5.4",
            "open": False,
        },
        {
            "title": "Периоды индексации",
            "fields": by_repeat("3.11.6.2"),
            "repeat": "3.11.6.2",
            "open": False,
        },
        {
            "title": "Периоды изменения",
            "fields": by_repeat("3.11.7.2"),
            "repeat": "3.11.7.2",
            "open": False,
        },
        {
            "title": "Ошибочные периоды при изменении",
            "fields": by_repeat("3.11.7.3"),
            "repeat": "3.11.7.3",
            "open": False,
        },
        {
            "title": "Электронные сертификаты (ЭС)",
            "fields": nums_by_prefix(["3.13", "3.14", "3.15"]),
            "repeat": None,
            "open": False,
        },
        {
            "title": "Перечень ТРУ",
            "fields": by_repeat("3.13.10"),
            "repeat": "3.13.10",
            "open": False,
        },
    ]


def allowed_doc_types(kind: str) -> list[str]:
    if kind == "certificate":
        return ["1", "3", "4", "5"]
    if kind == "service":
        return ["1", "3", "4", "5", "6", "7", "11", "12"]
    if kind in ("natural", "benefit"):
        return ["1", "3", "4", "5", "6", "7", "8", "9", "11"]
    return ["1", "3", "4", "5", "6", "7", "8", "9", "10", "11", "12", "13", "14"]


def visible_columns(schema: dict, kind: str, doc_type: str) -> set[str]:
    prefixes = set(COMMON_PREFIXES)
    block = TYPE_BLOCKS.get(doc_type)
    if block:
        prefixes.add(block)
    if kind == "certificate":
        prefixes.add("3.13")
    out: set[str] = set()
    for m in schema["leaves"]:
        csv = m["csv"]
        num = m["num"]
        if csv in ("ПоставщикИнформации", "ИДПакета", "КоличествоЗаписей", "Решение_ИДЗаписи"):
            out.add(csv)
            continue
        if any(num == p or num.startswith(p + ".") for p in prefixes):
            out.add(csv)
    return out


ONMSZ_SENTINEL = "__ОНМСЗ__"


def required_columns(schema: dict, kind: str, doc_type: str) -> list[str]:
    req = list(BASE_REQUIRED) + [ONMSZ_SENTINEL] + list(TYPE_REQUIRED.get(doc_type, []))
    if kind == "certificate" and doc_type == "3":
        req += CERT_REQUIRED
    if kind in NON_MONEY_KINDS and doc_type == "3":
        req.append("Решение_СведенияОНазначении_ПериодыНазначения_ДенежныйЭквивалент")
    seen = set()
    out = []
    for col in req:
        if col not in seen:
            seen.add(col)
            out.append(col)
    return out


def _column_value(record: dict, group: dict, col: str, eff: dict | None = None) -> str:
    eff = eff if eff is not None else effective_fields(record, group)
    if eff.get(col):
        return str(eff.get(col))
    for occs in (record.get("repeats") or {}).values():
        for occ in occs:
            if occ.get(col):
                return str(occ.get(col))
    return ""


def _onmsz_filled(eff: dict) -> bool:
    if eff.get("Решение_ОНМСЗ_ИдентификаторОНМСЗ"):
        return True
    return all(
        eff.get(c)
        for c in (
            "Решение_ОНМСЗ_РеквизитыОНМСЗ_ИНН",
            "Решение_ОНМСЗ_РеквизитыОНМСЗ_КПП",
            "Решение_ОНМСЗ_РеквизитыОНМСЗ_ОГРН",
        )
    )


def profile_progress(record: dict, group: dict, schema: dict) -> dict:
    eff = effective_fields(record, group)
    kind = (group.get("kind") or "").strip()
    doc_type = eff.get("Решение_ТипДокумента") or "3"
    visible = visible_columns(schema, kind, doc_type)
    required = required_columns(schema, kind, doc_type)
    filled_required = 0
    for col in required:
        if col == ONMSZ_SENTINEL:
            ok = _onmsz_filled(eff)
        else:
            ok = bool(_column_value(record, group, col, eff))
        if ok:
            filled_required += 1
    filled_fields = sum(
        1 for col in visible if _column_value(record, group, col, eff)
    )
    return {
        "kind": kind,
        "kind_label": dict(MEASURE_KINDS).get(kind, "не выбран"),
        "doc_type": doc_type,
        "total_fields": len(visible),
        "filled_fields": filled_fields,
        "total_required": len(required),
        "filled_required": filled_required,
    }


def profile_counts(schema: dict, kind: str, doc_type: str = "3") -> dict:
    return {
        "total_fields": len(visible_columns(schema, kind, doc_type)),
        "total_required": len(required_columns(schema, kind, doc_type)),
    }


def required_field_set(schema: dict, kind: str, doc_type: str) -> set[str]:
    """Колонки, которые нужно помечать как обязательные в форме.

    Только поля, видимые для выбранного типа документа и вида МСЗ(П).
    """
    cols = set(required_columns(schema, kind, doc_type))
    visible = visible_columns(schema, kind, doc_type)
    if ONMSZ_SENTINEL in cols:
        cols.discard(ONMSZ_SENTINEL)
        cols.update(
            {
                "Решение_ОНМСЗ_ИдентификаторОНМСЗ",
                "Решение_ОНМСЗ_РеквизитыОНМСЗ_ИНН",
                "Решение_ОНМСЗ_РеквизитыОНМСЗ_КПП",
                "Решение_ОНМСЗ_РеквизитыОНМСЗ_ОГРН",
            }
        )
    for m in schema["leaves"]:
        req = m.get("required") or ""
        if req.startswith("Да") or (
            "обязательно, если заполнен" in req and "если не заполнен" not in req
        ):
            if m["csv"] in visible:
                cols.add(m["csv"])
    # дата рождения связанного лица обязательна по правилу (одна из двух форм)
    if "Решение_СведенияОНазначении_СвязанноеЛицо_ДатаРождения" in visible:
        cols.add("Решение_СведенияОНазначении_СвязанноеЛицо_ДатаРождения")
    # технические поля генерируются автоматически (ИД записи, пакет, дата-время)
    cols -= AUTO_COLUMNS
    return cols


def sections_for_ui(schema: dict, visible: set[str] | None = None) -> list[dict]:
    sections = _sections_for_ui_raw(schema)
    if visible is None:
        return sections
    out = []
    for sec in sections:
        fields = [f for f in sec["fields"] if f["csv"] in visible]
        if fields:
            item = dict(sec)
            item["fields"] = fields
            out.append(item)
    return out


def group_setting_fields(schema: dict) -> list[dict]:
    return [schema["by_csv"][c] for c in GROUP_SETTING_COLUMNS if c in schema["by_csv"]]
