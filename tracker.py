import json
import re
import sqlite3
from datetime import date, timedelta
from pathlib import Path

DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
MENU = ["📊 Overview", "🏋️ Workout", "🍽 Food", "⚖️ Body", "📈 Reports", "⚙️ Settings"]
PLAN = """Friday - Push
Bench Press 4x6-8
Incline DB Press 3x8-12

Saturday - Pull
Barbell Row 3x8
Cardio"""
FOOD = "Send name and kcal protein carbs fat, e.g. Chicken rice 650 45 70 21. Or send a barcode photo."
BODY = "Send kg, fat %, optional skeletal muscle kg and conditions. Example: 82.4 18.2 38.1 fasted pre"
SET = "Send kg reps high/mid/low, e.g. 80 8 h. Use one line per set."
NUM = r"\d+(?:\.\d+)?"


def connect(path):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.executescript("""
    PRAGMA foreign_keys=ON;
    CREATE TABLE IF NOT EXISTS plans(id INTEGER PRIMARY KEY,day TEXT,source TEXT);
    CREATE TABLE IF NOT EXISTS sessions(id INTEGER PRIMARY KEY,plan INTEGER REFERENCES plans,day TEXT,start TEXT,end TEXT,name TEXT,items TEXT);
    CREATE UNIQUE INDEX IF NOT EXISTS active ON sessions((1)) WHERE end IS NULL;
    CREATE TABLE IF NOT EXISTS cardio(id INTEGER PRIMARY KEY AUTOINCREMENT,session INTEGER REFERENCES sessions,km REAL NOT NULL,minutes REAL,speed REAL,incline REAL);
    CREATE INDEX IF NOT EXISTS cardio_session ON cardio(session);
    CREATE TABLE IF NOT EXISTS lifts(id INTEGER PRIMARY KEY AUTOINCREMENT,session INTEGER REFERENCES sessions,exercise TEXT,at TEXT,kg REAL,reps INTEGER,rating TEXT,reason TEXT);
    CREATE TABLE IF NOT EXISTS meals(id INTEGER PRIMARY KEY AUTOINCREMENT,day TEXT,at TEXT,name TEXT,kcal REAL,p REAL,c REAL,f REAL);
    CREATE TABLE IF NOT EXISTS targets(day TEXT,kind TEXT,kcal REAL,p REAL,c REAL,f REAL,PRIMARY KEY(day,kind));
    CREATE TABLE IF NOT EXISTS body(id INTEGER PRIMARY KEY AUTOINCREMENT,day TEXT,at TEXT,kg REAL,fat REAL,muscle REAL,food TEXT,training TEXT);
    CREATE TABLE IF NOT EXISTS saved(name TEXT PRIMARY KEY,values_json TEXT);
    CREATE TABLE IF NOT EXISTS complete(day TEXT PRIMARY KEY);
    CREATE TABLE IF NOT EXISTS state(key TEXT PRIMARY KEY,value TEXT);
    CREATE TABLE IF NOT EXISTS updates(id INTEGER PRIMARY KEY,at TEXT);
    CREATE TABLE IF NOT EXISTS buttons(id INTEGER PRIMARY KEY AUTOINCREMENT,batch INTEGER,action TEXT,day TEXT);
    """)
    return db


def plan(source):
    result = {}
    current = None
    for line in source.splitlines():
        line = line.strip()
        if not line:
            continue
        header = re.fullmatch(r"([A-Za-z]+)\s*[-:–—]\s*(.{1,40})", line)
        if header and header[1].title() in DAYS:
            current = header[1].title()
            if current in result:
                raise ValueError("Duplicate day")
            result[current] = (header[2], [])
            continue
        if current and line.lower() == "cardio":
            title, items = result[current]
            if (
                title.lower() == "rest"
                or len(items) >= 16
                or any(i[0].lower() == "cardio" for i in items)
            ):
                raise ValueError("Check cardio day or duplicate.")
            items.append(["Cardio", 1, None])
            continue
        m = re.fullmatch(r"(.{1,48}?)\s+(\d+)\s*[x×X]\s*(\d+)(?:[-–](\d+))?", line)
        if not m or not current:
            raise ValueError("Check this plan line: " + line)
        name, n, low, high = m.groups()
        title, items = result[current]
        if (
            title.lower() == "rest"
            or len(items) >= 16
            or not 1 <= int(n) <= 15
            or not 1 <= int(low) <= int(high or low) <= 999
            or any(i[0].lower() == name.lower() for i in items)
        ):
            raise ValueError("Check exercise, range or duplicate: " + line)
        items.append([name, int(n), low + ("-" + high if high else "")])
    if not any(items for _, items in result.values()) or any(
        not items and title.lower() != "rest" for title, items in result.values()
    ):
        raise ValueError("Include exercises under each training day.")
    return result


