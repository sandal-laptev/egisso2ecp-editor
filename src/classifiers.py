"""Хранилище классификаторов ЕЦП.

Файлы лежат в `classifiers/raw/` (CP1251 или UTF-8, разделитель `;`/`,`).
Классификаторы подключаются к выпадающим спискам и проверке кодов.
"""
from __future__ import annotations

import csv
import io
import json
import os
import re
import urllib.parse
import urllib.request
from pathlib import Path

from src import storage

BASE_DIR = Path(__file__).resolve().parent.parent  # корень проекта (src/..)
CLASSIFIERS_DIR = Path(
    os.environ.get("EGISSO2ECP_CLASSIFIERS", str(BASE_DIR / "data" / "classifiers"))
)
RAW_DIR = CLASSIFIERS_DIR / "raw"
DEFAULTS_DIR = BASE_DIR / "classifiers" / "defaults"

FIELD_MAP = {
    "Решение_ТипДействия": "actionTypesMSZ",
    "Решение_СведенияОНазначении_ОснованиеРешения": "serviceAssignmentType",
    "Решение_СведенияОНазначении_ФормаПредоставления": "ReferenceFormService",
    "Решение_СведенияОНазначении_ПериодичностьПредоставления": "ReferencePeriodService",
    "Решение_СведенияОНазначении_ИсточникФинансирования": "WaysFinanceMSZ",
    "Решение_СведенияОНазначении_КодРегиона": "SSRF",
    "Решение_СведенияОНазначении_ОКТМО": "classifierOktmo",
    "Решение_СведенияОНазначении_ПериодыНазначения_ЕдИзмерения": "classifierOkei",
    "Решение_СведенияОВозобновлении_ПериодыРазмерНазначения_ЕдИзмерения": "classifierOkei",
    "Решение_СведенияОбИндексации_ПериодыИРазмер_ЕдИзмерения": "classifierOkei",
    "Решение_СведенияОбИзменении_ПериодыРазмерНазначения_ЕдИзмерения": "classifierOkei",
    "Решение_ТипДокумента": "docTypesDeepIntegrat",
    "Заявление_ТипДокумента": "docTypesDeepIntegrat",
    "ДанныеФактовОказанияУслуг_ТипДокумента": "docTypesDeepIntegrat",
    "Решение_СведенияОбОтказе_ПричинаОтказа": "reasonStatusChangeMSZ",
    "Решение_СведенияОПриостПрекращ_ПричинаПрекращПриост": "reasonStatusChangeMSZ",
    "Решение_СведенияОбАннулировании_ПричинаОтмены": "reasonStatusChangeMSZ",
    "Решение_СведенияОбЭлектронныхСертификатах_ВыпускСертификата_ПереченьТРУ_КодТРУ": "truListES",
    "Заявление_ИсточникПодачи": "applicationSource",
    "Заявление_ТипПодачи": "applicationSubmitType",
    "Заявление_СтатусЗаявления": "applicationStatus",
    "ДанныеФактовОказанияУслуг_СтатусФакта": "deliveryDocumentStatus",
    "ДанныеФактовОказанияУслуг_РеквизитыВыплаты_КодСпособаДоставки": "waysDelivery",
    "ДанныеФактовОказанияУслуг_РеквизитыВыплаты_КодОПС": "postalOrganizations",
    "ДанныеФактовОказанияУслуг_РеквизитыВыплаты_КодСпособаВручения": "waysGiving",
    "ДанныеФактовОказанияУслуг_РеквизитыВыплаты_Адрес_ТипАдреса": "addressType",
    "ДанныеФактовОказанияУслуг_КодПричиныНеоплаты": "reasonsNonPayment",
    "Решение_КодМСЗ": "typicalMSZ",
    "Решение_СведенияОНазначении_КатегорияПолучателяЛокальная": "localCategories",
}

