import csv, io, json, logging, time
from collections import defaultdict, deque
from decimal import Decimal
from fastapi import FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field
from .config import settings
from .db import tx
from . import services
from .payments import NotConfigured, PayoutError, create_upi_payout, verify_webhook_signature
from .security import AuthError, hash_password, make_jwt, valid_upi, validate_init_data, verify_jwt, verify_password
import hmac as _hmac

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("skads")
app = FastAPI(title="SK ADS REVENUE PRO MAX API")
app.add_middleware(CORSMiddleware, allow_origins=settings.CORS_ORIGINS or [],
                   allow_methods=["GET", "POST", "PUT"], allow_headers=["Authorization", "Content-Type"])

# Simple in-memory rate limit: 60 req/min per key (IP or user).
_hits = defaultdict(deque)
def rate_limit(key: str, limit: int = 60):
    now = time.time(); q = _hits[key]
    while q and q[0] < now - 60: q.popleft()
    if len(q) >= limit: raise HTTPException(429, "Too many requests, slow down")
    q.append(now)

def current_user(authorization: str | None) -> dict:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "Login required")
    try:
        p = verify_jwt(authorization[7:])
    except AuthError as e:
        raise HTTPException(401, str(e))
    if p.get("role") != "user": raise HTTPException(403, "User token required")
    return p

def current_admin(authorization: str | None) -> dict:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "Admin login required")
    try:
        p = verify_jwt(authorization[7:])
    except AuthError as e:
        raise HTTPException(401, str(e))
    if p.get("role") != "admin": raise HTTPException(403, "Admin token required")
    return p


@app.on_event("startup")
def bootstrap_admin():
    # One-time admin creation: set ADMIN_USERNAME + ADMIN_PASSWORD in env,
    # restart, log in, then REMOVE ADMIN_PASSWORD from env.
    if settings.ADMIN_USERNAME and len(settings.ADMIN_PASSWORD) >= 10:
        try:
            with tx() as cur:
                cur.execute("insert into admin_users(username,password_hash) values (%s,%s) "
                            "on conflict (username) do update set password_hash=excluded.password_hash",
                            (settings.ADMIN_USERNAME, hash_password(settings.ADMIN_PASSWORD)))
            log.info("Admin bootstrap done for %s", settings.ADMIN_USERNAME)
        except Exception:
            log.exception("Admin bootstrap failed")


def tg_notify(chat_id, text):
    """Best-effort Telegram message via bot (admin alerts / user updates)."""
    if not chat_id or not settings.BOT_TOKEN:
        return
    try:
        import urllib.request
        req = urllib.request.Request(
            f"https://api.telegram.org/bot{settings.BOT_TOKEN}/sendMessage",
            data=json.dumps({"chat_id": chat_id, "text": text}).encode(),
            headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=8).read()
    except Exception:
        log.exception("tg_notify failed")

def _user_tg(user_id):
    try:
        with tx() as cur:
            cur.execute("select telegram_id from users where id=%s", (user_id,))
            r = cur.fetchone()
            return r["telegram_id"] if r else None
    except Exception:
        return None

@app.get("/health")
def health():  # must not need DB
    return {"ok": True, "service": "sk-ads-revenue-pro-max",
            "monetag_configured": settings.monetag_configured,
            "razorpayx_configured": settings.razorpayx_configured}

@app.get("/api/config")
def public_config():
    with tx() as cur:
        cfg = services.get_settings(cur)
        cur.execute("select enabled from ad_providers where id='monetag'")
        prov = cur.fetchone()
    ads_live = bool(prov and prov["enabled"] and settings.monetag_configured)
    return {"bot_username": settings.BOT_USERNAME,
            "ads_live": ads_live,
            "monetag_zone_id": settings.MONETAG_ZONE_ID if ads_live else None,
            "monetag_sdk_url": settings.MONETAG_SDK_URL if ads_live else None,
            "payment_mode": cfg["payment_mode"],
            "rewards": {k: (float(cfg[k]) if isinstance(cfg[k], Decimal) else cfg[k]) for k in
                        ("ad_reward_coins", "daily_ad_limit", "ad_cooldown_seconds",
                         "checkin_coins", "referral_reward_coins",
                         "min_withdraw_coins", "coins_per_inr")}}

class AuthIn(BaseModel):
    init_data: str
    start_param: str | None = None

@app.post("/api/auth/telegram")
def auth_telegram(body: AuthIn, request: Request):
    rate_limit("auth:" + (request.client.host if request.client else "?"), 30)
    try:
        data = validate_init_data(body.init_data)
    except AuthError as e:
        raise HTTPException(401, str(e))
    tg = data.get("user") or {}
    if not tg.get("id"): raise HTTPException(401, "No Telegram user in initData")
    start_param = body.start_param or data.get("start_param") or ""
    with tx() as cur:
        cur.execute("select * from users where telegram_id=%s", (tg["id"],))
        user = cur.fetchone(); is_new = user is None
        if is_new:
            for _ in range(5):
                code = services.new_referral_code()
                cur.execute("select 1 from users where referral_code=%s", (code,))
                if not cur.fetchone(): break
            cur.execute("""insert into users(telegram_id,username,first_name,last_name,
                language_code,referral_code) values (%s,%s,%s,%s,%s,%s) returning *""",
                (tg["id"], tg.get("username"), tg.get("first_name"), tg.get("last_name"),
                 tg.get("language_code"), code))
            user = cur.fetchone()
            cur.execute("insert into wallets(user_id) values (%s)", (user["id"],))
            # Referral attaches ONLY for a brand-new user, never self-referral.
            ref_code = start_param[4:] if start_param.startswith("ref_") else ""
            if ref_code and ref_code != code:
                cur.execute("select id from users where referral_code=%s", (ref_code,))
                ref = cur.fetchone()
                if ref and ref["id"] != user["id"]:
                    cur.execute("update users set referred_by=%s where id=%s",
                                (ref["id"], user["id"]))
                    cur.execute("""insert into referrals(referrer_id,referred_id)
                        values (%s,%s) on conflict (referred_id) do nothing""",
                        (ref["id"], user["id"]))
        else:
            cur.execute("""update users set username=%s,first_name=%s,last_name=%s,
                last_seen_at=now() where id=%s""",
                (tg.get("username"), tg.get("first_name"), tg.get("last_name"), user["id"]))
        if user["is_blocked"]: raise HTTPException(403, "Account blocked. Contact support.")
        dash = services.dashboard(cur, user["id"])
    token = make_jwt({"sub": str(user["id"]), "role": "user", "tg": tg["id"]})
    return {"token": token, "is_new": is_new, "dashboard": dash}

