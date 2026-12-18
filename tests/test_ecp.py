from __future__ import annotations

import csv
import io
import re
import tempfile
from datetime import datetime
from pathlib import Path

import pytest

from src import ecp, classifiers, kmsz_rules, storage

import app as webapp  # noqa: E402

webapp.ECP_STORE = Path(tempfile.mkdtemp(prefix="egisso2ecp-test-")) / "ecp_store.json"
_fdir = Path(tempfile.mkdtemp(prefix="egisso2ecp-formations-"))
webapp.SCENARIOS_DIR = _fdir
webapp.FORMATION_REGISTRY = _fdir / "index.json"

HEADER = (
    "Внешний UUID пакета;Внешний UUID факта назначения;"
    "Фамилия получателя МСЗ(П);Имя получателя МСЗ(П);Отчество получателя МСЗ(П);"
    "СНИЛС получателя МСЗ(П);Код ЛМСЗ;Дата решения;Дата начала;Дата окончания;"
    "Размер назначения;Сумма-эквивалент;ФИО лица-основания;"
    "СНИЛС лица-основания;Дата загрузки"
)
ROW = (
    "pkg-1;9bd9f526-ab12-47cc-a16f-54ae1b245005;Тумакова;Наталья;Сергеевна;"
    "2275002404;1;22-09-2016;01-01-2025;31-12-2025;17107.00;17107.00;"
    "Микстайс Данила Владимирович;194-691-653 23;16-12-2025 17:29"
)
ROW2 = (
    "pkg-2;11111111-2222-3333-4444-555555555555;Иванова;Анна;Петровна;"
    "075-917-743 08;1;11-09-2017;01-01-2025;31-12-2025;17107.00;17107.00;"
    "Сивирин Вячеслав Романович;175-776-094 21;04-12-2025 12:48"
)
SAMPLE = HEADER + "\n" + ROW + "\n"
SAMPLE2 = HEADER + "\n" + ROW + "\n" + ROW2 + "\n"

GROUP_FORM = {
    "kind": "money",
    "g__ПоставщикИнформации": "12345",
    "g__Решение_ОНМСЗ_РеквизитыОНМСЗ_ИНН": "7707083893",
    "g__Решение_ОНМСЗ_РеквизитыОНМСЗ_КПП": "770701001",
    "g__Решение_ОНМСЗ_РеквизитыОНМСЗ_ОГРН": "1027700132195",
    "g__Решение_КодМСЗ": "120009",
    "g__Решение_КодЛМСЗ": "11111111-2222-3333-4444-555555555555",
    "g__Решение_СведенияОНазначении_ЛМСЗ": "60160001",
    "g__Решение_СведенияОНазначении_КатегорияПолучателяЛокальная": "2200000000000000000",
    "g__Решение_СведенияОНазначении_КодЛокальнойКатегории": "22222222-3333-4444-5555-666666666666",
    "g__Решение_ТипДействия": "1",
    "g__Решение_СведенияОНазначении_ОснованиеРешения": "1",
    "g__Решение_СведенияОНазначении_ФормаПредоставления": "1",
    "g__Решение_СведенияОНазначении_ПериодичностьПредоставления": "1",
    "g__Решение_СведенияОНазначении_ИсточникФинансирования": "1",
}


def fill_for_export(job, kind="money"):
    schema = ecp.load_schema()
    for code, group in job["groups"].items():
        group["kind"] = kind
        for k, v in GROUP_FORM.items():
            if k.startswith("g__"):
                group["settings"][k[3:]] = v
        for rec in group["records"]:
            rec["fields"]["Решение_РеквизитыРешения_НомерРешения"] = "42-1"
            rec["fields"]["Решение_СведенияОНазначении_ИДЗаявления"] = "10937"
            for rel in rec["repeats"].get("3.11.1.7", []):
                rel["Решение_СведенияОНазначении_СвязанноеЛицо_ДатаРождения"] = "1980-01-01"
    return schema


def test_make_job_prefills_egisso_data():
    rows = ecp.read_source_rows(SAMPLE.encode("utf-8"))
    job = ecp.make_job("sample.csv", rows)
    assert list(job["groups"]) == ["1"]
    rec = job["groups"]["1"]["records"][0]
    f = rec["fields"]
    assert f["Решение_Получатель_СНИЛС"] == "022-750-024 04"
    assert ecp.normalize_snils("865618867") == "008-656-188 67"
    assert ecp.normalize_snils("2275002404") == "022-750-024 04"
    assert ecp.normalize_snils("022-750-024 04") == "022-750-024 04"
    assert f["Решение_Получатель_ФИО_Фамилия"] == "Тумакова"
    assert f["Решение_РеквизитыРешения_ДатаРешения"] == "2016-09-22"
    assert f["Решение_ТипДокумента"] == "3"
    assert rec["key"] == "9bd9f526-ab12-47cc-a16f-54ae1b245005"
    assert rec["source_package"] == "pkg-1"
    period = rec["repeats"]["3.11.1.6"][0]
    assert period["Решение_СведенияОНазначении_ПериодыНазначения_СуммаКоличество"] == "17107.00"
    related = rec["repeats"]["3.11.1.7"][0]
    assert related["Решение_СведенияОНазначении_СвязанноеЛицо_ФИО_Фамилия"] == "Микстайс"


