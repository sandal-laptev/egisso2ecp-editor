"""egisso2ecp-editor — накопление выгрузок ЕГИССО и подготовка пакета для ЕЦП."""
from __future__ import annotations

import io
import functools
import hashlib
import hmac
import json
import secrets
import shutil
import os
import re
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

import markdown
from markdown.extensions.toc import slugify_unicode
from flask import (
    Flask,
    abort,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    send_file,
    send_from_directory,
    url_for,
)

from src import ecp, kmsz_rules, classifiers, storage

BASE_DIR = Path(__file__).resolve().parent
ECP_STORE = Path(
    os.environ.get("WEBFIOSPLIT_ECP_STORE", str(BASE_DIR / "data" / "ecp_store.json"))
)
SCENARIOS_DIR = Path(
    os.environ.get("EGISSO2ECP_FORMATIONS", str(BASE_DIR / "data" / "formations"))
)
FORMATION_REGISTRY = SCENARIOS_DIR / "index.json"
DOCS_DIR = BASE_DIR / "docs"
DOCS_META = [
    {
        "slug": "algoritm-csv-resheniy",
        "title": "Алгоритм формирования CSV сведений о решениях",
        "file": "algoritm-csv-resheniy.md",
        "note": "Колонки, строки, вложенные повторы и полный шаблон столбцов.",
        "section": "docs",
    },
    {
        "slug": "metod-rek-lk-rsmsz",
        "title": "Методические рекомендации по работе в ЛК РСМСЗ",
        "file": "metod-rek-lk-rsmsz.md",
        "note": "Заявления, решения, факты, загрузка CSV/XML и форматно-логический контроль.",
        "section": "docs",
    },
    {
        "slug": "kmsz-metodicheskie-rekomendacii",
        "title": "Методические рекомендации по формированию КМСЗ",
        "file": "kmsz-metodicheskie-rekomendacii.md",
        "note": "Термины, правила и порядок добавления ЛМСЗ, категорий и ТМСЗ в Классификатор МСЗ.",
        "section": "docs",
    },
    {
        "slug": "arhivnye-naznacheniya",
        "title": "Загрузка архивных назначений в ГИС ЕЦП (5 мер)",
        "file": "arhivnye-naznacheniya.md",
        "note": "Порядок загрузки исторических назначений: ЛМСЗ, коды категорий, шаблон «Решения/Периоды».",
        "section": "docs",
    },
    {
        "slug": "instrukciya-razmeshchenie-mszp",
        "title": "Инструкция ЕЦП: размещение сведений о МСЗ(П)",
        "file": "instrukciya-razmeshchenie-mszp.md",
        "note": "Внесение исторических решений в ЕЦП: роль, поля, периоды, пакет и подписание УКЭП.",
        "section": "docs",
    },
    {
        "slug": "ecp-sources",
        "title": "Источники ЕЦП на сайте СФР",
        "file": "ecp-sources.md",
        "note": "Опись скачанных документов и ключевые связи по полям (СМЭВ, КМСЗ, РУВ).",
        "section": "docs",
    },
    {
        "slug": "opeka",
        "title": "Сценарий: опека и попечительство",
        "file": "cookbooks/opeka.md",
        "note": "Начисление выплаты опекуну: шаблон заполнения и чек-лист.",
        "section": "cookbooks",
    },
    {
        "slug": "pensii",
        "title": "Сценарий: пенсионные и ежемесячные выплаты",
        "file": "cookbooks/pensii.md",
        "note": "Назначение пенсии/ЕДВ: поля, справочники, особенности.",
        "section": "cookbooks",
    },
    {
        "slug": "izmenenie-indeksaciya-prodlenie",
        "title": "Сценарий: изменение, индексация, продление",
        "file": "cookbooks/izmenenie-indeksaciya-prodlenie.md",
        "note": "Типы документов 11/10/12, периоды и ошибочные периоды.",
        "section": "cookbooks",
    },
    {
        "slug": "priostanovka-prekrashenie",
        "title": "Сценарий: приостановка и прекращение",
        "file": "cookbooks/priostanovka-prekrashenie.md",
        "note": "Приостановка, возобновление, прекращение, восстановление, аннулирование.",
        "section": "cookbooks",
    },
    {
        "slug": "otkaz",
        "title": "Сценарий: решение об отказе",
        "file": "cookbooks/otkaz.md",
        "note": "Минимальный набор полей и причина отказа.",
        "section": "cookbooks",
    },
    {
        "slug": "certifikat-es",
        "title": "Сценарий: электронный сертификат (ЭС)",
        "file": "cookbooks/certifikat-es.md",
        "note": "Поля ЭС, перечень ТРУ, прекращение и блокировка.",
        "section": "cookbooks",
    },
    {
        "slug": "naturalnaya-usluga",
        "title": "Сценарий: натуральная форма, услуга, льгота",
        "file": "cookbooks/naturalnaya-usluga.md",
        "note": "Неденежные формы: денежный эквивалент и допустимые типы документов.",
        "section": "cookbooks",
    },
    {
        "slug": "istoricheskie-svedeniya",
        "title": "Сценарий: исторические сведения (2023–2026)",
        "file": "cookbooks/istoricheskie-svedeniya.md",
        "note": "Что передавать и что не передавать при переносе исторических данных.",
        "section": "cookbooks",
    },
    {
        "slug": "zayavleniya",
        "title": "Сценарий: заявления о назначении",
        "file": "cookbooks/zayavleniya.md",
        "note": "Шаблон полей заявления по разделу 4 и 8.1.6.",
        "section": "cookbooks",
    },
    {
        "slug": "ruv-postavshchik",
        "title": "Сценарий: реквизиты поставщика и ОНМСЗ в РУВ",
        "file": "cookbooks/ruv-postavshchik.md",
        "note": "Откуда взять ПоставщикИнформации, реквизиты ОНМСЗ, допустимые МСЗ и куда подать заявку.",
        "section": "cookbooks",
    },
    {
        "slug": "fakty-vyplat",
        "title": "Сценарий: факты предоставления и выплат",
        "file": "cookbooks/fakty-vyplat.md",
        "note": "Факт выплаты/предоставления, реквизиты выплаты и причины неоплаты.",
        "section": "cookbooks",
    },
]


MAX_BYTES = 50 * 1024 * 1024
ECP_LOCK = threading.RLock()


@contextmanager
def _locked(path: Path):
    """Потоковая (RLock) + межпроцессная (flock) блокировка на файл хранилища."""
    with ECP_LOCK, storage.locked(path):
        yield

# Реквизиты, общие для всех формирований (хранятся вне формирований, в data/)
GLOBAL_COLUMNS = [
    "ПоставщикИнформации",
    "Решение_ОНМСЗ_ИдентификаторОНМСЗ",
    "Решение_ОНМСЗ_РеквизитыОНМСЗ_ИНН",
    "Решение_ОНМСЗ_РеквизитыОНМСЗ_КПП",
    "Решение_ОНМСЗ_РеквизитыОНМСЗ_ОГРН",
    "Решение_СведенияОНазначении_КодРегиона",
    "Решение_СведенияОНазначении_ОКТМО",
]


def _global_store_path() -> Path:
    env = os.environ.get("EGISSO2ECP_GLOBAL_STORE")
    if env:
        return Path(env)
    return ECP_STORE.parent / "global_store.json"


def _load_global_store() -> dict:
    p = _global_store_path()
    if not p.is_file():
        return {"settings": {}, "journal": []}
    data = storage.load_json(p)
    if not isinstance(data, dict):
        raise storage.StoreCorruptedError(f"файл хранилища {p} имеет неожиданную структуру")
    data.setdefault("settings", {})
    data.setdefault("journal", [])
    return data


def _global_journal_add(data: dict, kind: str, text: str) -> None:
    entries = data.setdefault("journal", [])
    entries.append(
        {
            "at": datetime.now().isoformat(timespec="seconds"),
            "type": kind,
            "text": text,
            "user": _current_user(),
        }
    )
    if len(entries) > 500:
        del entries[:-500]


def _save_global_store(data: dict) -> None:
    p = _global_store_path()
    storage.atomic_write_text(p, json.dumps(data, ensure_ascii=False, indent=1))
app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = MAX_BYTES
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
# при TLS (в т.ч. самоподписанном) кука сессии — только по HTTPS
app.config["SESSION_COOKIE_SECURE"] = os.environ.get("EGISSO2ECP_TLS", "auto").strip().lower() != "off"
_DEV_MODE = os.environ.get("EGISSO2ECP_DEV") == "1"
app.secret_key = os.environ.get("EGISSO2ECP_SECRET") or (
    "egisso2ecp-local-secret" if _DEV_MODE else ""
)


# --- аутентификация и роли -------------------------------------------------

_ROLE_ENV = (
    ("admin", "EGISSO2ECP_ADMIN_USER", "EGISSO2ECP_ADMIN_PASSWORD"),
    ("editor", "EGISSO2ECP_USER", "EGISSO2ECP_PASSWORD"),
    ("viewer", "EGISSO2ECP_VIEWER_USER", "EGISSO2ECP_VIEWER_PASSWORD"),
)


PUBLIC_ENDPOINTS = {"login_page", "login_do", "static", "pwa_manifest", "pwa_sw"}


def _auth_enabled() -> bool:
    return os.environ.get("EGISSO2ECP_AUTH", "on").strip().lower() != "off"


def _users() -> dict[str, tuple[str, str]]:
    users: dict[str, tuple[str, str]] = {}
    for role, uvar, pvar in _ROLE_ENV:
        username = os.environ.get(uvar, "").strip()
        password = os.environ.get(pvar, "")
        if username and password:
            users.setdefault(username, (password, role))
    return users


