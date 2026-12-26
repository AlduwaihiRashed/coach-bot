# Proxmox deployment plan

Status — proposed rollout, no host changes made. This phase can run independently of AI.

## 1. Inventory and placement

When server details are available, confirm CPU architecture, available RAM, storage pool, backup destination, network bridge and admin access method. Check for an existing maintained Docker VM. Otherwise create a small Debian VM on Proxmox with an initial 2 vCPU, 2 GB RAM and 16 GB disk. Enable guest autostart, time synchronization and the guest agent. Adjust resources after measuring. Keep inference capacity separate.

Use a private LAN address. Allow administration from the management network. The bot needs outbound DNS and HTTPS for Telegram and product lookup. Publish no application ports. Keep the database on VM-local storage.

## 2. Stage

1. Install Docker Engine and the Compose plugin in the VM. Check out the reviewed revision under /opt/coach-bot and record the commit.
2. Copy .env.example to .env, restrict permissions to the operator and set token, owner ID and timezone. Keep the project directory and Compose project name stable so the named volume remains the same.
3. Run the following from that directory.

```sh
docker compose config --quiet
docker compose build --pull
docker compose run --rm coach python -c 'import bot, tracker; tracker.connect("data/coach.sqlite").close()'
```

4. For legacy CSV exports, mount a private directory read-only with files readable by UID 10001 and run the importer before first use.

```sh
docker compose run --rm -v /srv/coach-import:/import:ro coach python import_sheets.py /import
```

If transferring an existing SQLite tracker instead, use a verified snapshot and the restore procedure below. Never run both import paths on the same database.

## 3. Cutover and acceptance

Stop the old poller. Run `docker compose up -d`, then inspect `docker compose ps` and `docker compose logs --tail=50 coach`. Verify owner-only access, real product lookup, local date, set/meal/body entry, edits, timer delivery and report totals. Restart mid-session and verify resume. Reboot the VM and check automatic recovery. Remove test entries or use a disposable staging volume and a separate test token. Preserve the old sheets until historical totals are reconciled.

## 4. Backup, upgrades and rollback

Set up a daily Proxmox VM backup to separate storage. Copy verified application snapshots off-host with encryption. Alert on missing daily snapshots, low disk space and repeated restarts. Test restoring to an isolated VM with polling disabled before relying on backups.

Before each update, record the current commit, run `docker compose exec coach python backup.py` and copy the printed snapshot path out with `docker compose cp coach:/app/data/backups/FILENAME ./safe-copy.sqlite`. Move it to private storage. Review any schema changes, build the new revision, run tests, then use `docker compose up -d --build`. Repeat smoke checks.

For rollback stop the service, preserve the current database, restore the previous revision and rebuild. For an incompatible schema, restore its matching snapshot while stopped. Substitute an absolute host snapshot path readable by UID 10001.

```sh
docker compose stop coach
docker compose run --rm -v /absolute/snapshot.sqlite:/restore.sqlite:ro coach python -c 'import sqlite3; src=sqlite3.connect("file:/restore.sqlite?mode=ro",uri=True); assert src.execute("pragma integrity_check").fetchone()==("ok",); src.backup(sqlite3.connect("data/coach.sqlite"))'
docker compose up -d
```

Reconcile any logs entered after the restored snapshot. Never remove the data volume during an update.
