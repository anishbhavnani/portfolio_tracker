import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")
(BASE_DIR / "data").mkdir(exist_ok=True)

from certs import use_system_certificates  # noqa: E402
CA_BUNDLE = use_system_certificates(BASE_DIR / "data")  # trust Windows roots (antivirus/proxy TLS scanning); see certs.py

DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{BASE_DIR / 'data' / 'stocks.db'}")
ANALYSIS_TTL_HOURS = float(os.getenv("ANALYSIS_TTL_HOURS", "6"))
LLM_MODEL = os.getenv("LLM_MODEL", "gpt-4o-mini")
AGENT_TIMEOUT_SECONDS = float(os.getenv("AGENT_TIMEOUT_SECONDS", "180"))  # per wave; a slow agent falls back to rules
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TWILIO_ACCOUNT_SID = os.getenv("TWILIO_ACCOUNT_SID", "")
TWILIO_AUTH_TOKEN = os.getenv("TWILIO_AUTH_TOKEN", "")
TWILIO_WHATSAPP_FROM = os.getenv("TWILIO_WHATSAPP_FROM", "whatsapp:+14155238886")
APP_SECRET = os.getenv("APP_SECRET", "dev-secret-change-me")
ALLOW_SIGNUP = os.getenv("ALLOW_SIGNUP", "true").strip().lower() in ("1", "true", "yes")  # set false to hide sign-up
# Brute-force limits: LOGIN_MAX_FAILURES failed logins per email (or 4x that per IP) within LOGIN_LOCK_MINUTES lock it for
# LOGIN_LOCK_MINUTES; at most SIGNUP_MAX_PER_HOUR new accounts per IP (or per browser session if the IP is unknown).
LOGIN_MAX_FAILURES = int(os.getenv("LOGIN_MAX_FAILURES", "5"))
LOGIN_LOCK_MINUTES = int(os.getenv("LOGIN_LOCK_MINUTES", "15"))
SIGNUP_MAX_PER_HOUR = int(os.getenv("SIGNUP_MAX_PER_HOUR", "5"))
# Email verification after sign-up: a 6-digit code, valid VERIFY_CODE_MINUTES. Sent over SMTP (TLS, certificate checked).
# Without SMTP_HOST the code is written to the server log instead (local development only).
EMAIL_VERIFICATION = os.getenv("EMAIL_VERIFICATION", "true").strip().lower() in ("1", "true", "yes")
VERIFY_CODE_MINUTES = int(os.getenv("VERIFY_CODE_MINUTES", "15"))
SMTP_HOST = os.getenv("SMTP_HOST", "").strip()
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER = os.getenv("SMTP_USER", "").strip()
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "")
SMTP_FROM = os.getenv("SMTP_FROM", "").strip() or SMTP_USER
SMTP_SSL = os.getenv("SMTP_SSL", "false").strip().lower() in ("1", "true", "yes")  # true = implicit TLS (port 465); false = STARTTLS
# Demo mode (default): no login page; every visitor shares one demo account with a seeded wishlist and portfolio.
REQUIRE_LOGIN = os.getenv("REQUIRE_LOGIN", "false").strip().lower() in ("1", "true", "yes")


def has_llm_key() -> bool:
    if LLM_MODEL.startswith("ollama/"):
        return True
    return bool(
        os.getenv("OPENAI_API_KEY")
        or os.getenv("GOOGLE_API_KEY")
        or os.getenv("GEMINI_API_KEY")
        or os.getenv("ANTHROPIC_API_KEY")
    )