@app.get("/api/dashboard")
def get_dashboard(authorization: str | None = Header(None)):
    p = current_user(authorization)
    with tx() as cur:
        return services.dashboard(cur, p["sub"])

class AdSessionIn(BaseModel):
    purpose: str = "earn"

@app.post("/api/ads/session")
def ad_session(body: AdSessionIn | None = None, authorization: str | None = Header(None)):
    purpose = (body.purpose if body else "earn") or "earn"
    if purpose not in ("earn", "extra_spin", "extra_scratch"):
        raise HTTPException(422, "Unknown ad purpose")
    p = current_user(authorization); rate_limit("ads:" + p["sub"], 20)
    with tx() as cur:
        cfg = services.get_settings(cur)
        cur.execute("select enabled from ad_providers where id='monetag'")
        prov = cur.fetchone()
        if not (prov and prov["enabled"] and settings.monetag_configured):
            raise HTTPException(503, "Ads are not activated yet")
        cur.execute("""select count(*) c from ad_events where user_id=%s
            and coalesce(request_var,'earn_button')='earn_button'
            and (created_at at time zone 'Asia/Kolkata')::date =
                (now() at time zone 'Asia/Kolkata')::date""", (p["sub"],))
        if purpose == "earn" and int(cur.fetchone()["c"]) >= int(cfg["daily_ad_limit"]):
            raise HTTPException(429, "Daily ad limit reached, come back tomorrow")
        if purpose != "earn":
            cap = 3 if purpose == "extra_spin" else 1
            cur.execute("""select count(*) c from ad_events where user_id=%s
                and request_var=%s and status='credited'
                and (created_at at time zone 'Asia/Kolkata')::date =
                    (now() at time zone 'Asia/Kolkata')::date""", (p["sub"], purpose))
            if int(cur.fetchone()["c"]) >= cap:
                raise HTTPException(429, "Aaj ke extra mauke khatam. Kal phir aana!")
        cur.execute("""select created_at from ad_events where user_id=%s
            order by created_at desc limit 1""", (p["sub"],))
        last = cur.fetchone()
        if last:
            wait = int(cfg["ad_cooldown_seconds"]) - (time.time() - last["created_at"].timestamp())
            if wait > 0: raise HTTPException(429, f"Wait {int(wait)+1}s before next ad")
        ymid = services.new_ymid()
        rv = "earn_button" if purpose == "earn" else purpose
        cur.execute("""insert into ad_events(user_id,provider,ymid,zone_id,request_var)
            values (%s,'monetag',%s,%s,%s)""",
            (p["sub"], ymid, settings.MONETAG_ZONE_ID, rv))
    return {"ymid": ymid, "request_var": rv}

@app.get("/api/ads/status/{ymid}")
def ad_status(ymid: str, authorization: str | None = Header(None)):
    p = current_user(authorization)
    with tx() as cur:
        cur.execute("select status,reward_coins from ad_events where ymid=%s and user_id=%s",
                    (ymid, p["sub"]))
        row = cur.fetchone()
        if not row: raise HTTPException(404, "Ad session not found")
        return {"status": row["status"], "reward_coins": row["reward_coins"]}