def test_merge_accumulates_without_duplicates():
    store = ecp.empty_store()
    rows = ecp.read_source_rows(SAMPLE2.encode("utf-8"))
    s1 = ecp.merge_job(store, "part1.csv", rows[:1])
    assert s1["added"] == 1 and s1["updated"] == 0 and s1["matched"] == 0
    # повторный импорт без изменений: ключ найден, данные те же — matched, не updated
    s2 = ecp.merge_job(store, "part2.csv", rows)
    assert s2["added"] == 1 and s2["updated"] == 0 and s2["matched"] == 1
    recs = store["groups"]["1"]["records"]
    assert len(recs) == 2
    recs[0]["fields"]["Решение_РеквизитыРешения_НомерРешения"] = "42-1"
    s3 = ecp.merge_job(store, "part3.csv", rows[:1])
    assert s3["updated"] == 0 and s3["matched"] == 1
    assert recs[0]["fields"]["Решение_РеквизитыРешения_НомерРешения"] == "42-1"
    assert len(recs) == 2


def test_merge_deduplicates_keys_within_one_file():
    store = ecp.empty_store()
    rows = ecp.read_source_rows((HEADER + "\n" + ROW + "\n" + ROW + "\n").encode("utf-8"))
    summary = ecp.merge_job(store, "dup.csv", rows)
    assert summary["added"] == 1
    assert summary["matched"] == 1
    recs = store["groups"]["1"]["records"]
    assert len(recs) == 1


def test_profile_depends_on_measure_kind():
    schema = ecp.load_schema()
    money = ecp.profile_counts(schema, "money", "3")
    service = ecp.profile_counts(schema, "service", "3")
    cert = ecp.profile_counts(schema, "certificate", "3")
    assert money["total_fields"] == service["total_fields"]
    assert cert["total_fields"] > money["total_fields"]
    assert cert["total_required"] > money["total_required"]
    cert_visible = ecp.visible_columns(schema, "certificate", "3")
    assert (
        "Решение_СведенияОбЭлектронныхСертификатах_ВыпускСертификата_НомерКартыМИР"
        in cert_visible
    )
    assert "Решение_СведенияОНазначении_ПериодыНазначения_ДенежныйЭквивалент" in ecp.required_columns(
        schema, "service", "3"
    )
    assert "Решение_СведенияОНазначении_ПериодыНазначения_ДенежныйЭквивалент" not in ecp.required_columns(
        schema, "money", "3"
    )
    # сертификат ограничивает типы документов
    assert ecp.allowed_doc_types("certificate") == ["1", "3", "4", "5"]


def test_validation_kind_rules():
    rows = ecp.read_source_rows(SAMPLE.encode("utf-8"))
    job = ecp.make_job("sample.csv", rows)
    schema = ecp.load_schema()
    assert ecp.validate_job(job, schema)[0]["errors"]

    fill_for_export(job, kind="service")
    rec = job["groups"]["1"]["records"][0]
    rec["repeats"]["3.11.1.6"][0].pop(
        "Решение_СведенияОНазначении_ПериодыНазначения_ДенежныйЭквивалент", None
    )
    errs = ecp.validate_job(job, schema)[0]["errors"]
    assert any("Денежный эквивалент" in e for e in errs)

    fill_for_export(job, kind="certificate")
    errs = ecp.validate_job(job, schema)[0]["errors"]
    assert any("сертификат" in e.lower() for e in errs)
    for col in ecp.CERT_REQUIRED:
        rec["fields"][col] = "x"
    rec["fields"]["Решение_СведенияОбЭлектронныхСертификатах_ВыпускСертификата_ДатаНачалаДействияЭС"] = "2025-01-01"
    rec["fields"]["Решение_СведенияОбЭлектронныхСертификатах_ВыпускСертификата_НомерКартыМИР"] = "2200000000000000"
    errs = ecp.validate_job(job, schema)[0]["errors"]
    assert not any("сертификат" in e.lower() for e in errs)


def test_validation_and_csv_export():
    rows = ecp.read_source_rows(SAMPLE.encode("utf-8"))
    job = ecp.make_job("sample.csv", rows)
    schema = fill_for_export(job)
    assert ecp.validate_job(job, schema)[0]["errors"] == []

    data, meta = ecp.build_export(job)
    assert data.startswith(b"\xef\xbb\xbf")
    assert meta["records"] == 1
    table = list(csv.reader(io.StringIO(data.decode("utf-8-sig")), delimiter=";"))
    columns = schema["columns"]
    assert table[0] == columns
    assert len(table[0]) == 107
    base = {columns[i]: v for i, v in enumerate(table[1]) if v}
    assert set(base) == {"ПоставщикИнформации", "ИДПакета", "КоличествоЗаписей"}
    recrow = {columns[i]: v for i, v in enumerate(table[2]) if v}
    assert recrow["Решение_Получатель_СНИЛС"] == "022-750-024 04"
    assert "Решение_СведенияОНазначении_ПериодыНазначения_СуммаКоличество" not in recrow
    assert "ПоставщикИнформации" not in recrow
    prow = {columns[i]: v for i, v in enumerate(table[3]) if v}
    assert all(c.startswith("Решение_СведенияОНазначении_ПериодыНазначения_") for c in prow)
    rrow = {columns[i]: v for i, v in enumerate(table[4]) if v}
    assert all("СвязанноеЛицо" in c for c in rrow)


