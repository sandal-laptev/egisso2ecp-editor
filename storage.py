"""Единый слой хранения: межпроцессные блокировки, атомарная запись, бэкапы.

- `locked(path)` — межпроцессная блокировка через `fcntl.flock` на файле
  `<path>.lock`; повторный вход в том же процессе — no-op (реентерабельно).
- `atomic_write_text` / `atomic_write_bytes` — запись через уникальный
  временный файл + `os.replace` + fsync; перед перезаписью сохраняет копию
  в `backups/` (ротация).
- `load_json` — отличает «файла нет» от «файл повреждён»
  (`StoreCorruptedError`).
"""
from __future__ import annotations

import contextlib
import fcntl
import json
import os
import shutil
import tempfile
import threading
import time
from pathlib import Path


class StoreCorruptedError(RuntimeError):
    """Файл хранилища существует, но не читается или не разбирается."""


class LockTimeoutError(RuntimeError):
    """Не удалось получить межпроцессную блокировку за отведённое время."""


_LOCK_TIMEOUT = float(os.environ.get("EGISSO2ECP_LOCK_TIMEOUT", "30"))

# Реентерабельность: ключ — путь + идентификатор потока. Другой поток в том же
# процессе берёт собственный flock (flock привязан к открытому файловому
# дескриптору, поэтому потоки корректно блокируют друг друга).
_HELD: dict[tuple[str, int], int] = {}
_HELD_GUARD = threading.Lock()

_BACKUP_KEEP = int(os.environ.get("EGISSO2ECP_BACKUP_KEEP", "10"))


def lock_path_for(path: Path) -> Path:
    return Path(str(path) + ".lock")


@contextlib.contextmanager
def locked(path: Path, timeout: float | None = None):
    """Межпроцессная блокировка на файл.

    Реентерабельна только для потока-владельца; другой поток в том же процессе
    честно ожидает flock.
    """
    timeout = _LOCK_TIMEOUT if timeout is None else timeout
    key = (str(path), threading.get_ident())
    with _HELD_GUARD:
        depth = _HELD.get(key, 0)
        _HELD[key] = depth + 1
    if depth:
        try:
            yield
        finally:
            _release(key)
        return

    lock_path = lock_path_for(path)
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        deadline = time.monotonic() + timeout
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise LockTimeoutError(
                        f"не удалось получить блокировку {path} за {timeout:.0f} с"
                    )
                time.sleep(0.05)
        try:
            yield
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)
        _release(key)


def _release(key) -> None:
    with _HELD_GUARD:
        if _HELD.get(key, 0) <= 1:
            _HELD.pop(key, None)
        else:
            _HELD[key] -= 1


def _backup(path: Path) -> None:
    """Перед перезаписью сохраняет копию файла в backups/ с ротацией.

    Имя содержит микросекунды — серия записей в одну секунду даёт разные копии.
    """
    if not path.is_file():
        return
    backup_dir = path.parent / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S") + "-%06d" % (time.time_ns() // 1000 % 1_000_000)
    target = backup_dir / f"{path.stem}-{stamp}.json"
    counter = 0
    while target.is_file():  # защита от коллизии в ту же микросекунду
        counter += 1
        target = backup_dir / f"{path.stem}-{stamp}-{counter}.json"
    try:
        shutil.copy2(path, target)
    except OSError:
        return
    try:
        files = sorted(backup_dir.glob(f"{path.stem}-*.json"))
        for old in files[:-_BACKUP_KEEP]:
            old.unlink()
    except OSError:
        pass


def atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    _backup(path)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def atomic_write_bytes(path: Path, raw: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    _backup(path)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(raw)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def load_json(path: Path, default=None):
    """Отсутствует — default; повреждён/не читается — StoreCorruptedError."""
    if not path.is_file():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise StoreCorruptedError(
            f"файл хранилища {path} повреждён или не читается: {exc}"
        ) from exc