def _check_startup_config() -> None:
    if _DEV_MODE:
        return
    secret = os.environ.get("EGISSO2ECP_SECRET", "")
    if not secret or secret == "egisso2ecp-local-secret":
        raise RuntimeError(
            "EGISSO2ECP_SECRET не задан или равен значению по умолчанию — "
            "задайте уникальный секрет перед запуском"
        )
    if _auth_enabled() and not _users():
        raise RuntimeError(
            "аутентификация включена, но пользователи не заданы — укажите "
            "EGISSO2ECP_USER/EGISSO2ECP_PASSWORD (или *_ADMIN_*/_VIEWER_*) либо "
            "явно отключите проверку (EGISSO2ECP_AUTH=off только для доверенной сети)"
        )


_check_startup_config()


def _current_user() -> str:
    try:
        return session.get("user") or ""
    except RuntimeError:
        return ""


def _csrf_token() -> str:
    token = session.get("csrf_token")
    if not token:
        token = secrets.token_hex(16)
        session["csrf_token"] = token
    return token


def admin_required(fn):
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        if _auth_enabled() and session.get("role") != "admin":
            abort(403)
        return fn(*args, **kwargs)

    return wrapper


@app.before_request
def _require_auth_and_csrf():
    if not _auth_enabled() or request.endpoint in PUBLIC_ENDPOINTS:
        return None
    user = session.get("user")
    if not user:
        if request.method in ("GET", "HEAD"):
            return redirect(url_for("login_page", next=request.full_path.rstrip("?")))
        return jsonify({"error": "Требуется вход"}), 401
    if request.method == "POST":
        if session.get("role") == "viewer":
            return jsonify({"error": "Роль «просмотр» не позволяет изменять данные"}), 403
        token = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token", "")
        expected = session.get("csrf_token") or ""
        if not expected or not token or not hmac.compare_digest(str(token), str(expected)):
            return jsonify({"error": "Неверный CSRF-токен — обновите страницу и повторите"}), 400
    return None


FIELD_LABELS = {
    "Решение_КодМСЗ": "Код типовой МСЗ (КМСЗ ЕЦП)",
    "Решение_КодЛМСЗ": "UUID локальной МСЗ поставщика (ЕЦП)",
    "Решение_СведенияОНазначении_ЛМСЗ": "Код локальной МСЗ (ЕЦП)",
    "Решение_СведенияОНазначении_КатегорияПолучателяЛокальная": "Код локальной категории (ЕЦП)",
    "Решение_СведенияОНазначении_КодЛокальнойКатегории": "UUID локальной категории (ЕЦП)",
}


FIELD_DOCS = {
    "ПоставщикИнформации": "ruv-postavshchik#что-взять-из-карточки",
    "Решение_ОНМСЗ_ИдентификаторОНМСЗ": "ruv-postavshchik#что-взять-из-карточки",
    "Решение_ОНМСЗ_РеквизитыОНМСЗ_ИНН": "ruv-postavshchik#что-взять-из-карточки",
    "Решение_ОНМСЗ_РеквизитыОНМСЗ_КПП": "ruv-postavshchik#что-взять-из-карточки",
    "Решение_ОНМСЗ_РеквизитыОНМСЗ_ОГРН": "ruv-postavshchik#что-взять-из-карточки",
    "Решение_ТипДокумента": "metod-rek-lk-rsmsz#5-формирование-сведений-о-вынесенном-решении-по-мсзп-для-последующего-размещения-в-ецп",
    "Решение_КодМСЗ": "kmsz-metodicheskie-rekomendacii#общие-положения",
    "Заявление_КодМСЗ": "kmsz-metodicheskie-rekomendacii#общие-положения",
    "ДанныеФактовОказанияУслуг_КодМСЗ": "kmsz-metodicheskie-rekomendacii#общие-положения",
    "Решение_КодЛМСЗ": "ruv-postavshchik#локальные-мсз-и-категории-лк-классификатор-мсз",
    "Решение_СведенияОНазначении_ЛМСЗ": "kmsz-metodicheskie-rekomendacii#порядок-добавления-лмсз-в-классификатор",
    "Решение_СведенияОНазначении_КатегорияПолучателяЛокальная": "kmsz-metodicheskie-rekomendacii#локальные-категории-и-их-правила",
    "Решение_СведенияОНазначении_КодЛокальнойКатегории": "ruv-postavshchik#локальные-мсз-и-категории-лк-классификатор-мсз",
    "Решение_СведенияОНазначении_ПризнакИсторическихДанных": "istoricheskie-svedeniya#обязательные-пометки",
    "Решение_СведенияОНазначении_ПериодыНазначения_ПризнакМонетизации": "naturalnaya-usluga#главное-отличие",
    "Решение_СведенияОВозобновлении_ПериодыРазмерНазначения_ПризнакМонетизации": "naturalnaya-usluga#главное-отличие",
    "Решение_СведенияОбИзменении_ПериодыРазмерНазначения_ПризнакМонетизации": "naturalnaya-usluga#главное-отличие",
    "Решение_СведенияОНазначении_ПериодыНазначения_ДенежныйЭквивалент": "naturalnaya-usluga#главное-отличие",
    "Решение_СведенияОВозобновлении_ПериодыРазмерНазначения_ДенежныйЭквивалент": "naturalnaya-usluga#главное-отличие",
    "Решение_СведенияОбИзменении_ПериодыРазмерНазначения_ДенежныйЭквивалент": "naturalnaya-usluga#главное-отличие",
    "Решение_СведенияОбЭлектронныхСертификатах_ВыпускСертификата_ПереченьТРУ_КодТРУ": "certifikat-es#перечень-тру",
    "Решение_СведенияОбЭлектронныхСертификатах_ВыпускСертификата_ТипCертификата": "certifikat-es#дополнительные-поля-для-решения-о-назначении-тип-3",
    "Решение_СведенияОбЭлектронныхСертификатах_БлокировкаСертификата_ПричинаБлокировкиЭС": "certifikat-es#прекращение-и-обновление",
}


def field_doc(meta: dict) -> str:
    csv = meta.get("csv") if isinstance(meta, dict) else None
    return FIELD_DOCS.get(csv, "")


app.jinja_env.globals["field_doc"] = field_doc


def field_label(meta: dict) -> str:
    csv = meta.get("csv") if isinstance(meta, dict) else None
    return FIELD_LABELS.get(csv) or meta.get("desc") or csv or ""


app.jinja_env.globals["field_label"] = field_label

FIELD_HINTS = {
    "Решение_КодМСЗ": "код типовой МСЗ по КМСЗ ЕЦП, 6 цифр",
    "Решение_КодЛМСЗ": "UUID локальной МСЗ",
    "Решение_СведенияОНазначении_КодЛокальнойКатегории": "UUID локальной категории",
    "Решение_СведенияОНазначении_ЛМСЗ": "числовой код локальной МСЗ",
    "Решение_СведенияОНазначении_КатегорияПолучателяЛокальная": "19 цифр кода локальной категории",
    "Решение_ОНМСЗ_РеквизитыОНМСЗ_ИНН": "10 или 12 цифр, контрольная сумма",
    "Решение_ОНМСЗ_РеквизитыОНМСЗ_КПП": "9 символов: 4 цифры + 2 цифры/буквы + 3 цифры",
    "Решение_ОНМСЗ_РеквизитыОНМСЗ_ОГРН": "13 цифр, контрольная сумма",
    "Решение_СведенияОНазначении_ОКТМО": "8 или 11 цифр",
    "Решение_Получатель_СНИЛС": "XXX-XXX-XXX YY",
    "Решение_СведенияОНазначении_СвязанноеЛицо_СНИЛС": "XXX-XXX-XXX YY",
    "Решение_РеквизитыРешения_ТехническиеДатаВремя": "ГГГГ-ММ-ДДTЧЧ:ММ:СС",
    "Решение_ИДЗаписи": "UUID",
    "ИДПакета": "UUID",
}


def field_hint(meta: dict) -> str:
    if not isinstance(meta, dict):
        return ""
    csv = meta.get("csv") or ""
    if csv in FIELD_HINTS:
        return FIELD_HINTS[csv]
    typ = (meta.get("type") or "").lower()
    if typ.startswith("string (guid)") or csv in ("Решение_ИДЗаписи", "ИДПакета"):
        return "UUID"
    if typ.startswith("datetime"):
        return "ГГГГ-ММ-ДДTЧЧ:ММ:СС"
    if typ.startswith("date"):
        return "ГГГГ-ММ-ДД"
    if typ.startswith("boolean"):
        return "true / false"
    if typ.startswith("decimal"):
        return "число, например 1234.56"
    if typ.startswith("integer") or typ.startswith("long"):
        return "целое число"
    if typ.startswith("string (10") or typ.startswith("string (12"):
        return "10 или 12 цифр"
    if typ.startswith("string (9"):
        return "9 символов"
    return ""


app.jinja_env.globals["field_hint"] = field_hint


def _dict_options(field: str) -> list[dict]:
    return ecp.load_dictionaries().get("options", {}).get(field, [])


def _all_option_fields() -> set[str]:
    return set(classifiers.FIELD_MAP) | set(_dict_options_map().keys())


def _dict_options_map() -> dict:
    return ecp.load_dictionaries().get("options", {})


def _option_label(field: str, value) -> str:
    if value in (None, ""):
        return ""
    value = str(value)
    if field in classifiers.FIELD_MAP:
        return classifiers.label_for(field, value)
    for o in _dict_options(field):
        if str(o.get("value")) == value:
            return o.get("label") or value
    return value


