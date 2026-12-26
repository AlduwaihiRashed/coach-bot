"""Create a consistent snapshot of the local tracker."""

import os
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path


def snapshot(db, folder):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / datetime.now(UTC).strftime("coach-%Y%m%d-%H%M%S.sqlite")
    with closing(sqlite3.connect(target)) as out:
        db.backup(out)
        if out.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise RuntimeError("Backup integrity check failed")
    return target


if __name__ == "__main__":
    path = Path(os.getenv("DB_PATH", "data/coach.sqlite")).resolve(strict=True)
    with closing(sqlite3.connect(path)) as db:
        print(snapshot(db, path.parent / "backups"))
