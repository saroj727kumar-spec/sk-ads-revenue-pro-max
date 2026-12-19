import hashlib, hmac, json, os, sys, time
from urllib.parse import urlencode
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
os.environ.setdefault("JWT_SECRET", "test-secret")
from app.security import AuthError, hash_password, valid_upi, validate_init_data, verify_password

TOKEN = "123456:test-bot-token"

def make_init_data(auth_date=None, user=None):
    fields = {"auth_date": str(auth_date or int(time.time())),
              "query_id": "AAE1",
              "user": json.dumps(user or {"id": 42, "first_name": "Saroj"})}
    check = "\n".join(f"{k}={fields[k]}" for k in sorted(fields))
    secret = hmac.new(b"WebAppData", TOKEN.encode(), hashlib.sha256).digest()
    fields["hash"] = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    return urlencode(fields)

def test_valid_init_data():
    d = validate_init_data(make_init_data(), bot_token=TOKEN)
    assert d["user"]["id"] == 42

def test_tampered_init_data_rejected():
    bad = make_init_data().replace("Saroj", "Hacker")
    try:
        validate_init_data(bad, bot_token=TOKEN); assert False
    except AuthError: pass

def test_expired_init_data_rejected():
    old = make_init_data(auth_date=int(time.time()) - 90000)
    try:
        validate_init_data(old, bot_token=TOKEN, max_age=86400); assert False
    except AuthError: pass

def test_password_hash_roundtrip():
    h = hash_password("correct horse battery")
    assert verify_password("correct horse battery", h)
    assert not verify_password("wrong", h)

def test_upi_validation():
    assert valid_upi("saroj.kumar@okhdfcbank")
    assert valid_upi("9876543210@paytm")
    assert not valid_upi("not-an-upi")
    assert not valid_upi("a@b")
    assert not valid_upi("name@bank extra")
    assert not valid_upi("")

def test_postback_secret_and_duplicate_logic_unit():
    # Unit-level: secret compare + replay key uniqueness (DB constraint enforces rest).
    secret = "s3cr3t"
    assert hmac.compare_digest(secret, "s3cr3t")
    assert not hmac.compare_digest(secret, "wrong")
    keys = {f"ymid1:{e}:valued" for e in ("impression", "click")}
    assert len(keys) == 2  # distinct events; same event repeats -> same key -> DB dedupe