def _search_all_options(field: str, q: str, limit: int = 50, allowed: str = "") -> list[dict]:
    if field in classifiers.FIELD_MAP:
        items = classifiers.search(field, q, limit=500)
    else:
        ql = (q or "").strip().lower()
        items = []
        for o in _dict_options(field):
            v = str(o.get("value", ""))
            label = o.get("label") or v
            name = label.split(" - ", 1)[-1] if " - " in label else label
            if ql and ql not in v.lower() and ql not in name.lower():
                continue
            items.append({"value": v, "label": label, "name": name})

        def _kf(it):
            v = it["value"]
            return (0, int(v), v) if v.isdigit() else (1, v.lower())

        items.sort(key=_kf)
    if allowed:
        aset = {a.strip() for a in allowed.split(",") if a.strip()}
        items = [it for it in items if it["value"] in aset]
    return items[:limit]


app.jinja_env.globals["classifier_label"] = _option_label

STAGES = [
    ("upload", "1. Загрузка", "ecp_upload"),
    ("edit", "2. Редактирование", "ecp_edit"),
    ("validation", "3. Валидация и выгрузка", "ecp_validation"),
]


def clean_name(raw: str) -> str:
    name = (raw or "").replace("\\", "/").split("/")[-1].strip()
    name = re.sub(r"[\x00-\x1f\x7f]", "", name)
    return name or "upload.csv"


def _load_registry() -> dict:
    data = {}
    if FORMATION_REGISTRY.is_file():
        data = storage.load_json(FORMATION_REGISTRY)
        if not isinstance(data, dict):
            raise storage.StoreCorruptedError(
                f"файл реестра {FORMATION_REGISTRY} имеет неожиданную структуру"
            )
    items = data.get("items") or []
    if not items:
        items.insert(
            0,
            {
                "id": "default",
                "title": "Основное",
                "scenario_slug": "",
                "description": "Исходный набор данных",
                "created_at": "",
                "store": "ecp_store.json",
            },
        )
    data["items"] = items
    return data


def _save_registry(reg: dict) -> None:
    storage.atomic_write_text(
        FORMATION_REGISTRY, json.dumps(reg, ensure_ascii=False, indent=1)
    )


def _active_items(reg: dict) -> list[dict]:
    return [i for i in reg.get("items", []) if not i.get("archived")]


def _current_formation_id(reg: dict | None = None) -> str:
    reg = reg or _load_registry()
    active = _active_items(reg)
    fid = session.get("formation_id") or (active[0]["id"] if active else "default")
    if not any(i.get("id") == fid for i in active):
        fid = active[0]["id"] if active else "default"
    return fid


def _current_formation(reg: dict | None = None) -> dict:
    reg = reg or _load_registry()
    fid = _current_formation_id(reg)
    return next(i for i in _active_items(reg) if i["id"] == fid)


def _store_path_for(fid: str) -> Path:
    if fid == "default":
        return ECP_STORE
    return SCENARIOS_DIR / f"{fid}.json"


def _current_store_path() -> Path:
    return _store_path_for(_current_formation_id())


def _active_globals(global_settings: dict) -> set[str]:
    return {col for col in GLOBAL_COLUMNS if str(global_settings.get(col, "")).strip()}


def _hide_globals(store: dict, active_globals: set[str]) -> None:
    """Прячет локальные значения активных глобальных колонок в _hidden_globals."""
    for group in (store.get("groups") or {}).values():
        for rec in group.get("records") or []:
            fields = rec.setdefault("fields", {})
            stash = rec.setdefault("_hidden_globals", {})
            for col in active_globals:
                if col in fields:
                    stash[col] = fields.pop(col)


def _restore_globals(store: dict, active_globals: set[str]) -> None:
    """Возвращает локальные значения из _hidden_globals обратно в fields."""
    for group in (store.get("groups") or {}).values():
        for rec in group.get("records") or []:
            fields = rec.setdefault("fields", {})
            stash = rec.get("_hidden_globals") or {}
            for col, value in stash.items():
                if col not in fields:
                    fields[col] = value


def _load_ecp_store() -> dict:
    path = _current_store_path()
    store = ecp.load_store(path)
    # нормализация СНИЛС только в памяти; запись — при сохранении (не при чтении)
    ecp.fix_snils_in_store(store)
    global_settings = _load_global_store().get("settings") or {}
    active_globals = _active_globals(global_settings)
    for group in (store.get("groups") or {}).values():
        settings = group.setdefault("settings", {})
        for col in active_globals:
            settings[col] = global_settings[col]
    _hide_globals(store, active_globals)
    return store


def _strip_hidden(store: dict) -> dict:
    """Копия store без служебного ключа _hidden_globals (в файл не пишется)."""

    def clean_rec(rec: dict) -> dict:
        return {k: v for k, v in rec.items() if k != "_hidden_globals"}

    out = dict(store)
    out["groups"] = {
        code: {**grp, "records": [clean_rec(r) for r in grp.get("records") or []]}
        for code, grp in (store.get("groups") or {}).items()
    }
    return out


def _save_ecp_store(store: dict) -> None:
    ecp.fix_snils_in_store(store)
    global_settings = _load_global_store().get("settings") or {}
    active_globals = _active_globals(global_settings)
    for group in (store.get("groups") or {}).values():
        settings = group.get("settings") or {}
        for col in active_globals:
            settings.pop(col, None)
    # локальные значения глобальных колонок сохраняем в файле, чтобы они
    # не терялись при снятии глобальной настройки (D-16); служебный
    # _hidden_globals в файл не попадает.
    _restore_globals(store, active_globals)
    try:
        ecp.save_store(_strip_hidden(store), _current_store_path())
    finally:
        _hide_globals(store, active_globals)


def _journal_add(store: dict, kind: str, text: str, details: str = "") -> None:
    entries = store.setdefault("journal", [])
    entries.append(
        {
            "at": datetime.now().isoformat(timespec="seconds"),
            "type": kind,
            "text": text,
            "details": details,
            "user": _current_user(),
        }
    )
    if len(entries) > 500:
        del entries[:-500]


def _export_journal(store: dict) -> list[dict]:
    entries = list(store.get("journal") or [])
    if not entries and store.get("exports"):
        labels = {rec.get("id"): ecp.record_label(rec) for rec in _iter_records(store)}
        for exp in store.get("exports") or []:
            ids = exp.get("record_ids") or []
            entries.append(
                {
                    "at": exp.get("at", ""),
                    "type": "export",
                    "text": f"Выгрузка {str(exp.get('format', '')).upper()}: записей {exp.get('count', len(ids))}, пакет {exp.get('package_id', '')}",
                    "details": ", ".join(labels.get(i, i) for i in ids),
                }
            )
    return list(reversed(entries))


@app.context_processor
def _inject_formations():
    try:
        reg = _load_registry()
        cur = _current_formation(reg)
        store = ecp.load_store(_store_path_for(cur.get("id", "default")))
        role = session.get("role") or ""
        role_labels = {"admin": "администратор", "editor": "редактор", "viewer": "просмотр"}
        return {
            "formations": _active_items(reg),
            "current_formation": cur,
            "export_journal": _export_journal(store),
            "csrf_token": _csrf_token(),
            "current_user": _current_user(),
            "current_role_label": role_labels.get(role, role),
            "is_admin": (not _auth_enabled()) or role == "admin",
            "can_edit": (not _auth_enabled()) or role != "viewer",
        }
    except Exception:  # noqa: BLE001
        return {
            "formations": [],
            "current_formation": {},
            "export_journal": [],
            "csrf_token": "",
            "current_user": "",
            "current_role_label": "",
            "is_admin": False,
            "can_edit": False,
        }


HISTORY_LIMIT = 50
SNAPSHOT_REASONS = {
    "before-save": "перед сохранением",
    "save": "сохранение",
    "import": "импорт",
    "before-restore": "перед восстановлением",
    "restore": "восстановление",
    "before-clear": "перед очисткой",
}


def _history_root() -> Path:
    env = os.environ.get("EGISSO2ECP_HISTORY")
    return Path(env) if env else ECP_STORE.parent / "history"


def _record_hash(rec: dict) -> str:
    payload = {
        k: v
        for k, v in (rec or {}).items()
        if k != "last_export" and not k.startswith("_")
    }
    data = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def _snapshot_dir(fid: str, rid: str) -> Path:
    return _history_root() / (fid or "default") / rid


def _snapshot_record(fid: str, rec: dict, reason: str = "save") -> str | None:
    rid = rec.get("id")
    if not rid:
        return None
    h = _record_hash(rec)
    d = _snapshot_dir(fid, rid)
    d.mkdir(parents=True, exist_ok=True)
    existing = sorted(d.glob("*.json"))
    if existing:
        try:
            last = json.loads(existing[-1].read_text(encoding="utf-8"))
            if last.get("hash") == h:
                return None
        except (OSError, ValueError):
            pass
    now = datetime.now()
    name = now.strftime("%Y%m%dT%H%M%S%f") + f"-{h[:8]}.json"
    payload = {
        "at": now.isoformat(timespec="seconds"),
        "reason": reason,
        "hash": h,
        "record": rec,
    }
    path = d / name
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)
    files = sorted(d.glob("*.json"))
    for old in files[:-HISTORY_LIMIT]:
        try:
            old.unlink()
        except OSError:
            pass
    return name


def _repeat_titles(schema: dict) -> dict:
    out = {}
    for sec in ecp._sections_for_ui_raw(schema):
        if sec.get("repeat"):
            out[sec["repeat"]] = sec.get("title") or sec["repeat"]
    return out


