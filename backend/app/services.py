"""Wallet ledger operations. Every caller runs inside db.tx()."""
import secrets, string

def new_referral_code() -> str:
    return "SK" + "".join(secrets.choice(string.ascii_uppercase + string.digits) for _ in range(8))

def new_ymid() -> str:
    # Monetag ymid: letters/digits/-/_/. only, unique per ad show.
    return "sk-" + secrets.token_hex(12)

def get_settings(cur) -> dict:
    cur.execute("select * from reward_settings where id=1")
    return cur.fetchone()

def audit(cur, actor: str, action: str, detail=None):
    cur.execute("insert into audit_logs(actor,action,detail) values (%s,%s,%s)",
                (actor, action, __import__("json").dumps(detail or {})))

def credit(cur, user_id, coins: int, tx_type: str, reference=None, note=None) -> int:
    cur.execute("select available_coins from wallets where user_id=%s for update", (user_id,))
    row = cur.fetchone()
    if not row: raise ValueError("wallet not found")
    new_bal = row["available_coins"] + coins
    cur.execute("""update wallets set available_coins=%s,
        total_earned_coins=total_earned_coins+%s, updated_at=now() where user_id=%s""",
        (new_bal, coins, user_id))
    cur.execute("""insert into transactions(user_id,type,amount_coins,balance_after,reference,note)
        values (%s,%s,%s,%s,%s,%s)""", (user_id, tx_type, coins, new_bal, reference, note))
    return new_bal

def maybe_pay_referral(cur, referred_user_id, cfg) -> None:
    """Referral reward: once only, after referred user's first valued ad.
    Caller invokes this inside the postback credit transaction."""
    cur.execute("""select * from referrals where referred_id=%s
        and reward_paid_at is null for update""", (referred_user_id,))
    ref = cur.fetchone()
    if not ref: return
    coins = int(cfg["referral_reward_coins"])
    cur.execute("""update referrals set qualified_at=now(), reward_coins=%s,
        reward_paid_at=now() where id=%s""", (coins, ref["id"]))
    if coins > 0:
        credit(cur, ref["referrer_id"], coins, "referral_reward",
               reference=str(ref["id"]), note="Referral qualified (first valued ad)")

def dashboard(cur, user_id) -> dict:
    cur.execute("""select u.telegram_id,u.username,u.first_name,u.referral_code,u.is_blocked,
        w.available_coins,w.pending_coins,w.total_earned_coins,w.total_withdrawn_coins
        from users u join wallets w on w.user_id=u.id where u.id=%s""", (user_id,))
    d = dict(cur.fetchone())
    cur.execute("""select coalesce(sum(amount_coins),0) as today from transactions
        where user_id=%s and amount_coins>0
        and (created_at at time zone 'Asia/Kolkata')::date =
            (now() at time zone 'Asia/Kolkata')::date""", (user_id,))
    d["today_earnings_coins"] = int(cur.fetchone()["today"])
    cur.execute("select count(*) c from ad_events where user_id=%s and status='credited'", (user_id,))
    d["total_ads_watched"] = int(cur.fetchone()["c"])
    cur.execute("""select count(*) c from ad_events where user_id=%s and status='credited'
        and (created_at at time zone 'Asia/Kolkata')::date =
            (now() at time zone 'Asia/Kolkata')::date""", (user_id,))
    d["ads_watched_today"] = int(cur.fetchone()["c"])
    cur.execute("""select coalesce(sum(amount_coins),0) s from transactions
        where user_id=%s and type='referral_reward'""", (user_id,))
    d["referral_earnings_coins"] = int(cur.fetchone()["s"])
    cur.execute("""select type,amount_coins,balance_after,note,created_at from transactions
        where user_id=%s order by created_at desc limit 20""", (user_id,))
    cur.execute("""select checkin_date from daily_checkins where user_id=%s
        order by checkin_date desc limit 30""", (user_id,))
    dates = [r["checkin_date"] for r in cur.fetchall()]
    from datetime import date, timedelta
    streak, expect = 0, date.today()
    if dates and dates[0] == expect - timedelta(days=1):
        expect = dates[0]
    for dt in dates:
        if dt == expect:
            streak += 1; expect -= timedelta(days=1)
        else:
            break
    d["checkin_streak"] = streak
    d["checked_in_today"] = bool(dates and dates[0] == date.today())
    d["recent_transactions"] = [
        {**r, "created_at": r["created_at"].isoformat()} for r in cur.fetchall()]
    return d