def test_xml_export():
    rows = ecp.read_source_rows(SAMPLE.encode("utf-8"))
    job = ecp.make_job("sample.csv", rows)
    fill_for_export(job)
    data, meta = ecp.build_xml(job)
    text = data.decode("utf-8")
    assert meta["records"] == 1
    assert text.startswith('<?xml version="1.0" encoding="UTF-8"?>')
    assert "<ns0:ЭДСФР" in text
    assert 'xmlns:ns0="http://пф.рф/МСЗСР/2026-06-01"' in text
    assert 'xmlns:УТ8="http://пф.рф/УТ/2025-01-01"' in text
    assert "<ns0:МСЗСР>" in text
    assert "<ns0:ПоставщикИнформации>12345</ns0:ПоставщикИнформации>" in text
    assert "<ns0:Решение>" in text
    assert "<ns0:ИДЗаписи>" in text
    assert "<ns0:Получатель>" in text and "<УТ8:СНИЛС>022-750-024 04</УТ8:СНИЛС>" in text
    assert "<ns0:ПериодыНазначения>" in text
    assert "<ns0:СвязанноеЛицо>" in text
    assert "<ns0:КоличествоЗаписей>1</ns0:КоличествоЗаписей>" in text


def test_web_flow_three_stages():
    client = webapp.app.test_client()
    assert client.get("/").status_code == 302
    assert client.get("/ecp").status_code == 302
    for path in ("/upload", "/edit", "/common", "/validation"):
        assert client.get(path).status_code == 200

    r = client.post(
        "/upload",
        data={"file": (io.BytesIO(SAMPLE2.encode("cp1251")), "egisso.csv")},
        content_type="multipart/form-data",
    )
    assert r.status_code == 302
    assert r.headers["Location"].startswith("/edit?added=2")
    client.post(
        "/upload",
        data={"file": (io.BytesIO(SAMPLE2.encode("cp1251")), "egisso.csv")},
        content_type="multipart/form-data",
    )
    html = client.get("/edit").data.decode("utf-8")
    assert "Тумакова" in html and "Иванова" in html
    assert html.count("Открыть") == 2
    assert 'data-label="Получатель"' in html and 'data-label="Пакет"' in html
    rid = re.search(r"/record/([a-f0-9]+)", html).group(1)

    r = client.post("/global", data=GROUP_FORM)
    assert r.status_code == 302
    r = client.post("/common/1", data=GROUP_FORM)
    assert r.status_code == 302
    common_html = client.get("/common").data.decode("utf-8")
    assert 'value="money" selected' in common_html
    assert 'value="1 - Денежная"' in common_html
    assert 'name="g__Решение_СведенияОНазначении_ФормаПредоставления" value="1"' in common_html

    r = client.get(f"/record/{rid}")
    assert r.status_code == 200
    rec_html = r.data.decode("utf-8")
    assert "обяз. " in rec_html and "полей " in rec_html
    assert "Только обязательные поля" in rec_html
    assert 'name="f__Решение_ТипДокумента" value="3"' in rec_html
    assert 'value="3 - Решение о назначении"' in rec_html
    assert 'data-classifier-csv="Решение_СведенияОНазначении_ПериодыНазначения_ЕдИзмерения"' in rec_html
    assert 'data-classifier-combo' in rec_html
    assert 'data-classifier-url="/classifiers/search?field=' in rec_html
    r = client.get(f"/record/{rid}?only_required=1")
    only_html = r.data.decode("utf-8")
    assert "Показать все поля" in only_html
    assert "Комментарий" not in only_html
    form = {
        "f__Решение_ТипДокумента": "3",
        "f__Решение_Получатель_СНИЛС": "022-750-024 04",
        "f__Решение_Получатель_ФИО_Фамилия": "Тумакова",
        "f__Решение_Получатель_ФИО_Имя": "Наталья",
        "f__Решение_Получатель_ФИО_Отчество": "Сергеевна",
        "f__Решение_РеквизитыРешения_НомерРешения": "42-1",
        "f__Решение_РеквизитыРешения_ДатаРешения": "2016-09-22",
        "f__Решение_СведенияОНазначении_ПризнакИсторическихДанных": "true",
        "r__3.11.1.6__0__Решение_СведенияОНазначении_ПериодыНазначения_СуммаКоличество": "17107.00",
        "r__3.11.1.6__0__Решение_СведенияОНазначении_ПериодыНазначения_ЕдИзмерения": "643",
        "r__3.11.1.6__0__Решение_СведенияОНазначении_ПериодыНазначения_ДатаС": "2025-01-01",
        "r__3.11.1.6__0__Решение_СведенияОНазначении_ПериодыНазначения_ДатаПо": "2025-12-31",
        "r__3.11.1.7__0__Решение_СведенияОНазначении_СвязанноеЛицо_СНИЛС": "194-691-653 23",
        "r__3.11.1.7__0__Решение_СведенияОНазначении_СвязанноеЛицо_ФИО_Фамилия": "Микстайс",
        "r__3.11.1.7__0__Решение_СведенияОНазначении_СвязанноеЛицо_ДатаРождения": "1980-01-01",
    }
    r = client.post(f"/record/{rid}", data=form)
    assert r.status_code == 302

    val_html = client.get("/validation").data.decode("utf-8")
    assert "с ошибками: 1" in val_html

    r = client.get(f"/export?id={rid}&format=csv")
    assert r.status_code == 200
    table = list(csv.reader(io.StringIO(r.data.decode("utf-8-sig")), delimiter=";"))
    assert len(table) == 5
    assert table[1][0] == "12345"

    r = client.get(f"/export?id={rid}&format=xml")
    assert r.status_code == 200
    assert "Повторная выгрузка без изменений" in r.data.decode("utf-8")

    r = client.get(f"/export?id={rid}&format=xml&confirm_repeat=1")
    assert r.status_code == 200
    assert "<ns0:ЭДСФР" in r.data.decode("utf-8")
    assert r.headers["Content-Type"].startswith("application/xml")


