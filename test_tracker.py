import io
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
import qrcode

from bot import allowed, decode, process
from tracker import MENU, PLAN, Tracker, connect

NOW = datetime.fromisoformat("2026-12-25T23:00:00+04:00")


@pytest.fixture
def t(tmp_path):
    return Tracker(connect(tmp_path / "db"), NOW)


def start(t):
    t.action("plan")
    t.message(PLAN)
    t.action("confirm", PLAN)
    t.action("start", 1, "Friday")


def test_workout(t, tmp_path):
    start(t)
    t.message("80 8 h\n75 7 low")
    t.action("reason", 2, 0, "Tired")
    t.message("Rice 200 5 40 1")
    t.message("Bench Press 80kg 8 reps high")
    assert "✅✅✅⬜" in t.overview()[0]
    t.db.commit()
    t.db.close()
    t = Tracker(connect(tmp_path / "db"), NOW + timedelta(hours=2))
    assert "✅✅✅⬜" in t.overview()[0]
    assert "120 min" in t.action("finish", 1)[0]
    assert "1805 kg" in t.report(t.today)[0]
    assert "Last · 80×8" in t.action("start", 1, "Friday")[0]


def test_targets(t):
    t.action("goal", "daily")
    t.message("2400 180 255 73")
    t.action("goal", "rest")
    t.message("2000 150 220 60")
    assert "2000 kcal" in t.intake(t.day)
    t.action("goal", "rest")
    t.message("clear")
    assert "2400 kcal" in t.intake(t.day)
    t.message("أرز 400 20 60 8")
    t.action("save", 1)
    t.action("repeat", "أرز", t.day)
    assert "Remaining 1600 kcal" in t.intake(t.day)
    t.action("delete", "meals", 1)
    t.action("food", "2026-12-24")
    t.message("100 1 2 3")
    assert "400 kcal" in t.intake(t.day)
    t.action("complete", t.day, True)
    assert "1/7" in t.report(t.today)[0]


def test_body(t):
    assert (
        "Lean 67.40"
        in t.message("Weight 82.4kg 18.2% 38.1 muscle fasted pre workout")[0]
    )
    assert "post" in t.action("condition", 1, "training", "post")[0]
    t.message(MENU[3])
    assert "Fat 16.00" in t.message("80 20")[0]


def test_buttons(t):
    start(t)
    _msg, keys = process(t, 10, "80 8 h")
    high = keys[1][0].callback_data
    process(t, 11, callback=high)
    assert process(t, 11, callback=high) is None
    assert "expired" in process(t, 12, callback=high)[0]
    with pytest.raises(ValueError):
        process(t, 13, "80 9 h\n70 0 m")
    assert t.one("SELECT count(*) FROM lifts")[0] == 2


def test_product(t):
    b = io.BytesIO()
    qrcode.make("https://id.gs1.org/01/12345678901234").save(b, format="PNG")
    code = decode(b.getvalue())
    process(t, 1, scan=(code, None))
    process(t, 2, "Milk 60 3 5 3")
    _, buttons = process(t, 3, scan=(code, t.saved("#" + code)))
    msg, keys = process(t, 4, callback=buttons[0][2].callback_data)
    assert "120 kcal" in msg
    assert "120 kcal" in process(t, 5, callback=keys[0][0].callback_data)[0]


def test_owner():
    u = SimpleNamespace(
        effective_user=SimpleNamespace(id=1),
        effective_chat=SimpleNamespace(id=1, type="private"),
    )
    assert allowed(u, 1) and not allowed(u, 2)
    u.effective_chat.type = "group"
    assert not allowed(u, 1)


def test_edits_and_backup(t, tmp_path):
    from backup import snapshot

    start(t)
    t.action("extra", 1)
    t.message("Fly 2x8")
    t.message("8 8 h")
    t.action("editset", 1)
    t.message("10 9 low")
    assert t.one("SELECT kg FROM lifts")[0] == 10
    t.action("timer", 1, 2, 60)
    assert t.get("timer") == NOW.timestamp() + 60
    t.message("Rice 50 1 3 5")
    t.action("editmeal", 1)
    t.message("100 1 3 5")
    t.db.commit()
    copy = connect(snapshot(t.db, tmp_path / "backups"))
    assert copy.execute("SELECT name,kcal FROM meals").fetchone()[:] == ("Rice", 100)
    assert copy.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


