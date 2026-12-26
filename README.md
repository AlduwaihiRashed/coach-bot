# Coach Bot

Single-owner Telegram tracker. Python 3.14, SQLite, long polling. No model or Google account required. See the [AI implementation plan](docs/ai.md).

## Run locally

Create a Telegram bot with BotFather. Copy .env.example to .env and fill in the bot token and your numeric Telegram user ID. Keep the file private. Stop any other process polling that token. Run from the repository root.

```sh
python3.14 -m venv .venv
.venv/bin/pip install -r requirements.txt
set -a
. ./.env
set +a
.venv/bin/python bot.py
```

Alternatively run `docker compose up -d --build` with the same .env. Compose uses its own volume. Local and container databases are separate. Keep DB_PATH at the default in Compose.

## In Telegram

Send /start in private chat. Use /cancel to exit a prompt without closing your workout. /overview refreshes your dashboard. Buttons expire at local midnight or when another action on the same message succeeds.

1. Settings → Daily targets accepts kcal, protein, carbs and fat in grams, e.g. `2400 180 255 73`. Optional rest targets override these on unscheduled days without a session. Send `clear` under Rest targets to remove the override.
2. Settings → Replace plan accepts full weekday names in English. Paste the complete schedule and confirm. Replacing starts a new version today. Omitted days are rest days. Keep exercise names consistent for history. Example follows.

```text
Friday - Push
Bench Press 4x6-8
DB Press 3x10

Saturday - Pull
Row 3x8-12
```

3. Workout → select any day. Send `80 8 h` for kg, reps and satisfaction. Paste multiple lines or tap High, Mid or Low to reuse suggested numbers. High means satisfied at approximately zero reps in reserve. Low can mean fatigue or capacity left. Add the reason if useful. Use 0 for unweighted sets. Volume counts entered kg × reps only. Tap Workout to switch exercises, add one or finish. A session stays on its start date across midnight. Add `Cardio` on its own line under any training day, including a cardio-only day, or tap Add cardio during a workout. KM takes distance only. Treadmill takes minutes, km/h and incline percent in one message, e.g. `30 6 3`. Finish and weekly reports include total distance (including treadmill speed × hours) and treadmill minutes.
4. Send `Chicken rice 650 45 70 21` or just the four numbers. Arabic meal names also work. Food includes favorites, past dates, corrections and a completeness flag. A past date applies to the next manual meal. Photos always add to today after portion confirmation. Numeric product codes and GS1 /01/ links are supported. Check the per-100 g/ml basis against the label. Uncached codes go to [Open Food Facts](https://world.openfoodfacts.org/) (ODbL). Photos are decoded locally after Telegram delivery. Missing products can be entered manually and cached.
5. Body → send `82.4 18.2 38.1 fasted pre` for kg, fat percentage, optional skeletal muscle kg and conditions. Or send `weight 82.4 18.2` directly. Use buttons for food and training state. Delete and re-enter incorrect measurements.
6. Reports shows seven days including today, session details, measurements and simple weight/fat trends. Earlier week moves back seven days. These are on-demand numerical summaries. Scheduled coaching and free-text meal estimation are planned separately.

## Data

SQLite contains personal information in plaintext. Restrict file and backup access. The bot takes daily 03:00 local snapshots while running and retains the newest 14 in data/backups. Run `python backup.py` in the configured environment for a manual snapshot. Copy snapshots off the machine. Stop polling before restoring a verified snapshot to DB_PATH.

For a one-time migration, export NutritionLog.csv, BodyMetrics.csv and WorkoutSets.csv with headers in the original column order into a private folder outside the repo. Use ISO dates and HH:MM times. With the bot stopped and an empty local database, run `.venv/bin/python import_sheets.py /path/to/folder`. Check totals before switching. Same-day workouts with the same routine are grouped. Legacy timestamps and satisfaction that were never recorded stay unknown. The legacy table preserves raw rows including water and lean mass. Neither is counted as skeletal muscle. Re-enter the plan and targets manually.

## Tests

Install requirements-dev.txt and run `.venv/bin/python -m pytest -q`. Tests use temporary databases and generated images, with no Telegram credentials or external requests.
