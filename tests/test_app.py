"""Тесты приложения: аутентификация, CSRF, роли, целостность данных."""
from __future__ import annotations

import io
import json
import multiprocessing
import re
from pathlib import Path

import app as webapp
import classifiers
import ecp
import storage

import test_ecp as te  # noqa: E402 — общие фикстуры строк выгрузки


def _auth_client(monkeypatch, admin=True):
    monkeypatch.setenv("EGISSO2ECP_AUTH", "on")
    if admin:
        monkeypatch.setenv("EGISSO2ECP_ADMIN_USER", "admin")
        monkeypatch.setenv("EGISSO2ECP_ADMIN_PASSWORD", "secret")
    return webapp.app.test_client()


def _login(client, username="admin", password="secret"):
    return client.post("/login", data={"username": username, "password": password})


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
    client.post("/logout")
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
    client.post("/logout")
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
    client.post("/logout")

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
    client.post("/logout")

    _login(client, "ed", "edpw")
    r = client.post(
        "/classifiers/fetch/actionTypesMSZ", data={"csrf_token": _csrf(client)}
    )
    assert r.status_code == 403  # редактору классификаторы недоступны
    r = client.post(
        "/global", data={"csrf_token": _csrf(client), "g__ПоставщикИнформации": "2"}
    )
    assert r.status_code == 302  # но редактировать данные может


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