def numbers(s):
    if not re.fullmatch(rf"{NUM}(?:\s+{NUM}){{3}}", s):
        raise ValueError(FOOD)
    vals = list(map(float, s.split()))
    if max(vals) > 100000:
        raise ValueError("Check nutrition values.")
    return vals


def macros(v):
    return f"{v[0]:g} kcal · {v[1]:g}P {v[2]:g}C {v[3]:g}F"


def button(label, *args):
    return label, list(args)


def go(label):
    return button(label, "menu", label)


def parse_set(line):
    m = re.fullmatch(
        rf"({NUM})\s*(?:kg)?\s*(?:x|×|\s)\s*(\d+)\s*(?:reps?)?\s+(h|high|m|mid|l|low)",
        line.strip().lower(),
    )
    if not m or float(m[1]) > 2000 or not 1 <= int(m[2]) <= 999:
        raise ValueError(SET)
    return float(m[1]), int(m[2]), {"h": "high", "m": "mid", "l": "low"}[m[3][0]]


class Tracker:
    def __init__(self, db, now):
        self.db = db
        self.now = now
        self.at = now.isoformat(timespec="seconds")
        self.today = now.date()
        self.day = str(self.today)
        self.weekday = DAYS[now.weekday()]
        self.sql = db.execute

    def one(self, q, *args):
        return self.sql(q, args).fetchone()

    def get(self, key):
        row = self.one("SELECT value FROM state WHERE key=?", key)
        return json.loads(row[0]) if row else None

    def put(self, key, value):
        if key == "prompt":
            self.put("prompt_day", self.day)
        self.sql("REPLACE INTO state VALUES(?,?)", (key, json.dumps(value)))

    def prompt(self, text, *mode):
        self.put("prompt", mode)
        return text, [[go(MENU[0])]]

    def active(self):
        return self.one("SELECT * FROM sessions WHERE end IS NULL")

    def schedule(self):
        p = self.one(
            "SELECT * FROM plans WHERE day<=? ORDER BY day DESC,id DESC LIMIT 1",
            self.day,
        )
        return (p, plan(p["source"])) if p else (None, {})

    def totals(self, start, end):
        return self.one(
            "SELECT total(kcal),total(p),total(c),total(f) FROM meals WHERE day BETWEEN ? AND ?",
            start,
            end,
        )

    def intake(self, day):
        vals = self.totals(day, day)
        training = self.one("SELECT id FROM sessions WHERE day=?", day)
        p = self.one(
            "SELECT source FROM plans WHERE day<=? ORDER BY day DESC,id DESC LIMIT 1",
            day,
        )
        if p and plan(p[0]).get(DAYS[date.fromisoformat(day).weekday()], ("", []))[1]:
            training = True
        goal = self.one(
            "SELECT kcal,p,c,f FROM targets WHERE day<=? AND kcal IS NOT NULL AND day=(SELECT max(t.day) FROM targets t WHERE t.kind=targets.kind AND t.day<=? ) AND kind IN ('daily',?) ORDER BY kind DESC,day DESC LIMIT 1",
            day,
            day,
            "daily" if training else "rest",
        )
        text = f"🍽 {day} · " + macros(vals)
        if goal:
            text += (
                "\nTarget "
                + macros(goal)
                + "\nRemaining "
                + macros([round(b - a, 2) for a, b in zip(vals, goal)])
            )
        else:
            text += "\nSet targets in Settings."
        return text

    def overview(self):
        text = self.intake(self.day)
        p, days = self.schedule()
        s = self.active() or self.one(
            "SELECT * FROM sessions WHERE day=? ORDER BY id DESC LIMIT 1", self.day
        )
        title, items = days.get(self.weekday, ("Rest", []))
        rows = []
        if s:
            title, items = s["name"], json.loads(s["items"])
            title += f" · {s['start'][:16].replace('T', ' ')}" + (
                " ✓" if s["end"] else " · active"
            )
        text += "\n\n🏋️ " + (title if p or s else "Set up your plan in Settings")
        if p:
            text += f"\nPlan since {p['day']} · Week {(self.today - date.fromisoformat(p['day'])).days // 7 + 1}"
        for i, (name, n, r) in enumerate(items):
            if r is None:
                if not s:
                    text += "\nCardio · ⬜"
                continue
            done = (
                self.one(
                    "SELECT count(*) FROM lifts WHERE session=? AND exercise=?",
                    s["id"],
                    name,
                )[0]
                if s
                else 0
            )
            text += (
                f"\n{name} · {n}×{r}\n"
                + "✅" * min(n, done)
                + "⬜" * max(0, n - done)
                + (f" +{done - n}" if done > n else "")
            )
            if s and not s["end"]:
                rows.append([button(name, "exercise", s["id"], i)])
        if s:
            summary = self.cardio_summary("session=?", s["id"])
            planned = any(item[2] is None for item in items)
            if summary or planned:
                text += summary or "\nCardio · ⬜"
            if not s["end"]:
                rows.append(
                    [
                        button(
                            "Cardio" if planned or summary else "Add cardio",
                            "cardio",
                            s["id"],
                        )
                    ]
                )
        if p and not items:
            for i in range(1, 8):
                d = DAYS[(self.today.weekday() + i) % 7]
                if days.get(d, ("", []))[1]:
                    text += f"\nNext {d} · {days[d][0]}"
                    break
        b = self.one("SELECT * FROM body ORDER BY day DESC,id DESC LIMIT 1")
        if b:
            text += f"\n\n⚖️ {b['day']} · {b['kg']:g} kg · {b['fat']:g}% fat" + (
                f" · {b['muscle']:g} kg muscle" if b["muscle"] else ""
            )
        rows.append([go(MENU[1]), go(MENU[2]), go(MENU[0])])
        return text, rows

    def meal(self, day, name, values):
        if len(name) > 64:
            raise ValueError("Shorten the meal name to 64 characters.")
        id = self.sql(
            "INSERT INTO meals VALUES(NULL,?,?,?,?,?,?,?)",
            (day, self.at, name, *values),
        ).lastrowid
        return f"✅ {name} · {macros(values)}\n" + self.intake(day), [
            [
                button("Undo", "delete", "meals", id),
                button("Save favorite", "save", id),
            ],
            [go(MENU[2]), go(MENU[0])],
        ]

    def food(self, day):
        rows = []
        for name, v in self.sql(
            "SELECT * FROM saved WHERE name NOT LIKE '#' || '%' ORDER BY name LIMIT 30"
        ):
            if not name.startswith("#"):
                rows.append(
                    [
                        button("＋ " + name, "repeat", name, day),
                        button("Remove", "forget", name),
                    ]
                )
        complete = self.one("SELECT * FROM complete WHERE day=?", day)
        rows.extend(
            [
                [
                    button("View / correct meals", "logs", day),
                    button(
                        "Reopen" if complete else "Mark complete",
                        "complete",
                        day,
                        not complete,
                    ),
                ],
                [
                    button("Yesterday", "food", str(self.today - timedelta(days=1))),
                    button("Other date", "date"),
                    go(MENU[0]),
                ],
            ]
        )
        self.put("prompt", ["meal", day])
        return self.intake(day) + "\n\n" + FOOD, rows

    def workout(self):
        s = self.active()
        if not s:
            p, days = self.schedule()
            if not p:
                return self.menu(MENU[5])
            return "Start a session · choose any training day", [
                [
                    button(
                        ("Today · " if d == self.weekday else "") + d + " · " + title,
                        "start",
                        p["id"],
                        d,
                    )
                ]
                for d, (title, items) in days.items()
                if items
            ]
        text, rows = self.overview()
        rows.insert(
            0,
            [
                button("Finish workout", "finish", s["id"]),
                button("Add exercise", "extra", s["id"]),
            ],
        )
        return text, rows

    def cardio_summary(self, where, *args):
        count, km, minutes, treadmill = self.one(
            f"""SELECT count(*),total(km),total(minutes),count(minutes)
            FROM cardio JOIN sessions ON sessions.id=cardio.session WHERE {where}""",
            *args,
        )
        if not count:
            return ""
        unit = "entry" if count == 1 else "entries"
        text = f"\n✅ Cardio · {count} {unit} · {km:.2f} km"
        if treadmill:
            text += f" · Treadmill {minutes:g} min"
        return text

    def cardio(self, session):
        rows = []
        if not session["end"]:
            rows.append(
                [
                    button(kind, "cardio", session["id"], kind)
                    for kind in ("KM", "Treadmill")
                ]
            )
        for entry in self.sql(
            "SELECT * FROM cardio WHERE session=? ORDER BY id DESC LIMIT 60",
            (session["id"],),
        ):
            label = f"{entry['km']:.2f} km"
            if entry["minutes"]:
                label += f" · {entry['minutes']:g} min · {entry['speed']:g} km/h · {entry['incline']:g}%"
            rows.append([button("Delete " + label, "delete", "cardio", entry["id"])])
        return "Cardio · choose a type or remove an entry", rows + [[go(MENU[1])]]

    def exercise(self, s, i, kg=None, reps=None):
        name, n, target = json.loads(s["items"])[i]
        if target is None:
            return self.cardio(s)
        sets = self.sql(
            "SELECT * FROM lifts WHERE session=? AND exercise=? ORDER BY id",
            (s["id"], name),
        ).fetchall()
        prev = self.sql(
            "SELECT * FROM lifts WHERE exercise=? AND session=(SELECT max(session) FROM lifts WHERE exercise=? AND session<?) ORDER BY id",
            (name, name, s["id"]),
        ).fetchall()
        text = f"🏋️ {name} · {n} × {target}\n"

        def fmt(x):
            return f"{x['kg']:g}×{x['reps']} {x['rating']}"

        if prev:
            text += "Last · " + ", ".join(map(fmt, prev[:15]))
        text += "\nToday · " + (", ".join(map(fmt, sets[-15:])) or "No sets yet")
        ref = prev[len(sets)] if len(prev) > len(sets) else (sets or prev or [None])[-1]
        if kg is None and ref:
            kg, reps = ref["kg"], ref["reps"]
        rows = []
        if kg is not None:
            text += f"\nNext · {kg:g} kg × {reps}"
            rows.append(
                [
                    button(
                        label, "exercise", s["id"], i, max(0, kg + a), max(1, reps + b)
                    )
                    for label, a, b in [
                        ("−2.5", -2.5, 0),
                        ("+2.5", 2.5, 0),
                        ("−1 rep", 0, -1),
                        ("+1 rep", 0, 1),
                    ]
                ]
            )
            rows.append(
                [
                    button(label, "lift", s["id"], i, f"{kg} {reps} {r}", len(sets))
                    for label, r in zip(["🟢 High", "🟡 Mid", "🔴 Low"], "hml")
                ]
            )
        if sets:
            last = sets[-1]
            if last["rating"] == "low" and not last["reason"]:
                rows.append(
                    [
                        button(x, "reason", last["id"], i, x)
                        for x in ["Had more", "Tired"]
                    ]
                )
            rows.append(
                [
                    button("Undo last", "delete", "lifts", last["id"]),
                    button("Set history", "sets", s["id"], i),
                ]
            )
        rows.append(
            [
                button(f"Rest {seconds}s", "timer", s["id"], i, seconds)
                for seconds in (60, 90, 120)
            ]
        )
        rows.append(
            [
                button(
                    "Next →", "exercise", s["id"], (i + 1) % len(json.loads(s["items"]))
                ),
                go(MENU[1]),
                go(MENU[0]),
            ]
        )
        self.put("exercise", [s["id"], i])
        return text + "\n" + SET, rows

    def lift(self, s, i, text, count=None):
        name, _, target = json.loads(s["items"])[i]
        if target is None:
            raise ValueError("Open Cardio to log distance or treadmill.")
        if (
            count is not None
            and count
            != self.one(
                "SELECT count(*) FROM lifts WHERE session=? AND exercise=?",
                s["id"],
                name,
            )[0]
        ):
            raise ValueError("Sets changed. Reopen the exercise.")
        for line in text.splitlines():
            values = parse_set(line)
            self.sql(
                "INSERT INTO lifts VALUES(NULL,?,?,?,?,?,?,NULL)",
                (s["id"], name, self.at, *values),
            )
        return self.exercise(s, i)

    def report(self, end):
        start = str(end - timedelta(days=6))
        end = str(end)

        def count(table):
            return self.one(
                f"SELECT count(*) FROM {table} WHERE day BETWEEN ? AND ?", start, end
            )[0]

        stats = self.one(
            """SELECT count(*),total(kg*reps),total(rating='high'),total(rating='mid'),total(rating='low')
        FROM lifts JOIN sessions ON sessions.id=lifts.session WHERE day BETWEEN ? AND ?""",
            start,
            end,
        )
        text = f"📈 {start} – {end}\n🏋️ {count('sessions')} sessions · {stats[0]} sets · {stats[1]:g} kg volume\nHigh {stats[2]:g} · Mid {stats[3]:g} · Low {stats[4]:g}"
        text += self.cardio_summary("day BETWEEN ? AND ?", start, end)
        text += (
            "\n\n🍽 Logged · "
            + macros(self.totals(start, end))
            + f"\n{count('complete')}/7 days marked complete"
        )
        rows = []
        for s in self.sql(
            "SELECT * FROM sessions WHERE day BETWEEN ? AND ? ORDER BY id DESC LIMIT 20",
            (start, end),
        ):
            rows.append([button(s["day"] + " " + s["name"], "history", s["id"])])
        for b in self.sql(
            "SELECT * FROM body WHERE day BETWEEN ? AND ? ORDER BY day,id LIMIT 20",
            (start, end),
        ):
            text += f"\n⚖️ {b['day']} · {b['kg']:g} kg · {b['fat']:g}% · {b['food']} {b['training']}"
            rows.append([button("Body " + b["at"][:16], "body", b["id"])])
        measurements = self.sql(
            "SELECT day,kg,fat FROM body WHERE day<=? ORDER BY day DESC,id DESC LIMIT 12",
            (end,),
        ).fetchall()[::-1]
        if len(measurements) > 1:
            text += (
                "\n\nLast measurements · "
                + measurements[0][0]
                + " to "
                + measurements[-1][0]
            )
            for idx, unit in [(1, "kg"), (2, "% fat")]:
                v = [m[idx] for m in measurements]
                chart = "".join(
                    "▁▂▃▄▅▆▇█"[round(7 * (x - min(v)) / (max(v) - min(v) or 1))]
                    for x in v
                )
                text += f"\n{v[0]:g} {chart} {v[-1]:g} {unit}"
        rows.append(
            [
                button(
                    "Earlier week",
                    "report",
                    str(date.fromisoformat(start) - timedelta(days=1)),
                ),
                go(MENU[4]),
            ]
        )
        return text, rows

    def menu(self, label):
        self.put("prompt", None)
        if label == MENU[0]:
            return self.overview()
        if label == MENU[1]:
            return self.workout()
        if label == MENU[2]:
            return self.food(self.day)
        if label == MENU[3]:
            return self.prompt(BODY, "body")
        if label == MENU[4]:
            return self.report(self.today)
        p, _ = self.schedule()
        return (
            "⚙️ Settings\n"
            + self.intake(self.day)
            + "\n\n"
            + (p["source"] if p else "No plan yet")
        ), [
            [
                button("Daily targets", "goal", "daily"),
                button("Rest targets", "goal", "rest"),
            ],
            [button("Replace plan", "plan"), button("Plan history", "plans")],
            [go(MENU[0])],
        ]

    def body(self, id):
        b = self.record("body", id)
        mass = b["kg"] * b["fat"] / 100
        text = f"⚖️ {b['day']} · {b['kg']:g} kg · {b['fat']:g}%\nFat {mass:.2f} kg · Lean {b['kg'] - mass:.2f} kg"
        if b["muscle"]:
            text += f"\nSkeletal muscle {b['muscle']:g} kg"
        return text + f"\n{b['food']} · {b['training']}", [
            [
                button(x, "condition", id, "food", x)
                for x in ("fasted", "eaten", "unknown")
            ],
            [
                button(x, "condition", id, "training", x)
                for x in ("pre", "post", "rest", "unknown")
            ],
            [button("Delete", "delete", "body", id), go(MENU[0])],
        ]

    def record(self, table, id):
        row = self.one(f"SELECT * FROM {table} WHERE id=?", id)
        if not row:
            raise ValueError("Entry no longer exists.")
        return row

    def message(self, text):
        text = text.strip()
        if text in MENU:
            return self.menu(text)
        if text in ("/start", "/cancel", "/overview"):
            return self.menu(MENU[0])
        mode = self.get("prompt") or ["auto"]
        if self.get("prompt_day") != self.day:
            mode = ["auto"]
        self.put("prompt", None)
        if mode[0] == "cardio":
            _, sid, kind = mode
            s = self.active()
            if not s or s["id"] != sid:
                raise ValueError("Session closed.")
            minutes = speed = incline = None
            if kind == "KM":
                if not re.fullmatch(NUM, text) or not 0 < float(text) <= 10000:
                    raise ValueError("Send a positive distance in km, e.g. 5.2")
                km = float(text)
            else:
                if not re.fullmatch(rf"{NUM}\s+{NUM}\s+-?{NUM}", text):
                    raise ValueError("Send minutes, km/h and incline %, e.g. 30 6 3")
                minutes, speed, incline = map(float, text.split())
                if not (
                    0 < minutes <= 1440 and 0 < speed <= 100 and -100 <= incline <= 100
                ):
                    raise ValueError("Check treadmill minutes, speed and incline.")
                km = minutes * speed / 60
            self.sql(
                "INSERT INTO cardio(session,km,minutes,speed,incline) VALUES(?,?,?,?,?)",
                (sid, km, minutes, speed, incline),
            )
            return self.workout()
        if mode[0] == "editmeal":
            m = self.record("meals", mode[1])
            parts = text.rsplit(maxsplit=4)
            name = parts.pop(0) if len(parts) == 5 else m["name"]
            if len(name) > 64:
                raise ValueError(FOOD)
            self.sql(
                "UPDATE meals SET name=?,kcal=?,p=?,c=?,f=? WHERE id=?",
                (name, *numbers(" ".join(parts)), mode[1]),
            )
            return self.action("entry", mode[1])
        if mode[0] == "editset":
            r = self.record("lifts", mode[1])
            kg, reps, rating = parse_set(text)
            self.sql(
                "UPDATE lifts SET kg=?,reps=?,rating=?,reason=NULL WHERE id=?",
                (kg, reps, rating, mode[1]),
            )
            return self.action("history", r["session"])
        if mode[0] == "extra":
            s = self.active()
            if not s or s["id"] != mode[1]:
                raise ValueError("Session closed.")
            items = json.loads(s["items"])
            parsed = plan("Monday - Extra\n" + text)
            if len(text.splitlines()) != 1 or len(items) >= 16:
                raise ValueError("Add one exercise, max 16 per session.")
            item = parsed["Monday"][1][0]
            if any(x[0].lower() == item[0].lower() for x in items):
                raise ValueError("Already in workout.")
            items.append(item)
            self.sql(
                "UPDATE sessions SET items=? WHERE id=?", (json.dumps(items), s["id"])
            )
            return self.exercise(self.active(), len(items) - 1)
        if mode[0] == "plan":
            if len(text) > 3200:
                raise ValueError("Plan too long (3200 characters max).")
            plan(text)
            return (
                "Start today? Omitted days are rest days. Active workouts keep their original exercises.\n"
                + text,
                [[button("Confirm plan", "confirm", text), go(MENU[5])]],
            )
        if mode[0] == "goal":
            if text == "clear" and mode[1] == "rest":
                self.sql("DELETE FROM targets WHERE kind='rest' AND day=?", (self.day,))
                self.sql("REPLACE INTO targets(day,kind) VALUES(?,'rest')", (self.day,))
            else:
                v = numbers(text)
                if not v[0]:
                    raise ValueError("Enter a positive calorie target.")
                self.sql(
                    "REPLACE INTO targets VALUES(?,?,?,?,?,?)", (self.day, mode[1], *v)
                )
            return self.menu(MENU[5])
        if mode[0] == "date":
            day = date.fromisoformat(text)
            if day > self.today:
                raise ValueError("Use today or an earlier day.")
            return self.food(str(day))
        if mode[0] == "product":
            name, *v = text.rsplit(maxsplit=4)
            return self.product(mode[1], name, numbers(" ".join(v)))
        if mode[0] == "portion":
            if not re.fullmatch(NUM, text) or not 0 < float(text) <= 10000:
                raise ValueError("Enter grams or ml.")
            return self.portion(mode[1], float(text))
        if (
            mode[0] == "auto"
            and re.search(r"fasted|eaten|pre|post|rest", text)
            and re.fullmatch(
                rf"{NUM}\s+{NUM}(?:\s+{NUM})?(?:\s+(?:fasted|eaten))?(?:\s+(?:pre|post|rest))?",
                text,
            )
        ):
            mode = ["body"]
        if mode[0] == "body" or re.match(r"^(weight|body)\s", text, re.IGNORECASE):
            raw = re.sub(
                r"\b(weight|body|fat|muscle|workout)\b|kg|%", " ", text.lower()
            )
            m = re.fullmatch(
                rf"\s*({NUM})\s+({NUM})(?:\s+({NUM}))?(?:\s+(fasted|eaten))?(?:\s+(pre|post|rest|before|after))?\s*",
                raw,
            )
            if (
                not m
                or not 0 < float(m[1]) < 1000
                or not 0 < float(m[2]) < 100
                or (m[3] and not 0 < float(m[3]) <= float(m[1]))
            ):
                raise ValueError(BODY)
            id = self.sql(
                "INSERT INTO body VALUES(NULL,?,?,?,?,?,?,?)",
                (
                    self.day,
                    self.at,
                    float(m[1]),
                    float(m[2]),
                    float(m[3]) if m[3] else None,
                    m[4] or "unknown",
                    m[5] or "unknown",
                ),
            ).lastrowid
            return self.body(id)
        if re.search(r"\s(h|high|mid|m|low|l)$", text, re.IGNORECASE):
            s = self.active()
            if not s:
                raise ValueError("Start a workout first.")
            ex = self.get("exercise")
            for i, (name, *_) in enumerate(json.loads(s["items"])):
                if text.lower().startswith(name.lower() + " "):
                    return self.lift(s, i, text[len(name) :].strip())
            if not ex or ex[0] != s["id"]:
                raise ValueError("Choose an exercise first.")
            return self.lift(s, ex[1], text)
        parts = text.rsplit(maxsplit=4)
        if len(parts) == 5 and not re.fullmatch(NUM, parts[0]):
            name = parts.pop(0)
        else:
            name = "Meal"
        v = numbers(" ".join(parts))
        return self.meal(mode[1] if mode[0] == "meal" else self.day, name, v)

    def product(self, code, name, v):
        self.sql(
            "REPLACE INTO saved VALUES(?,?)", ("#" + code, json.dumps([name[:64], v]))
        )
        return name[:64] + " per 100 g/ml\n" + macros(v), [
            [button(str(q), "portion", code, q) for q in (50, 100, 200, 250)],
            [
                button("Custom g/ml", "custom", code),
                button("Correct label", "manual", code),
            ],
        ]

    def portion(self, code, q):
        name, v = self.saved("#" + code)
        vals = [round(x * q / 100, 2) for x in v]
        return f"{name} · {q:g} g/ml\n" + macros(vals), [
            [button("Add today", "add", name, vals), go(MENU[0])]
        ]

    def saved(self, name):
        r = self.one("SELECT values_json FROM saved WHERE name=?", name)
        if not r:
            raise ValueError("Saved item unavailable.")
        return json.loads(r[0])

    def action(self, op, *a):
        self.put("prompt", None)
        if op == "editset":
            return self.prompt(SET, "editset", *a)
        if op == "editmeal":
            return self.prompt(FOOD, "editmeal", *a)
        if op == "extra":
            return self.prompt(
                "Send exercise and sets, e.g. Cable fly 3x12", "extra", *a
            )
        if op == "menu":
            return self.menu(*a)
        if op == "food":
            return self.food(*a)
        if op == "date":
            return self.prompt("Send date YYYY-MM-DD", "date")
        if op == "body":
            return self.body(*a)
        if op == "report":
            return self.report(date.fromisoformat(a[0]))
        if op == "manual":
            return self.prompt(
                "Enter product name and values per 100 g/ml. " + FOOD, "product", *a
            )
        if op == "custom":
            return self.prompt("How many grams or ml?", "portion", *a)
        if op == "portion":
            return self.portion(*a)
        if op == "add":
            return self.meal(self.day, *a)
        if op == "condition":
            id, col, value = a
            self.sql(f"UPDATE body SET {col}=? WHERE id=?", (value, id))
            return self.body(id)
        if op == "goal":
            return self.prompt(
                "Send kcal protein carbs fat, e.g. 2400 180 255 73"
                + (" or clear to use daily targets" if a[0] == "rest" else ""),
                "goal",
                *a,
            )
        if op == "plan":
            return self.prompt("Paste your weekly plan. Example\n" + PLAN, "plan")
        if op == "plans":
            return "Plan versions", [
                [button(f"{p['day']} #{p['id']}", "view", p["id"])]
                for p in self.sql("SELECT * FROM plans ORDER BY id DESC LIMIT 30")
            ] + [[go(MENU[5])]]
        if op == "view":
            return self.record("plans", a[0])["source"], [[go(MENU[5])]]
        if op == "confirm":
            self.sql("INSERT INTO plans VALUES(NULL,?,?)", (self.day, a[0]))
            return self.overview()
        if op == "complete":
            self.sql(
                "INSERT OR IGNORE INTO complete VALUES(?)"
                if a[1]
                else "DELETE FROM complete WHERE day=?",
                a[:1],
            )
            return self.food(a[0])
        if op == "logs":
            return self.intake(a[0]), [
                [button(f"{m['name']} · {m['kcal']:g} kcal", "entry", m["id"])]
                for m in self.sql(
                    "SELECT * FROM meals WHERE day=? ORDER BY id DESC LIMIT 60", a
                )
            ] + [[button("Back", "food", *a)]]
        if op == "entry":
            m = self.record("meals", a[0])
            return m["name"] + " · " + macros(m[4:]), [
                [
                    button("Repeat today", "add", m["name"], m[4:]),
                    button("Delete", "delete", "meals", *a),
                    button("Save", "save", *a),
                ],
                [button("Edit", "editmeal", *a)],
            ]
        if op == "save":
            m = self.record("meals", a[0])
            self.sql(
                "REPLACE INTO saved VALUES(?,?)",
                (m["name"].lstrip("#"), json.dumps(m[4:])),
            )
            return self.food(self.day)
        if op == "forget":
            self.sql("DELETE FROM saved WHERE name=?", a)
            return self.food(self.day)
        if op == "repeat":
            return self.meal(a[1], a[0], self.saved(a[0]))
        if op == "delete":
            table, id = a
            row = self.record(table, id)
            self.sql(f"DELETE FROM {table} WHERE id=?", (id,))
            if table == "meals":
                return self.food(row["day"])
            return self.overview()
        if op == "history":
            s = self.record("sessions", a[0])
            rows = [
                [button(x[0], "sets", s["id"], i)]
                for i, x in enumerate(json.loads(s["items"]))
                if x[2] is not None
            ]
            summary = self.cardio_summary("session=?", s["id"])
            if summary:
                rows.append([button("Cardio", "cardio", s["id"])])
            return f"{s['name']}\n{s['start']} → {s['end'] or 'active'}" + summary, rows
        if op == "cardio" and len(a) == 1:
            return self.cardio(self.record("sessions", a[0]))
        if op == "sets":
            name = json.loads(self.record("sessions", a[0])["items"])[a[1]][0]
            return name + " · tap to correct a set", [
                [
                    button(
                        f"{r['kg']:g}×{r['reps']} {r['rating']} {r['reason'] or ''}",
                        "editset",
                        r["id"],
                    ),
                    button("🗑", "delete", "lifts", r["id"]),
                ]
                for r in self.sql(
                    "SELECT * FROM lifts WHERE session=? AND exercise=? ORDER BY id DESC LIMIT 60",
                    (a[0], name),
                )
            ] + [[go(MENU[1])]]
        s = self.active()
        if op == "start":
            p, days = self.schedule()
            if s or p["id"] != a[0]:
                return self.workout()
            title, items = days[a[1]]
            self.sql(
                "INSERT INTO sessions VALUES(NULL,?,?,?,NULL,?,?)",
                (p["id"], self.day, self.at, title, json.dumps(items)),
            )
            return self.exercise(self.active(), 0)
        if op == "reason":
            r = self.record("lifts", a[0])
            if s and s["id"] == r["session"]:
                self.sql("UPDATE lifts SET reason=? WHERE id=?", (a[2], a[0]))
                return self.exercise(s, a[1])
            return self.overview()
        if not s or s["id"] != a[0]:
            return self.overview()
        if op == "cardio":
            hint = (
                "Send distance in km, e.g. 5.2"
                if a[1] == "KM"
                else "Send minutes, speed (km/h) and incline (%), e.g. 30 6 3"
            )
            return self.prompt(hint, "cardio", *a)
        if op == "timer":
            self.put("timer", (self.now + timedelta(seconds=a[2])).timestamp())
            text, rows = self.exercise(s, a[1])
            return text + f"\n⏱ {a[2]}s rest started", rows
        if op == "exercise":
            return self.exercise(s, *a[1:])
        if op == "lift":
            return self.lift(s, *a[1:])
        if op == "finish":
            self.put("timer", None)
            self.sql("UPDATE sessions SET end=? WHERE id=?", (self.at, s["id"]))
            n, v = self.one(
                "SELECT count(*),total(kg*reps) FROM lifts WHERE session=?", s["id"]
            )
            minutes = int(
                (self.now - self.now.fromisoformat(s["start"])).total_seconds() / 60
            )
            text = f"✅ {s['name']} · {minutes} min · {n} sets · {v:g} kg volume"
            text += self.cardio_summary("session=?", s["id"])
            for r in self.sql(
                """SELECT exercise,max(kg) AS best FROM lifts WHERE session=? GROUP BY exercise""",
                (s["id"],),
            ):
                old = self.one(
                    "SELECT max(kg) FROM lifts WHERE exercise=? AND session<?",
                    (r["exercise"]),
                    s["id"],
                )[0]
                if old is not None and r["best"] > old:
                    text += f"\n🏆 {r['exercise']} · new max {r['best']:g} kg"
            return text, [[go(MENU[0]), go(MENU[4])]]
        raise ValueError("Open the menu again.")