def test_classifier_store_and_validation():
    assert classifiers.validate_value("Решение_ТипДействия", "1")[0]
    assert not classifiers.validate_value("Решение_ТипДействия", "999")[0]
    assert classifiers.validate_value("Решение_СведенияОНазначении_ОКТМО", "40327000")[0]
    found = classifiers.search("Решение_СведенияОНазначении_ОКТМО", "Коломяги", 5)
    assert any(item["value"] == "40327000" for item in found)
    assert classifiers.options("Решение_СведенияОНазначении_ФормаПредоставления")
    summary = classifiers.summary()
    assert len(summary) == 22
    missing = [x for x in summary if not x["count"]]
    assert [x["key"] for x in missing] == ["localCategories"]
    assert all(x["url"].startswith("https://esnsi.gosuslugi.ru/classifiers/") for x in summary if x["key"] not in ("localCategories", "typicalMSZ"))
    assert any(x["key"] == "reasonStatusChangeMSZ" and x["url"].endswith("/23713") for x in summary)
    assert any(x["key"] == "typicalMSZ" and x["count"] == 387 for x in summary)
    assert classifiers.validate_value("Решение_КодМСЗ", "120009")[0]
    assert classifiers.validate_value(
        "Решение_СведенияОНазначении_ПериодыНазначения_ЕдИзмерения", "383"
    )[0]
    okei = [s for s in classifiers.summary() if s["key"] == "classifierOkei"][0]
    assert okei["count"] > 500
    assert "Решение_СведенияОНазначении_ПериодыНазначения_ЕдИзмерения" in okei["fields"]

    rows = ecp.read_source_rows(SAMPLE.encode("utf-8"))
    job = ecp.make_job("sample.csv", rows)
    fill_for_export(job)
    job["groups"]["1"]["settings"]["Решение_ТипДействия"] = "999"
    errs = ecp.validate_job(job, ecp.load_schema())[0]["errors"]
    assert any("отсутствует в справочнике" in e for e in errs)

    client = webapp.app.test_client()
    r = client.get("/classifiers")
    assert r.status_code == 200
    assert "ОКТМО" in r.data.decode("utf-8")
    r = client.get("/classifiers/search?field=Решение_СведенияОНазначении_ОКТМО&q=Коломяги")
    assert r.status_code == 200
    assert any(item["value"] == "40327000" for item in r.get_json())
    r = client.get("/classifiers/search?field=Решение_КодМСЗ&q=инвалид")
    assert r.status_code == 200
    assert any("инвалид" in item["name"].lower() for item in r.get_json())
    r = client.get("/classifiers/search?field=Решение_ТипДокумента&q=назнач")
    assert r.status_code == 200
    assert any(item["value"] == "3" for item in r.get_json())
    r = client.get("/classifiers/search?field=Решение_ТипДокумента&allowed=1,3&q=")
    assert {item["value"] for item in r.get_json()} == {"1", "3"}


def test_classifier_override_and_reset():
    old_raw = classifiers.RAW_DIR
    classifiers.RAW_DIR = Path(tempfile.mkdtemp(prefix="classifiers-test-")) / "raw"
    try:
        raw = "Code;Name\nX;Тест\n".encode("cp1251")
        classifiers.save_raw("ReferenceFormService", raw)
        opts = classifiers.options("Решение_СведенияОНазначении_ФормаПредоставления")
        assert opts == [{"value": "X", "label": "X - Тест", "name": "Тест"}]
        info = [s for s in classifiers.summary() if s["key"] == "ReferenceFormService"][0]
        assert info["is_override"] is True
        assert classifiers.reset_raw("ReferenceFormService") is True
        opts = classifiers.options("Решение_СведенияОНазначении_ФормаПредоставления")
        assert len(opts) == 7
        info = [s for s in classifiers.summary() if s["key"] == "ReferenceFormService"][0]
        assert info["is_override"] is False
    finally:
        classifiers.RAW_DIR = old_raw