def _fmt_val(value) -> str:
    if value in (None, ""):
        return "пусто"
    if isinstance(value, bool):
        return "true" if value else "false"
    text = str(value).replace("\n", " ").strip()
    return text if len(text) <= 80 else text[:77] + "..."


def _field_label_for(schema: dict, col: str) -> str:
    if col in FIELD_LABELS:
        return FIELD_LABELS[col]
    return (schema.get("by_csv", {}).get(col) or {}).get("desc") or col


def _diff_records(old: dict, new: dict, schema: dict, repeat_titles: dict) -> list[str]:
    changes: list[str] = []
    of = old.get("fields") or {}
    nf = new.get("fields") or {}
    for col in sorted(set(of) | set(nf)):
        a = of.get(col, "")
        b = nf.get(col, "")
        if a == b:
            continue
        label = _field_label_for(schema, col)
        if not a:
            changes.append(f"{label}: добавлено «{_fmt_val(b)}»")
        elif not b:
            changes.append(f"{label}: удалено (было «{_fmt_val(a)}»)")
        else:
            changes.append(f"{label}: {_fmt_val(a)} → {_fmt_val(b)}")
    oreps = old.get("repeats") or {}
    nreps = new.get("repeats") or {}
    for rg in sorted(set(oreps) | set(nreps)):
        a_list = oreps.get(rg) or []
        b_list = nreps.get(rg) or []
        if a_list == b_list:
            continue
        title = repeat_titles.get(rg, rg)
        if len(a_list) != len(b_list):
            changes.append(f"{title}: строк {len(a_list)} → {len(b_list)}")
            continue
        for idx, (a_row, b_row) in enumerate(zip(a_list, b_list), 1):
            for col in sorted(set(a_row) | set(b_row)):
                a = a_row.get(col, "")
                b = b_row.get(col, "")
                if a == b:
                    continue
                label = _field_label_for(schema, col)
                if not a:
                    changes.append(f"{title}, строка {idx} — {label}: добавлено «{_fmt_val(b)}»")
                elif not b:
                    changes.append(f"{title}, строка {idx} — {label}: удалено (было «{_fmt_val(a)}»)")
                else:
                    changes.append(f"{title}, строка {idx} — {label}: {_fmt_val(a)} → {_fmt_val(b)}")
    return changes


def _list_snapshots(fid: str, rid: str, schema: dict | None = None) -> list[dict]:
    d = _snapshot_dir(fid, rid)
    schema = schema or ecp.load_schema()
    repeat_titles = _repeat_titles(schema)
    raw = []
    for path in sorted(d.glob("*.json")):
        try:
            meta = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        raw.append((path.name, meta))
    raw.reverse()
    out = []
    for idx, (name, meta) in enumerate(raw):
        reason = meta.get("reason", "")
        prev_meta = raw[idx + 1][1] if idx + 1 < len(raw) else None
        if prev_meta and isinstance(meta.get("record"), dict) and isinstance(prev_meta.get("record"), dict):
            changes = _diff_records(prev_meta["record"], meta["record"], schema, repeat_titles)
        else:
            changes = ["первый снимок"]
        if not meta.get("record"):
            changes = []
        out.append(
            {
                "name": name,
                "at": meta.get("at", ""),
                "reason": SNAPSHOT_REASONS.get(reason, reason),
                "hash": meta.get("hash", ""),
                "changes": changes,
            }
        )
    return out

def _load_snapshot(fid: str, rid: str, name: str) -> dict | None:
    if not name or "/" in name or name.startswith("."):
        return None
    path = _snapshot_dir(fid, rid) / name
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _iter_records(store: dict):
    for group in (store.get("groups") or {}).values():
        for rec in group.get("records") or []:
            yield rec


def _export_repeats(store: dict, selected_ids: set) -> list[dict]:
    out = []
    for rec in _iter_records(store):
        if rec.get("id") not in selected_ids:
            continue
        le = rec.get("last_export") or {}
        if le.get("hash") and le.get("hash") == _record_hash(rec):
            out.append(
                {
                    "id": rec.get("id"),
                    "label": ecp.record_label(rec),
                    "at": le.get("at", ""),
                    "format": le.get("format", ""),
                    "package_id": le.get("package_id", ""),
                }
            )
    return out


def _mark_exported(store: dict, selected_ids: set, fmt: str, package_id: str) -> None:
    at = datetime.now().isoformat(timespec="seconds")
    exports = store.setdefault("exports", [])
    exports.append(
        {
            "at": at,
            "format": fmt,
            "package_id": package_id,
            "record_ids": sorted(selected_ids),
            "count": len(selected_ids),
        }
    )
    if len(exports) > 200:
        del exports[:-200]
    labels = []
    for rec in _iter_records(store):
        if rec.get("id") in selected_ids:
            rec["last_export"] = {
                "at": at,
                "format": fmt,
                "package_id": package_id,
                "hash": _record_hash(rec),
            }
            labels.append(ecp.record_label(rec))
    _journal_add(
        store,
        "export",
        f"Выгрузка {fmt.upper()}: записей {len(selected_ids)}, пакет {package_id}",
        ", ".join(labels),
    )


def _find_record(store: dict, rid: str):
    for code, group in (store.get("groups") or {}).items():
        for rec in group.get("records") or []:
            if rec.get("id") == rid:
                return code, group, rec
    abort(404)


def _package_index(store: dict) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for _code, group in (store.get("groups") or {}).items():
        for rec in group.get("records") or []:
            pkg = ecp.source_package(rec)
            if pkg:
                out.setdefault(pkg, []).append(rec)
    return out


def _record_siblings(store: dict, rec: dict):
    pkg = ecp.source_package(rec)
    if not pkg:
        return "", []
    recs = _package_index(store).get(pkg, [])
    return pkg, [r for r in recs if r.get("id") != rec.get("id")]


ERROR_COL_RE = re.compile(r"\b(?:Период|Связанное лицо)\s+(\d+):")


def _error_links(errors: list[str], schema: dict, group_code: str = "") -> list[dict]:
    cols = sorted(schema.get("columns", []), key=len, reverse=True)
    common_cols = set(ecp.GROUP_SETTING_COLUMNS)
    global_cols = set(GLOBAL_COLUMNS)
    out = []
    for err in errors:
        text = str(err)
        target = next((c for c in cols if c in text), "")
        if not target and text.startswith("Не заполнен ОНМСЗ"):
            target = "Решение_ОНМСЗ_ИдентификаторОНМСЗ"
        m = ERROR_COL_RE.search(text)
        repeat_index = str(int(m.group(1)) - 1) if m else ""
        targets = [target] if target else []
        if text.startswith("Не заполнен ОНМСЗ"):
            targets = [
                "Решение_ОНМСЗ_ИдентификаторОНМСЗ",
                "Решение_ОНМСЗ_РеквизитыОНМСЗ_ИНН",
                "Решение_ОНМСЗ_РеквизитыОНМСЗ_КПП",
                "Решение_ОНМСЗ_РеквизитыОНМСЗ_ОГРН",
            ]
            target = targets[0]
        out.append(
            {
                "text": text,
                "target": target,
                "targets": targets,
                "repeat_index": repeat_index,
                "global": bool(target and target in global_cols),
                "common": bool(target and target in common_cols and target not in global_cols),
                "group_code": group_code,
            }
        )
    return out


def _package_report(store: dict, errors_by_record: dict) -> list[dict]:
    out = []
    for pkg, recs in _package_index(store).items():
        if len(recs) < 2:
            continue
        bad = sum(1 for r in recs if errors_by_record.get(r.get("id")))
        out.append({"package": pkg, "total": len(recs), "bad": bad})
    return sorted(out, key=lambda x: x["package"])


def _nav(active: str) -> dict:
    return {"stages": STAGES, "active": active}


def _classifier_options() -> dict[str, list[dict]]:
    out = {}
    for field in classifiers.FIELD_MAP:
        opts = classifiers.options(field)
        if opts:
            out[field] = opts
    return out


def _rows_for_group(
    group: dict, errors_by_record: dict, schema: dict, pkg_index: dict | None = None
) -> list[dict]:
    rows = []
    for rec in group.get("records") or []:
        periods = (rec.get("repeats") or {}).get("3.11.1.6") or []
        first_period = periods[0] if periods else {}
        progress = ecp.profile_progress(rec, group, schema)
        pkg = ecp.source_package(rec)
        pkg_recs = (pkg_index or {}).get(pkg, []) if pkg else []
        pkg_total = len(pkg_recs)
        siblings_bad = sum(
            1
            for r in pkg_recs
            if r.get("id") != rec.get("id") and errors_by_record.get(r.get("id"))
        )
        rows.append(
            {
                "package": pkg,
                "package_total": pkg_total,
                "siblings": max(0, pkg_total - 1),
                "siblings_bad": siblings_bad,
                "id": rec.get("id"),
                "label": ecp.record_label(rec),
                "snils": (rec.get("fields") or {}).get("Решение_Получатель_СНИЛС", ""),
                "date": (rec.get("fields") or {}).get("Решение_РеквизитыРешения_ДатаРешения", ""),
                "date_from": first_period.get("Решение_СведенияОНазначении_ПериодыНазначения_ДатаС", ""),
                "date_to": first_period.get("Решение_СведенияОНазначении_ПериодыНазначения_ДатаПо", ""),
                "amount": first_period.get("Решение_СведенияОНазначении_ПериодыНазначения_СуммаКоличество", ""),
                "errors": len(errors_by_record.get(rec.get("id"), [])),
                "progress": progress,
                "exported_at": (rec.get("last_export") or {}).get("at", ""),
                "exported_changed": bool(
                    (rec.get("last_export") or {}).get("hash")
                    and (rec.get("last_export") or {}).get("hash") != _record_hash(rec)
                ),
                "exported_format": (rec.get("last_export") or {}).get("format", ""),
                "exported_package": (rec.get("last_export") or {}).get("package_id", ""),
            }
        )
    return rows


