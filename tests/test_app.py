"""Тесты приложения: аутентификация, CSRF, роли, целостность данных."""
from __future__ import annotations

import csv
import io
import json
import multiprocessing
import re
import tempfile
import threading
from pathlib import Path

import pytest

import app as webapp
from src import classifiers, ecp, kmsz_rules, storage

import test_ecp as te  # noqa: E402 — общие фикстуры строк выгрузки


def _auth_client(monkeypatch, admin=True):
    monkeypatch.setenv("EGISSO2ECP_AUTH", "on")
    if admin:
        monkeypatch.setenv("EGISSO2ECP_ADMIN_USER", "admin")
        monkeypatch.setenv("EGISSO2ECP_ADMIN_PASSWORD", "secret")
    return webapp.app.test_client()


def _login(client, username="admin", password="secret"):
    # GET /login выдаёт CSRF-токен в сессию
    client.get("/login")
    with client.session_transaction() as sess:
        token = sess.get("csrf_token", "")
    return client.post(
        "/login",
        data={"username": username, "password": password, "csrf_token": token},
    )


def _logout(client):
    return client.post("/logout", data={"csrf_token": _csrf(client)})


def _csrf(client):
    with client.session_transaction() as sess:
        return sess.get("csrf_token", "")


def test_login_required_for_all_pages(monkeypatch):
    client = _auth_client(monkeypatch)
    for path in (
        "/",
        "/upload",
        "/edit",
        "/common",
        "/validation",
        "/record/whatever",
        "/export",
        "/classifiers",
        "/global",
        "/formations",
        "/docs",
    ):
        r = client.get(path)
        assert r.status_code == 302
        assert "/login" in r.headers["Location"]
    r = client.post("/upload", data={})
    assert r.status_code == 401
    # неверный пароль
    r = _login(client, password="wrong")
    assert "login" in r.headers["Location"]
    assert client.get("/upload").status_code == 302
    # верный вход открывает страницы
    r = _login(client)
    assert r.status_code == 302
    assert client.get("/upload").status_code == 200
    # выход снова закрывает доступ
    _logout(client)
    assert client.get("/upload").status_code == 302


def test_csrf_required_for_posts(monkeypatch):
    client = _auth_client(monkeypatch)
    _login(client)
    token = _csrf(client)
    assert token
    r = client.post("/global", data={})
    assert r.status_code == 400
    r = client.post("/global", data={"csrf_token": "wrong-token"})
    assert r.status_code == 400
    r = client.post(
        "/global", data={"csrf_token": token, "g__ПоставщикИнформации": "12345"}
    )
    assert r.status_code == 302
    # страница входа содержит токен для форм
    _logout(client)
    assert client.get("/login").status_code == 200


def test_roles_viewer_readonly_admin_classifiers(monkeypatch):
    monkeypatch.setenv("EGISSO2ECP_AUTH", "on")
    monkeypatch.setenv("EGISSO2ECP_VIEWER_USER", "look")
    monkeypatch.setenv("EGISSO2ECP_VIEWER_PASSWORD", "lookpw")
    monkeypatch.setenv("EGISSO2ECP_ADMIN_USER", "boss")
    monkeypatch.setenv("EGISSO2ECP_ADMIN_PASSWORD", "bosspw")
    monkeypatch.setenv("EGISSO2ECP_USER", "ed")
    monkeypatch.setenv("EGISSO2ECP_PASSWORD", "edpw")
    client = webapp.app.test_client()
    _login(client, "look", "lookpw")
    assert client.get("/upload").status_code == 200
    r = client.post("/global", data={"csrf_token": _csrf(client)})
    assert r.status_code == 403  # просмотрщик не меняет данные
    r = client.get("/export")
    assert r.status_code == 403  # экспорт меняет store — просмотрщику нельзя
    _logout(client)

    _login(client, "boss", "bosspw")
    r = client.post(
        "/global", data={"csrf_token": _csrf(client), "g__ПоставщикИнформации": "1"}
    )
    assert r.status_code == 302
    monkeypatch.setattr(
        classifiers, "fetch_from_esni", lambda key: {"rows": 1, "changed": False}
    )
    r = client.post(
        "/classifiers/fetch/actionTypesMSZ", data={"csrf_token": _csrf(client)}
    )
    assert r.status_code == 302  # админ управляет классификаторами
    _logout(client)

    _login(client, "ed", "edpw")
    r = client.post(
        "/classifiers/fetch/actionTypesMSZ", data={"csrf_token": _csrf(client)}
    )
    assert r.status_code == 403  # редактору классификаторы недоступны
    r = client.post(
        "/global", data={"csrf_token": _csrf(client), "g__ПоставщикИнформации": "2"}
    )
    assert r.status_code == 302  # но редактировать данные может
    page = client.get("/classifiers").get_data(as_text=True)
    assert "Загрузить / заменить" not in page
    assert "Обновить из ЕСНСИ" not in page
    page = client.get("/formations").get_data(as_text=True)
    assert "В архив" not in page
    _logout(client)

    _login(client, "boss", "bosspw")
    page = client.get("/classifiers").get_data(as_text=True)
    assert "Загрузить / заменить" in page
    r = client.post(
        "/formations", data={"csrf_token": _csrf(client), "title": "Второе"}
    )
    assert r.status_code == 302
    page = client.get("/formations").get_data(as_text=True)
    assert "В архив" in page
    _logout(client)


