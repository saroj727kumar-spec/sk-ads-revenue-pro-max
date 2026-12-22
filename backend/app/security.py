import base64, hashlib, hmac, json, re, secrets, time
from urllib.parse import parse_qsl
from .config import settings

class AuthError(Exception): pass

def validate_init_data(init_data: str, bot_token: str | None = None,
                       max_age: int | None = None, now: int | None = None) -> dict:
    """Official Telegram WebApp initData validation. Returns parsed fields."""
    token = bot_token if bot_token is not None else settings.BOT_TOKEN
    if not token: raise AuthError("BOT_TOKEN not configured on server")
    if not init_data: raise AuthError("Missing initData")
    pairs = dict(parse_qsl(init_data, keep_blank_values=True))
    received_hash = pairs.pop("hash", None)
    if not received_hash: raise AuthError("Missing hash")
    data_check = "\n".join(f"{k}={pairs[k]}" for k in sorted(pairs))
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    expected = hmac.new(secret, data_check.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, received_hash):
        raise AuthError("Invalid initData signature")
    auth_date = int(pairs.get("auth_date", "0") or 0)
    limit = max_age if max_age is not None else settings.INITDATA_MAX_AGE
    if limit and (now or int(time.time())) - auth_date > limit:
        raise AuthError("initData expired, reopen the Mini App")
    if "user" in pairs:
        try: pairs["user"] = json.loads(pairs["user"])
        except json.JSONDecodeError: raise AuthError("Invalid user payload")
    return pairs

# --- Minimal HS256 JWT (stdlib only) ---
def _b64(b: bytes) -> str: return base64.urlsafe_b64encode(b).rstrip(b"=").decode()
def _unb64(s: str) -> bytes: return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))

def make_jwt(payload: dict, ttl: int | None = None) -> str:
    if not settings.JWT_SECRET: raise AuthError("JWT_SECRET not configured")
    body = dict(payload, exp=int(time.time()) + (ttl or settings.JWT_TTL_SECONDS))
    head = _b64(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
    data = f"{head}.{_b64(json.dumps(body).encode())}"
    sig = _b64(hmac.new(settings.JWT_SECRET.encode(), data.encode(), hashlib.sha256).digest())
    return f"{data}.{sig}"

def verify_jwt(token: str) -> dict:
    try:
        head, body, sig = token.split(".")
    except ValueError:
        raise AuthError("Malformed token")
    expected = _b64(hmac.new(settings.JWT_SECRET.encode(), f"{head}.{body}".encode(),
                             hashlib.sha256).digest())
    if not hmac.compare_digest(expected, sig): raise AuthError("Invalid token")
    payload = json.loads(_unb64(body))
    if payload.get("exp", 0) < int(time.time()): raise AuthError("Token expired")
    return payload

# --- Admin password hashing (pbkdf2) ---
def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16); iters = 210_000
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iters)
    return f"pbkdf2_sha256${iters}${base64.b64encode(salt).decode()}${base64.b64encode(dk).decode()}"

def verify_password(password: str, stored: str) -> bool:
    try:
        _, iters, salt_b64, hash_b64 = stored.split("$")
        dk = hashlib.pbkdf2_hmac("sha256", password.encode(),
                                 base64.b64decode(salt_b64), int(iters))
        return hmac.compare_digest(base64.b64encode(dk).decode(), hash_b64)
    except Exception:
        return False

UPI_RE = re.compile(r"^[a-zA-Z0-9.\-_]{2,64}@[a-zA-Z]{2,32}$")
UPI_HANDLES = {
    "okhdfcbank","okicici","okaxis","oksbi","okbizaxis","okhdfc","ybl","ibl","axl",
    "paytm","pthdfc","ptsbi","ptaxis","ptyes","payzapp","upi","sbi","hdfcbank",
    "icici","axisbank","kotak","yesbank","indus","federal","rbl","idfcfirst",
    "barodampay","cbin","unionbank","pnb","canarabank","idbi","boi","centralbank",
    "mahb","dbs","hsbc","citi","scb","jio","airtel","freecharge","amazonpay",
    "gpay","phonepe","bhim","naviaxis","yespay","icicihdfc","sib","kvb","tmb",
    "dcb","equitas","ujjivan","aubank","bandhan","karnataka","saraswat","apgvb",
}
FAKE_WORDS = ("test","fake","dummy","demo","example","sample","abcd","xyz","qwerty",
              "admin","user123","name","yourname","upiid","mobilenumber")

def valid_upi(upi: str) -> bool:
    u = (upi or "").strip().lower()
    if not UPI_RE.match(u):
        return False
    local, handle = u.split("@", 1)
    if handle not in UPI_HANDLES:
        return False
    if len(local) < 3 or local.startswith(".") or local.endswith(".") or ".." in local:
        return False
    if any(w in local for w in FAKE_WORDS):
        return False
    digits = "".join(ch for ch in local if ch.isdigit())
    if digits and len(set(digits)) == 1 and len(digits) >= 6:
        return False  # 9999999999 style
    if local in ("1234567890","9876543210","0123456789"):
        return False
    if local.isdigit() and len(local) != 10:
        return False  # mobile-number UPI must be 10 digits
    if local.isdigit() and local[0] not in "6789":
        return False  # Indian mobile starts 6-9
    return True