def _groups_context() -> tuple[list[dict], int, int]:
    store = _load_ecp_store()
    schema = ecp.load_schema()
    report = ecp.validate_job(store, schema)
    errors_by_record = {r["record_id"]: r["errors"] for r in report if r.get("record_id")}
    pkg_index = _package_index(store)
    groups = []
    total_records = 0
    total_bad = 0
    for code, group in sorted(
        (store.get("groups") or {}).items(),
        key=lambda kv: (kv[0] == "—", kv[0]),
    ):
        kind = (group.get("kind") or "").strip()
        rows = _rows_for_group(group, errors_by_record, schema, pkg_index)
        total_records += len(rows)
        total_bad += sum(1 for r in rows if r["errors"])
        groups.append(
            {
                "code": code,
                "group": group,
                "kind": kind,
                "kind_label": dict(ecp.MEASURE_KINDS).get(kind, "не выбран"),
                "profile": ecp.profile_counts(schema, kind, "3"),
                "records": rows,
            }
        )
    return groups, total_records, total_bad


# --- вход и выход ---------------------------------------------------------

@app.get("/login")
def login_page():
    # выдать CSRF-токен ещё до входа, чтобы POST /login его проверял
    _csrf_token()
    return render_template(
        "login.html",
        error=request.args.get("error"),
        next_url=request.args.get("next", ""),
    )


@app.post("/login")
def login_do():
    if _auth_enabled():
        token = request.form.get("csrf_token") or ""
        expected = session.get("csrf_token") or ""
        if not expected or not token or not hmac.compare_digest(str(token), str(expected)):
            return redirect(
                url_for("login_page", error="Сессия устарела — обновите страницу и повторите вход")
            )
    username = (request.form.get("username") or "").strip()
    password = request.form.get("password") or ""
    entry = _users().get(username)
    if entry and hmac.compare_digest(entry[0], password):
        session.clear()
        session["user"] = username
        session["role"] = entry[1]
        session["csrf_token"] = secrets.token_hex(16)
        next_url = (request.form.get("next") or "").strip()
        if next_url.startswith("/") and not next_url.startswith("//"):
            return redirect(next_url)
        return redirect(url_for("ecp_upload"))
    return redirect(url_for("login_page", error="Неверное имя пользователя или пароль"))


@app.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("login_page"))


@app.errorhandler(storage.StoreCorruptedError)
def _store_corrupted(exc):
    return (
        "Хранилище повреждено — изменения заблокированы. "
        f"{exc}. Восстановите файл из резервной копии и перезапустите приложение.",
        500,
    )


@app.errorhandler(storage.LockTimeoutError)
def _lock_timeout(exc):
    return f"Сервис занят другой операцией записи. {exc}. Повторите через минуту.", 503


@app.route("/")
def index():
    return redirect(url_for("ecp_upload"))


@app.get("/ecp")
def ecp_legacy():
    return redirect(url_for("ecp_upload"))


@app.get("/upload")
def ecp_upload():
    store = _load_ecp_store()
    groups, total_records, total_bad = _groups_context()
    return render_template(
        "upload.html",
        **_nav("upload"),
        imports=list(reversed((store.get("imports") or [])[-5:])),
        total_records=total_records,
        total_bad=total_bad,
        groups_count=len(groups),
        error=request.args.get("error"),
    )


@app.post("/upload")
def ecp_upload_do():
    upload = request.files.get("file")
    if upload is None or not upload.filename:
        return redirect(url_for("ecp_upload", error="Выберите файл .csv"))
    name = clean_name(upload.filename)
    if not name.lower().endswith(".csv"):
        return redirect(url_for("ecp_upload", error="Нужен файл с расширением .csv"))
    raw = upload.read()
    try:
        rows = ecp.read_source_rows(raw)
    except Exception as exc:  # noqa: BLE001
        return redirect(url_for("ecp_upload", error=f"Не удалось прочитать CSV: {exc}"))
    if not rows:
        return redirect(url_for("ecp_upload", error="В файле нет строк с данными"))
    with _locked(_current_store_path()):
        store = _load_ecp_store()
        summary = ecp.merge_job(store, name, rows)
        _journal_add(
            store,
            "import",
            f"Загрузка {name}: добавлено {summary['added']}, обновлено {summary['updated']}",
        )
        _save_ecp_store(store)
        fid = _current_formation_id()
        updated_ids = set(summary.get("updated_ids") or [])
        if updated_ids:
            for g in (store.get("groups") or {}).values():
                for rec in g.get("records") or []:
                    if rec.get("id") in updated_ids:
                        _snapshot_record(fid, rec, "import")
    return redirect(
        url_for("ecp_edit")
        + f"?added={summary['added']}&updated={summary['updated']}"
    )


@app.post("/reset")
def ecp_reset():
    if request.form.get("confirm") != "1":
        return redirect(url_for("ecp_upload", error="Подтвердите очистку данных формирования"))
    reg = _load_registry()
    expected = (_current_formation(reg).get("title") or "").strip()
    typed = (request.form.get("confirm_title") or "").strip()
    if not expected or typed != expected:
        return redirect(
            url_for("ecp_upload", error="Название формирования введено неверно — данные не очищены")
        )
    with _locked(_current_store_path()):
        store = _load_ecp_store()
        fid = _current_formation_id()
        for g in (store.get("groups") or {}).values():
            for rec in g.get("records") or []:
                _snapshot_record(fid, rec, "before-clear")
        path = _current_store_path()
        if (store.get("groups") or store.get("imports")) and path.is_file():
            backup_dir = path.parent / "backups"
            backup_dir.mkdir(parents=True, exist_ok=True)
            stamp = time.strftime("%Y%m%d-%H%M%S")
            (backup_dir / f"{path.stem}-{stamp}.json").write_bytes(path.read_bytes())
        fresh = ecp.empty_store()
        fresh["journal"] = list(store.get("journal") or [])
        _journal_add(fresh, "reset", "Данные формирования очищены")
        _save_ecp_store(fresh)
    return redirect(url_for("ecp_upload", reset="1"))


@app.get("/global")
def global_settings():
    schema = ecp.load_schema()
    data = _load_global_store()
    fields = [
        f for f in ecp.group_setting_fields(schema) if f["csv"] in set(GLOBAL_COLUMNS)
    ]
    return render_template(
        "global.html",
        **_nav("global"),
        fields=fields,
        settings=data.get("settings") or {},
        classifier_fields=_all_option_fields(),
        saved=request.args.get("saved"),
    )


@app.post("/global")
def global_save():
    with _locked(_global_store_path()):
        data = _load_global_store()
        settings = data.setdefault("settings", {})
        before = dict(settings)
        allowed = set(GLOBAL_COLUMNS)
        for key, value in request.form.items():
            if key.startswith("g__"):
                col = key[3:]
                if col in allowed:
                    settings[col] = value.strip()
        changed = [
            c
            for c in sorted(set(settings) | set(before))
            if settings.get(c, "") != before.get(c, "")
        ]
        if changed:
            _global_journal_add(
                data, "global", "Изменены общие реквизиты: " + ", ".join(changed)
            )
        _save_global_store(data)
    return redirect(url_for("global_settings", saved="1"))


@app.get("/formations")
def formations_page():
    reg = _load_registry()
    cur_id = _current_formation_id(reg)
    items = []
    archived = []
    journals = {}
    for it in reg["items"]:
        store = ecp.load_store(_store_path_for(it["id"]))
        groups = store.get("groups") or {}
        records = sum(len(g.get("records") or []) for g in groups.values())
        imports = store.get("imports") or []
        sources = sorted({imp.get("name", "") for imp in imports if imp.get("name")})
        journal = _export_journal(store)
        journals[it["id"]] = journal
        entry = {
            **it,
            "records": records,
            "imports_count": len(imports),
            "sources": sources,
            "is_current": it["id"] == cur_id,
            "journal_count": len(journal),
        }
        (archived if it.get("archived") else items).append(entry)
    scenarios = [m for m in DOCS_META if m.get("section") == "cookbooks"]
    return render_template(
        "formations.html",
        **_nav("formations"),
        items=items,
        archived=archived,
        scenarios=scenarios,
        journals=journals,
        error=request.args.get("error"),
    )


