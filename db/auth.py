"""User auth: pbkdf2 hashing (no native bcrypt dependency) stored in DB, plus brute-force limits.

Limits (config.LOGIN_MAX_FAILURES / LOGIN_LOCK_MINUTES / SIGNUP_MAX_PER_HOUR), kept in the auth_attempts table so they
hold across browser sessions and app restarts:
- an email is locked after LOGIN_MAX_FAILURES failed logins inside the window (wrong password, unknown email or a
  wrong human-check answer), until enough of them age out of the window; a success clears that email's failures;
- an IP (or browser session) is locked after 4x as many failures, which stops one client trying many emails;
- sign-ups are capped per IP (or browser session) per hour.
"""
import hashlib, hmac, math, os, re
from datetime import datetime, timedelta, timezone

import config
from db.database import get_session
from db.models import User, AuthAttempt, EmailVerification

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


EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MIN_PASSWORD = 8


def validate_signup(name, email, password):
    """Returns an error message, or "" if the details are acceptable."""
    if not (name or "").strip():
        return "Please enter your name."
    if not EMAIL_RE.match((email or "").strip()):
        return "Please enter a valid email address."
    if len(password or "") < MIN_PASSWORD:
        return f"Password must be at least {MIN_PASSWORD} characters."
    return ""


def signup(name, email, password, ip=""):
    err = validate_signup(name, email, password)
    if err:
        return None, err
    minutes = signup_wait_minutes(ip)
    if minutes:
        return None, f"Too many new accounts from this connection. Please try again in {minutes} minute{'s' if minutes != 1 else ''}."
    s = get_session()
    try:
        email = email.strip().lower()
        if s.query(User).filter_by(email=email).first():
            return None, "An account with this email already exists."
        u = User(name=name.strip(), email=email, password_hash=hash_pw(password))
        s.add(u); s.flush()
        if config.EMAIL_VERIFICATION:  # same transaction: a new account is never usable before its email is verified
            s.add(EmailVerification(user_id=u.id))
        s.commit(); s.refresh(u)
        s.expunge(u)
    finally:
        s.close()
    record_attempt("signup", email, ip, ok=True)
    return u, ""


IP_FACTOR = 4  # an IP / session may fail this many times more than one email before it is locked


def _now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _norm(email):
    return (email or "").strip().lower()


def record_attempt(kind, email="", ip="", ok=False):
    """Log one login / sign-up attempt. A successful login clears that email's earlier failures."""
    s = get_session()
    try:
        email = _norm(email)
        if kind == "login" and ok and email:
            s.query(AuthAttempt).filter_by(kind="login", email=email, ok=0).delete()
        s.add(AuthAttempt(kind=kind, email=email, ip=ip or "", ok=int(bool(ok)), created_at=_now()))
        s.query(AuthAttempt).filter(AuthAttempt.created_at < _now() - timedelta(days=2)).delete()  # keep the table small
        s.commit()
    finally:
        s.close()


def _minutes_until(times, limit, window):
    """times = attempt times (oldest first) inside the window. Locked while len >= limit; unlocks when the
    limit-th newest one ages out. Returns whole minutes left (at least 1), or 0 when not locked."""
    if limit <= 0 or len(times) < limit:
        return 0
    left = (times[-limit] + window - _now()).total_seconds()
    return max(1, math.ceil(left / 60)) if left > 0 else 0


def login_lock_minutes(email="", ip="") -> int:
    """Minutes until this email / IP may try to log in again; 0 = allowed."""
    window = timedelta(minutes=config.LOGIN_LOCK_MINUTES)
    s = get_session()
    try:
        q = s.query(AuthAttempt.created_at).filter(AuthAttempt.kind == "login", AuthAttempt.ok == 0, AuthAttempt.created_at >= _now() - window)
        by_email = [t for (t,) in q.filter(AuthAttempt.email == _norm(email)).order_by(AuthAttempt.created_at)] if _norm(email) else []
        by_ip = [t for (t,) in q.filter(AuthAttempt.ip == ip).order_by(AuthAttempt.created_at)] if ip else []
    finally:
        s.close()
    return max(_minutes_until(by_email, config.LOGIN_MAX_FAILURES, window),
               _minutes_until(by_ip, config.LOGIN_MAX_FAILURES * IP_FACTOR, window))


def signup_wait_minutes(ip="") -> int:
    """Minutes until this IP / session may create another account; 0 = allowed."""
    if not ip:
        return 0
    window = timedelta(hours=1)
    s = get_session()
    try:
        times = [t for (t,) in s.query(AuthAttempt.created_at).filter(AuthAttempt.kind == "signup", AuthAttempt.ok == 1, AuthAttempt.ip == ip,
                                                                      AuthAttempt.created_at >= _now() - window).order_by(AuthAttempt.created_at)]
    finally:
        s.close()
    return _minutes_until(times, config.SIGNUP_MAX_PER_HOUR, window)


def lock_message(minutes):
    return f"Too many failed sign-in attempts. Please try again in {minutes} minute{'s' if minutes != 1 else ''}."


def login(email, password, ip=""):
    """(user, "") on success, else (None, message). Locked emails / IPs are refused before the password is checked."""
    minutes = login_lock_minutes(email, ip)
    if minutes:
        return None, lock_message(minutes)
    s = get_session()
    try:
        u = s.query(User).filter_by(email=_norm(email)).first()
        ok = bool(u and check_pw(password, u.password_hash))
    finally:
        s.close()
    record_attempt("login", email, ip, ok)
    return (u, "") if ok else (None, "Invalid email or password.")
