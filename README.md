# SK ADS REVENUE PRO MAX — Telegram Mini App

Production-oriented Telegram Ads Revenue Sharing & Reward Platform.
**Status: code complete, NOT live.** It becomes operational only after the
owner completes the activation checklist below with his own accounts/keys.
No ad revenue, payment, balance, or ad completion is ever fabricated:
coins credit **only** on a verified Monetag server postback (`valued`,
once per `ymid`); payouts are manual until RazorpayX KYC/activation.

## Architecture
```
Telegram user ── Mini App (frontend/, static HTTPS)
                     │ initData (validated server-side) + JWT
                     ▼
               FastAPI backend (backend/) ── Supabase PostgreSQL (database/schema.sql)
                     ▲                                ▲
   Monetag postback ─┘ (secret + replay protection)   └─ immutable ledger
   RazorpayX webhook ─┘ (HMAC signature)
Admin ── admin/ panel (separate username/password login, admin JWT)
Bot ── bot/bot.py (/start → WebApp button, referral passthrough)
```

## Folder structure
- `frontend/` index.html, styles.css, app.js, config.js (set API base URL)
- `admin/` index.html, admin.js (separate admin login)
- `backend/` FastAPI app (`app/main.py` endpoints, `security.py` initData/JWT/
  password, `services.py` wallet ledger, `payments.py` RazorpayX, `db.py`,
  `config.py`), requirements.txt, .env.example, Dockerfile, render.yaml,
  scripts/create_admin.py
- `database/schema.sql` — all 13 tables, RLS locked (no anon policies),
  immutable transactions trigger, unique ymid/referral/check-in/webhook keys
- `bot/bot.py` — long-polling bot
- `tests/test_security.py` — initData, password, UPI, postback-secret units
- `SETUP_HINDI.md` — full Android-phone step-by-step (Hindi/Hinglish)

## Key rules implemented
- Telegram initData HMAC validation + freshness; JWT session.
- Ad session → unique `ymid` → Monetag `show_ZONE({type:'end',ymid,requestVar})`
  → frontend polls server; credit only via postback `reward_event_type=valued`,
  once per ymid; `non_valued` never credits; duplicate postbacks return 200.
- Integer coins, DB transactions, row locks, immutable ledger.
- Referral pays once, only after referred user's first valued ad; no self-referral.
- Daily check-in once/day (Asia/Kolkata), daily ad limit + cooldown.
- Withdrawal: atomic available→pending hold; manual approve/reject/mark-paid
  with UTR; auto mode only when RazorpayX fully configured (else honest
  manual fallback); failed payout webhook refunds coins.
- Admin: stats, users block/unblock, settings, providers, withdrawals,
  audit logs, CSV export. Rate limiting, CORS allowlist, pydantic validation.
- Reward defaults in schema (10 coins/ad etc.) are **admin-configurable
  placeholders to review**, not earnings promises.

## Activation checklist (owner only — secrets never in chat)
1. BotFather: create bot, set Mini App URL (frontend HTTPS URL).
2. Supabase: create project, run `database/schema.sql`, copy pooler DATABASE_URL.
3. Deploy backend (Render free / Docker), set env vars from `.env.example`.
4. Host `frontend/` + `admin/` on HTTPS static hosting; set `frontend/config.js`
   API base + backend `CORS_ORIGINS`.
5. Create admin: `python backend/scripts/create_admin.py <username>`.
6. Monetag: create TMA rewarded zone, set `MONETAG_ZONE_ID`/`MONETAG_SDK_URL`,
   paste postback URL (see SETUP_HINDI.md), enable provider in Admin panel.
7. RazorpayX (optional, later): KYC + payout activation, then keys + webhook,
   switch payment mode to auto in Admin.
8. Test: real ad → postback → credit; duplicate postback; manual withdrawal.

Full Hindi steps: **SETUP_HINDI.md**.