@app.get("/api/postback/monetag")
def monetag_postback(secret: str = "", ymid: str = "", zone_id: str = "",
                     sub_zone_id: str = "", event_type: str = "",
                     reward_event_type: str = "", estimated_price: str = "",
                     telegram_id: str = "", request_var: str = ""):
    # Secret check first; invalid secret gets 403 and nothing is recorded as credit.
    if not settings.MONETAG_POSTBACK_SECRET or not _hmac.compare_digest(
            secret, settings.MONETAG_POSTBACK_SECRET):
        raise HTTPException(403, "Invalid secret")
    if settings.MONETAG_ZONE_ID and zone_id and zone_id != settings.MONETAG_ZONE_ID:
        raise HTTPException(403, "Unknown zone")
    raw = {"ymid": ymid, "zone_id": zone_id, "sub_zone_id": sub_zone_id,
           "event_type": event_type, "reward_event_type": reward_event_type,
           "estimated_price": estimated_price, "telegram_id": telegram_id,
           "request_var": request_var}
    try:
        price = Decimal(estimated_price) if estimated_price else None
    except Exception:
        price = None
    with tx() as cur:
        # Replay protection: same ymid+event_type recorded once.
        cur.execute("""insert into webhook_events(provider,event_key,raw)
            values ('monetag',%s,%s) on conflict (provider,event_key) do nothing
            returning id""", (f"{ymid}:{event_type}:{reward_event_type}", json.dumps(raw)))
        if not cur.fetchone():
            return {"ok": True, "duplicate": True}
        cur.execute("select * from ad_events where ymid=%s for update", (ymid,))
        ev = cur.fetchone()
        if not ev:
            log.warning("postback for unknown ymid %s", ymid)
            return {"ok": True, "unknown_ymid": True}
        if ev["status"] in ("credited", "non_valued"):
            return {"ok": True, "already_processed": True}
        if reward_event_type == "valued":
            cfg = services.get_settings(cur)
            coins = 0 if ev.get("request_var") in ("extra_spin", "extra_scratch") else int(cfg["ad_reward_coins"])
            cur.execute("""update ad_events set status='credited',reward_event_type=%s,
                event_type=%s,estimated_price=%s,sub_zone_id=%s,reward_coins=%s,
                credited_at=now() where id=%s""",
                (reward_event_type, event_type, price, sub_zone_id, coins, ev["id"]))
            if coins > 0:
                services.credit(cur, ev["user_id"], coins, "ad_reward",
                                reference=ymid, note="Verified rewarded ad")
            services.maybe_pay_referral(cur, ev["user_id"], cfg)
            services.audit(cur, "monetag_postback", "ad_credited",
                           {"ymid": ymid, "coins": coins, "estimated_price": str(price)})
        elif reward_event_type == "non_valued":
            cur.execute("""update ad_events set status='non_valued',reward_event_type=%s,
                event_type=%s,estimated_price=%s,sub_zone_id=%s where id=%s""",
                (reward_event_type, event_type, price, sub_zone_id, ev["id"]))
        else:
            # impression/click etc.: log only, never credit, keep pending.
            cur.execute("update ad_events set event_type=%s where id=%s", (event_type, ev["id"]))
    return {"ok": True}

@app.post("/api/checkin")
def checkin(authorization: str | None = Header(None)):
    p = current_user(authorization)
    with tx() as cur:
        cfg = services.get_settings(cur); coins = int(cfg["checkin_coins"])
        cur.execute("""insert into daily_checkins(user_id,checkin_date,coins)
            values (%s,(now() at time zone 'Asia/Kolkata')::date,%s)
            on conflict (user_id,checkin_date) do nothing returning user_id""",
            (p["sub"], coins))
        if not cur.fetchone():
            raise HTTPException(409, "Already checked in today")
        bal = services.credit(cur, p["sub"], coins, "checkin", note="Daily check-in")
    return {"coins": coins, "available_coins": bal}

@app.get("/api/transactions")
def transactions(authorization: str | None = Header(None), limit: int = Query(50, le=200)):
    p = current_user(authorization)
    with tx() as cur:
        cur.execute("""select type,amount_coins,balance_after,note,created_at
            from transactions where user_id=%s order by created_at desc limit %s""",
            (p["sub"], limit))
        return [{**r, "created_at": r["created_at"].isoformat()} for r in cur.fetchall()]

@app.get("/api/referrals")
def referrals(authorization: str | None = Header(None)):
    p = current_user(authorization)
    with tx() as cur:
        cur.execute("select referral_code from users where id=%s", (p["sub"],))
        code = cur.fetchone()["referral_code"]
        cur.execute("""select count(*) total,
            count(qualified_at) qualified, coalesce(sum(reward_coins),0) earned
            from referrals where referrer_id=%s""", (p["sub"],))
        s = cur.fetchone()
        cur.execute("""select u.first_name,u.username,r.qualified_at,r.reward_coins,r.created_at
            from referrals r join users u on u.id=r.referred_id
            where r.referrer_id=%s order by r.created_at desc limit 50""", (p["sub"],))
        rows = [{**r, "created_at": r["created_at"].isoformat(),
                 "qualified_at": r["qualified_at"].isoformat() if r["qualified_at"] else None}
                for r in cur.fetchall()]
    link = f"https://t.me/{settings.BOT_USERNAME}?start=ref_{code}" if settings.BOT_USERNAME else None
    return {"milestones": MILESTONES,
            "referral_code": code, "referral_link": link,
            "total_invited": int(s["total"]), "qualified": int(s["qualified"]),
            "earned_coins": int(s["earned"]), "history": rows}

class WithdrawIn(BaseModel):
    coins: int = Field(gt=0)
    upi_id: str

@app.get("/api/withdrawals")
def list_withdrawals(authorization: str | None = Header(None)):
    p = current_user(authorization)
    with tx() as cur:
        cur.execute("""select id,coins,amount_inr,upi_id,method,status,reject_reason,
            utr_reference,created_at from withdrawal_requests
            where user_id=%s order by created_at desc limit 50""", (p["sub"],))
        return [{**r, "id": str(r["id"]), "amount_inr": float(r["amount_inr"]),
                 "created_at": r["created_at"].isoformat()} for r in cur.fetchall()]