def test_docs_internal_links_keep_embed_and_toolbar():
    client = webapp.app.test_client()
    page = client.get("/docs/istoricheskie-svedeniya?embed=1").get_data(as_text=True)
    # встроенный режим: внутренние ссылки ведут в тот же iframe
    assert "/docs/instrukciya-razmeshchenie-mszp?embed=1" in page
    assert "/docs/arhivnye-naznacheniya?embed=1" in page
    # тулбар и кнопки истории в шторке
    assert "docs-toolbar" not in page
    base_html = client.get("/upload").get_data(as_text=True)
    assert 'id="docs-back"' in base_html
    assert 'id="docs-forward"' in base_html
    assert 'id="docs-home"' in base_html
    assert 'id="docs-drawer-q"' in base_html
    # при отдельном открытии страницы панель с локальным поиском остаётся
    standalone = client.get("/docs/istoricheskie-svedeniya").get_data(as_text=True)
    assert "docs-toolbar" in standalone
    assert "Поиск в документе" in standalone
    # вне embed — обычные ссылки без embed
    page2 = client.get("/docs/istoricheskie-svedeniya").get_data(as_text=True)
    assert "/docs/instrukciya-razmeshchenie-mszp" in page2


def test_corrupted_store_blocks_requests_and_preserves_file():
    webapp.ECP_STORE.write_text("{не json", encoding="utf-8")
    client = webapp.app.test_client()
    r = client.get("/upload")
    assert r.status_code == 500
    r = client.post("/reset", data={"confirm": "1", "confirm_title": "Основное"})
    assert r.status_code == 500
    assert webapp.ECP_STORE.read_text(encoding="utf-8") == "{не json"


def test_corrupted_registry_raises():
    webapp.FORMATION_REGISTRY.write_text("{bad", encoding="utf-8")
    client = webapp.app.test_client()
    assert client.get("/upload").status_code == 500


def test_corrupted_global_store_raises(monkeypatch, tmp_path):
    monkeypatch.setenv("EGISSO2ECP_GLOBAL_STORE", str(tmp_path / "global_store.json"))
    (tmp_path / "global_store.json").write_text("[]", encoding="utf-8")
    client = webapp.app.test_client()
    assert client.get("/upload").status_code == 500


def _worker(path: str, _i: int) -> None:
    for _ in range(10):
        with storage.locked(Path(path)):
            data = storage.load_json(Path(path), {"n": 0})
            data["n"] = data.get("n", 0) + 1
            storage.atomic_write_text(Path(path), json.dumps(data, ensure_ascii=False))


def test_interprocess_lock_prevents_lost_updates(tmp_path):
    p = tmp_path / "counter.json"
    p.write_text('{"n": 0}', encoding="utf-8")
    procs = [
        multiprocessing.Process(target=_worker, args=(str(p), i)) for i in range(4)
    ]
    for proc in procs:
        proc.start()
    for proc in procs:
        proc.join(timeout=60)
        assert proc.exitcode == 0
    data = json.loads(p.read_text(encoding="utf-8"))
    assert data["n"] == 40


def test_atomic_write_creates_backup(tmp_path):
    p = tmp_path / "store.json"
    storage.atomic_write_text(p, '{"v": 1}')
    storage.atomic_write_text(p, '{"v": 2}')
    backups = sorted((tmp_path / "backups").glob("store-*.json"))
    assert backups
    assert json.loads(backups[0].read_text(encoding="utf-8")) == {"v": 1}
    assert json.loads(p.read_text(encoding="utf-8")) == {"v": 2}