def test_docs_pages_and_search():
    docs_dir = Path(__file__).resolve().parent.parent / "docs"
    assert (docs_dir / "algoritm-csv-resheniy.md").is_file()
    assert (docs_dir / "metod-rek-lk-rsmsz.md").is_file()
    assert "Алгоритм формирование строк" in (
        docs_dir / "algoritm-csv-resheniy.md"
    ).read_text(encoding="utf-8")
    metod_text = (docs_dir / "metod-rek-lk-rsmsz.md").read_text(encoding="utf-8")
    assert "Форматно-логический контроль" in metod_text
    assert "```text" not in metod_text
    assert metod_text.count("|---|---|---|---|---|---|---|") >= 3

    client = webapp.app.test_client()
    r = client.get("/docs")
    assert r.status_code == 200
    html = r.data.decode("utf-8")
    assert "Алгоритм формирования CSV сведений о решениях" in html
    assert "Методические рекомендации" in html

    r = client.get("/docs/algoritm-csv-resheniy")
    assert r.status_code == 200
    html = r.data.decode("utf-8")
    assert "Алгоритм формирование строк" in html
    assert "Столбцы в шаблоне csv пакета сведений о решениях" in html

    r = client.get("/docs/metod-rek-lk-rsmsz")
    assert r.status_code == 200
    doc_html = r.data.decode("utf-8")
    assert "Форматно-логический контроль" in doc_html
    assert doc_html.count('<div class="table-wrap"><table>') >= 3
    assert 'src="img/metod-rek-lk-rsmsz/fig-01.webp"' in doc_html
    assert 'href="https://esnsi.gosuslugi.ru/classifiers/23712"' in doc_html
    assert 'href="https://esnsi.gosuslugi.ru/classifiers/23752"' in doc_html
    assert 'href="https://nsud.gosuslugi.ru/pud/#/inquiries/card/887a3c6b-6513-41fc-bfce-d0adc0a1a60c"' in doc_html
    assert "clas sifiers" not in metod_text and " classifiers/" not in metod_text
    assert client.get("/docs/unknown").status_code == 404
    assert client.get("/docs/img/metod-rek-lk-rsmsz/fig-01.webp").status_code == 200

    r = client.get("/docs?q=ПризнакИсторическихДанных")
    assert r.status_code == 200
    html = r.data.decode("utf-8")
    assert "Найдено:" in html and "ПризнакИсторическихДанных" in html

    # сценарийи — отдельные страницы по темам
    html = client.get("/docs").data.decode("utf-8")
    assert "Сценарии" in html
    assert "Сценарий: опека и попечительство" in html
    # в содержании карточек — не только заголовок документа, но и подразделы
    assert "/docs/algoritm-csv-resheniy#алгоритм-формирование-строк" in html
    assert "/docs/metod-rek-lk-rsmsz#1-общие-положения" in html
    for slug in ("opeka", "pensii", "certifikat-es", "fakty-vyplat"):
        r = client.get(f"/docs/{slug}")
        assert r.status_code == 200
        assert "Шаблон" in r.data.decode("utf-8") or "Сценарий" in r.data.decode("utf-8")
    assert "Денежный эквивалент" in client.get("/docs/naturalnaya-usluga").data.decode("utf-8")


def test_reset_clears_data_not_classifiers():
    client = webapp.app.test_client()
    client.post("/upload", data={"file": (io.BytesIO(SAMPLE.encode("cp1251")), "d.csv")}, content_type="multipart/form-data")
    assert "Тумакова" in client.get("/edit").data.decode("utf-8")
    before = len(classifiers.summary())
    # без подтверждения не сбрасываем
    r = client.post("/reset", data={})
    assert r.status_code == 302
    assert "Тумакова" in client.get("/edit").data.decode("utf-8")
    # с подтверждением — очищаем
    r = client.post("/reset", data={"confirm": "1", "confirm_title": "не то название"})
    assert r.status_code == 302
    assert "Тумакова" in client.get("/edit").data.decode("utf-8")

    r = client.post("/reset", data={"confirm": "1", "confirm_title": "Основное"})
    assert r.status_code == 302
    assert "reset=1" in r.headers["Location"]
    edit_html = client.get("/edit").data.decode("utf-8")
    assert "Пока нет записей" in edit_html
    assert "/record/" not in edit_html
    upload_html = client.get("/upload?reset=1").data.decode("utf-8")
    assert "очищены" in upload_html
    assert "Очистить формирование" in upload_html
    # классификаторы на месте
    assert len(classifiers.summary()) == before
    assert classifiers.validate_value("Решение_ТипДействия", "1")[0]


def test_classifier_fetch_route(monkeypatch):
    client = webapp.app.test_client()
    called = {}

    def fake_fetch(key):
        called[key] = True
        return {"rows": 11, "changed": True}

    monkeypatch.setattr(classifiers, "fetch_from_esni", fake_fetch)
    r = client.post("/classifiers/fetch/actionTypesMSZ")
    assert r.status_code == 302
    assert "updated=actionTypesMSZ" in r.headers["Location"]
    assert "rows=11" in r.headers["Location"]
    assert called.get("actionTypesMSZ") is True
    html = client.get("/classifiers?updated=actionTypesMSZ&rows=11").data.decode("utf-8")
    assert "обновлён из ЕСНСИ" in html and "11" in html
    # без изменений — override не создаётся, показываем сообщение
    monkeypatch.setattr(classifiers, "fetch_from_esni", lambda key: {"rows": 11, "changed": False})
    r = client.post("/classifiers/fetch/actionTypesMSZ")
    assert "unchanged=actionTypesMSZ" in r.headers["Location"]
    html = client.get("/classifiers?unchanged=actionTypesMSZ&rows=11").data.decode("utf-8")
    assert "без изменений" in html
    r = client.post("/classifiers/fetch/unknown_key")
    assert "error=" in r.headers["Location"]


def test_classifier_content_compare():
    a = "Code;Name\n1;Один\n2;Два\n".encode("utf-8-sig")
    b = "\ufeffCode;Name\n2;Два\n1;Один\n".encode("utf-8")
    c = "Code;Name\n1;Один\n2;Три\n".encode("utf-8")
    assert classifiers.same_classifier_content(a, b) is True
    assert classifiers.same_classifier_content(a, c) is False

