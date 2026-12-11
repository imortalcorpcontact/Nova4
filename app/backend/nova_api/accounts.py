"""SQLite accounts, password hashing and signed session tokens for Nova4."""

from __future__ import annotations
import base64, hashlib, hmac, json, os, secrets, sqlite3, time
from contextlib import contextmanager
from pathlib import Path

DB_PATH = Path(os.getenv("NOVA_ACCOUNTS_DB", "./data/nova_accounts.sqlite3"))
PLANS = {
    "decouverte": {"label": "Découverte", "daily_limit": 30, "priority": 2},
    "plus": {"label": "Nova Plus", "daily_limit": 300, "priority": 1},
    "studio": {"label": "Nova Studio", "daily_limit": 1000, "priority": 0},
}


@contextmanager
def _db():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute(
        """CREATE TABLE IF NOT EXISTS users (
        id TEXT PRIMARY KEY, email TEXT UNIQUE NOT NULL, display_name TEXT NOT NULL,
        password_hash TEXT NOT NULL, plan TEXT NOT NULL DEFAULT 'decouverte',
        created_at INTEGER NOT NULL, active INTEGER NOT NULL DEFAULT 1
    )"""
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS usage (
        user_id TEXT NOT NULL, day TEXT NOT NULL, requests INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY(user_id, day), FOREIGN KEY(user_id) REFERENCES users(id)
    )"""
    )
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _password_hash(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return _b64(salt) + "$" + _b64(digest)


def _password_ok(password: str, stored: str) -> bool:
    try:
        salt_s, digest_s = stored.split("$", 1)
        salt = base64.urlsafe_b64decode(salt_s + "=" * (-len(salt_s) % 4))
        expected = base64.urlsafe_b64decode(digest_s + "=" * (-len(digest_s) % 4))
        actual = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False


def _secret() -> bytes:
    value = os.getenv("NOVA_AUTH_SECRET", "")
    if len(value) < 32:
        raise RuntimeError(
            "NOVA_AUTH_SECRET doit contenir au moins 32 caractères aléatoires."
        )
    return value.encode()


def _token(user_id: str) -> str:
    head = _b64(b'{"alg":"HS256","typ":"JWT"}')
    body = _b64(
        json.dumps(
            {"sub": user_id, "exp": int(time.time()) + 60 * 60 * 24 * 14},
            separators=(",", ":"),
        ).encode()
    )
    signature = _b64(
        hmac.new(_secret(), f"{head}.{body}".encode(), hashlib.sha256).digest()
    )
    return f"{head}.{body}.{signature}"


def user_from_token(token: str | None):
    if not token:
        return None
    try:
        head, body, signature = token.split(".")
        expected = _b64(
            hmac.new(_secret(), f"{head}.{body}".encode(), hashlib.sha256).digest()
        )
        if not hmac.compare_digest(signature, expected):
            return None
        payload = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
        if int(payload["exp"]) < time.time():
            return None
        with _db() as conn:
            row = conn.execute(
                "SELECT id,email,display_name,plan,created_at FROM users WHERE id=? AND active=1",
                (payload["sub"],),
            ).fetchone()
            return dict(row) if row else None
    except Exception:
        return None


def register(email: str, display_name: str, password: str):
    email = email.strip().lower()
    display_name = display_name.strip()
    if (
        len(email) > 254
        or "@" not in email
        or len(display_name) < 2
        or len(display_name) > 40
    ):
        raise ValueError("Adresse e-mail ou nom affiché invalide.")
    if len(password) < 10 or len(password) > 128:
        raise ValueError("Le mot de passe doit contenir entre 10 et 128 caractères.")
    _secret()
    user_id = secrets.token_urlsafe(18)
    try:
        with _db() as conn:
            conn.execute(
                "INSERT INTO users(id,email,display_name,password_hash,created_at) VALUES(?,?,?,?,?)",
                (
                    user_id,
                    email,
                    display_name,
                    _password_hash(password),
                    int(time.time()),
                ),
            )
    except sqlite3.IntegrityError:
        raise ValueError("Cette adresse e-mail possède déjà un compte.")
    return {"token": _token(user_id), "user": user_from_token(_token(user_id))}


def login(email: str, password: str):
    _secret()
    with _db() as conn:
        row = conn.execute(
            "SELECT id,password_hash FROM users WHERE email=? AND active=1",
            (email.strip().lower(),),
        ).fetchone()
    if not row or not _password_ok(password, row["password_hash"]):
        raise ValueError("Adresse e-mail ou mot de passe incorrect.")
    token = _token(row["id"])
    return {"token": token, "user": user_from_token(token)}


def consume_quota(user: dict):
    plan = PLANS.get(user["plan"], PLANS["decouverte"])
    day = time.strftime("%Y-%m-%d", time.gmtime())
    with _db() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO usage(user_id,day,requests) VALUES(?,?,0)",
            (user["id"], day),
        )
        row = conn.execute(
            "SELECT requests FROM usage WHERE user_id=? AND day=?", (user["id"], day)
        ).fetchone()
        if row["requests"] >= plan["daily_limit"]:
            return False, row["requests"], plan["daily_limit"]
        conn.execute(
            "UPDATE usage SET requests=requests+1 WHERE user_id=? AND day=?",
            (user["id"], day),
        )
        return True, row["requests"] + 1, plan["daily_limit"]


def set_plan(user_id: str, plan: str):
    if plan not in PLANS:
        raise ValueError("Forfait inconnu.")
    with _db() as conn:
        conn.execute("UPDATE users SET plan=? WHERE id=?", (plan, user_id))


def account_snapshot(user: dict):
    plan = PLANS.get(user["plan"], PLANS["decouverte"])
    day = time.strftime("%Y-%m-%d", time.gmtime())
    with _db() as conn:
        row = conn.execute(
            "SELECT requests FROM usage WHERE user_id=? AND day=?", (user["id"], day)
        ).fetchone()
    return {**user, "plan_details": plan, "used_today": row["requests"] if row else 0}