MANIFEST = {
    "actionTypesMSZ": {
        "title": "Тип действия для МСЗ",
        "raw": "actionTypesMSZ.csv",
        "url": "https://esnsi.gosuslugi.ru/classifiers/23717",
        "code_col": "Code",
        "name_col": "Name",
        "extra": ["Shortname"],
    },
    "serviceAssignmentType": {
        "title": "Тип назначения услуги",
        "raw": "serviceAssignmentType.csv",
        "url": "https://esnsi.gosuslugi.ru/classifiers/23751",
        "code_col": "Code",
        "name_col": "Name",
    },
    "ReferenceFormService": {
        "title": "Форма предоставления услуги",
        "raw": "ReferenceFormService.csv",
        "url": "https://esnsi.gosuslugi.ru/classifiers/23750",
        "code_col": "Code",
        "name_col": "Name",
    },
    "ReferencePeriodService": {
        "title": "Периодичность предоставления услуги",
        "raw": "ReferencePeriodService.csv",
        "url": "https://esnsi.gosuslugi.ru/classifiers/23752",
        "code_col": "Code",
        "name_col": "Name",
    },
    "WaysFinanceMSZ": {
        "title": "Способ финансирования МСЗ",
        "raw": "WaysFinanceMSZ.csv",
        "url": "https://esnsi.gosuslugi.ru/classifiers/26359",
        "code_col": "Code",
        "name_col": "Name",
        "extra": ["codeWaysEGICCO"],
    },
    "SSRF": {
        "title": "Код субъекта РФ (ССРФ)",
        "raw": "SSRF.csv",
        "url": "https://esnsi.gosuslugi.ru/classifiers/15484",
        "code_col": "KOD",
        "name_col": "NAIM",
    },
    "classifierOktmo": {
        "title": "ОКТМО",
        "raw": "classifierOktmo.csv",
        "url": "https://esnsi.gosuslugi.ru/classifiers/16257",
        "code_col": "Код",
        "name_col": "Наименование",
        "extra": ["Дополнительные данные"],
        "normalize": "oktmo",
    },
    "classifierOkei": {
        "title": "ОКЕИ (единицы измерения)",
        "raw": "classifierOkei.csv",
        "url": "https://esnsi.gosuslugi.ru/classifiers/16266",
        "code_col": "Код",
        "name_col": "Наименование единицы измерения",
        "extra": ["Условное обозначение (Национальное)"],
    },
    "docTypesDeepIntegrat": {
        "title": "Тип документа (глубокая интеграция)",
        "raw": "docTypesDeepIntegrat.csv",
        "url": "https://esnsi.gosuslugi.ru/classifiers/23712",
    },
    "reasonStatusChangeMSZ": {
        "title": "Причина изменения статуса МСЗ",
        "raw": "reasonStatusChangeMSZ.csv",
        "url": "https://esnsi.gosuslugi.ru/classifiers/23713",
    },
    "truListES": {
        "title": "Перечень видов ТРУ для ЭС",
        "raw": "truListES.csv",
        "url": "https://esnsi.gosuslugi.ru/classifiers/26185",
        "code_col": "Код вида ТРУ",
        "name_col": "Наименование вида ТРУ",
    },
    "applicationSource": {
        "title": "Источник подачи заявления",
        "raw": "applicationSource.csv",
        "url": "https://esnsi.gosuslugi.ru/classifiers/23755",
    },
    "applicationSubmitType": {
        "title": "Тип подачи заявления",
        "raw": "applicationSubmitType.csv",
        "url": "https://esnsi.gosuslugi.ru/classifiers/23716",
    },
    "applicationStatus": {
        "title": "Статус заявления",
        "raw": "applicationStatus.csv",
        "url": "https://esnsi.gosuslugi.ru/classifiers/23707",
    },
    "deliveryDocumentStatus": {
        "title": "Статус доставочного документа",
        "raw": "deliveryDocumentStatus.csv",
        "url": "https://esnsi.gosuslugi.ru/classifiers/26246",
    },
    "waysDelivery": {
        "title": "Способ осуществления выплаты (доставки)",
        "raw": "waysDelivery.csv",
        "url": "https://esnsi.gosuslugi.ru/classifiers/23806",
    },
    "postalOrganizations": {
        "title": "Организации почтовой связи",
        "raw": "postalOrganizations.csv",
        "url": "https://esnsi.gosuslugi.ru/classifiers/18414",
        "code_col": "INDEX",
        "name_col": "OPSNAME",
    },
    "waysGiving": {
        "title": "Способ вручения",
        "raw": "waysGiving.csv",
        "url": "https://esnsi.gosuslugi.ru/classifiers/23753",
    },
    "addressType": {
        "title": "Тип адреса",
        "raw": "addressType.csv",
        "url": "https://esnsi.gosuslugi.ru/classifiers/12272",
    },
    "reasonsNonPayment": {
        "title": "Причина неоплаты ОНМСЗ",
        "raw": "reasonsNonPayment.csv",
        "url": "https://esnsi.gosuslugi.ru/classifiers/26358",
    },
    "typicalMSZ": {
        "title": "Типовые МСЗ (КМСЗ ЕЦП)",
        "raw": "typicalMSZ.csv",
        "code_col": "Code",
        "name_col": "Name",
    },
    "MSZName": {
        "title": "МСЗ ЕГИССО (архив)",
        "raw": "MSZName.csv",
        "url": "https://esnsi.gosuslugi.ru/classifiers/23754",
        "code_col": "Code",
        "name_col": "FullName",
    },
    "localCategories": {
        "title": "Локальные категории получателей (КМСЗ)",
        "raw": "localCategories.csv",
    },
}