def test_package_siblings_marking_and_partial_export():
    same_pkg_sample = (
        HEADER
        + "\n"
        + ROW.replace("pkg-1;", "pkg-same;", 1)
        + "\n"
        + ROW2.replace("pkg-2;", "pkg-same;", 1)
        + "\n"
    )
    rows = ecp.read_source_rows(same_pkg_sample.encode("utf-8"))
    job = ecp.make_job("same.csv", rows)
    recs = job["groups"]["1"]["records"]
    assert len(recs) == 2
    assert recs[0]["source_package"] == "pkg-same"
    gaps = ecp.package_gaps(job, {recs[0]["id"]})
    assert len(gaps) == 1 and gaps[0]["total"] == 2 and gaps[0]["skipped"] == 1
    assert ecp.package_gaps(job, {recs[0]["id"], recs[1]["id"]}) == []

    client = webapp.app.test_client()
    client.post(
        "/upload",
        data={"file": (io.BytesIO(same_pkg_sample.encode("cp1251")), "same.csv")},
        content_type="multipart/form-data",
    )
    html = client.get("/edit").data.decode("utf-8")
    assert "в пакете: 2" in html
    ids = re.findall(r"/record/([a-f0-9]+)", html)
    assert len(ids) >= 2
    r = client.get(f"/export?id={ids[0]}&format=csv")
    assert r.status_code == 200
    page = r.data.decode("utf-8")
    assert "Не все записи исходного пакета" in page
    assert "Выгрузить всё равно" in page
    assert "confirm_partial" in page
    val = client.get("/validation").data.decode("utf-8")
    assert "Исходные пакеты ЕГИССО" in val

def test_docs_drawer_and_embed():
    client = webapp.app.test_client()
    html = client.get("/upload").data.decode("utf-8")
    assert 'id="docs-drawer"' in html
    assert 'id="docs-drawer-tab"' in html
    assert 'data-src="/docs?embed=1"' in html
    assert 'class="embed-mode"' not in html

    r = client.get("/docs?embed=1")
    assert r.status_code == 200
    html = r.data.decode("utf-8")
    assert 'class="embed-mode"' in html
    assert "embed=1" in html
    r = client.get("/docs/opeka?embed=1")
    assert r.status_code == 200
    html = r.data.decode("utf-8")
    assert 'data-src="/docs?embed=1"' in html
    assert 'id="docs-home"' in html

def test_formations_create_switch_delete():
    client = webapp.app.test_client()
    r = client.post(
        "/formations",
        data={
            "title": "Опека 2026",
            "scenario_slug": "opeka",
            "file": (io.BytesIO(SAMPLE.encode("cp1251")), "op.csv"),
        },
        content_type="multipart/form-data",
    )
    assert r.status_code == 302 and "/edit" in r.headers["Location"]
    reg = webapp._load_registry()
    new = [i for i in reg["items"] if i["title"] == "Опека 2026"][0]
    assert webapp._store_path_for(new["id"]).is_file()
    assert "Тумакова" in client.get("/edit").data.decode("utf-8")

    r = client.post(
        "/formations",
        data={"title": "Пенсии 2026", "scenario_slug": "pensii", "description": "без файла"},
    )
    assert r.status_code == 302
    html = client.get("/formations").data.decode("utf-8")
    assert "Опека 2026" in html and "Пенсии 2026" in html
    assert "без исходных файлов" in html
    assert 'href="/docs/opeka"' in html

    r = client.post("/formations/switch", data={"formation_id": "default"})
    assert r.status_code == 302
    reg = webapp._load_registry()
    fid = [i["id"] for i in reg["items"] if i["title"] == "Пенсии 2026"][0]
    r = client.post(f"/formations/{fid}/delete")
    assert r.status_code == 302
    assert any(i["id"] == fid and not i.get("archived") for i in webapp._load_registry()["items"])

    r = client.post(f"/formations/{fid}/archive")
    assert r.status_code == 302
    archived_item = [i for i in webapp._load_registry()["items"] if i["id"] == fid][0]
    assert archived_item.get("archived")
    assert webapp._store_path_for(fid).is_file()
    html = client.get("/formations").data.decode("utf-8")
    assert "Восстановить" in html and "Удалить навсегда" in html

    r = client.post(f"/formations/{fid}/restore")
    assert r.status_code == 302
    assert not [i for i in webapp._load_registry()["items"] if i["id"] == fid][0].get("archived")

    client.post(f"/formations/{fid}/archive")
    r = client.post(f"/formations/{fid}/delete")
    assert r.status_code == 302
    assert all(i["title"] != "Пенсии 2026" for i in webapp._load_registry()["items"])
    assert not webapp._store_path_for(fid).is_file()

    # «Основное» теперь можно архивировать и удалить, если есть другое активное формирование
    assert any(i["id"] == "default" for i in webapp._load_registry()["items"])
    r = client.post("/formations/default/archive")
    assert r.status_code == 302
    assert [i for i in webapp._load_registry()["items"] if i["id"] == "default"][0].get("archived")
    r = client.post("/formations/default/delete")
    assert r.status_code == 302
    assert all(i["id"] != "default" for i in webapp._load_registry()["items"])


def test_empty_template_record_by_scenario():
    client = webapp.app.test_client()
    r = client.post(
        "/formations",
        data={"title": "Шаблон опеки", "scenario_slug": "opeka", "group_code": "1"},
    )
    assert r.status_code == 302 and "/record/" in r.headers["Location"]
    reg = webapp._load_registry()
    item = [i for i in reg["items"] if i["title"] == "Шаблон опеки"][0]
    store = ecp.load_store(webapp._store_path_for(item["id"]))
    assert "1" in store["groups"]
    group = store["groups"]["1"]
    assert group["kind"] == "money"
    assert group["settings"]["Решение_ТипДействия"] == "1"
    assert group["settings"]["Решение_СведенияОНазначении_ФормаПредоставления"] == "1"
    rec = group["records"][0]
    assert rec["fields"]["Решение_ТипДокумента"] == "3"
    assert "3.11.1.6" in rec["repeats"] and rec["repeats"]["3.11.1.6"] == [{}]
    page = client.get(r.headers["Location"]).data.decode("utf-8")
    assert "Запись решения" in page
    # кнопка добавления пустой записи
    r = client.post(f"/formations/{item['id']}/add-empty")
    assert r.status_code == 302 and "/record/" in r.headers["Location"]
    store = ecp.load_store(webapp._store_path_for(item["id"]))
    assert len(store["groups"]["—"]["records"]) == 1