@app.post("/formations")
def formations_create():
    title = (request.form.get("title") or "").strip()
    if not title:
        return redirect(url_for("formations_page", error="Укажите название формирования"))
    scenario_slug = (request.form.get("scenario_slug") or "").strip()
    description = (request.form.get("description") or "").strip()
    group_code = (request.form.get("group_code") or "").strip()
    upload = request.files.get("file")
    rows = None
    source_name = ""
    if upload and upload.filename:
        source_name = clean_name(upload.filename)
        if not source_name.lower().endswith(".csv"):
            return redirect(url_for("formations_page", error="Нужен файл с расширением .csv"))
        try:
            rows = ecp.read_source_rows(upload.read())
        except Exception as exc:  # noqa: BLE001
            return redirect(url_for("formations_page", error=f"Не удалось прочитать CSV: {exc}"))
        if not rows:
            return redirect(url_for("formations_page", error="В файле нет строк с данными"))
    fid = uuid.uuid4().hex[:12]
    item = {
        "id": fid,
        "title": title,
        "scenario_slug": scenario_slug,
        "description": description,
        "created_at": time.strftime("%Y-%m-%d %H:%M"),
        "store": f"{fid}.json",
    }
    with _locked(FORMATION_REGISTRY):
        reg = _load_registry()
        reg["items"].append(item)
        _save_registry(reg)
    session["formation_id"] = fid
    with _locked(path := _store_path_for(fid)):
        store = ecp.empty_store()
        _journal_add(store, "create", f"Формирование создано: {title}")
        path = _store_path_for(fid)
        if rows is not None:
            summary = ecp.merge_job(store, source_name, rows)
            _journal_add(
                store,
                "import",
                f"Загрузка {source_name}: добавлено {summary['added']}, обновлено {summary['updated']}",
            )
            ecp.save_store(store, path)
        else:
            if scenario_slug:
                rec = ecp.add_template_record(store, scenario_slug, group_code or "—")
                _journal_add(store, "record_add", f"Добавлена пустая запись: {ecp.record_label(rec)}")
                ecp.save_store(store, path)
            else:
                ecp.save_store(store, path)
    if rows is not None:
        return redirect(
            url_for("ecp_edit")
            + f"?added={summary['added']}&updated={summary['updated']}"
        )
    if scenario_slug:
        return redirect(url_for("ecp_record_page", rid=rec["id"]))
    return redirect(url_for("ecp_upload"))


@app.post("/formations/<fid>/add-empty")
def formation_add_empty(fid: str):
    reg = _load_registry()
    item = next((i for i in reg["items"] if i.get("id") == fid), None)
    if item is None or item.get("archived"):
        return redirect(url_for("formations_page", error="Формирование не найдено"))
    session["formation_id"] = fid
    with _locked(_store_path_for(fid)):
        path = _store_path_for(fid)
        store = ecp.load_store(path)
        rec = ecp.add_template_record(store, item.get("scenario_slug", ""), "—")
        _journal_add(store, "record_add", f"Добавлена пустая запись: {ecp.record_label(rec)}")
        ecp.save_store(store, path)
    return redirect(url_for("ecp_record_page", rid=rec["id"]))


@app.post("/formations/switch")
def formation_switch():
    fid = (request.form.get("formation_id") or "").strip()
    reg = _load_registry()
    if not any(i.get("id") == fid and not i.get("archived") for i in reg["items"]):
        return redirect(url_for("formations_page", error="Формирование не найдено"))
    session["formation_id"] = fid
    return redirect(url_for("ecp_edit"))


@app.post("/formations/<fid>/archive")
@admin_required
def formation_archive(fid: str):
    with _locked(FORMATION_REGISTRY):
        reg = _load_registry()
        item = next((i for i in reg["items"] if i.get("id") == fid), None)
        if item is None:
            return redirect(url_for("formations_page", error="Формирование не найдено"))
        if len(_active_items(reg)) <= 1 and not item.get("archived"):
            return redirect(
                url_for("formations_page", error="Нельзя архивировать единственное активное формирование")
            )
        item["archived"] = True
        item["archived_at"] = time.strftime("%Y-%m-%d %H:%M")
        _save_registry(reg)
    try:
        path = _store_path_for(fid)
        with _locked(path):
            store = ecp.load_store(path)
            _journal_add(store, "archive", "Формирование перемещено в архив")
            ecp.save_store(store, path)
    except OSError:
        pass
    if session.get("formation_id") == fid:
        session.pop("formation_id", None)
    return redirect(url_for("formations_page"))


@app.post("/formations/<fid>/restore")
@admin_required
def formation_restore(fid: str):
    with _locked(FORMATION_REGISTRY):
        reg = _load_registry()
        item = next((i for i in reg["items"] if i.get("id") == fid), None)
        if item is None:
            return redirect(url_for("formations_page", error="Формирование не найдено"))
        item.pop("archived", None)
        item.pop("archived_at", None)
        _save_registry(reg)
    try:
        path = _store_path_for(fid)
        with _locked(path):
            store = ecp.load_store(path)
            _journal_add(store, "restore_archive", "Формирование восстановлено из архива")
            ecp.save_store(store, path)
    except OSError:
        pass
    return redirect(url_for("formations_page"))


@app.post("/formations/<fid>/delete")
@admin_required
def formation_delete(fid: str):
    with _locked(FORMATION_REGISTRY):
        reg = _load_registry()
        item = next((i for i in reg["items"] if i.get("id") == fid), None)
        if item is None:
            return redirect(url_for("formations_page", error="Формирование не найдено"))
        if not item.get("archived"):
            return redirect(url_for("formations_page", error="Сначала переместите формирование в архив"))
        reg["items"] = [i for i in reg["items"] if i.get("id") != fid]
        _save_registry(reg)
    path = _store_path_for(fid)
    try:
        if path.is_file():
            path.unlink()
    except OSError:
        pass
    try:
        shutil.rmtree(_history_root() / fid, ignore_errors=True)
    except OSError:
        pass
    if session.get("formation_id") == fid:
        session.pop("formation_id", None)
    return redirect(url_for("formations_page"))


@app.get("/edit")
def ecp_edit():
    groups, total_records, total_bad = _groups_context()
    return render_template(
        "edit.html",
        **_nav("edit"),
        groups=groups,
        total_records=total_records,
        total_bad=total_bad,
        added=request.args.get("added"),
        updated=request.args.get("updated"),
    )


@app.get("/common")
def ecp_common():
    store = _load_ecp_store()
    schema = ecp.load_schema()
    groups = []
    for code, group in sorted(
        (store.get("groups") or {}).items(),
        key=lambda kv: (kv[0] == "—", kv[0]),
    ):
        kind = (group.get("kind") or "").strip()
        groups.append(
            {
                "code": code,
                "group": group,
                "kind": kind,
                "profile": ecp.profile_counts(schema, kind, "3"),
            }
        )
    allowed_by_group = {
        g["code"]: kmsz_rules.allowed_map((g["group"].get("settings") or {}).get("Решение_КодМСЗ", ""))
        for g in groups
    }
    group_fields = [
        f for f in ecp.group_setting_fields(schema) if f["csv"] not in set(GLOBAL_COLUMNS)
    ]
    return render_template(
        "common.html",
        **_nav("common"),
        groups=groups,
        group_fields=group_fields,
        kinds=ecp.MEASURE_KINDS,
        options=_classifier_options(),
        classifier_fields=_all_option_fields(),
        allowed_by_group=allowed_by_group,
    )


@app.post("/common/<code>")
def ecp_common_save(code: str):
    with _locked(_current_store_path()):
        store = _load_ecp_store()
        group = (store.get("groups") or {}).get(code)
        if group is None:
            abort(404)
        kind = (request.form.get("kind") or "").strip()
        if kind not in {k for k, _ in ecp.MEASURE_KINDS}:
            kind = ""
        before_kind = group.get("kind") or ""
        before_settings = dict(group.get("settings") or {})
        group["kind"] = kind
        allowed = set(ecp.GROUP_SETTING_COLUMNS)
        settings = dict(group.get("settings") or {})
        for key, value in request.form.items():
            if key.startswith("g__"):
                col = key[3:]
                if col in allowed:
                    settings[col] = value.strip()
        group["settings"] = settings
        if kind != before_kind or settings != before_settings:
            changes = []
            if kind != before_kind:
                old_label = dict(ecp.MEASURE_KINDS).get(before_kind, before_kind or "не выбран")
                new_label = dict(ecp.MEASURE_KINDS).get(kind, kind or "не выбран")
                changes.append(f"вид МСЗ(П): {old_label} → {new_label}")
            if settings != before_settings:
                changed_cols = [
                    c for c in set(settings) | set(before_settings)
                    if settings.get(c, "") != before_settings.get(c, "")
                ]
                changes.append("поля: " + ", ".join(sorted(changed_cols)) if changed_cols else "общие поля")
            _journal_add(
                store,
                "common",
                f"Изменены общие данные МСЗ(П) {code} — " + "; ".join(changes),
            )
        _save_ecp_store(store)
    return redirect(url_for("ecp_common") + f"#group-{code}")