@app.post("/api/withdrawals")
def create_withdrawal(body: WithdrawIn, authorization: str | None = Header(None)):
    p = current_user(authorization); rate_limit("wd:" + p["sub"], 5)
    upi = body.upi_id.strip()
    if not valid_upi(upi): raise HTTPException(422, "❌ Fake/galat UPI ID! Apni asli UPI ID daalo, jaise apna-mobile-number@paytm ya naam@okhdfcbank. Request nahi bheji gayi.")
    with tx() as cur:
        cfg = services.get_settings(cur)
        if body.coins < int(cfg["min_withdraw_coins"]):
            raise HTTPException(422, f"Minimum withdrawal is {cfg['min_withdraw_coins']} coins")
        cur.execute("select * from wallets where user_id=%s for update", (p["sub"],))
        w = cur.fetchone()
        if w["available_coins"] < body.coins:
            raise HTTPException(422, "Insufficient available balance")
        amount_inr = (Decimal(body.coins) / Decimal(cfg["coins_per_inr"])).quantize(Decimal("0.01"))
        # Atomic hold: available -> pending, ledger entry, request row.
        new_bal = w["available_coins"] - body.coins
        cur.execute("""update wallets set available_coins=%s,pending_coins=pending_coins+%s,
            updated_at=now() where user_id=%s""", (new_bal, body.coins, p["sub"]))
        method = "razorpayx" if (cfg["payment_mode"] == "auto" and settings.razorpayx_configured) else "manual"
        cur.execute("""insert into withdrawal_requests(user_id,coins,amount_inr,upi_id,method)
            values (%s,%s,%s,%s,%s) returning id""",
            (p["sub"], body.coins, amount_inr, upi, method))
        wd_id = str(cur.fetchone()["id"])
        cur.execute("""insert into transactions(user_id,type,amount_coins,balance_after,reference,note)
            values (%s,'withdrawal_hold',%s,%s,%s,'Withdrawal requested')""",
            (p["sub"], -body.coins, new_bal, wd_id))
        services.audit(cur, p["sub"], "withdrawal_requested", {"id": wd_id, "coins": body.coins})
        cur.execute("select first_name from users where id=%s", (p["sub"],))
        name = cur.fetchone()["first_name"] or "SK Ads User"
    status, note = "pending", "Request received. Admin will process it manually."
    tg_notify(settings.ADMIN_TELEGRAM_ID,
              f"🔔💸 PAYMENT REQUEST AAYA HAI!\n\nUser: {name}\nAmount: ₹{amount_inr} ({body.coins} coins)\nUPI: {upi}\n\nJaldi Admin Panel kholke pay karo:\nhttps://sk-ads-admin.onrender.com")
    if method == "razorpayx":
        try:
            payout = create_upi_payout(name=name, upi_id=upi,
                                       amount_inr=float(amount_inr), reference_id=wd_id)
            with tx() as cur:
                cur.execute("""update withdrawal_requests set status='processing',
                    provider_payout_id=%s,updated_at=now() where id=%s""",
                    (payout.get("id"), wd_id))
                cur.execute("""insert into payment_records(withdrawal_id,provider,provider_ref,
                    status,amount_inr,raw) values (%s,'razorpayx',%s,%s,%s,%s)""",
                    (wd_id, payout.get("id"), payout.get("status", "processing"),
                     amount_inr, json.dumps(payout)))
            status, note = "processing", "Payout sent to provider; final status comes via webhook."
        except (NotConfigured, PayoutError) as e:
            with tx() as cur:
                cur.execute("""update withdrawal_requests set method='manual',updated_at=now()
                    where id=%s""", (wd_id,))
                services.audit(cur, "system", "auto_payout_fallback_manual",
                               {"id": wd_id, "error": str(e)})
            note = "Auto payout unavailable; request is pending for manual processing."
    return {"id": wd_id, "status": status, "amount_inr": float(amount_inr), "note": note}

@app.post("/api/webhooks/razorpayx")
async def razorpayx_webhook(request: Request,
                            x_razorpay_signature: str | None = Header(None)):
    raw = await request.body()
    if not verify_webhook_signature(raw, x_razorpay_signature or ""):
        raise HTTPException(403, "Invalid webhook signature")
    payload = json.loads(raw or b"{}")
    event = payload.get("event", "")
    entity = ((payload.get("payload") or {}).get("payout") or {}).get("entity") or {}
    payout_id, ref = entity.get("id"), entity.get("reference_id")
    with tx() as cur:
        cur.execute("""insert into webhook_events(provider,event_key,raw)
            values ('razorpayx',%s,%s) on conflict (provider,event_key) do nothing returning id""",
            (f"{event}:{payout_id}", json.dumps(payload)))
        if not cur.fetchone(): return {"ok": True, "duplicate": True}
        cur.execute("""select * from withdrawal_requests
            where provider_payout_id=%s or id::text=%s for update""", (payout_id, ref or ""))
        wd = cur.fetchone()
        if not wd: return {"ok": True, "unknown_payout": True}
        if wd["status"] in ("paid", "rejected"): return {"ok": True, "already_final": True}
        if event == "payout.processed":
            cur.execute("""update withdrawal_requests set status='paid',utr_reference=%s,
                updated_at=now() where id=%s""", (entity.get("utr"), wd["id"]))
            cur.execute("""update wallets set pending_coins=pending_coins-%s,
                total_withdrawn_coins=total_withdrawn_coins+%s,updated_at=now()
                where user_id=%s""", (wd["coins"], wd["coins"], wd["user_id"]))
            cur.execute("select available_coins from wallets where user_id=%s", (wd["user_id"],))
            bal = cur.fetchone()["available_coins"]
            cur.execute("""insert into transactions(user_id,type,amount_coins,balance_after,reference,note)
                values (%s,'withdrawal_paid',0,%s,%s,'Payout processed')""",
                (wd["user_id"], bal, str(wd["id"])))
        elif event in ("payout.failed", "payout.reversed"):
            cur.execute("""update withdrawal_requests set status='failed',updated_at=now()
                where id=%s""", (wd["id"],))
            cur.execute("""update wallets set pending_coins=pending_coins-%s,updated_at=now()
                where user_id=%s""", (wd["coins"], wd["user_id"]))
            services.credit(cur, wd["user_id"], int(wd["coins"]), "withdrawal_refund",
                            reference=str(wd["id"]), note="Payout failed, coins refunded")
            # credit() also adds to total_earned; undo that part for a refund.
            cur.execute("""update wallets set total_earned_coins=total_earned_coins-%s
                where user_id=%s""", (wd["coins"], wd["user_id"]))
        cur.execute("""insert into payment_records(withdrawal_id,provider,provider_ref,status,raw)
            values (%s,'razorpayx',%s,%s,%s)""",
            (wd["id"], payout_id, event, json.dumps(entity)))
    return {"ok": True}