RECORD_FORM = {
    "f__Решение_ТипДокумента": "3",
    "f__Решение_Получатель_СНИЛС": "022-750-024 04",
    "f__Решение_Получатель_ФИО_Фамилия": "Тумакова",
    "f__Решение_Получатель_ФИО_Имя": "Наталья",
    "f__Решение_Получатель_ФИО_Отчество": "Сергеевна",
    "f__Решение_РеквизитыРешения_НомерРешения": "42-1",
    "f__Решение_РеквизитыРешения_ДатаРешения": "2016-09-22",
    "f__Решение_СведенияОНазначении_ПризнакИсторическихДанных": "true",
    "r__3.11.1.6__0__Решение_СведенияОНазначении_ПериодыНазначения_СуммаКоличество": "17107.00",
    "r__3.11.1.6__0__Решение_СведенияОНазначении_ПериодыНазначения_ЕдИзмерения": "383",
    "r__3.11.1.6__0__Решение_СведенияОНазначении_ПериодыНазначения_ДатаС": "2025-01-01",
    "r__3.11.1.6__0__Решение_СведенияОНазначении_ПериодыНазначения_ДатаПо": "2025-12-31",
    "r__3.11.1.7__0__Решение_СведенияОНазначении_СвязанноеЛицо_СНИЛС": "194-691-653 23",
    "r__3.11.1.7__0__Решение_СведенияОНазначении_СвязанноеЛицо_ФИО_Фамилия": "Микстайс",
    "r__3.11.1.7__0__Решение_СведенияОНазначении_СвязанноеЛицо_ДатаРождения": "1980-01-01",
}


def _upload_and_fill(client) -> str:
    client.post(
        "/upload",
        data={"file": (io.BytesIO(te.SAMPLE.encode("cp1251")), "egisso.csv")},
        content_type="multipart/form-data",
    )
    client.post("/global", data=te.GROUP_FORM)
    client.post("/common/1", data=te.GROUP_FORM)
    html = client.get("/edit").data.decode("utf-8")
    rid = re.search(r"/record/([a-f0-9]+)", html).group(1)
    r = client.post(f"/record/{rid}", data=dict(RECORD_FORM))
    assert r.status_code == 302
    return rid


def _store_record(rid: str) -> dict:
    store = ecp.load_store(webapp._store_path_for("default"))
    for grp in (store.get("groups") or {}).values():
        for rec in grp.get("records") or []:
            if rec.get("id") == rid:
                return rec
    raise AssertionError("запись не найдена")


def test_export_requisites_persisted_across_exports():
    client = webapp.app.test_client()
    rid = _upload_and_fill(client)
    r = client.get(f"/export?id={rid}&format=csv")
    assert r.status_code == 200
    rec = _store_record(rid)
    id1 = rec["fields"].get("Решение_ИДЗаписи")
    tech1 = rec["fields"].get("Решение_РеквизитыРешения_ТехническиеДатаВремя")
    assert id1 and tech1
    # повторная выгрузка не меняет идентификатор и техническую дату
    r = client.get(f"/export?id={rid}&format=csv&confirm_repeat=1")
    assert r.status_code == 200
    rec2 = _store_record(rid)
    assert rec2["fields"].get("Решение_ИДЗаписи") == id1
    assert rec2["fields"].get("Решение_РеквизитыРешения_ТехническиеДатаВремя") == tech1
    # хэш выгрузки соответствует сохранённым значениям
    assert rec2["last_export"]["hash"] == webapp._record_hash(rec2)


def test_record_save_deletes_removed_repeat_rows():
    client = webapp.app.test_client()
    rid = _upload_and_fill(client)
    rec = _store_record(rid)
    oid = rec["repeats"]["3.11.1.6"][0].get("occ_id")
    assert oid  # после первого сохранения строки повтора стабильны
    # пользователь удалил строку периода и сохранил запись заново
    form = dict(RECORD_FORM)
    form.pop("r__3.11.1.6__0__Решение_СведенияОНазначении_ПериодыНазначения_СуммаКоличество")
    form.pop("r__3.11.1.6__0__Решение_СведенияОНазначении_ПериодыНазначения_ЕдИзмерения")
    form.pop("r__3.11.1.6__0__Решение_СведенияОНазначении_ПериодыНазначения_ДатаС")
    form.pop("r__3.11.1.6__0__Решение_СведенияОНазначении_ПериодыНазначения_ДатаПо")
    form.pop("r__3.11.1.6__0__occ_id", None)
    r = client.post(f"/record/{rid}", data=form)
    assert r.status_code == 302
    rec2 = _store_record(rid)
    assert rec2["repeats"].get("3.11.1.6", []) == []
    assert rec2["repeats"]["3.11.1.7"][0].get("occ_id")


# --- остаточные замечания R-01…R-07 -----------------------------------------