# --- проверки из чек-листа исправлений (AUDIT_REPORT) -----------------------


def _filled_job(kind="money"):
    rows = ecp.read_source_rows(SAMPLE.encode("utf-8"))
    job = ecp.make_job("sample.csv", rows)
    fill_for_export(job, kind=kind)
    return job


def test_repeat_fields_type_negative_classifier_date_validation():
    job = _filled_job()
    rec = job["groups"]["1"]["records"][0]
    period = rec["repeats"]["3.11.1.6"][0]
    period["Решение_СведенияОНазначении_ПериодыНазначения_СуммаКоличество"] = "-5"
    period["Решение_СведенияОНазначении_ПериодыНазначения_ЕдИзмерения"] = "999999"
    period["Решение_СведенияОНазначении_ПериодыНазначения_ДатаС"] = "2025-02-30"
    errs = ecp.validate_job(job, ecp.load_schema())[0]["errors"]
    assert any("не может быть отрицательным" in e for e in errs)
    assert any("999999" in e and "отсутствует в справочнике" in e for e in errs)
    assert any("несуществующая дата" in e and "2025-02-30" in e for e in errs)
    # корректный повтор проходит без ошибок
    period["Решение_СведенияОНазначении_ПериодыНазначения_СуммаКоличество"] = "17107.00"
    period["Решение_СведенияОНазначении_ПериодыНазначения_ЕдИзмерения"] = "383"
    period["Решение_СведенияОНазначении_ПериодыНазначения_ДатаС"] = "2025-02-28"
    assert ecp.validate_job(job, ecp.load_schema())[0]["errors"] == []


def test_doc_type_must_match_measure_kind():
    job = _filled_job(kind="certificate")
    rec = job["groups"]["1"]["records"][0]
    rec["fields"]["Решение_ТипДокумента"] = "8"
    errs = ecp.validate_job(job, ecp.load_schema())[0]["errors"]
    assert any("не предусмотрен для вида МСЗ(П)" in e and "8" in e for e in errs)
    rec["fields"]["Решение_ТипДокумента"] = "3"
    errs = ecp.validate_job(job, ecp.load_schema())[0]["errors"]
    assert not any("не предусмотрен для вида МСЗ(П)" in e for e in errs)


def test_type_5_6_repeat_required_checked_in_repeat_context():
    job = _filled_job()
    rec = job["groups"]["1"]["records"][0]
    rec["fields"]["Решение_ТипДокумента"] = "6"
    rec["repeats"] = {"3.11.3.3": []}
    schema = ecp.load_schema()
    errs = ecp.validate_job(job, schema)[0]["errors"]
    assert any(
        "Для типа 6 не заполнено" in e
        and "Решение_СведенияОПриостПрекращ_ПричинаПрекращПриост" in e
        for e in errs
    )
    # размещение в полях верхнего уровня не считается валидным
    rec["fields"]["Решение_СведенияОПриостПрекращ_ПричинаПрекращПриост"] = "1"
    errs = ecp.validate_job(job, schema)[0]["errors"]
    assert any(
        "Для типа 6 не заполнено" in e
        and "Решение_СведенияОПриостПрекращ_ПричинаПрекращПриост" in e
        for e in errs
    )
    # корректное размещение в повторе — ложной ошибки нет
    rec["fields"].pop("Решение_СведенияОПриостПрекращ_ПричинаПрекращПриост", None)
    rec["repeats"]["3.11.3.3"] = [
        {"Решение_СведенияОПриостПрекращ_ПричинаПрекращПриост": "1"}
    ]
    errs = ecp.validate_job(job, schema)[0]["errors"]
    assert not any(
        "Для типа 6 не заполнено" in e
        and "Решение_СведенияОПриостПрекращ_ПричинаПрекращПриост" in e
        for e in errs
    )


def test_calendar_dates_rejected_everywhere():
    assert ecp.parse_date("2025-02-30") == ""
    assert ecp.parse_date("2025-13-40") == ""
    assert ecp.parse_date("2024-02-29") == "2024-02-29"
    assert ecp.parse_date("2025-02-29") == ""
    assert ecp.parse_datetime("2025-02-30 25:99") == ""
    assert ecp.parse_datetime("18.08.2025 19:16") == "2025-08-18T19:16:00"


def test_csv_export_matches_official_primer_formats():
    job = _filled_job()
    data, meta = ecp.build_export(job, now=datetime(2025, 12, 18, 12, 0, 0))
    assert data.startswith(b"\xef\xbb\xbf")
    table = list(csv.reader(io.StringIO(data.decode("utf-8-sig")), delimiter=";"))
    columns = table[0]
    recrow = {columns[i]: v for i, v in enumerate(table[2]) if v}
    assert recrow["Решение_РеквизитыРешения_ДатаРешения"] == "22.09.2016 0:00"
    assert (
        recrow["Решение_РеквизитыРешения_ТехническиеДатаВремя"]
        == "16.12.2025 17:29"
    )
    assert recrow["Решение_СведенияОНазначении_ПризнакИсторическихДанных"] == "ИСТИНА"
    prow = {columns[i]: v for i, v in enumerate(table[3]) if v}
    assert prow["Решение_СведенияОНазначении_ПериодыНазначения_ДатаС"] == "01.01.2025 0:00"
    assert prow["Решение_СведенияОНазначении_ПериодыНазначения_ДатаПо"] == "31.12.2025 0:00"