# ---------------- Admin ----------------
class AdminLogin(BaseModel):
    username: str; password: str

@app.post("/api/admin/login")
def admin_login(body: AdminLogin, request: Request):
    rate_limit("admin:" + (request.client.host if request.client else "?"), 10)
    with tx() as cur:
        cur.execute("select * from admin_users where username=%s", (body.username,))
        a = cur.fetchone()
    if not a or not verify_password(body.password, a["password_hash"]):
        raise HTTPException(401, "Invalid admin credentials")
    return {"token": make_jwt({"sub": str(a["id"]), "role": "admin", "name": a["username"]})}


# ---------- Spin Wheel + Referral Milestones ----------
SPIN_PRIZES = [(0, 25), (2, 25), (5, 22), (10, 15), (15, 7), (20, 4), (50, 2)]  # coins, weight
SPIN_DAILY_LIMIT = 3
MILESTONES = [
    {"invites": 30, "prize": "🎧 Premium Headphones"},
    {"invites": 60, "prize": "📱 Infinix Note 50X 5G"},
    {"invites": 120, "prize": "🍎 iPhone 17 Pro"},
]

def _extra_today(cur, user_id, purpose):
    cur.execute("""select count(*) as n from ad_events where user_id=%s
        and request_var=%s and status='credited'
        and (created_at at time zone 'Asia/Kolkata')::date = (now() at time zone 'Asia/Kolkata')::date""",
        (user_id, purpose))
    return int(cur.fetchone()["n"])

def _spins_today(cur, user_id):
    cur.execute("""select count(*) as n from transactions where user_id=%s and type='spin_wheel'
        and (created_at at time zone 'Asia/Kolkata')::date = (now() at time zone 'Asia/Kolkata')::date""",
        (user_id,))
    return int(cur.fetchone()["n"])

@app.get("/api/spin")
def spin_status(authorization: str | None = Header(None)):
    p = current_user(authorization)
    with tx() as cur:
        used = _spins_today(cur, p["sub"])
        extra = min(3, _extra_today(cur, p["sub"], "extra_spin"))
    return {"spins_left": max(0, SPIN_DAILY_LIMIT + extra - used), "daily_limit": SPIN_DAILY_LIMIT + extra,
            "extra_used": extra,
            "prizes": [c for c, _ in SPIN_PRIZES]}

@app.post("/api/spin")
def spin(authorization: str | None = Header(None)):
    p = current_user(authorization); rate_limit("spin:" + p["sub"], 10)
    import secrets as _secrets
    with tx() as cur:
        used = _spins_today(cur, p["sub"])
        allowed = SPIN_DAILY_LIMIT + min(3, _extra_today(cur, p["sub"], "extra_spin"))
        if used >= allowed:
            raise HTTPException(429, "Free spin khatam! Ad dekho, 1 extra spin pao.")
        total_w = sum(w for _, w in SPIN_PRIZES)
        roll = _secrets.randbelow(total_w)
        prize, acc = 0, 0
        for coins, w in SPIN_PRIZES:
            acc += w
            if roll < acc:
                prize = coins; break
        if prize > 0:
            bal = services.credit(cur, p["sub"], prize, "spin_wheel", note="Spin wheel prize")
        else:
            cur.execute("select available_coins from wallets where user_id=%s", (p["sub"],))
            bal = cur.fetchone()["available_coins"]
            cur.execute("""insert into transactions(user_id,type,amount_coins,balance_after,note)
                values (%s,'spin_wheel',0,%s,'Spin wheel - better luck')""", (p["sub"], bal))
        services.audit(cur, p["sub"], "spin_wheel", {"prize": prize})
    return {"prize_coins": prize, "balance": bal,
            "spins_left": max(0, allowed - used - 1)}

class ClaimIn(BaseModel):
    invites: int

@app.post("/api/referrals/claim")
def claim_milestone(body: ClaimIn, authorization: str | None = Header(None)):
    p = current_user(authorization); rate_limit("claim:" + p["sub"], 5)
    ms = next((x for x in MILESTONES if x["invites"] == body.invites), None)
    if not ms: raise HTTPException(422, "Invalid milestone")
    with tx() as cur:
        cur.execute("select count(*) as n from referrals where referrer_id=%s", (p["sub"],))
        invited = int(cur.fetchone()["n"])
        if invited < ms["invites"]:
            raise HTTPException(422, f"Invite {ms['invites']} friends first (you have {invited})")
        cur.execute("""select count(*) as n from audit_logs where actor=%s and action='milestone_claim'
            and details->>'invites'=%s""", (p["sub"], str(ms["invites"])))
        if int(cur.fetchone()["n"]) > 0:
            raise HTTPException(409, "Already claimed. Admin will contact you.")
        cur.execute("select first_name, telegram_id from users where id=%s", (p["sub"],))
        u = cur.fetchone()
        services.audit(cur, p["sub"], "milestone_claim",
                       {"invites": ms["invites"], "prize": ms["prize"]})
    tg_notify(settings.ADMIN_TELEGRAM_ID,
              f"🏆 Milestone claim!\nUser: {u['first_name']} (TG {u['telegram_id']})\n"
              f"Invites: {invited}\nPrize: {ms['prize']}")
    return {"ok": True, "message": "Claim received! Admin will contact you on Telegram."}