def test_locked_is_thread_safe(tmp_path):
    p = tmp_path / "counter.json"
    p.write_text('{"n": 0}', encoding="utf-8")
    errors: list[BaseException] = []

    def worker():
        try:
            for _ in range(500):
                with storage.locked(p):
                    data = storage.load_json(p, {"n": 0})
                    data["n"] = data.get("n", 0) + 1
                    storage.atomic_write_text(p, json.dumps(data, ensure_ascii=False))
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    assert not errors
    data = json.loads(p.read_text(encoding="utf-8"))
    assert data["n"] == 2000


def test_locked_reentrant_only_for_owner_thread(tmp_path):
    p = tmp_path / "store.json"
    p.write_text('{"n": 0}', encoding="utf-8")
    with storage.locked(p):
        with storage.locked(p):
            storage.atomic_write_text(p, '{"n": 1}')
    assert json.loads(p.read_text(encoding="utf-8")) == {"n": 1}


def test_type_switch_drops_hidden_fields():
    client = webapp.app.test_client()
    rid = _upload_and_fill(client)
    rec = _store_record(rid)
    assert (
        rec["fields"].get("Решение_СведенияОНазначении_ПризнакИсторическихДанных")
        == "true"
    )
    # переключаем запись с типа 3 на тип 4 (отказ)
    form = {
        "f__Решение_ТипДокумента": "4",
        "f__Решение_Получатель_СНИЛС": "022-750-024 04",
        "f__Решение_РеквизитыРешения_НомерРешения": "42-1",
        "f__Решение_РеквизитыРешения_ДатаРешения": "2016-09-22",
        "f__Решение_СведенияОбОтказе_ПричинаОтказа": "1",
    }
    r = client.post(f"/record/{rid}", data=form)
    assert r.status_code == 302
    rec2 = _store_record(rid)
    assert "Решение_СведенияОНазначении_ПризнакИсторическихДанных" not in rec2["fields"]
    # выгрузка не содержит скрытых полей (в т.ч. из общих настроек группы)
    r = client.get(f"/export?id={rid}&format=csv")
    assert r.status_code == 200
    table = list(csv.reader(io.StringIO(r.data.decode("utf-8-sig")), delimiter=";"))
    recrow = {table[0][i]: v for i, v in enumerate(table[2]) if v}
    assert "Решение_СведенияОНазначении_ОснованиеРешения" not in recrow
    assert "Решение_СведенияОНазначении_ПризнакИсторическихДанных" not in recrow
    assert recrow["Решение_СведенияОбОтказе_ПричинаОтказа"] == "1"


def test_classifier_upload_broken_file_redirects_with_error(monkeypatch):
    old_raw = classifiers.RAW_DIR
    classifiers.RAW_DIR = Path(tempfile.mkdtemp(prefix="classifiers-test4-")) / "raw"
    try:
        client = _auth_client(monkeypatch)
        _login(client)
        token = _csrf(client)
        r = client.post(
            "/classifiers/upload",
            data={
                "key": "ReferenceFormService",
                "file": (io.BytesIO(b"garbage\x00"), "broken.csv"),
                "csrf_token": token,
            },
            content_type="multipart/form-data",
        )
        assert r.status_code == 302
        assert "error=" in r.headers["Location"]
        path = classifiers.RAW_DIR / classifiers.MANIFEST["ReferenceFormService"]["raw"]
        assert not path.is_file()
    finally:
        classifiers.RAW_DIR = old_raw
        kmsz_rules.reset_cache()


class _FakeResp:
    def __init__(self, payload, content_type="application/json"):
        self._payload = json.dumps(payload).encode("utf-8")
        self.headers = {"Content-Type": content_type}

    def read(self, limit=None):
        return self._payload if limit is None else self._payload[:limit]

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _page(header, rows, total):
    return {"header": [{"value": h} for h in header], "body": rows, "total": total}


def test_fetch_from_esni_happy_path(monkeypatch):
    old_raw = classifiers.RAW_DIR
    classifiers.RAW_DIR = Path(tempfile.mkdtemp(prefix="classifiers-fetch-")) / "raw"
    try:
        rows = [
            {"elements": [{"value": "1", "order": 0}, {"value": "Один", "order": 1}]},
            {"elements": [{"value": "2", "order": 0}, {"value": "Два", "order": 1}]},
        ]
        responses = iter(
            [
                _FakeResp(_page(["Code", "Name"], rows[:1], total=2)),
                _FakeResp(_page(["Code", "Name"], rows[1:], total=2)),
            ]
        )
        monkeypatch.setattr("urllib.request.urlopen", lambda req, timeout=None: next(responses))
        result = classifiers.fetch_from_esni("ReferenceFormService")
        assert result["changed"] is True and result["rows"] == 2
        opts = classifiers.options("Решение_СведенияОНазначении_ФормаПредоставления")
        assert [o["value"] for o in opts] == ["1", "2"]
    finally:
        classifiers.RAW_DIR = old_raw
        kmsz_rules.reset_cache()


