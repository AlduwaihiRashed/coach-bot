"""
Fitness Tracker Telegram Bot
Stack: python-telegram-bot v20+ | gspread | Google Sheets
"""

import os
import logging
from datetime import date, datetime
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, MessageHandler,
    CallbackQueryHandler, ConversationHandler, filters, ContextTypes
)
import gspread
from google.oauth2.service_account import Credentials

# ─── Logging ────────────────────────────────────────────────────────────────
logging.basicConfig(format="%(asctime)s - %(name)s - %(levelname)s - %(message)s", level=logging.INFO)
logger = logging.getLogger(__name__)

# ─── Config ──────────────────────────────────────────────────────────────────
BOT_TOKEN     = os.environ["BOT_TOKEN"]           # set in environment
SHEET_NAME    = os.environ.get("SHEET_NAME", "FitnessTracker")
GOOGLE_CREDS_JSON = os.environ.get("GOOGLE_CREDS_JSON")
CREDS_FILE    = os.environ.get("GOOGLE_CREDS", "credentials.json")

# ─── Google Sheets Setup ─────────────────────────────────────────────────────
SCOPES = ["https://spreadsheets.google.com/feeds", "https://www.googleapis.com/auth/drive"]

def get_sheets():
    if GOOGLE_CREDS_JSON:
        import json
        info  = json.loads(GOOGLE_CREDS_JSON)
        creds = Credentials.from_service_account_info(info, scopes=SCOPES)
    else:
        creds = Credentials.from_service_account_file(CREDS_FILE, scopes=SCOPES)
    gc = gspread.authorize(creds)
    sh = gc.open(SHEET_NAME)
    return {
        "metrics":   sh.worksheet("BodyMetrics"),
        "nutrition": sh.worksheet("NutritionLog"),
        "sets":      sh.worksheet("WorkoutSets"),
        "exercises": sh.worksheet("ExerciseLibrary"),
        "summary":   sh.worksheet("DailySummary"),
    }

# ─── Conversation States ──────────────────────────────────────────────────────
(
    MAIN_MENU,
    # Body Metrics
    M_BODYFAT, M_MASSWT, M_TOTALWT,
    # Nutrition
    N_INPUT,
    # Workout
    W_ROUTINE, W_EXERCISE, W_SETS, W_NEXT,
) = range(9)

# ─── Exercise Library (fallback if sheet isn't seeded yet) ───────────────────
DEFAULT_ROUTINES = {
    "Push": ["Bench Press", "Incline DB Press", "Overhead Press", "Tricep Pushdown", "Lateral Raise"],
    "Pull": ["Deadlift", "Barbell Row", "Pull-ups", "Lat Pulldown", "Face Pull", "Bicep Curl"],
    "Legs": ["Squat", "Romanian Deadlift", "Leg Press", "Leg Curl", "Calf Raise"],
}

def get_routines(sheets) -> dict:
    """Load routines from ExerciseLibrary sheet, fall back to defaults."""
    try:
        rows = sheets["exercises"].get_all_records()
        result = {}
        for row in rows:
            if str(row.get("Active", "TRUE")).upper() != "FALSE":
                r = row["Routine"]
                e = row["Exercise"]
                result.setdefault(r, []).append(e)
        return result if result else DEFAULT_ROUTINES
    except Exception:
        return DEFAULT_ROUTINES

# ─── Helpers ─────────────────────────────────────────────────────────────────
def today() -> str:
    return str(date.today())

def now_time() -> str:
    return datetime.now().strftime("%H:%M")

def main_keyboard():
    return ReplyKeyboardMarkup(
        [["📏 Body Metrics", "🍎 Log Meal"],
         ["🏋️ Log Workout",  "📊 Summary"]],
        resize_keyboard=True
    )

def parse_floats(text: str) -> list[float] | None:
    try:
        return [float(x) for x in text.split()]
    except ValueError:
        return None