_CACHE: dict[str, tuple[tuple[int, int], list[dict], dict[str, dict]]] = {}

# Дополнения к справочникам, которых может ещё не быть в выгрузке ЕСНСИ
EXTRA_ITEMS = {
    "serviceAssignmentType": [
        {"value": "2", "name": "Проактивно", "label": "2 - Проактивно"},
    ],
}


def _decode(raw: bytes) -> str:
    for enc in ("utf-8-sig", "cp1251", "utf-8"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def raw_path(key: str) -> tuple[Path | None, bool]:
    """Возвращает файл справочника и признак, что он переопределён пользователем."""
    meta = MANIFEST.get(key)
    if not meta:
        return None, False
    override = RAW_DIR / meta["raw"]
    if override.is_file():
        return override, True
    default = DEFAULTS_DIR / meta["raw"]
    if default.is_file():
        return default, False
    return None, False


def _norm(key: str, code: str) -> str:
    code = (code or "").strip()
    if MANIFEST.get(key, {}).get("normalize") == "oktmo":
        code = code.replace(".", "")
    return code


def _pick_col(header: list[str], meta: dict, kind: str) -> int | None:
    key = "code_col" if kind == "code" else "name_col"
    if meta.get(key):
        return header.index(meta[key]) if meta[key] in header else None
    if kind == "code":
        candidates = ["Code", "code", "KOD", "Код", "Код "]
    else:
        candidates = ["Name", "name", "NAIM", "Наименование", "Наименование "]
    for cand in candidates:
        if cand in header:
            return header.index(cand)
    for i, h in enumerate(header):
        low = h.strip().lower()
        if kind == "code" and ("код" in low or low in ("code", "kod")):
            return i
        if kind == "name" and ("наимен" in low or "name" in low or low == "naim"):
            return i
    return None


def _load(key: str):
    meta = MANIFEST.get(key)
    if not meta:
        return [], {}
    path, _is_override = raw_path(key)
    if path is None:
        return [], {}
    stat = path.stat()
    signature = (stat.st_mtime_ns, stat.st_size)
    cached = _CACHE.get(key)
    if cached and cached[0] == signature:
        return cached[1], cached[2]

    text = _decode(path.read_bytes())
    first = text.splitlines()[0] if text.splitlines() else ""
    delim = ";" if first.count(";") >= first.count(",") else ","
    rows = list(csv.reader(io.StringIO(text), delimiter=delim))
    if not rows:
        return [], {}
    header = [h.strip() for h in rows[0]]
    idx = {h: i for i, h in enumerate(header)}
    ci = _pick_col(header, meta, "code")
    ni = _pick_col(header, meta, "name")
    if ci is None:
        ci = 0
    if ni is None:
        ni = 1 if len(header) > 1 else 0
    extras = [(col, idx[col]) for col in meta.get("extra", []) if col in idx]
    items = []
    by_code: dict[str, dict] = {}
    for row in rows[1:]:
        if ci >= len(row):
            continue
        code = _norm(key, row[ci])
        if not code:
            continue
        name = row[ni].strip() if ni < len(row) else ""
        item = {"value": code, "label": f"{code} - {name}" if name else code, "name": name}
        for col, ei in extras:
            if ei < len(row) and row[ei].strip():
                item[col] = row[ei].strip()
        items.append(item)
        by_code.setdefault(code, item)
    for extra in EXTRA_ITEMS.get(key, []):
        if extra["value"] not in by_code:
            item = {
                "value": extra["value"],
                "label": extra.get("label") or f"{extra['value']} - {extra.get('name', '')}",
                "name": extra.get("name", ""),
            }
            items.append(item)
            by_code[item["value"]] = item
    _CACHE[key] = (signature, items, by_code)
    return items, by_code


def field_key(field: str) -> str | None:
    return FIELD_MAP.get(field)


def is_large(field: str) -> bool:
    return field_key(field) == "classifierOktmo"


def options(field: str) -> list[dict] | None:
    key = field_key(field)
    if not key or is_large(field):
        return None
    items, _ = _load(key)
    return items or None


def _sort_key(item: dict):
    code = item.get("value", "")
    if code.isdigit():
        return (0, int(code), code)
    return (1, code.lower())


def label_for(field: str, value: str) -> str:
    key = field_key(field)
    if not key or value in (None, ""):
        return "" if value in (None, "") else str(value)
    _items, by_code = _load(key)
    item = by_code.get(_norm(key, str(value)))
    return item["label"] if item else str(value)


def search(field: str, query: str, limit: int = 50) -> list[dict]:
    key = field_key(field)
    if not key:
        return []
    items, _ = _load(key)
    q = (query or "").strip().lower()
    if not q:
        return sorted(items, key=_sort_key)[:limit]
    out = []
    for item in sorted(items, key=_sort_key):
        if q in item["value"].lower() or q in item.get("name", "").lower():
            out.append(item)
            if len(out) >= limit:
                break
    return out


def validate_value(field: str, value: str) -> tuple[bool, str]:
    key = field_key(field)
    if not key:
        return True, ""
    meta = MANIFEST.get(key, {})
    items, by_code = _load(key)
    path, _is_override = raw_path(key)
    if not items:
        # Файл классификатора есть, но пуст/бит — коды не проверены: не пропускаем.
        if path is not None:
            return False, meta.get("title", key)
        # Классификатор не установлен (например, локальные категории) — проверка формата.
        return True, meta.get("title", key)
    code = _norm(key, value)
    return code in by_code, meta.get("title", key)


def summary() -> list[dict]:
    by_key: dict[str, dict] = {}
    for field, key in FIELD_MAP.items():
        meta = MANIFEST.get(key, {})
        entry = by_key.setdefault(
            key,
            {
                "key": key,
                "title": meta.get("title", key),
                "fields": [],
                "count": 0,
                "raw": meta.get("raw", ""),
                "url": meta.get("url", ""),
                "is_override": False,
            },
        )
        entry["fields"].append(field)
    for key, entry in by_key.items():
        items, _ = _load(key)
        _path, is_override = raw_path(key)
        entry["count"] = len(items)
        entry["is_override"] = is_override
    return list(by_key.values())


MAX_RAW_BYTES = 50 * 1024 * 1024
MAX_FETCH_PAGE_BYTES = 64 * 1024 * 1024


def _reset_kmsz_cache() -> None:
    """Сбрасывает кэш правил КМСЗ (зависит от названий классификаторов)."""
    try:
        from src import kmsz_rules

        kmsz_rules.reset_cache()
    except Exception:  # noqa: BLE001
        pass


def _require_valid_csv(key: str, raw: bytes) -> None:
    """Не даёт записать пустой/битый файл вместо рабочего классификатора."""
    if len(raw) > MAX_RAW_BYTES:
        raise ValueError(
            f"файл классификатора слишком большой ({len(raw)} байт, лимит {MAX_RAW_BYTES})"
        )
    try:
        header, body = csv_matrix(raw)
    except csv.Error as exc:
        raise ValueError(f"файл классификатора {key} битый (не CSV): {exc}") from exc
    if not header or not body:
        raise ValueError(f"файл классификатора {key} пуст или не является CSV")


def save_raw(key: str, raw: bytes) -> str:
    meta = MANIFEST.get(key)
    if not meta:
        raise KeyError(key)
    _require_valid_csv(key, raw)
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    path = RAW_DIR / meta["raw"]
    with storage.locked(path):
        storage.atomic_write_bytes(path, raw)
    _CACHE.pop(key, None)
    _reset_kmsz_cache()
    return str(path)


def reset_raw(key: str) -> bool:
    """Удаляет пользовательское переопределение — возвращается дефолтный файл."""
    meta = MANIFEST.get(key)
    if not meta:
        raise KeyError(key)
    path = RAW_DIR / meta["raw"]
    removed = False
    with storage.locked(path):
        if path.is_file():
            path.unlink()
            removed = True
    _CACHE.pop(key, None)
    _reset_kmsz_cache()
    return removed

def esni_classifier_id(key: str) -> str | None:
    meta = MANIFEST.get(key) or {}
    m = re.search(r"/classifiers/(\d+)", meta.get("url", ""))
    return m.group(1) if m else None


def csv_matrix(raw: bytes):
    text = _decode(raw)
    first = text.splitlines()[0] if text.splitlines() else ""
    delim = ";" if first.count(";") >= first.count(",") else ","
    rows = list(csv.reader(io.StringIO(text), delimiter=delim))
    if not rows:
        return [], []
    header = [c.strip() for c in rows[0]]
    body = [
        tuple(c.strip() for c in r)
        for r in rows[1:]
        if any((c or "").strip() for c in r)
    ]
    return header, sorted(body)


def same_classifier_content(old_raw: bytes, new_raw: bytes) -> bool:
    return csv_matrix(old_raw) == csv_matrix(new_raw)


def fetch_from_esni(key: str, page_size: int = 1000, max_rows: int = 120000) -> dict:
    """Скачивает классификатор из ЕСНСИ в override-хранилище. Возвращает число строк."""
    if key not in MANIFEST:
        raise KeyError(key)
    cid = esni_classifier_id(key)
    if not cid:
        raise ValueError("у классификатора нет ссылки на ЕСНСИ")

    def api(page: int) -> dict:
        url = (
            f"https://esnsi.gosuslugi.ru/rest/ext/v1/classifiers/{cid}/data?"
            + urllib.parse.urlencode({"pageNumber": page, "pageSize": page_size})
        )
        req = urllib.request.Request(url, headers={"Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=60) as resp:
            ctype = (resp.headers.get("Content-Type") or "").lower()
            if "json" not in ctype:
                raise ValueError(
                    f"неожиданный Content-Type ответа ЕСНСИ: {ctype or 'отсутствует'}"
                )
            raw = resp.read(MAX_FETCH_PAGE_BYTES + 1)
            if len(raw) > MAX_FETCH_PAGE_BYTES:
                raise ValueError(
                    f"ответ ЕСНСИ больше {MAX_FETCH_PAGE_BYTES} байт — обновление прервано"
                )
            data = json.loads(raw.decode("utf-8"))
            if not isinstance(data, dict) or not isinstance(data.get("header"), list):
                raise ValueError("ответ ЕСНСИ имеет неожиданную структуру")
            return data

    first = api(1)
    header = [
        (h.get("value", "") if isinstance(h, dict) else "")
        for h in first.get("header", [])
    ]
    total = int(first.get("total") or 0)
    if total > max_rows:
        raise ValueError(
            f"слишком большой: {total} строк (лимит автообновления {max_rows}) — загрузите файл вручную"
        )
    rows = list(first.get("body") or [])
    page = 1
    while len(rows) < total:
        page += 1
        body = api(page).get("body") or []
        if not body:
            break
        rows.extend(body)

    buf = io.StringIO(newline="")
    writer = csv.writer(buf, delimiter=";", quoting=csv.QUOTE_MINIMAL)
    writer.writerow(header)
    for row in rows:
        elems = sorted(row.get("elements") or [], key=lambda e: e.get("order", 0))
        writer.writerow(["" if e.get("value") is None else str(e.get("value")) for e in elems])
    data = buf.getvalue().encode("utf-8-sig")
    current_path, _is_override = raw_path(key)
    if current_path is not None and same_classifier_content(current_path.read_bytes(), data):
        return {"rows": len(rows), "changed": False}
    save_raw(key, data)
    return {"rows": len(rows), "changed": True}
