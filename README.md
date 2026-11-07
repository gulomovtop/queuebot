# Telegram Queue-Number Bot (one doctor)

A visitor scans a QR code, opens the bot, takes a queue number for a patient, and follows the physical queue
themselves. The bot does **not** track what happens in the doctor's room: no called/waiting/completed state,
no doctor queue controls, no notifications about the queue. Python · aiogram 3 · SQLAlchemy 2 (async) ·
Alembic · PostgreSQL · Redis (FSM drafts). All user text is Uzbek (Latin) in `app/bot/messages_uz.py`.

## What it does
- Visitor menu: 📋 Navbat olish · 🎫 Mening navbatim · 💬 Shifokorga savol · 📞 Bog‘lanish
- Flow: Navbat olish → "ishonchingiz komilmi?" (Ha / Ortga) → patient name → review
  (Tasdiqlash / Tahrirlash / Bekor qilish) → ticket:

      🎟️ Sizning navbat raqamingiz:

      🎟️ Navbat №001
      📅 06.10.26

      👤 Bemor: Vali Valiyev

  The number is the real daily sequence (001, 002, …) and restarts every day at 00:00 **Asia/Tashkent**.
- Max 3 tickets per Telegram account per Tashkent calendar day (by Telegram user ID, whichever patient they are for).
- 💬 Shifokorga savol: the first screen has only two buttons, ❓ Ko‘p beriladigan savollar (opens the four FAQ
  questions with a ⬅️ Ortga button; answers are static, from config) and 👨‍⚕️ Shifokorga yozish (opens the doctor's own
  Telegram chat, `https://t.me/<DOCTOR_TELEGRAM_USERNAME>`). The bot stores and relays nothing.
- `/admin` (configured `ADMIN_TELEGRAM_ID` only): 📊 Statistika (today / lifetime), 📋 Bugungi navbat (today's
  patient names in queue order) and 📢 Broadcast (preview + confirm, outbox with retry/backoff; blocked users just fail).

## Time
The server clock is never used for the queue day. "Today", the daily number sequence, the 3-ticket limit,
Bugungi navbat and today's statistics all use `Asia/Tashkent`. Old tickets are never deleted; only the current
day's tickets are shown or counted as "today".

## Layout
- `app/bot/` handlers, keyboards, callbacks, FSM states, Uzbek messages (validate + render only)
- `app/services/` `ticket_service` (number allocation, limit, idempotency, stats), `broadcast_service`
- `app/workers/outbox_worker.py` sends committed broadcast messages
- `app/database/` models + Alembic migrations (`0002` removes the old physical-queue state, `0003` removes patient age)
- `tests/` run against a throwaway real PostgreSQL (`pgserver`); schema is built by the real migrations

## Tests
    uv venv .venv && uv pip install --python .venv/bin/python -r requirements-dev.txt
    .venv/bin/python -m pytest

## Deploy on Railway
1. Add the **PostgreSQL** and **Redis** plugins and this repo as a service (`Dockerfile` + `railway.json`).
2. Variables (see `.env.example`): `BOT_TOKEN`, `ADMIN_TELEGRAM_ID`, `DATABASE_URL=${{Postgres.DATABASE_URL}}`,
   `REDIS_URL=${{Redis.REDIS_URL}}`, `DOCTOR_TELEGRAM_USERNAME`, `DOCTOR_CONTACT` and the `FAQ_*` answers.
3. Migrations run as the pre-deploy command (`alembic upgrade head`).
4. Keep **one replica** (long polling). `RAILWAY_DEPLOYMENT_OVERLAP_SECONDS=0` avoids two pollers during a redeploy;
   aiogram also retries on Telegram's getUpdates conflict.

## Data
Patient name belongs to the ticket, never to the Telegram user. Only a ticket's creator can open it. Decide a
retention period for old tickets and set up PostgreSQL backups (Railway backup availability depends on your plan).
