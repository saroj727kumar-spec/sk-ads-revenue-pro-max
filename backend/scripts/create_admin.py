"""Create/update admin user. Usage (env DATABASE_URL set):
python scripts/create_admin.py <username>   (password asked securely)"""
import getpass, sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from app.db import tx
from app.security import hash_password

if len(sys.argv) != 2:
    raise SystemExit("Usage: python scripts/create_admin.py <username>")
pw = getpass.getpass("Admin password (min 10 chars): ")
if len(pw) < 10: raise SystemExit("Password too short")
if pw != getpass.getpass("Repeat password: "): raise SystemExit("Passwords do not match")
with tx() as cur:
    cur.execute("""insert into admin_users(username,password_hash) values (%s,%s)
        on conflict (username) do update set password_hash=excluded.password_hash""",
        (sys.argv[1], hash_password(pw)))
print("Admin saved:", sys.argv[1])