@app.get("/api/channel-check")
def channel_check(authorization: str | None = Header(None)):
    p = current_user(authorization)
    channel = settings.REQUIRED_CHANNEL
    link = "https://t.me/" + channel.lstrip("@") if channel else None
    if not channel or not settings.BOT_TOKEN:
        return {"joined": True, "channel_link": link}
    with tx() as cur:
        cur.execute("select telegram_id from users where id=%s", (p["sub"],))
        tg_id = cur.fetchone()["telegram_id"]
    try:
        import urllib.request, urllib.parse
        q = urllib.parse.urlencode({"chat_id": channel, "user_id": tg_id})
        with urllib.request.urlopen(
                f"https://api.telegram.org/bot{settings.BOT_TOKEN}/getChatMember?{q}",
                timeout=8) as resp:
            data = json.loads(resp.read())
        status = (data.get("result") or {}).get("status", "")
        joined = status in ("creator", "administrator", "member", "restricted")
        return {"joined": joined, "channel_link": link}
    except Exception:
        log.exception("channel check failed; failing open")
        return {"joined": True, "channel_link": link}


class BroadcastIn(BaseModel):
    message: str = Field(min_length=1, max_length=2000)

@app.post("/api/admin/broadcast")
def admin_broadcast(body: BroadcastIn, authorization: str | None = Header(None)):
    a = current_admin(authorization)
    with tx() as cur:
        cur.execute("select telegram_id from users where is_blocked=false")
        ids = [r["telegram_id"] for r in cur.fetchall()]
        services.audit(cur, a["name"], "broadcast", {"users": len(ids),
                       "preview": body.message[:100]})
    sent = failed = 0
    for tg_id in ids:
        try:
            import urllib.request
            req = urllib.request.Request(
                f"https://api.telegram.org/bot{settings.BOT_TOKEN}/sendMessage",
                data=json.dumps({"chat_id": tg_id, "text": body.message,
                                 "reply_markup": {"inline_keyboard": [[
                                     {"text": "▶️ Open SK ADS",
                                      "url": "https://t.me/" + settings.BOT_USERNAME}]]}}).encode(),
                headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=8).read()
            sent += 1
        except Exception:
            failed += 1
    return {"ok": True, "sent": sent, "failed": failed, "total_users": len(ids)}


@app.post("/api/scratch")
def scratch(authorization: str | None = Header(None)):
    p = current_user(authorization); rate_limit("scratch:" + p["sub"], 10)
    import secrets as _secrets
    with tx() as cur:
        cur.execute("""select count(*) as n from transactions where user_id=%s and type='scratch_card'
            and (created_at at time zone 'Asia/Kolkata')::date = (now() at time zone 'Asia/Kolkata')::date""",
            (p["sub"],))
        allowed = 1 + min(1, _extra_today(cur, p["sub"], "extra_scratch"))
        if int(cur.fetchone()["n"]) >= allowed:
            raise HTTPException(429, "Aaj ka free scratch card ho gaya! Ad dekho, 1 extra card pao.")
        prizes = [(0,30),(5,30),(10,22),(20,12),(50,6)]
        roll = _secrets.randbelow(sum(w for _,w in prizes)); prize=0; acc=0
        for coins,w in prizes:
            acc+=w
            if roll<acc: prize=coins; break
        if prize>0:
            bal = services.credit(cur, p["sub"], prize, "scratch_card", note="Scratch card prize")
        else:
            cur.execute("select available_coins from wallets where user_id=%s",(p["sub"],))
            bal = cur.fetchone()["available_coins"]
            cur.execute("""insert into transactions(user_id,type,amount_coins,balance_after,note)
                values (%s,'scratch_card',0,%s,'Scratch card - better luck')""",(p["sub"],bal))
    return {"prize_coins": prize, "balance": bal}

@app.get("/api/admin/stats")
def admin_stats(authorization: str | None = Header(None)):
    current_admin(authorization)
    q = {
      "total_users": "select count(*) c from users",
      "active_users_7d": "select count(*) c from users where last_seen_at > now()-interval '7 days'",
      "ads_credited": "select count(*) c from ad_events where status='credited'",
      "publisher_revenue_estimated": "select coalesce(sum(estimated_price),0) c from ad_events where status='credited'",
      "reward_liability_coins": "select coalesce(sum(available_coins+pending_coins),0) c from wallets",
      "total_withdrawn_coins": "select coalesce(sum(total_withdrawn_coins),0) c from wallets",
      "pending_withdrawals": "select count(*) c from withdrawal_requests where status='pending'",
      "referrals_total": "select count(*) c from referrals",
      "referrals_qualified": "select count(*) c from referrals where qualified_at is not null",
      "non_valued_events": "select count(*) c from ad_events where status='non_valued'",
    }
    out = {}
    with tx() as cur:
        for k, sql in q.items():
            cur.execute(sql); v = cur.fetchone()["c"]
            out[k] = float(v) if isinstance(v, Decimal) else int(v)
    return out