def test_corrupted_store_raises_instead_of_empty():
    p = Path(tempfile.mkdtemp()) / "broken.json"
    p.write_text("{не json", encoding="utf-8")
    with pytest.raises(storage.StoreCorruptedError):
        ecp.load_store(p)
    assert p.read_text(encoding="utf-8") == "{не json"


def test_kmsz_cache_invalidated_after_classifier_change():
    old_raw = classifiers.RAW_DIR
    classifiers.RAW_DIR = Path(tempfile.mkdtemp(prefix="classifiers-test2-")) / "raw"
    try:
        before = kmsz_rules.allowed_map("120009")
        raw = "Code;Name\n1;НоваяФорма\n2;Другая\n".encode("cp1251")
        classifiers.save_raw("ReferenceFormService", raw)
        after = kmsz_rules.allowed_map("120009")
        assert before != after
    finally:
        classifiers.RAW_DIR = old_raw
        kmsz_rules.reset_cache()


def test_save_raw_rejects_broken_classifier():
    old_raw = classifiers.RAW_DIR
    classifiers.RAW_DIR = Path(tempfile.mkdtemp(prefix="classifiers-test3-")) / "raw"
    try:
        with pytest.raises(ValueError):
            classifiers.save_raw("ReferenceFormService", b"\xff\xfe garbage")
        with pytest.raises(ValueError):
            classifiers.save_raw("ReferenceFormService", "Code;Name\n".encode("utf-8"))
    finally:
        classifiers.RAW_DIR = old_raw
        kmsz_rules.reset_cache()


def test_repeat_save_drops_deleted_rows():
    from werkzeug.datastructures import MultiDict

    old = {
        "3.11.1.6": [
            {"occ_id": "a1", "Решение_СведенияОНазначении_ПериодыНазначения_СуммаКоличество": "10"},
            {"occ_id": "b2", "Решение_СведенияОНазначении_ПериодыНазначения_СуммаКоличество": "20"},
        ]
    }
    form = MultiDict(
        [
            ("r__3.11.1.6__1__occ_id", "b2"),
            ("r__3.11.1.6__1__Решение_СведенияОНазначении_ПериодыНазначения_СуммаКоличество", "25"),
        ]
    )
    new = webapp._apply_repeats_full(form, old)
    rows = new["3.11.1.6"]
    assert len(rows) == 1
    assert rows[0]["Решение_СведенияОНазначении_ПериодыНазначения_СуммаКоличество"] == "25"
    assert rows[0]["occ_id"] == "b2"


def test_repeat_partial_save_preserves_hidden_rows():
    from werkzeug.datastructures import MultiDict

    old = {
        "3.11.1.7": [
            {"occ_id": "a1", "Решение_СведенияОНазначении_СвязанноеЛицо_СНИЛС": "111"},
            {"occ_id": "b2", "Решение_СведенияОНазначении_СвязанноеЛицо_СНИЛС": "222"},
        ]
    }
    form = MultiDict(
        [
            ("r__3.11.1.7__0__occ_id", "a1"),
            ("r__3.11.1.7__0__Решение_СведенияОНазначении_СвязанноеЛицо_ДатаРождения", "1980-01-01"),
        ]
    )
    new = webapp._apply_repeats_partial(form, old)
    rows = new["3.11.1.7"]
    assert len(rows) == 2
    assert rows[0]["Решение_СведенияОНазначении_СвязанноеЛицо_СНИЛС"] == "111"
    assert rows[0]["Решение_СведенияОНазначении_СвязанноеЛицо_ДатаРождения"] == "1980-01-01"
    assert rows[1]["Решение_СведенияОНазначении_СвязанноеЛицо_СНИЛС"] == "222"


def test_global_columns_do_not_destroy_local_values(monkeypatch, tmp_path):
    webapp.ECP_STORE = tmp_path / "ecp_store.json"
    monkeypatch.setenv("EGISSO2ECP_GLOBAL_STORE", str(tmp_path / "global_store.json"))
    rows = ecp.read_source_rows(SAMPLE.encode("utf-8"))
    store = ecp.empty_store()
    ecp.merge_job(store, "x.csv", rows)
    rec = next(iter(store["groups"]["1"]["records"]))
    rec["fields"]["ПоставщикИнформации"] = "local-supplier"
    ecp.save_store(store, webapp.ECP_STORE)
    with webapp.app.test_request_context():
        # глобальная настройка активна — показывается глобальное значение
        webapp._save_global_store({"settings": {"ПоставщикИнформации": "global-supplier"}})
        s2 = webapp._load_ecp_store()
        rec2 = next(iter(s2["groups"]["1"]["records"]))
        eff2 = ecp.effective_fields(rec2, s2["groups"]["1"])
        assert eff2.get("ПоставщикИнформации") == "global-supplier"
        webapp._save_ecp_store(s2)
        # глобальная настройка снята — локальное значение не потеряно
        webapp._save_global_store({"settings": {}})
        s3 = webapp._load_ecp_store()
        rec3 = next(iter(s3["groups"]["1"]["records"]))
        eff3 = ecp.effective_fields(rec3, s3["groups"]["1"])
        assert eff3.get("ПоставщикИнформации") == "local-supplier"
