import sqlite3
import zipfile

import pytest
from test_workflow import image

from accountant.config import DEV, PROD, Config
from accountant.core import backup
from accountant.core.service import Service


@pytest.mark.parametrize("password", [None, "hemligt lösenord"])
def test_backup_and_restore(service, config, tmp_path, password):
    file = service.import_file(image(tmp_path / "a.png"))
    ident = service.create_documents(file, [[0]])[0]
    config.update({"language": "th"})
    path = backup.create(config, service.db, password)
    assert backup.is_encrypted(path) == bool(password)
    if password:
        assert b"PNG" not in path.read_bytes()
        for wrong in (None, "fel"):
            with pytest.raises(backup.BackupError):
                backup.verify(path, wrong)
    service.close()
    elsewhere = Config(PROD, tmp_path / "ny dator")          # återställning på en annan dator
    backup.restore(path, elsewhere, password)
    restored = Service(elsewhere)
    try:
        stored = restored.file(restored.get(ident).file_id)["path"]
        assert str(tmp_path / "ny dator") in stored and open(stored, "rb").read() == (tmp_path / "a.png").read_bytes()
        assert elsewhere["language"] == "th"
    finally:
        restored.close()


def test_restore_keeps_replaced_data(service, config):
    path = backup.create(config, service.db)
    service.create_manual()
    service.close()
    backup.restore(path, config)
    old = next(config.base.glob("before-restore-*")) / config.db_file.name
    assert sqlite3.connect(old).execute("SELECT COUNT(*) FROM documents").fetchone()[0] == 1
    assert sqlite3.connect(config.db_file).execute("SELECT COUNT(*) FROM documents").fetchone()[0] == 0


def test_damage_is_detected_before_anything_is_replaced(service, config):
    path = backup.create(config, service.db, "x")
    data = bytearray(path.read_bytes())
    data[len(data) // 2] ^= 1
    path.write_bytes(data)
    with pytest.raises(backup.BackupError):
        backup.restore(path, config, "x")
    assert service.db.integrity() == "ok" and not list(config.base.glob("before-restore-*"))
    path.write_bytes(bytes(data[:-40]))
    with pytest.raises(backup.BackupError):
        backup.verify(path, "x")


def test_malicious_paths_are_refused(service, config, tmp_path):
    path = backup.create(config, service.db)
    with zipfile.ZipFile(path) as z:
        import json
        manifest, files = json.loads(z.read("manifest.json")), {n: z.read(n) for n in z.namelist()}
    evil = tmp_path / "evil.zip"
    manifest["sha256"]["../../evil"] = "0"
    with zipfile.ZipFile(evil, "w") as z:
        for name, data in {**files, "../../evil": b"x", "manifest.json": json.dumps(manifest)}.items():
            z.writestr(name, data)
    with pytest.raises(backup.BackupError):
        backup.verify(evil)


def test_retention_schedule_and_profile(service, config, tmp_path):
    config.update({"backup": {"keep": 2, "verify": False}})
    assert backup.due(config, service.db)
    paths = [backup.create(config, service.db) for _ in range(3)]
    left = sorted(config.path("backups").glob("backup-*"))
    assert left == sorted(paths[1:]) and not backup.due(config, service.db)
    with pytest.raises(backup.BackupError):
        backup.restore(paths[-1], Config(DEV, tmp_path / "dev"))
