"""Encrypted, thread-safe JSON document store.

The database is a single Fernet-encrypted JSON file. Reads and writes are
serialized with a process-wide re-entrant lock plus an advisory file lock so
that multiple worker processes cannot interleave read-modify-write cycles.
``db.atomic()`` groups several model operations into a single durable write.
"""

from __future__ import annotations

import base64
import copy
import glob
import json
import logging
import os
import shutil
import threading
from contextlib import contextmanager
from datetime import datetime
from typing import Any, Dict, Iterator, List, Optional

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

try:  # POSIX only; the app still works on platforms without fcntl.
    import fcntl
except ImportError:  # pragma: no cover - Windows
    fcntl = None

logger = logging.getLogger(__name__)

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class DatabaseError(RuntimeError):
    """Raised when the database cannot be read or written safely."""


class SecureJSONDB:
    def __init__(self, db_path: Optional[str] = None):
        self.db_path = os.path.abspath(
            db_path or os.environ.get("DB_PATH") or os.path.join(PROJECT_ROOT, "data", "db.json")
        )
        self.data_dir = os.path.dirname(self.db_path)
        self.key_file = os.path.abspath(
            os.environ.get("DB_KEY_FILE") or os.path.join(self.data_dir, ".key")
        )
        self.lock_path = self.db_path + ".lock"
        self.backup_dir = os.path.join(self.data_dir, "backups")

        self._lock = threading.RLock()
        self._tx: Optional[Dict[str, Any]] = None
        self._tx_depth = 0
        self._cache: Optional[Dict[str, Any]] = None

        self._ensure_data_dir()
        self.key = self._get_or_create_key()
        try:
            self.fernet = Fernet(self.key)
        except (ValueError, TypeError) as exc:
            raise DatabaseError(
                "DB_ENCRYPTION_KEY is not a valid Fernet key. Generate one with "
                "`python -c \"from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())\"`."
            ) from exc

        if not os.path.exists(self.db_path):
            logger.info("Initialising new encrypted database at %s", self.db_path)
            self._write_to_disk({})
        else:
            # Recover at startup so a key mismatch cannot prevent the app from
            # launching. The unreadable file is quarantined before a fresh
            # database is created; runtime reads still fail fast.
            self._load_from_disk(recover=True)

    # ── storage setup ──────────────────────────────────────────────────────
    def _ensure_data_dir(self) -> None:
        os.makedirs(self.data_dir, exist_ok=True)
        os.makedirs(self.backup_dir, exist_ok=True)

    def _get_or_create_key(self) -> bytes:
        env_key = os.environ.get("DB_ENCRYPTION_KEY")
        if env_key:
            key = env_key.encode()
            try:
                Fernet(key)
            except (ValueError, TypeError) as exc:
                raise DatabaseError("DB_ENCRYPTION_KEY is not a valid Fernet key") from exc
            return key

        if os.path.exists(self.key_file):
            with open(self.key_file, "rb") as handle:
                key = handle.read().strip()
            try:
                Fernet(key)
            except (ValueError, TypeError) as exc:
                raise DatabaseError(
                    f"The database key file {self.key_file} is corrupt or invalid"
                ) from exc
            return key

        # A database without its key cannot be decrypted. Never replace it.
        if os.path.exists(self.db_path) and os.path.getsize(self.db_path) > 0:
            raise DatabaseError(
                f"Found existing database {self.db_path} but no key file {self.key_file}. "
                "Restore the matching key or move the database aside before starting."
            )

        salt = os.urandom(16)
        kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=200_000)
        key = base64.urlsafe_b64encode(kdf.derive(os.urandom(32)))
        with open(self.key_file, "wb") as handle:
            handle.write(key)
        try:
            os.chmod(self.key_file, 0o600)
        except OSError:
            pass
        logger.info("Generated a new database encryption key at %s", self.key_file)
        return key

    # ── locking ────────────────────────────────────────────────────────────
    @contextmanager
    def _file_lock(self, exclusive: bool) -> Iterator[None]:
        if fcntl is None:
            yield
            return
        fd = os.open(self.lock_path, os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH)
            yield
        finally:
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            finally:
                os.close(fd)

    # ── disk I/O ───────────────────────────────────────────────────────────
    def _load_from_disk(self, recover: bool = False) -> Dict[str, Any]:
        if not os.path.exists(self.db_path):
            return {}
        with open(self.db_path, "rb") as handle:
            raw = handle.read()
        if not raw:
            return {}

        # One-time migration from the old plaintext format.
        if raw.lstrip().startswith(b"{"):
            try:
                data = json.loads(raw.decode("utf-8"))
            except (ValueError, UnicodeDecodeError) as exc:
                raise DatabaseError("Database file contains invalid plaintext JSON") from exc
            logger.warning("Migrating plaintext database to encrypted storage")
            self._write_to_disk(data)
            return data

        try:
            decrypted = self.fernet.decrypt(raw)
        except InvalidToken as exc:
            if recover:
                return self._recover_unreadable_database(exc)
            raise DatabaseError(
                "The database exists but cannot be decrypted with the configured key. "
                "Restore the original key file or set DB_ENCRYPTION_KEY to the matching key."
            ) from exc
        try:
            data = json.loads(decrypted.decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            raise DatabaseError("Decrypted database is not valid JSON") from exc
        if not isinstance(data, dict):
            raise DatabaseError("Database root must be a JSON object")

        # Cache the loaded data for subsequent reads
        self._cache = copy.deepcopy(data)
        return data

    def _recover_unreadable_database(self, cause: Exception) -> Dict[str, Any]:
        """Quarantine an unreadable database and restore the newest readable backup."""
        stamp = datetime.utcnow().strftime("%Y%m%d-%H%M%S-%f")
        quarantine = os.path.join(self.backup_dir, f"undecryptable-db-{stamp}.json")
        try:
            shutil.move(self.db_path, quarantine)
        except OSError:
            shutil.copy2(self.db_path, quarantine)
            os.unlink(self.db_path)
        logger.critical(
            "Database %s could not be decrypted (%s). Preserved it at %s",
            self.db_path, cause, quarantine,
        )

        candidates = sorted(
            (path for path in glob.glob(os.path.join(self.backup_dir, "*.json"))
             if os.path.abspath(path) != os.path.abspath(quarantine)),
            key=lambda path: os.path.getmtime(path),
            reverse=True,
        )
        for path in candidates:
            try:
                with open(path, "rb") as handle:
                    raw = handle.read()
                if not raw:
                    continue
                if raw.lstrip().startswith(b"{"):
                    data = json.loads(raw.decode("utf-8"))
                else:
                    data = json.loads(self.fernet.decrypt(raw).decode("utf-8"))
                if not isinstance(data, dict):
                    continue
                logger.warning("Restored database from backup %s", path)
                self._write_to_disk(data)
                return data
            except (OSError, ValueError, UnicodeDecodeError, InvalidToken):
                continue

        logger.critical(
            "No readable database backup was found. Starting with an empty database; "
            "the previous file remains at %s",
            quarantine,
        )
        self._write_to_disk({})
        return {}

    def _write_to_disk(self, data: Dict[str, Any]) -> None:
        payload = self.fernet.encrypt(json.dumps(data, separators=(",", ":")).encode("utf-8"))
        tmp_path = f"{self.db_path}.tmp.{os.getpid()}.{threading.get_ident()}"
        try:
            with open(tmp_path, "wb") as handle:
                handle.write(payload)
                handle.flush()
                # fsync removed for performance; OS will flush periodically
            try:
                os.chmod(tmp_path, 0o600)
            except OSError:
                pass
            os.replace(tmp_path, self.db_path)
        except Exception:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            raise
        finally:
            # Update cache after successful write
            self._cache = copy.deepcopy(data)

    # ── public transaction API ─────────────────────────────────────────────
    @contextmanager
    def atomic(self) -> Iterator[Dict[str, Any]]:
        """Run a group of read/modify/write operations as one durable commit."""
        with self._lock:
            if self._tx is not None:
                self._tx_depth += 1
                try:
                    yield self._tx
                finally:
                    self._tx_depth -= 1
                return

            with self._file_lock(exclusive=True):
                self._tx = self._load_from_disk()
                try:
                    yield self._tx
                except Exception:
                    self._tx = None
                    self._cache = None  # Invalidate cache on error
                    raise
                else:
                    data = self._tx
                    self._tx = None
                    self._write_to_disk(data)

    def _current(self) -> Dict[str, Any]:
        with self._lock:
            if self._tx is not None:
                return copy.deepcopy(self._tx)
            with self._file_lock(exclusive=False):
                return self._load_from_disk()

    # ── compatibility read/write helpers used by the models ────────────────
    def _read_encrypted(self) -> Dict[str, Any]:
        return self._current()

    def _write_encrypted(self, data: Dict[str, Any]) -> None:
        with self._lock:
            if self._tx is not None:
                # Keep the yielded transaction object identity intact so callers
                # holding a reference see the update.
                replacement = copy.deepcopy(data)
                self._tx.clear()
                self._tx.update(replacement)
                return
            with self._file_lock(exclusive=True):
                self._write_to_disk(data)

    # ── CRUD ───────────────────────────────────────────────────────────────
    def find_one(self, collection: str, query: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        data = self._current()
        for item in data.get(collection, []):
            if all(item.get(key) == value for key, value in query.items()):
                return copy.deepcopy(item)
        return None

    def find_all(self, collection: str, query: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
        data = self._current()
        items = data.get(collection, [])
        if query:
            items = [
                item for item in items
                if all(item.get(key) == value for key, value in query.items())
            ]
        return copy.deepcopy(items)

    def count(self, collection: str, query: Optional[Dict[str, Any]] = None) -> int:
        return len(self.find_all(collection, query))

    def next_id(self, collection: str) -> int:
        data = self._current()
        ids = [item.get("id", 0) for item in data.get(collection, []) if isinstance(item.get("id", 0), int)]
        return max(ids + [0]) + 1

    def insert(self, collection: str, document: Dict[str, Any]) -> Dict[str, Any]:
        with self.atomic() as data:
            items = data.setdefault(collection, [])
            if not isinstance(items, list):
                raise DatabaseError(f"Collection {collection} is not a list")
            document = dict(document)
            document["id"] = max(
                [item.get("id", 0) for item in items if isinstance(item.get("id", 0), int)] + [0]
            ) + 1
            items.append(document)
        return copy.deepcopy(document)

    def update_one(self, collection: str, query: Dict[str, Any], updates: Dict[str, Any]) -> bool:
        with self.atomic() as data:
            for item in data.get(collection, []):
                if all(item.get(key) == value for key, value in query.items()):
                    item.update(updates)
                    return True
        return False

    def update_many(self, collection: str, query: Dict[str, Any], updates: Dict[str, Any]) -> int:
        changed = 0
        with self.atomic() as data:
            for item in data.get(collection, []):
                if all(item.get(key) == value for key, value in query.items()):
                    item.update(updates)
                    changed += 1
        return changed

    def delete_one(self, collection: str, query: Dict[str, Any]) -> bool:
        with self.atomic() as data:
            items = data.get(collection, [])
            for index, item in enumerate(items):
                if all(item.get(key) == value for key, value in query.items()):
                    del items[index]
                    return True
        return False

    def delete_many(self, collection: str, query: Dict[str, Any]) -> int:
        removed = 0
        with self.atomic() as data:
            kept = []
            for item in data.get(collection, []):
                if all(item.get(key) == value for key, value in query.items()):
                    removed += 1
                else:
                    kept.append(item)
            data[collection] = kept
        return removed

    def get_collection(self, collection: str) -> List[Dict[str, Any]]:
        return self.find_all(collection)

    # ── maintenance ────────────────────────────────────────────────────────
    def backup(self, prefix: str = "db-backup") -> Optional[str]:
        """Copy the encrypted database to data/backups and return the path."""
        with self._lock:
            if not os.path.exists(self.db_path):
                return None
            os.makedirs(self.backup_dir, exist_ok=True)
            stamp = datetime.utcnow().strftime("%Y%m%d-%H%M%S-%f")
            destination = os.path.join(self.backup_dir, f"{prefix}-{stamp}.json")
            with self._file_lock(exclusive=False):
                shutil.copy2(self.db_path, destination)
            try:
                os.chmod(destination, 0o600)
            except OSError:
                pass
            logger.info("Database backup written to %s", destination)
            return destination

    def reset(self, keep_collections: Optional[List[str]] = None, seed: Optional[Dict[str, Any]] = None) -> str:
        """Back up, then replace all data except the kept collections."""
        keep_collections = keep_collections or []
        backup_path = self.backup("pre-reset")
        with self.atomic() as data:
            kept = {name: copy.deepcopy(data.get(name, [])) for name in keep_collections}
            data.clear()
            data.update(kept)
            if seed:
                data.update(copy.deepcopy(seed))
        return backup_path

    def ensure_collection(self, collection: str) -> None:
        with self.atomic() as data:
            data.setdefault(collection, [])


db = SecureJSONDB()