@app.get("/api/admin/users")
def admin_users(authorization: str | None = Header(None), limit: int = Query(100, le=500)):
    current_admin(authorization)
    with tx() as cur:
        cur.execute("""select u.id,u.telegram_id,u.username,u.first_name,u.is_blocked,u.created_at,
            w.available_coins,w.total_earned_coins from users u
            join wallets w on w.user_id=u.id order by u.created_at desc limit %s""", (limit,))
        return [{**r, "id": str(r["id"]), "created_at": r["created_at"].isoformat()}
                for r in cur.fetchall()]

@app.post("/api/admin/users/{user_id}/block")
def admin_block(user_id: str, authorization: str | None = Header(None)):
    a = current_admin(authorization)
    with tx() as cur:
        cur.execute("update users set is_blocked=true where id=%s returning id", (user_id,))
        if not cur.fetchone(): raise HTTPException(404, "User not found")
        services.audit(cur, a["name"], "user_blocked", {"user_id": user_id})
    return {"ok": True}

@app.post("/api/admin/users/{user_id}/unblock")
def admin_unblock(user_id: str, authorization: str | None = Header(None)):
    a = current_admin(authorization)
    with tx() as cur:
        cur.execute("update users set is_blocked=false where id=%s returning id", (user_id,))
        if not cur.fetchone(): raise HTTPException(404, "User not found")
        services.audit(cur, a["name"], "user_unblocked", {"user_id": user_id})
    return {"ok": True}

class SettingsIn(BaseModel):
    ad_reward_coins: int = Field(ge=0); daily_ad_limit: int = Field(ge=0)
    ad_cooldown_seconds: int = Field(ge=0); checkin_coins: int = Field(ge=0)
    referral_reward_coins: int = Field(ge=0); min_withdraw_coins: int = Field(ge=1)
    coins_per_inr: float = Field(gt=0); payment_mode: str

@app.get("/api/admin/settings")
def admin_get_settings(authorization: str | None = Header(None)):
    current_admin(authorization)
    with tx() as cur:
        cfg = services.get_settings(cur)
    return {k: (float(v) if isinstance(v, Decimal) else v) for k, v in cfg.items()
            if k not in ("id", "updated_at")}

@app.put("/api/admin/settings")
def admin_put_settings(body: SettingsIn, authorization: str | None = Header(None)):
    a = current_admin(authorization)
    if body.payment_mode not in ("manual", "auto"):
        raise HTTPException(422, "payment_mode must be manual or auto")
    if body.payment_mode == "auto" and not settings.razorpayx_configured:
        raise HTTPException(422, "RazorpayX credentials not configured; cannot enable auto mode")
    with tx() as cur:
        cur.execute("""update reward_settings set ad_reward_coins=%s,daily_ad_limit=%s,
            ad_cooldown_seconds=%s,checkin_coins=%s,referral_reward_coins=%s,
            min_withdraw_coins=%s,coins_per_inr=%s,payment_mode=%s,updated_at=now()
            where id=1""", (body.ad_reward_coins, body.daily_ad_limit, body.ad_cooldown_seconds,
            body.checkin_coins, body.referral_reward_coins, body.min_withdraw_coins,
            body.coins_per_inr, body.payment_mode))
        services.audit(cur, a["name"], "settings_updated", body.model_dump())
    return {"ok": True}

@app.get("/api/admin/withdrawals")
def admin_withdrawals(authorization: str | None = Header(None), status: str = ""):
    current_admin(authorization)
    with tx() as cur:
        if status:
            cur.execute("""select w.*,u.telegram_id,u.username from withdrawal_requests w
                join users u on u.id=w.user_id where w.status=%s
                order by w.created_at desc limit 200""", (status,))
        else:
            cur.execute("""select w.*,u.telegram_id,u.username from withdrawal_requests w
                join users u on u.id=w.user_id order by w.created_at desc limit 200""")
        return [{**r, "id": str(r["id"]), "user_id": str(r["user_id"]),
                 "amount_inr": float(r["amount_inr"]),
                 "created_at": r["created_at"].isoformat(),
                 "updated_at": r["updated_at"].isoformat()} for r in cur.fetchall()]

class RejectIn(BaseModel): reason: str
class PaidIn(BaseModel): utr_reference: str = ""

def _wd_for_update(cur, wd_id):
    cur.execute("select * from withdrawal_requests where id=%s for update", (wd_id,))
    wd = cur.fetchone()
    if not wd: raise HTTPException(404, "Withdrawal not found")
    return wd

@app.post("/api/admin/withdrawals/{wd_id}/approve")
def admin_approve(wd_id: str, authorization: str | None = Header(None)):
    a = current_admin(authorization)
    with tx() as cur:
        wd = _wd_for_update(cur, wd_id)
        if wd["status"] != "pending": raise HTTPException(409, f"Status is {wd['status']}")
        cur.execute("update withdrawal_requests set status='approved',updated_at=now() where id=%s", (wd_id,))
        services.audit(cur, a["name"], "withdrawal_approved", {"id": wd_id})
        uid, amt = wd["user_id"], wd["amount_inr"]
    tg_notify(_user_tg(uid), f"✅ Tumhari withdrawal request APPROVE ho gayi!\nAmount: ₹{amt}\nPaisa jald hi tumhari UPI par bhej diya jayega.")
    return {"ok": True}