@app.get("/record/<rid>")
def ecp_record_page(rid: str):
    store = _load_ecp_store()
    schema = ecp.load_schema()
    code, group, rec = _find_record(store, rid)
    eff = ecp.effective_fields(rec, group)
    kind = (group.get("kind") or "").strip()
    doc_type = eff.get("Решение_ТипДокумента") or "3"
    visible = ecp.visible_columns(schema, kind, doc_type) - set(GLOBAL_COLUMNS)
    errors = ecp.validate_record(rec, group, schema)
    error_links = _error_links(errors, schema, code)
    progress = ecp.profile_progress(rec, group, schema)
    pkg, siblings = _record_siblings(store, rec)
    siblings_bad = 0
    for sib in siblings:
        for _c, g2 in (store.get("groups") or {}).items():
            if any(r.get("id") == sib.get("id") for r in g2.get("records") or []):
                if ecp.validate_record(sib, g2, schema):
                    siblings_bad += 1
                break
    required_cols = ecp.required_field_set(schema, kind, doc_type)
    only_required = request.args.get("only_required") == "1"
    only_missing = request.args.get("only_missing") == "1"
    sections = ecp.sections_for_ui(schema, visible)
    if only_missing:
        filtered = []
        for sec in sections:
            if sec.get("repeat"):
                rg = sec["repeat"]
                occs = (rec.get("repeats") or {}).get(rg) or []
                fields = []
                for f in sec["fields"]:
                    if f["csv"] not in required_cols:
                        continue
                    if not occs or any(not str(occ.get(f["csv"]) or "").strip() for occ in occs):
                        fields.append(f)
            else:
                fields = [
                    f
                    for f in sec["fields"]
                    if f["csv"] in required_cols and not str(eff.get(f["csv"]) or "").strip()
                ]
            if fields:
                item = dict(sec)
                item["fields"] = fields
                filtered.append(item)
        sections = filtered
    elif only_required:
        filtered = []
        for sec in sections:
            fields = [f for f in sec["fields"] if f["csv"] in required_cols]
            if fields:
                item = dict(sec)
                item["fields"] = fields
                filtered.append(item)
        sections = filtered
    dicts = ecp.load_dictionaries()
    options = dict(dicts.get("options", {}))
    options.update(_classifier_options())
    if kind:
        allowed = set(ecp.allowed_doc_types(kind))
        if "Решение_ТипДокумента" in options:
            options["Решение_ТипДокумента"] = [
                o for o in options["Решение_ТипДокумента"] if o["value"] in allowed
            ]
    return render_template(
        "record.html",
        **_nav("edit"),
        code=code,
        record=rec,
        eff=eff,
        errors=errors,
        error_links=error_links,
        progress=progress,
        required_cols=required_cols,
        only_required=only_required,
        only_missing=only_missing,
        source_package=pkg,
        package_total=(len(siblings) + 1) if pkg else 0,
        siblings=len(siblings),
        siblings_bad=siblings_bad,
        sections=sections,
        options=options,
        classifier_fields=_all_option_fields(),
        doc_type_allowed=",".join(ecp.allowed_doc_types(kind or "money")),
        classifiers=dicts.get("classifiers", {}),
        snapshots=_list_snapshots(_current_formation_id(), rec["id"], schema),
        field_allowed=kmsz_rules.allowed_map(eff.get("Решение_КодМСЗ") or ""),
    )


def _parse_repeat_map(form) -> dict[str, dict[int, dict[str, str]]]:
    raw: dict[str, dict[int, dict[str, str]]] = {}
    for key, value in form.items():
        if not key.startswith("r__"):
            continue
        parts = key[3:].split("__", 2)
        if len(parts) != 3:
            continue
        rg, idx, col = parts
        if col == "occ_id":
            continue
        try:
            idx_i = int(idx)
        except ValueError:
            continue
        raw.setdefault(rg, {}).setdefault(idx_i, {})[col] = value.strip()
    return raw


def _parse_repeat_ids(form) -> dict[str, dict[int, str]]:
    out: dict[str, dict[int, str]] = {}
    for key, value in form.items():
        if not key.startswith("r__"):
            continue
        parts = key[3:].split("__", 2)
        if len(parts) != 3 or parts[2] != "occ_id":
            continue
        try:
            idx_i = int(parts[1])
        except ValueError:
            continue
        out.setdefault(parts[0], {})[idx_i] = value.strip()
    return out


def _new_occ_id() -> str:
    return uuid.uuid4().hex[:12]


def _repeat_row_clean(cols: dict[str, str]) -> dict[str, str]:
    return {k: v for k, v in cols.items() if v and k != "occ_id"}


def _apply_repeats_full(form, old_repeats: dict) -> dict:
    """Полное сохранение: записи формируются только из отправленных строк.

    Удалённые строки не сохраняются (совпадение по occ_id, для старых записей —
    по индексу).
    """
    raw = _parse_repeat_map(form)
    occ_ids = _parse_repeat_ids(form)
    out: dict[str, list[dict]] = {}
    for rg, by_idx in raw.items():
        old_list = old_repeats.get(rg) or []
        by_occ = {o.get("occ_id"): o for o in old_list if o.get("occ_id")}
        rows: list[dict] = []
        for idx in sorted(by_idx):
            cols = _repeat_row_clean(by_idx[idx])
            if not cols:
                continue
            oid = occ_ids.get(rg, {}).get(idx, "")
            target = by_occ.get(oid) if oid else None
            if target is None and idx < len(old_list) and not old_list[idx].get("occ_id"):
                target = old_list[idx]
            row = dict(cols)
            row["occ_id"] = (target.get("occ_id") if target else "") or _new_occ_id()
            rows.append(row)
        if rows:
            out[rg] = rows
    return out


def _apply_repeats_partial(form, old_repeats: dict) -> dict:
    """Частичное сохранение: обновляются отправленные строки, остальные сохраняются."""
    raw = _parse_repeat_map(form)
    occ_ids = _parse_repeat_ids(form)
    out: dict[str, list[dict]] = {}
    for rg, old_list in old_repeats.items():
        out[rg] = [dict(o) for o in (old_list or [])]
    for rg, by_idx in raw.items():
        rows = out.setdefault(rg, [])
        by_occ = {o.get("occ_id"): o for o in rows if o.get("occ_id")}
        for idx in sorted(by_idx):
            cols = _repeat_row_clean(by_idx[idx])
            if not cols:
                continue
            oid = occ_ids.get(rg, {}).get(idx, "")
            target = by_occ.get(oid) if oid else None
            if target is None and idx < len(rows) and not rows[idx].get("occ_id"):
                target = rows[idx]
            if target is not None:
                target.update(cols)
                target.setdefault("occ_id", _new_occ_id())
            else:
                row = dict(cols)
                row["occ_id"] = _new_occ_id()
                rows.append(row)
    return out


@app.post("/record/<rid>")
def ecp_record_save(rid: str):
    schema = ecp.load_schema()
    leaf_cols = {m["csv"] for m in schema["leaves"]}
    repeated_cols = {m["csv"] for m in schema["leaves"] if m.get("repeat_group")}
    with _locked(_current_store_path()):
        store = _load_ecp_store()
        fid = _current_formation_id()
        code, group, rec = _find_record(store, rid)
        _snapshot_record(fid, rec, "before-save")
        fields = dict(rec.get("fields") or {})
        for key, value in request.form.items():
            if not key.startswith("f__"):
                continue
            col = key[3:]
            if col in leaf_cols and col not in repeated_cols:
                fields[col] = value.strip()
        # очистка полей, скрытых для выбранного типа/вида (R-02)
        kind = (group.get("kind") or "").strip()
        doc_type = fields.get("Решение_ТипДокумента") or "3"
        visible = ecp.visible_columns(schema, kind, doc_type)
        fields = {
            col: v
            for col, v in fields.items()
            if col in visible or col in GLOBAL_COLUMNS
        }
        rec["fields"] = fields
        rec["doc_type"] = fields.get("Решение_ТипДокумента") or "3"
        partial = (
            request.args.get("only_required") == "1"
            or request.args.get("only_missing") == "1"
        )
        if partial:
            rec["repeats"] = _apply_repeats_partial(request.form, rec.get("repeats") or {})
        else:
            rec["repeats"] = _apply_repeats_full(request.form, rec.get("repeats") or {})
        _journal_add(store, "record_save", f"Сохранена запись: {ecp.record_label(rec)}")
        _save_ecp_store(store)
        _snapshot_record(fid, rec, "save")
    only_required = "1" if request.args.get("only_required") == "1" else None
    only_missing = "1" if request.args.get("only_missing") == "1" else None
    return redirect(
        url_for(
            "ecp_record_page",
            rid=rid,
            saved=1,
            only_required=only_required,
            only_missing=only_missing,
        )
    )


@app.post("/record/<rid>/restore/<name>")
def ecp_record_restore(rid: str, name: str):
    with _locked(_current_store_path()):
        store = _load_ecp_store()
        fid = _current_formation_id()
        _code, _group, rec = _find_record(store, rid)
        snap = _load_snapshot(fid, rid, name)
        if not snap or not isinstance(snap.get("record"), dict):
            abort(404)
        _snapshot_record(fid, rec, "before-restore")
        restored = snap["record"]
        for key in ("fields", "repeats", "doc_type", "source"):
            if key in restored:
                rec[key] = restored[key]
        rec["id"] = rid
        _journal_add(
            store,
            "restore",
            f"Запись восстановлена из снимка от {snap.get('at', '')}: {ecp.record_label(rec)}",
        )
        _save_ecp_store(store)
        _snapshot_record(fid, rec, "restore")
    return redirect(url_for("ecp_record_page", rid=rid, restored="1"))


@app.get("/validation")
def ecp_validation():
    store = _load_ecp_store()
    schema = ecp.load_schema()
    report = ecp.validate_job(store, schema)
    bad = [r for r in report if r["errors"]]
    errors_by_record = {r["record_id"]: r["errors"] for r in report if r.get("record_id")}
    packages = _package_report(store, errors_by_record)
    groups, total_records, total_bad = _groups_context()
    return render_template(
        "validation.html",
        **_nav("validation"),
        report=report,
        bad=bad,
        total=len(report),
        groups=groups,
        total_records=total_records,
        total_bad=total_bad,
        packages=packages,
        export_error=False,
    )


def _selected_ids(store: dict, code: str, ids: set[str] | None) -> set[str]:
    selected_ids: set[str] = set()
    for c, grp in (store.get("groups") or {}).items():
        if code and c != code:
            continue
        for rec in grp.get("records") or []:
            if ids is not None and rec.get("id") not in ids:
                continue
            selected_ids.add(rec.get("id"))
    return selected_ids


def _prepare_export_requisites(store: dict, selected_ids: set[str], stamp: str) -> bool:
    """Сохраняет сгенерированные ИДЗаписи и ТехническиеДатаВремя в запись (D-14)."""
    changed = False
    for grp in (store.get("groups") or {}).values():
        for rec in grp.get("records") or []:
            if rec.get("id") not in selected_ids:
                continue
            fields = rec.setdefault("fields", {})
            if not fields.get("Решение_ИДЗаписи"):
                fields["Решение_ИДЗаписи"] = ecp.new_guid()
                changed = True
            if not fields.get("Решение_РеквизитыРешения_ТехническиеДатаВремя"):
                fields["Решение_РеквизитыРешения_ТехническиеДатаВремя"] = stamp
                changed = True
    return changed


