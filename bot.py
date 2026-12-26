import asyncio
import io
import json
import logging
import os
import re
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import zxingcpp
from PIL import Image
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardMarkup
from telegram.error import TelegramError
from telegram.ext import Application, CallbackQueryHandler, MessageHandler, filters

from backup import snapshot
from tracker import MENU, Tracker, connect, numbers


def decode(data):
    with Image.open(io.BytesIO(data)) as im:
        if im.width * im.height > 20000000:
            raise ValueError("Send a smaller photo.")
        for code in zxingcpp.read_barcodes(im.convert("RGB")):
            m = re.fullmatch(
                r"(?:https?://[^/]+/01/)?([0-9]{8}|[0-9]{12,14})(?:[/?].*)?",
                code.text.strip(),
            )
            if m:
                return m[1]
    raise ValueError("Send a clear product barcode, numeric QR or GS1 /01/ QR.")


async def lookup(code):
    try:
        async with httpx.AsyncClient(
            timeout=6, headers={"User-Agent": "PersonalCoachBot/2.0"}
        ) as client:
            response = await client.get(
                f"https://world.openfoodfacts.org/api/v2/product/{code}.json",
                params={"fields": "product_name,nutriments"},
            )
            response.raise_for_status()
            p = response.json()["product"]
            name = p.get("product_name") or code
            v = numbers(
                " ".join(
                    str(p["nutriments"][x + "_100g"])
                    for x in ("energy-kcal", "proteins", "carbohydrates", "fat")
                )
            )
            return name, v
    except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
        return None


def process(t, uid, text=None, callback=None, scan=None):
    with t.db:
        if not t.sql("INSERT OR IGNORE INTO updates VALUES(?,?)", (uid, t.at)).rowcount:
            return
        if callback:
            r = t.one("SELECT * FROM buttons WHERE id=? AND day=?", callback, t.day)
            if not r:
                return "Button expired. Open the menu again.", []
            answer = t.action(*json.loads(r["action"]))
            t.sql("DELETE FROM buttons WHERE batch=?", (r["batch"],))
        elif scan:
            code, product = scan
            answer = t.product(code, *product) if product else t.action("manual", code)
        else:
            answer = t.message(text)
        msg, rows = answer
        keys = []
        for row in rows:
            buttons = []
            for label, action in row:
                id = t.sql(
                    "INSERT INTO buttons VALUES(NULL,?,?,?)",
                    (uid, json.dumps(action), t.day),
                ).lastrowid
                buttons.append(InlineKeyboardButton(label, callback_data=str(id)))
            keys.append(buttons)
        t.sql("DELETE FROM buttons WHERE day<?", (t.day,))
        t.sql(
            "DELETE FROM updates WHERE at<?", ((t.now - timedelta(days=7)).isoformat(),)
        )
        return msg, keys


def allowed(update, owner):
    return bool(
        update.effective_user
        and update.effective_user.id == owner
        and update.effective_chat
        and update.effective_chat.type == "private"
        and update.effective_chat.id == owner
    )


def main():
    owner = int(os.environ["TELEGRAM_OWNER_ID"])
    zone = ZoneInfo(os.getenv("TIMEZONE", "Asia/Dubai"))
    db = connect(os.getenv("DB_PATH", "data/coach.sqlite"))
    keyboard = ReplyKeyboardMarkup(
        [MENU[i : i + 2] for i in range(0, len(MENU), 2)],
        resize_keyboard=True,
        is_persistent=True,
    )

    async def handle(update, context):
        if not allowed(update, owner):
            return
        q = update.callback_query
        m = update.effective_message
        if q:
            try:
                await q.answer()
            except TelegramError:
                pass
        if not m:
            return
        t = Tracker(db, datetime.now(zone))
        scan = None
        try:
            if not q and m.photo:
                file = await m.photo[-1].get_file()
                code = await asyncio.to_thread(
                    decode, await file.download_as_bytearray()
                )
                product = (
                    t.saved("#" + code)
                    if t.one("SELECT 1 FROM saved WHERE name=?", "#" + code)
                    else await lookup(code)
                )
                scan = (code, product)
            answer = process(t, update.update_id, m.text, q.data if q else None, scan)
        except (ValueError, OSError, Image.DecompressionBombError) as e:
            await m.reply_text(
                str(e)[:800] + "\n/cancel to return.", reply_markup=keyboard
            )
            return
        if not answer:
            return
        msg, keys = answer
        markup = InlineKeyboardMarkup(keys) if keys else None
        if q and keys:
            try:
                await q.edit_message_text(msg, reply_markup=markup)
                return
            except TelegramError:
                pass
        if m.text == "/start":
            await m.reply_text(
                "Coach ready. Open Settings to add your plan and targets.",
                reply_markup=keyboard,
            )
        await m.reply_text(msg, reply_markup=markup or keyboard)

    app = Application.builder().token(os.environ["TELEGRAM_BOT_TOKEN"]).build()

    async def tick(context):
        t = Tracker(db, datetime.now(zone))
        until = t.get("timer")
        if until and until <= t.now.timestamp():
            with db:
                t.put("timer", None)
            if t.now.timestamp() - until < 90:
                await context.bot.send_message(owner, "⏱ Rest complete.")

    async def backup(context):
        folder = Path(os.getenv("DB_PATH", "data/coach.sqlite")).parent / "backups"
        snapshot(db, folder)
        for old in sorted(folder.glob("coach-????????-??????.sqlite"))[:-14]:
            old.unlink()

    app.job_queue.run_repeating(tick, interval=2)
    app.job_queue.run_daily(
        backup,
        datetime.now(zone).replace(hour=3, minute=0, second=0, microsecond=0).timetz(),
    )
    app.add_handler(CallbackQueryHandler(handle))
    app.add_handler(
        MessageHandler(
            (filters.TEXT | filters.PHOTO) & ~filters.UpdateType.EDITED_MESSAGE, handle
        )
    )
    app.run_polling(allowed_updates=["message", "callback_query"])


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING)
    main()
