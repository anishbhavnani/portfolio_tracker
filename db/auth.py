"""User auth: pbkdf2 hashing (no native bcrypt dependency) stored in DB."""
import hashlib, hmac, os
from db.database import get_session
from db.models import User

ITERATIONS = 260_000


def hash_pw(pw: str) -> str:
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, ITERATIONS)
    return f"{ITERATIONS}${salt.hex()}${dk.hex()}"


def check_pw(pw: str, stored: str) -> bool:
    try:
        it, salt_hex, hash_hex = stored.split("$")
        dk = hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt_hex), int(it))
        return hmac.compare_digest(dk.hex(), hash_hex)
    except Exception:
        return False


def signup(name, email, password):
    s = get_session()
    try:
        email = email.strip().lower()
        if s.query(User).filter_by(email=email).first():
            return None, "An account with this email already exists."
        u = User(name=name.strip(), email=email, password_hash=hash_pw(password))
        s.add(u); s.commit(); s.refresh(u)
        return u, ""
    finally:
        s.close()


def login(email, password):
    s = get_session()
    try:
        u = s.query(User).filter_by(email=email.strip().lower()).first()
        if u and check_pw(password, u.password_hash):
            return u, ""
        return None, "Invalid email or password."
    finally:
        s.close()