# ═══════════════════════════════════════════════════════════════════════════════
# START
# ═══════════════════════════════════════════════════════════════════════════════
async def start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    ctx.user_data.clear()
    await update.message.reply_text(
        "👋 *Fitness Tracker Bot*\nChoose what to log:",
        parse_mode="Markdown",
        reply_markup=main_keyboard()
    )
    return MAIN_MENU

# ═══════════════════════════════════════════════════════════════════════════════
# BODY METRICS  📏
# ═══════════════════════════════════════════════════════════════════════════════
async def metrics_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("Enter your *Body Fat %* (e.g. `15.5`):", parse_mode="Markdown")
    return M_BODYFAT

async def metrics_bodyfat(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    v = parse_floats(update.message.text)
    if not v or len(v) != 1:
        await update.message.reply_text("❌ One number only, e.g. `15.5`", parse_mode="Markdown")
        return M_BODYFAT
    ctx.user_data["bf"] = v[0]
    await update.message.reply_text("Enter *Muscle / Lean Mass* (kg):", parse_mode="Markdown")
    return M_MASSWT

async def metrics_masswt(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    v = parse_floats(update.message.text)
    if not v or len(v) != 1:
        await update.message.reply_text("❌ One number only, e.g. `72.0`", parse_mode="Markdown")
        return M_MASSWT
    ctx.user_data["mass"] = v[0]
    await update.message.reply_text("Enter *Total Body Weight* (kg):", parse_mode="Markdown")
    return M_TOTALWT

async def metrics_totalwt(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    v = parse_floats(update.message.text)
    if not v or len(v) != 1:
        await update.message.reply_text("❌ One number only, e.g. `90.0`", parse_mode="Markdown")
        return M_TOTALWT
    bf   = ctx.user_data["bf"]
    mass = ctx.user_data["mass"]
    total = v[0]
    try:
        sheets = get_sheets()
        sheets["metrics"].append_row([today(), bf, mass, total])
    except Exception as e:
        logger.error(e)
        await update.message.reply_text("⚠️ Saved locally but sheet write failed.")
    await update.message.reply_text(
        f"✅ *Body Metrics Saved*\n"
        f"Body Fat: `{bf}%`\nLean Mass: `{mass} kg`\nTotal Weight: `{total} kg`",
        parse_mode="Markdown", reply_markup=main_keyboard()
    )
    ctx.user_data.clear()
    return MAIN_MENU

# ═══════════════════════════════════════════════════════════════════════════════
# NUTRITION  🍎  (multiple meals per day)
# ═══════════════════════════════════════════════════════════════════════════════
async def nutrition_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "Log a meal — send *5 numbers* in this order:\n"
        "`Calories  Water(ml)  Protein(g)  Carbs(g)  Fat(g)`\n\n"
        "Example: `650 500 40 70 20`",
        parse_mode="Markdown"
    )
    return N_INPUT

async def nutrition_input(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    v = parse_floats(update.message.text)
    if not v or len(v) != 5:
        await update.message.reply_text("❌ Need exactly 5 numbers. Example: `650 500 40 70 20`", parse_mode="Markdown")
        return N_INPUT
    cal, water, prot, carb, fat = v
    try:
        sheets = get_sheets()
        sheets["nutrition"].append_row([today(), now_time(), cal, water, prot, carb, fat])
    except Exception as e:
        logger.error(e)

    # Show running daily total
    try:
        sheets = get_sheets()
        rows = [r for r in sheets["nutrition"].get_all_records() if r["Date"] == today()]
        t_cal  = sum(r["Calories"] for r in rows)
        t_wat  = sum(r["WaterML"]  for r in rows)
        t_pro  = sum(r["Protein"]  for r in rows)
        t_carb = sum(r["Carbs"]    for r in rows)
        t_fat  = sum(r["Fat"]      for r in rows)
        daily = (f"\n\n📈 *Daily Running Total ({len(rows)} meals)*\n"
                 f"Calories: `{t_cal:.0f}` | Water: `{t_wat/1000:.1f} L`\n"
                 f"Protein: `{t_pro:.0f}g` | Carbs: `{t_carb:.0f}g` | Fat: `{t_fat:.0f}g`")
    except Exception:
        daily = ""

    await update.message.reply_text(
        f"✅ *Meal Logged*\n"
        f"Calories: `{cal:.0f}` | Water: `{water:.0f} ml`\n"
        f"Protein: `{prot:.0f}g` | Carbs: `{carb:.0f}g` | Fat: `{fat:.0f}g`"
        + daily,
        parse_mode="Markdown", reply_markup=main_keyboard()
    )
    ctx.user_data.clear()
    return MAIN_MENU

# ═══════════════════════════════════════════════════════════════════════════════
# WORKOUT  🏋️
# ═══════════════════════════════════════════════════════════════════════════════
async def workout_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    try:
        routines = get_routines(get_sheets())
    except Exception:
        routines = DEFAULT_ROUTINES
    ctx.user_data["routines"] = routines
    ctx.user_data["sets"]     = []       # list of (exercise, set_num, weight, reps)

    kb = [[InlineKeyboardButton(r, callback_data=f"routine|{r}")] for r in routines]
    await update.message.reply_text(
        "Choose your *routine*:", parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup(kb)
    )
    return W_ROUTINE

async def workout_routine(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    routine = q.data.split("|")[1]
    ctx.user_data["routine"] = routine
    ctx.user_data["current_ex"] = None
    ctx.user_data["set_num"]    = 0
    return await _show_exercise_menu(q.message, ctx, routine, edit=True)

async def _show_exercise_menu(message, ctx, routine, edit=False):
    routines = ctx.user_data["routines"]
    exercises = routines.get(routine, [])
    kb = [[InlineKeyboardButton(e, callback_data=f"ex|{e}")] for e in exercises]
    kb.append([InlineKeyboardButton("✅ Finish Workout", callback_data="ex|DONE")])
    text = f"*{routine} Day* — choose an exercise:"
    if edit:
        await message.edit_text(text, parse_mode="Markdown", reply_markup=InlineKeyboardMarkup(kb))
    else:
        await message.reply_text(text, parse_mode="Markdown", reply_markup=InlineKeyboardMarkup(kb))
    return W_EXERCISE

async def workout_exercise(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    exercise = q.data.split("|")[1]

    if exercise == "DONE":
        return await workout_finish(q.message, ctx)

    ctx.user_data["current_ex"] = exercise
    ctx.user_data["set_num"]    = 1
    await q.message.edit_text(
        f"*{exercise}* — Set 1\nSend `weight reps` (e.g. `80 8`)\nor type `done` to finish this exercise.",
        parse_mode="Markdown"
    )
    return W_SETS

async def workout_sets(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    text = update.message.text.strip().lower()
    exercise = ctx.user_data["current_ex"]
    routine  = ctx.user_data["routine"]

    if text == "done":
        # Go back to exercise menu
        await update.message.reply_text(f"✅ *{exercise}* logged.", parse_mode="Markdown")
        return await _show_exercise_menu(update.message, ctx, routine)

    v = parse_floats(text)
    if not v or len(v) != 2:
        await update.message.reply_text("❌ Send `weight reps`, e.g. `80 8`. Type `done` to finish exercise.", parse_mode="Markdown")
        return W_SETS

    weight, reps = v
    set_num = ctx.user_data["set_num"]
    volume  = weight * reps
    ctx.user_data["sets"].append((exercise, set_num, weight, int(reps), volume))

    # Write to sheet immediately (so data isn't lost if bot restarts)
    try:
        sheets = get_sheets()
        sheets["sets"].append_row([today(), routine, exercise, set_num, weight, int(reps), volume])
    except Exception as e:
        logger.error(e)

    ctx.user_data["set_num"] += 1
    next_set = ctx.user_data["set_num"]
    await update.message.reply_text(
        f"✅ Set {set_num}: `{weight}kg × {int(reps)} reps` = `{volume:.0f} vol`\n"
        f"Send Set {next_set} `weight reps`, or type `done`.",
        parse_mode="Markdown"
    )
    return W_SETS

async def workout_finish(message, ctx: ContextTypes.DEFAULT_TYPE):
    routine  = ctx.user_data["routine"]
    all_sets = ctx.user_data["sets"]

    if not all_sets:
        await message.reply_text("No sets logged. Come back when you're ready 💪", reply_markup=main_keyboard())
        ctx.user_data.clear()
        return MAIN_MENU

    # ── Today's session summary ──────────────────────────────────────────────
    ex_totals = {}
    for ex, snum, w, r, vol in all_sets:
        d = ex_totals.setdefault(ex, {"sets": 0, "volume": 0, "best_w": 0, "best_r": 0})
        d["sets"]   += 1
        d["volume"] += vol
        if w > d["best_w"]:
            d["best_w"] = w
            d["best_r"] = r

    total_vol  = sum(v["volume"] for v in ex_totals.values())
    total_sets = sum(v["sets"]   for v in ex_totals.values())

    lines = [f"🏋️ *{routine} Day — Session Summary*\n"]
    lines.append(f"Exercises: {len(ex_totals)}  |  Sets: {total_sets}  |  Volume: `{total_vol:.0f} kg`\n")

    # ── Compare with previous same routine ──────────────────────────────────
    try:
        sheets   = get_sheets()
        all_rows = sheets["sets"].get_all_records()
        prev_rows = [r for r in all_rows if r["Routine"] == routine and r["Date"] < today()]

        if prev_rows:
            prev_date = max(r["Date"] for r in prev_rows)
            prev_rows = [r for r in prev_rows if r["Date"] == prev_date]
            prev_totals = {}
            for r in prev_rows:
                d = prev_totals.setdefault(r["Exercise"], {"volume": 0, "best_w": 0, "best_r": 0})
                d["volume"] += r["Volume"]
                if r["Weight"] > d["best_w"]:
                    d["best_w"] = r["Weight"]
                    d["best_r"] = r["Reps"]

            lines.append(f"*vs {prev_date}*")
            for ex, cur in ex_totals.items():
                if ex in prev_totals:
                    prev = prev_totals[ex]
                    diff = cur["volume"] - prev["volume"]
                    sign = "+" if diff >= 0 else ""
                    lines.append(f"• {ex}: `{cur['best_w']}×{cur['best_r']}` | vol {sign}{diff:.0f}")
                else:
                    lines.append(f"• {ex}: *new exercise* ✨")
            prev_vol  = sum(v["volume"] for v in prev_totals.values())
            vol_delta = total_vol - prev_vol
            sign = "+" if vol_delta >= 0 else ""
            lines.append(f"\nTotal volume: {sign}{vol_delta:.0f} kg vs last {routine}")
        else:
            lines.append("_First time logging this routine — baseline set!_")
    except Exception as e:
        logger.error(e)
        lines.append("_(Comparison unavailable)_")

    await message.reply_text("\n".join(lines), parse_mode="Markdown", reply_markup=main_keyboard())
    ctx.user_data.clear()
    return MAIN_MENU

# ═══════════════════════════════════════════════════════════════════════════════
# SUMMARY  📊
# ═══════════════════════════════════════════════════════════════════════════════
async def summary(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    t = today()
    lines = [f"📊 *Summary — {t}*\n"]

    try:
        sheets = get_sheets()

        # Body Metrics
        m_rows = [r for r in sheets["metrics"].get_all_records() if r["Date"] == t]
        if m_rows:
            m = m_rows[-1]
            lines.append(
                f"*📏 Body Metrics*\n"
                f"Total Weight: `{m['TotalWeight']} kg`\n"
                f"Lean Mass: `{m['LeanMass']} kg`\n"
                f"Body Fat: `{m['BodyFat']}%`\n"
            )
        else:
            lines.append("*📏 Body Metrics*\n_Not logged today_\n")

        # Nutrition
        n_rows = [r for r in sheets["nutrition"].get_all_records() if r["Date"] == t]
        if n_rows:
            lines.append(
                f"*🍎 Nutrition ({len(n_rows)} meals)*\n"
                f"Calories: `{sum(r['Calories'] for r in n_rows):.0f}`\n"
                f"Water: `{sum(r['WaterML'] for r in n_rows)/1000:.1f} L`\n"
                f"Protein: `{sum(r['Protein'] for r in n_rows):.0f}g`  "
                f"Carbs: `{sum(r['Carbs'] for r in n_rows):.0f}g`  "
                f"Fat: `{sum(r['Fat'] for r in n_rows):.0f}g`\n"
            )
        else:
            lines.append("*🍎 Nutrition*\n_Not logged today_\n")

        # Workout
        w_rows = [r for r in sheets["sets"].get_all_records() if r["Date"] == t]
        if w_rows:
            routine    = w_rows[0]["Routine"]
            total_vol  = sum(r["Volume"] for r in w_rows)
            exercises  = len(set(r["Exercise"] for r in w_rows))
            total_sets = len(w_rows)
            lines.append(
                f"*🏋️ Workout — {routine}*\n"
                f"Exercises: `{exercises}`  Sets: `{total_sets}`  Volume: `{total_vol:.0f} kg`\n"
            )
        else:
            lines.append("*🏋️ Workout*\n_Not logged today_\n")

    except Exception as e:
        logger.error(e)
        lines.append("⚠️ Could not fetch sheet data.")

    await update.message.reply_text("\n".join(lines), parse_mode="Markdown", reply_markup=main_keyboard())
    return MAIN_MENU

# ═══════════════════════════════════════════════════════════════════════════════
# CANCEL / FALLBACK
# ═══════════════════════════════════════════════════════════════════════════════
async def cancel(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    ctx.user_data.clear()
    await update.message.reply_text("❌ Cancelled.", reply_markup=main_keyboard())
    return MAIN_MENU

async def fallback(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("Use the menu buttons below 👇", reply_markup=main_keyboard())
    return MAIN_MENU

# ═══════════════════════════════════════════════════════════════════════════════
# MAIN
# ═══════════════════════════════════════════════════════════════════════════════
import asyncio

def main():
    asyncio.set_event_loop(asyncio.new_event_loop())
    app = Application.builder().token(BOT_TOKEN).build()

    conv = ConversationHandler(
        entry_points=[
            CommandHandler("start", start),
            MessageHandler(filters.Regex("^📏 Body Metrics$"), metrics_start),
            MessageHandler(filters.Regex("^🍎 Log Meal$"),     nutrition_start),
            MessageHandler(filters.Regex("^🏋️ Log Workout$"),  workout_start),
            MessageHandler(filters.Regex("^📊 Summary$"),      summary),
        ],
        states={
            MAIN_MENU: [
                MessageHandler(filters.Regex("^📏 Body Metrics$"), metrics_start),
                MessageHandler(filters.Regex("^🍎 Log Meal$"),     nutrition_start),
                MessageHandler(filters.Regex("^🏋️ Log Workout$"),  workout_start),
                MessageHandler(filters.Regex("^📊 Summary$"),      summary),
            ],
            M_BODYFAT:  [MessageHandler(filters.TEXT & ~filters.COMMAND, metrics_bodyfat)],
            M_MASSWT:   [MessageHandler(filters.TEXT & ~filters.COMMAND, metrics_masswt)],
            M_TOTALWT:  [MessageHandler(filters.TEXT & ~filters.COMMAND, metrics_totalwt)],
            N_INPUT:    [MessageHandler(filters.TEXT & ~filters.COMMAND, nutrition_input)],
            W_ROUTINE:  [CallbackQueryHandler(workout_routine, pattern=r"^routine\|")],
            W_EXERCISE: [CallbackQueryHandler(workout_exercise, pattern=r"^ex\|")],
            W_SETS:     [MessageHandler(filters.TEXT & ~filters.COMMAND, workout_sets)],
        },
        fallbacks=[
            CommandHandler("cancel", cancel),
            CommandHandler("start",  start),
            MessageHandler(filters.TEXT, fallback),
        ],
        per_message=False,
    )

    app.add_handler(conv)
    logger.info("Bot started. Polling...")
    app.run_polling(allowed_updates=Update.ALL_TYPES)

if __name__ == "__main__":
    main()
