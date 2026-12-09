import os

from utils.db import SecureJSONDB


def test_database_startup_recovers_from_unreadable_file(tmp_path):
    path = str(tmp_path / "db.json")
    first = SecureJSONDB(path)
    with first.atomic() as data:
        data["users"] = [{"id": 1, "username": "survivor"}]
    assert first.backup("before-corruption")

    with open(path, "wb") as handle:
        handle.write(b"this is not a fernet token")

    recovered = SecureJSONDB(path)
    assert recovered._load_from_disk()["users"] == [{"id": 1, "username": "survivor"}]
    assert any(name.startswith("undecryptable-db-")
               for name in os.listdir(recovered.backup_dir))