def test_fetch_from_esni_rejects_non_json(monkeypatch):
    resp = _FakeResp({}, content_type="text/html")
    monkeypatch.setattr("urllib.request.urlopen", lambda req, timeout=None: resp)
    with pytest.raises(ValueError):
        classifiers.fetch_from_esni("ReferenceFormService")


def test_fetch_from_esni_rejects_oversized_page(monkeypatch):
    monkeypatch.setattr(classifiers, "MAX_FETCH_PAGE_BYTES", 20)
    payload = {"header": [{"value": "Code"}], "body": [], "total": 0}
    monkeypatch.setattr("urllib.request.urlopen", lambda req, timeout=None: _FakeResp(payload))
    with pytest.raises(ValueError):
        classifiers.fetch_from_esni("ReferenceFormService")


def test_fetch_from_esni_rejects_bad_structure(monkeypatch):
    monkeypatch.setattr(
        "urllib.request.urlopen", lambda req, timeout=None: _FakeResp({"header": "nope"})
    )
    with pytest.raises(ValueError):
        classifiers.fetch_from_esni("ReferenceFormService")


def test_global_save_journals_changes_with_user(monkeypatch):
    client = _auth_client(monkeypatch)
    _login(client)
    token = _csrf(client)
    r = client.post(
        "/global", data={"csrf_token": token, "g__ПоставщикИнформации": "424242"}
    )
    assert r.status_code == 302
    data = json.loads(webapp._global_store_path().read_text(encoding="utf-8"))
    entries = data.get("journal") or []
    assert entries
    assert entries[-1]["user"] == "admin"
    assert "ПоставщикИнформации" in entries[-1]["text"]
    # без изменений запись в журнал не добавляется
    before = len(entries)
    r = client.post(
        "/global", data={"csrf_token": token, "g__ПоставщикИнформации": "424242"}
    )
    assert r.status_code == 302
    data2 = json.loads(webapp._global_store_path().read_text(encoding="utf-8"))
    assert len(data2.get("journal") or []) == before


def test_backup_names_unique_per_write(tmp_path):
    p = tmp_path / "store.json"
    for i in range(5):
        storage.atomic_write_text(p, '{"v": %d}' % i)
    backups = sorted((tmp_path / "backups").glob("store-*.json"))
    assert len(backups) == 4  # первая запись файл создаёт, дальше — по копии на запись
    assert len({b.name for b in backups}) == 4


def test_parse_date_unrecognized_returns_empty():
    assert ecp.parse_date("abc") == ""


def test_hidden_globals_not_persisted(monkeypatch, tmp_path):
    webapp.ECP_STORE = tmp_path / "ecp_store.json"
    monkeypatch.setenv("EGISSO2ECP_GLOBAL_STORE", str(tmp_path / "global_store.json"))
    rows = ecp.read_source_rows(te.SAMPLE.encode("utf-8"))
    store = ecp.empty_store()
    ecp.merge_job(store, "x.csv", rows)
    rec = next(iter(store["groups"]["1"]["records"]))
    rec["fields"]["ПоставщикИнформации"] = "local-supplier"
    ecp.save_store(store, webapp.ECP_STORE)
    with webapp.app.test_request_context():
        webapp._save_global_store({"settings": {"ПоставщикИнформации": "global"}})
        s2 = webapp._load_ecp_store()
        webapp._save_ecp_store(s2)
        raw = webapp.ECP_STORE.read_text(encoding="utf-8")
        assert "_hidden_globals" not in raw
        assert "local-supplier" in raw


def test_logout_requires_csrf(monkeypatch):
    client = _auth_client(monkeypatch)
    _login(client)
    r = client.post("/logout", data={})
    assert r.status_code == 400
    _logout(client)
    assert client.get("/upload").status_code == 302


def test_login_requires_csrf(monkeypatch):
    client = _auth_client(monkeypatch)
    # без GET /login в сессии нет токена — вход отклоняется
    r = client.post("/login", data={"username": "admin", "password": "secret"})
    assert r.status_code == 302 and "login" in r.headers["Location"]
    assert client.get("/upload").status_code == 302
    # с токеном — вход работает
    _login(client)
    assert client.get("/upload").status_code == 200
