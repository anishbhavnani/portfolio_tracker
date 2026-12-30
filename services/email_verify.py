"""Email verification for new accounts: a 6-digit code sent by email, entered in the app.

Rules: the code is random (secrets), only its hash is stored, it expires after config.VERIFY_CODE_MINUTES, allows
MAX_TRIES wrong entries before a new one is needed, and sending is limited (RESEND_SECONDS between codes, at most
MAX_SENDS_PER_HOUR per account). Accounts without an email_verifications row (older accounts, the demo account) count
as verified. Unverified accounts can't log in until they enter a code.
"""
import hashlib
import hmac
import secrets
from datetime import timedelta

import config
from db.auth import _now, record_attempt
from db.database import get_session
from db.models import AuthAttempt, EmailVerification
from services.email_service import send_email

MAX_TRIES = 5
RESEND_SECONDS = 60
MAX_SENDS_PER_HOUR = 5


def _hash(user_id, code):
    return hashlib.sha256(f"{user_id}:{code}".encode()).hexdigest()


def mask_email(email):
    name, _, domain = (email or "").partition("@")
    return (name[:2] + "•" * max(1, len(name) - 2) + "@" + domain) if domain else email


def needs_verification(user_id) -> bool:
    if not config.EMAIL_VERIFICATION:
        return False
    s = get_session()
    try:
        row = s.query(EmailVerification).filter_by(user_id=user_id).first()
        return bool(row and row.verified_at is None)
    finally:
        s.close()


def send_code(user_id, email, name="") -> tuple:
    """Issue a new code and email it. Returns (status, message): status is sent | logged | failed | wait."""
    now = _now()
    s = get_session()
    try:
        row = s.query(EmailVerification).filter_by(user_id=user_id).first()
        if row is None:
            row = EmailVerification(user_id=user_id); s.add(row)
        if row.verified_at is not None:
            return "sent", "This email is already verified."
        if row.sent_at and (now - row.sent_at).total_seconds() < RESEND_SECONDS:
            wait = RESEND_SECONDS - int((now - row.sent_at).total_seconds())
            return "wait", f"Please wait {wait} seconds before asking for another code."
        sends = s.query(AuthAttempt).filter(AuthAttempt.kind == "verify_send", AuthAttempt.email == email.lower(),
                                            AuthAttempt.created_at >= now - timedelta(hours=1)).count()
        if sends >= MAX_SENDS_PER_HOUR:
            return "wait", "Too many codes requested. Please try again in an hour."
        code = f"{secrets.randbelow(1_000_000):06d}"
        row.code_hash, row.sent_at, row.attempts = _hash(user_id, code), now, 0
        row.expires_at = now + timedelta(minutes=config.VERIFY_CODE_MINUTES)
        s.commit()
    finally:
        s.close()
    record_attempt("verify_send", email, "", ok=True)
    body = (f"Hi {name or 'there'},\n\nYour Agentic Portfolio verification code is: {code}\n\n"
            f"It expires in {config.VERIFY_CODE_MINUTES} minutes. If you didn't sign up, you can ignore this email.\n")
    status = send_email(email, f"{code} is your Agentic Portfolio code", body)
    return status, {"sent": f"We sent a 6-digit code to {mask_email(email)}.",
                    "logged": "Email sending isn't set up on this server (SMTP settings), so the code was written to the server log.",
                    "failed": "We couldn't send the email right now. Please try “Resend code” in a minute."}[status]


def check_code(user_id, code) -> tuple:
    """(True, "") when the code is right (the account becomes verified), else (False, message)."""
    code = "".join(ch for ch in str(code or "") if ch.isdigit())
    s = get_session()
    try:
        row = s.query(EmailVerification).filter_by(user_id=user_id).first()
        if row is None or row.verified_at is not None:
            return True, ""
        if not row.code_hash or row.attempts >= MAX_TRIES:
            return False, "Too many wrong codes. Please ask for a new code."
        if row.expires_at is None or _now() > row.expires_at:
            return False, "This code has expired. Please ask for a new code."
        if len(code) != 6 or not hmac.compare_digest(_hash(user_id, code), row.code_hash):
            row.attempts += 1; s.commit()
            left = MAX_TRIES - row.attempts
            return False, (f"That code is wrong. {left} attempt{'s' if left != 1 else ''} left." if left else
                           "Too many wrong codes. Please ask for a new code.")
        row.verified_at, row.code_hash = _now(), ""
        s.commit()
        return True, ""
    finally:
        s.close()
