"""Import original Google Sheets CSV exports into a fresh tracker."""

import csv
import os
import sys
from datetime import date, time
from pathlib import Path

from tracker import connect


def migrate(db, folder):
    db.execute(
        "CREATE TABLE IF NOT EXISTS legacy(sheet TEXT,line INTEGER,original TEXT,PRIMARY KEY(sheet,line))"
    )
    import json

    with db:
        if any(
            db.execute(f"SELECT 1 FROM {table}").fetchone()
            for table in ("legacy", "sessions", "body", "meals")
        ):
            raise ValueError("Use an empty tracker database.")
        sessions = {}
        for sheet in ("NutritionLog", "BodyMetrics", "WorkoutSets"):
            path = Path(folder) / (sheet + ".csv")
            with path.open(encoding="utf-8-sig", newline="") as f:
                reader = csv.reader(f)
                next(reader, None)
                for line, row in enumerate(reader, 2):
                    if not any(row):
                        continue
                    day = str(date.fromisoformat(row[0]))
                    db.execute(
                        "INSERT INTO legacy VALUES(?,?,?)",
                        (sheet, line, json.dumps(row)),
                    )
                    if sheet == "NutritionLog":
                        at = day + "T" + time.fromisoformat(row[1]).isoformat()
                        db.execute(
                            "INSERT INTO meals VALUES(NULL,?,?,?,?,?,?,?)",
                            (day, at, "Imported", *map(float, [row[2], *row[4:7]])),
                        )
                    elif sheet == "BodyMetrics":
                        db.execute(
                            "INSERT INTO body VALUES(NULL,?,?,?, ?,NULL,'unknown','unknown')",
                            (day, day, float(row[3]), float(row[1])),
                        )
                    else:
                        routine, exercise = row[1:3]
                        group = sessions.setdefault((day, routine), {})
                        group.setdefault(exercise, []).append(
                            (float(row[4]), int(float(row[5])))
                        )
        for (day, routine), exercises in sorted(sessions.items()):
            items = [[name, len(sets), "?"] for name, sets in exercises.items()]
            id = db.execute(
                "INSERT INTO sessions VALUES(NULL,NULL,?,?,?,?,?)",
                (day, day, day, routine, json.dumps(items)),
            ).lastrowid
            for name, sets in exercises.items():
                db.executemany(
                    "INSERT INTO lifts VALUES(NULL,?,?,?,?,?,NULL,NULL)",
                    [(id, name, day, *pair) for pair in sets],
                )


if __name__ == "__main__":
    migrate(connect(os.getenv("DB_PATH", "data/coach.sqlite")), sys.argv[1])