@app.post("/api/admin/withdrawals/{wd_id}/reject")
def admin_reject(wd_id: str, body: RejectIn, authorization: str | None = Header(None)):
    a = current_admin(authorization)
    with tx() as cur:
        wd = _wd_for_update(cur, wd_id)
        if wd["status"] not in ("pending", "approved"):
            raise HTTPException(409, f"Status is {wd['status']}")
        cur.execute("""update withdrawal_requests set status='rejected',reject_reason=%s,
            updated_at=now() where id=%s""", (body.reason, wd_id))
        cur.execute("update wallets set pending_coins=pending_coins-%s where user_id=%s",
                    (wd["coins"], wd["user_id"]))
        services.credit(cur, wd["user_id"], int(wd["coins"]), "withdrawal_refund",
                        reference=wd_id, note=f"Rejected: {body.reason}")
        cur.execute("update wallets set total_earned_coins=total_earned_coins-%s where user_id=%s",
                    (wd["coins"], wd["user_id"]))
        services.audit(cur, a["name"], "withdrawal_rejected", {"id": wd_id, "reason": body.reason})
        uid, coins = wd["user_id"], wd["coins"]
    tg_notify(_user_tg(uid), f"❌ Tumhari withdrawal request cancel ho gayi.\nWajah: {body.reason}\n🪙 {coins} coins tumhare balance me REFUND ho gaye hain. Dobara sahi UPI se request kar sakte ho.")
    return {"ok": True}

@app.post("/api/admin/withdrawals/{wd_id}/mark-paid")
def admin_mark_paid(wd_id: str, body: PaidIn, authorization: str | None = Header(None)):
    a = current_admin(authorization)
    with tx() as cur:
        wd = _wd_for_update(cur, wd_id)
        if wd["status"] not in ("pending", "approved"):
            raise HTTPException(409, f"Status is {wd['status']}")
        cur.execute("""update withdrawal_requests set status='paid',utr_reference=%s,
            updated_at=now() where id=%s""", (body.utr_reference, wd_id))
        cur.execute("""update wallets set pending_coins=pending_coins-%s,
            total_withdrawn_coins=total_withdrawn_coins+%s,updated_at=now() where user_id=%s""",
            (wd["coins"], wd["coins"], wd["user_id"]))
        cur.execute("select available_coins from wallets where user_id=%s", (wd["user_id"],))
        bal = cur.fetchone()["available_coins"]
        cur.execute("""insert into transactions(user_id,type,amount_coins,balance_after,reference,note)
            values (%s,'withdrawal_paid',0,%s,%s,%s)""",
            (wd["user_id"], bal, wd_id, f"Manual UPI paid, UTR {body.utr_reference}"))
        cur.execute("""insert into payment_records(withdrawal_id,provider,provider_ref,status,amount_inr)
            values (%s,'manual',%s,'paid',%s)""", (wd_id, body.utr_reference, wd["amount_inr"]))
        services.audit(cur, a["name"], "withdrawal_marked_paid",
                       {"id": wd_id, "utr": body.utr_reference})
        uid, amt, upi_id = wd["user_id"], wd["amount_inr"], wd["upi_id"]
    tg_notify(_user_tg(uid), f"🎉 Payment bhej diya gaya!\nAmount: ₹{amt}\nUPI: {upi_id}\nUTR: {body.utr_reference or '-'}\nApna UPI app check karo. SK ADS use karne ke liye dhanyavaad!")
    return {"ok": True}

@app.get("/api/admin/providers")
def admin_providers(authorization: str | None = Header(None)):
    current_admin(authorization)
    with tx() as cur:
        cur.execute("select id,name,enabled from ad_providers")
        rows = cur.fetchall()
    for r in rows:
        if r["id"] == "monetag":
            r["configured"] = settings.monetag_configured
    return rows

class ProviderIn(BaseModel): enabled: bool

@app.put("/api/admin/providers/{provider_id}")
def admin_provider_toggle(provider_id: str, body: ProviderIn,
                          authorization: str | None = Header(None)):
    a = current_admin(authorization)
    if provider_id == "monetag" and body.enabled and not settings.monetag_configured:
        raise HTTPException(422, "Set MONETAG_ZONE_ID and MONETAG_SDK_URL env vars first")
    with tx() as cur:
        cur.execute("update ad_providers set enabled=%s where id=%s returning id",
                    (body.enabled, provider_id))
        if not cur.fetchone(): raise HTTPException(404, "Provider not found")
        services.audit(cur, a["name"], "provider_toggled",
                       {"provider": provider_id, "enabled": body.enabled})
    return {"ok": True}

@app.get("/api/admin/audit-logs")
def admin_audit(authorization: str | None = Header(None)):
    current_admin(authorization)
    with tx() as cur:
        cur.execute("select actor,action,detail,created_at from audit_logs order by created_at desc limit 200")
        return [{**r, "created_at": r["created_at"].isoformat()} for r in cur.fetchall()]

@app.get("/api/admin/export/withdrawals.csv")
def admin_export(authorization: str | None = Header(None)):
    current_admin(authorization)
    with tx() as cur:
        cur.execute("""select w.id,w.created_at,u.telegram_id,w.coins,w.amount_inr,w.upi_id,
            w.method,w.status,w.utr_reference from withdrawal_requests w
            join users u on u.id=w.user_id order by w.created_at desc""")
        rows = cur.fetchall()
    buf = io.StringIO(); wtr = csv.writer(buf)
    wtr.writerow(["id", "created_at", "telegram_id", "coins", "amount_inr", "upi_id",
                  "method", "status", "utr_reference"])
    for r in rows:
        wtr.writerow([r["id"], r["created_at"].isoformat(), r["telegram_id"], r["coins"],
                      r["amount_inr"], r["upi_id"], r["method"], r["status"], r["utr_reference"]])
    return PlainTextResponse(buf.getvalue(), media_type="text/csv")