@app.get("/export")
def ecp_export():
    if _auth_enabled() and session.get("role") == "viewer":
        return jsonify(
            {"error": "Экспорт изменяет хранилище (пометка выгрузки) — роль «просмотр» запрещена"}
        ), 403
    code = (request.args.get("group") or "").strip()
    codes = [code] if code else None
    ids = {v for v in request.args.getlist("id") if v} or None
    fmt = (request.args.get("format") or "csv").lower()
    store = _load_ecp_store()
    selected_ids = _selected_ids(store, code, ids)
    gaps = ecp.package_gaps(store, selected_ids)
    repeats = _export_repeats(store, selected_ids)
    need_partial = bool(gaps) and request.args.get("confirm_partial") != "1"
    need_repeat = bool(repeats) and request.args.get("confirm_repeat") != "1"
    if need_partial or need_repeat:
        return render_template(
            "export_confirm.html",
            **_nav("validation"),
            gaps=gaps,
            repeats=repeats if need_repeat else [],
            need_partial=need_partial,
            need_repeat=need_repeat,
            fmt=fmt,
            group=code,
            ids=sorted(ids or []),
        )
    try:
        # чтение, построение пакета и пометка — в одной критической секции (D-04)
        with _locked(_current_store_path()):
            store = _load_ecp_store()
            selected_ids = _selected_ids(store, code, ids)
            stamp = datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
            if _prepare_export_requisites(store, selected_ids, stamp):
                _save_ecp_store(store)
            if fmt == "xml":
                data, meta = ecp.build_xml(store, codes, ids)
                ext = "xml"
                mimetype = "application/xml"
            else:
                data, meta = ecp.build_export(store, codes, ids)
                ext = "csv"
                mimetype = "text/csv; charset=utf-8"
            _mark_exported(store, selected_ids, fmt, str(meta.get("package_id") or ""))
            _save_ecp_store(store)
    except ecp.ExportError as exc:
        groups, total_records, total_bad = _groups_context()
        schema = ecp.load_schema()
        return render_template(
            "validation.html",
            **_nav("validation"),
            report=None,
            bad=exc.errors,
            total=len(exc.errors),
            groups=groups,
            total_records=total_records,
            total_bad=total_bad,
            packages=_package_report(store, {}),
            export_error=True,
        )
    parts = []
    if code:
        parts.append(f"lmsz-{code}")
    if ids:
        parts.append(f"selected-{len(ids)}")
    suffix = ("_" + "_".join(parts)) if parts else ""
    name = f"ecp_resheniya{suffix}.{ext}"
    resp = send_file(
        io.BytesIO(data), as_attachment=True, download_name=name, mimetype=mimetype
    )
    resp.headers["Content-Type"] = mimetype
    return resp


@app.errorhandler(413)
def too_large(_err):
    return redirect(url_for("ecp_upload", error="Файл больше 50 МБ"))


@app.get("/classifiers")
def classifiers_page():
    return render_template(
        "classifiers.html",
        **_nav("classifiers"),
        summary=classifiers.summary(),
        saved=request.args.get("saved"),
        updated=request.args.get("updated"),
        unchanged=request.args.get("unchanged"),
        rows=request.args.get("rows"),
        reset=request.args.get("reset"),
        error=request.args.get("error"),
    )


@app.post("/classifiers/upload")
@admin_required
def classifiers_upload():
    key = (request.form.get("key") or "").strip()
    upload = request.files.get("file")
    if not upload or not upload.filename:
        return redirect(url_for("classifiers_page", error="Выберите файл .csv"))
    if key not in classifiers.MANIFEST:
        return redirect(url_for("classifiers_page", error="Неизвестный классификатор"))
    try:
        classifiers.save_raw(key, upload.read())
    except (ValueError, OSError) as exc:
        return redirect(url_for("classifiers_page", error=f"Файл не принят: {exc}"))
    return redirect(url_for("classifiers_page", saved=key))


@app.post("/classifiers/fetch/<key>")
@admin_required
def classifiers_fetch(key: str):
    if key not in classifiers.MANIFEST:
        return redirect(url_for("classifiers_page", error="Неизвестный классификатор"))
    try:
        result = classifiers.fetch_from_esni(key)
    except Exception as exc:  # noqa: BLE001
        return redirect(
            url_for("classifiers_page", error=f"Не удалось обновить «{key}»: {exc}")
        )
    rows = result.get("rows", 0)
    if result.get("changed"):
        return redirect(url_for("classifiers_page", updated=key, rows=rows))
    return redirect(url_for("classifiers_page", unchanged=key, rows=rows))


@app.get("/classifiers/search")
def classifiers_search():
    field = (request.args.get("field") or "").strip()
    q = (request.args.get("q") or "").strip()
    allowed = (request.args.get("allowed") or "").strip()
    return jsonify(_search_all_options(field, q, limit=50, allowed=allowed))


# --- документация ---------------------------------------------------------

def _docs_list() -> list[dict]:
    docs = []
    for meta in DOCS_META:
        path = DOCS_DIR / meta["file"]
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        doc = dict(meta)
        doc["text"] = text
        doc["lines"] = text.count("\n") + 1
        docs.append(doc)
    return docs


def _render_markdown(text: str, embed: bool = False):
    def _link(match):
        url = match.group(1)
        tail = ""
        while url and url[-1] in ".,;:":
            tail = url[-1] + tail
            url = url[:-1]
        if not url:
            return match.group(0)
        return f'<a href="{url}" target="_blank" rel="noopener">{url}</a>{tail}'

    text = re.sub(r'(?<![\w">=\[])(?<!\]\()(https?://[^\s|<>)"\']+)', _link, text)
    md = markdown.Markdown(
        extensions=["tables", "fenced_code", "toc", "sane_lists"],
        extension_configs={"toc": {"slugify": slugify_unicode}},
    )
    html = md.convert(text)

    def _doc_href(match):
        slug = match.group(1)
        anchor = match.group(2) or ""
        url = url_for("docs_page", slug=slug)
        if embed:
            url += "?embed=1"
        return 'href="' + url + anchor + '"'

    html = re.sub(r'href="doc:([^"#]+)(#[^"]*)?"', _doc_href, html)
    html = html.replace("<table>", '<div class="table-wrap"><table>')
    html = html.replace("</table>", "</table></div>")
    return html, md.toc_tokens


def _search_docs(query: str, limit: int = 80) -> list[dict]:
    q = (query or "").strip().lower()
    if not q:
        return []
    out = []
    for doc in _docs_list():
        heading = ""
        for no, line in enumerate(doc["text"].splitlines(), 1):
            if line.startswith("#"):
                heading = line.lstrip("#").strip()
            if q in line.lower():
                snippet = line.strip()
                if len(snippet) > 260:
                    idx = snippet.lower().find(q)
                    start = max(0, idx - 90)
                    snippet = ("…" if start else "") + snippet[start : start + 260] + "…"
                out.append(
                    {
                        "slug": doc["slug"],
                        "title": doc["title"],
                        "heading": heading,
                        "line": no,
                        "snippet": snippet,
                    }
                )
                if len(out) >= limit:
                    return out
    return out


@app.get("/docs")
def docs_index():
    query = (request.args.get("q") or "").strip()
    docs = _docs_list()
    results = _search_docs(query) if query else []
    items = []
    if not query:
        for doc in docs:
            _html, toc = _render_markdown(doc["text"], embed=(request.args.get("embed") == "1"))
            items.append(
                {
                    "slug": doc["slug"],
                    "title": doc["title"],
                    "note": doc["note"],
                    "lines": doc["lines"],
                    "section": doc.get("section", "docs"),
                    "toc": toc[:12],
                }
            )
    return render_template(
        "docs_index.html",
        **_nav("docs"),
        query=query,
        results=results,
        items=items,
    )


@app.get("/docs/<slug>")
def docs_page(slug: str):
    meta = next((m for m in DOCS_META if m["slug"] == slug), None)
    if meta is None:
        abort(404)
    path = DOCS_DIR / meta["file"]
    if not path.is_file():
        abort(404)
    html, toc = _render_markdown(
        path.read_text(encoding="utf-8"), embed=(request.args.get("embed") == "1")
    )
    return render_template(
        "docs_doc.html",
        **_nav("docs"),
        title=meta["title"],
        slug=slug,
        html=html,
        toc=toc,
    )


@app.get("/docs/img/<path:filename>")
def docs_image(filename: str):
    return send_from_directory(DOCS_DIR / "img", filename)


@app.get("/manifest.webmanifest")
def pwa_manifest():
    return send_from_directory(
        app.static_folder, "manifest.webmanifest", mimetype="application/manifest+json"
    )


@app.get("/sw.js")
def pwa_sw():
    resp = send_from_directory(app.static_folder, "sw.js", mimetype="application/javascript")
    resp.headers["Service-Worker-Allowed"] = "/"
    resp.headers["Cache-Control"] = "no-cache"
    return resp


@app.post("/classifiers/reset")
@admin_required
def classifiers_reset():
    key = (request.form.get("key") or "").strip()
    if key not in classifiers.MANIFEST:
        return redirect(url_for("classifiers_page", error="Неизвестный классификатор"))
    classifiers.reset_raw(key)
    return redirect(url_for("classifiers_page", reset=key))


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "8088")), debug=False)
