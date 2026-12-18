"""Правила КМСЗ: допустимые формы, источники и периодичность по коду типовой МСЗ."""
from __future__ import annotations

import csv
from pathlib import Path

from src import classifiers

RULES_PATH = Path(__file__).resolve().parent.parent / "classifiers" / "defaults" / "kmszRules.csv"

_CACHE: dict = {}


def reset_cache() -> None:
    """Полный сброс кэша — вызывать после изменения классификаторов."""
    _CACHE.clear()


def _norm(value: str) -> str:
    return " ".join((value or "").replace("\xa0", " ").split()).strip()


def _load_rules() -> list[dict]:
    if not RULES_PATH.is_file():
        return []
    stat = RULES_PATH.stat()
    sig = (stat.st_mtime_ns, stat.st_size)
    if _CACHE.get("sig") == sig:
        return _CACHE["rows"]
    text = RULES_PATH.read_bytes().decode("utf-8-sig", errors="replace")
    rows = []
    for row in csv.DictReader(text.splitlines(), delimiter=";"):
        rows.append({k: _norm(v) for k, v in row.items() if k})
    _CACHE["sig"] = sig
    _CACHE["rows"] = rows
    _CACHE.pop("by_code", None)
    return rows


def _classifier_maps() -> tuple[dict, dict, dict]:
    forms, _ = classifiers._load("ReferenceFormService")
    finance, _ = classifiers._load("WaysFinanceMSZ")
    periods, _ = classifiers._load("ReferencePeriodService")
    form_by_name = {_norm(i["name"]).lower(): i["value"] for i in forms}
    finance_by_name = {_norm(i["name"]).lower(): i["value"] for i in finance}
    period_by_code = {i["value"]: i["name"] for i in periods}
    return form_by_name, finance_by_name, period_by_code


def _by_code() -> dict[str, list[dict]]:
    _load_rules()
    if "by_code" in _CACHE:
        return _CACHE["by_code"]
    form_by_name, finance_by_name, _ = _classifier_maps()
    out: dict[str, list[dict]] = {}
    for row in _CACHE["rows"]:
        code = row.get("TypicalMSZCode", "")
        if not code:
            continue
        form_value = form_by_name.get(row.get("Form", "").lower(), "")
        finance_value = finance_by_name.get(row.get("FinanceSource", "").lower(), "")
        out.setdefault(code, []).append(
            {
                **row,
                "form_value": form_value,
                "finance_value": finance_value,
            }
        )
    _CACHE["by_code"] = out
    return out


def rules_for(code: str) -> list[dict]:
    return _by_code().get(str(code or "").strip(), [])


def _period_family(value: str) -> str:
    low = _norm(value).lower()
    if low == "разовая":
        return "once"
    if low == "периодическая":
        return "periodic"
    if low == "мультипериодическая":
        return "multi"
    return ""


def allowed_map(code: str) -> dict:
    """Возвращает допустимые коды полей формы/финансирования/периодичности для ТМСЗ."""
    rows = rules_for(code)
    if not rows:
        return {}
    forms = sorted({r["form_value"] for r in rows if r.get("form_value")})
    finance = sorted({r["finance_value"] for r in rows if r.get("finance_value")})
    _, _, period_by_code = _classifier_maps()
    period_allowed = set()
    for r in rows:
        fam = _period_family(r.get("Periodicity", ""))
        if fam == "once":
            period_allowed.add("1")
        elif fam == "periodic":
            period_allowed.update(c for c in period_by_code if c != "1")
        elif fam == "multi":
            period_allowed.update(period_by_code.keys())
    return {
        "Решение_СведенияОНазначении_ФормаПредоставления": ",".join(forms),
        "Решение_СведенияОНазначении_ИсточникФинансирования": ",".join(finance),
        "Решение_СведенияОНазначении_ПериодичностьПредоставления": ",".join(
            c for c in period_by_code if c in period_allowed
        ),
    }


def check_selection(code: str, form: str = "", finance: str = "", periodicity: str = "") -> list[tuple[str, str]]:
    """Проверяет допустимость выбранных значений по правилам ТМСЗ.

    Возвращает список (колонка, текст ошибки).
    """
    rows = rules_for(code)
    if not rows:
        return []
    form = (form or "").strip()
    finance = (finance or "").strip()
    periodicity = (periodicity or "").strip()
    problems: list[tuple[str, str]] = []
    form_by_name, finance_by_name, period_by_code = _classifier_maps()
    form_names = {v: k for k, v in form_by_name.items()}
    finance_names = {v: k for k, v in finance_by_name.items()}
    allowed_forms = {r.get("form_value") for r in rows if r.get("form_value")}
    allowed_finance = {r.get("finance_value") for r in rows if r.get("finance_value")}
    if form and form not in allowed_forms:
        name = classifiers.label_for("Решение_СведенияОНазначении_ФормаПредоставления", form)
        problems.append(
            (
                "Решение_СведенияОНазначении_ФормаПредоставления",
                f"Форма предоставления «{name}» не предусмотрена для выбранного кода типовой МСЗ",
            )
        )
    if finance and finance not in allowed_finance:
        name = classifiers.label_for("Решение_СведенияОНазначении_ИсточникФинансирования", finance)
        problems.append(
            (
                "Решение_СведенияОНазначении_ИсточникФинансирования",
                f"Источник финансирования «{name}» не предусмотрен для выбранного кода типовой МСЗ",
            )
        )
    if periodicity:
        allowed_periods = set(allowed_map(code).get(
            "Решение_СведенияОНазначении_ПериодичностьПредоставления", ""
        ).split(","))
        if periodicity not in allowed_periods:
            name = period_by_code.get(periodicity, periodicity)
            problems.append(
                (
                    "Решение_СведенияОНазначении_ПериодичностьПредоставления",
                    f"Периодичность «{name}» не предусмотрена для выбранного кода типовой МСЗ",
                )
            )
    if form and finance and not problems:
        matched = False
        for r in rows:
            if r.get("form_value") != form or r.get("finance_value") != finance:
                continue
            fam = _period_family(r.get("Periodicity", ""))
            if not periodicity or fam == "multi" or (fam == "once" and periodicity == "1") or (
                fam == "periodic" and periodicity != "1"
            ):
                matched = True
                break
        if not matched:
            problems.append(
                (
                    "Решение_СведенияОНазначении_ФормаПредоставления",
                    "Комбинация формы предоставления, источника финансирования и периодичности не предусмотрена правилами для выбранного кода типовой МСЗ",
                )
            )
    return problems