def test_session_snapshot(t):
    start(t)
    t.action("confirm", "Friday - Legs\nSquat 4x10")
    assert "Bench Press" in t.overview()[0]
    t.message("80 8 h")
    t.action("finish", 1)
    assert "Squat" in t.action("start", 2, "Friday")[0]
    assert "Bench Press" in t.action("history", 1)[1][0][0][0]


def test_validation(t):
    for bad in ("-10 2 2 2", "nan 3 5 5", "Weight 80 120", "1 2 3 4 5"):
        with pytest.raises(ValueError):
            process(t, 50, bad)
    assert t.totals(t.day, t.day)[0] == 0


def test_offline_startup(monkeypatch, tmp_path):
    import bot

    monkeypatch.setenv("TELEGRAM_OWNER_ID", "123")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:fake")
    monkeypatch.setenv("DB_PATH", str(tmp_path / "bot.sqlite"))

    def check(app, **kwargs):
        assert len(app.job_queue.jobs()) == 2

    monkeypatch.setattr(bot.Application, "run_polling", check)
    bot.main()


def test_legacy(tmp_path, t):
    from import_sheets import migrate

    for sheet, row in [
        ("NutritionLog", "12:00,400,300,20,70,4"),
        ("BodyMetrics", "20,64,80"),
        ("WorkoutSets", "Upper,Bench,1,50,8,400"),
    ]:
        (tmp_path / (sheet + ".csv")).write_text("headers\n2026-12-24," + row)
    migrate(t.db, tmp_path)
    assert "400 kcal" in t.report(t.today)[0]
    assert t.one("SELECT muscle FROM body")[0] is None
    assert t.one("SELECT rating FROM lifts")[0] is None
    with pytest.raises(ValueError):
        migrate(t.db, tmp_path)


def test_midnight_prompt(t):
    t.message(MENU[2])
    tomorrow = Tracker(t.db, NOW + timedelta(days=1))
    tomorrow.message("Rice 100 2 20 1")
    assert tomorrow.totals(t.day, t.day)[0] == 0
    assert tomorrow.totals(tomorrow.day, tomorrow.day)[0] == 100


def test_cardio_day(t):
    source = "Friday - Run\nCardio"
    t.action("plan")
    t.message(source)
    t.action("confirm", source)
    _, rows = t.action("start", 1, "Friday")
    km, treadmill = rows[0]
    assert "distance" in t.action(*km[1])[0]
    assert "5.25 km" in t.message("5.25")[0]
    assert "incline" in t.action(*treadmill[1])[0]
    t.message("30 6 3.5")
    assert "3.5%" in t.action("cardio", 1)[1][1][0][0]
    for summary in (t.action("finish", 1)[0], t.report(t.today)[0]):
        assert "2 entries · 8.25 km · Treadmill 30 min" in summary
        assert "0 sets · 0 kg" in summary
    assert "8.25 km" in t.action("history", 1)[0]
    t.action("delete", "cardio", 2)
    assert "1 entry · 5.25 km" in t.report(t.today)[0]
    assert "Cardio" not in t.report(t.today - timedelta(days=1))[0]


def test_extra_cardio(t):
    start(t)
    t.message("80 8 h")
    assert any(label == "Add cardio" for row in t.workout()[1] for label, _ in row)
    for kind, invalid in (
        ("KM", "0"),
        ("KM", "3 4"),
        ("Treadmill", "30 6"),
        ("Treadmill", "30 0 1"),
    ):
        t.action("cardio", 1, kind)
        with pytest.raises(ValueError):
            t.message(invalid)
    t.action("cardio", 1, "Treadmill")
    t.message("15 8 0")
    summary = t.action("finish", 1)[0]
    assert "1 sets · 640 kg" in summary
    assert "1 entry · 2.00 km" in summary
