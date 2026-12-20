"""WhatsApp (Twilio if configured, else queued + wa.me link) and Telegram (Bot API, free)."""
import config  # noqa: F401  (first: sets the CA bundle before yfinance/curl_cffi load; see certs.py)
import requests
from config import TELEGRAM_BOT_TOKEN, TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, TWILIO_WHATSAPP_FROM
from db.database import get_session
from db.models import NotificationLog


def _log(user_id, channel, symbol, message, status):
    s = get_session()
    try:
        s.add(NotificationLog(user_id=user_id, channel=channel, symbol=symbol, message=message, status=status)); s.commit()
    except Exception:
        s.rollback()
    finally:
        s.close()


def send_telegram(user, message, symbol=""):
    chat_id = getattr(user, "telegram_chat_id", "") or ""
    if not TELEGRAM_BOT_TOKEN or not chat_id:
        _log(user.id, "telegram", symbol, message, "queued")
        return {"channel": "telegram", "status": "queued", "detail": "Set TELEGRAM_BOT_TOKEN and user's Telegram Chat ID (Profile page explains how)."}
    try:
        r = requests.post(f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage",
                          json={"chat_id": chat_id, "text": message, "disable_web_page_preview": True}, timeout=15)
        ok = r.ok
    except Exception as e:
        ok = False; r = None
    _log(user.id, "telegram", symbol, message, "sent" if ok else "failed")
    return {"channel": "telegram", "status": "sent" if ok else "failed", "detail": "" if ok else (r.text[:200] if r is not None else "network error")}


def send_whatsapp(user, message, symbol=""):
    number = getattr(user, "whatsapp_number", "") or ""
    if not number:
        _log(user.id, "whatsapp", symbol, message, "queued")
        return {"channel": "whatsapp", "status": "queued", "detail": "No WhatsApp number saved on profile."}
    if TWILIO_ACCOUNT_SID and TWILIO_AUTH_TOKEN:
        try:
            r = requests.post(f"https://api.twilio.com/2010-04-01/Accounts/{TWILIO_ACCOUNT_SID}/Messages.json",
                              data={"From": TWILIO_WHATSAPP_FROM, "To": f"whatsapp:{number}", "Body": message},
                              auth=(TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN), timeout=15)
            ok = r.ok
        except Exception:
            ok, r = False, None
        _log(user.id, "whatsapp", symbol, message, "sent" if ok else "failed")
        return {"channel": "whatsapp", "status": "sent" if ok else "failed", "detail": "" if ok else (r.text[:200] if r is not None else "network error")}
    # Not configured: queue + provide tap-to-send link
    _log(user.id, "whatsapp", symbol, message, "queued")
    import urllib.parse
    return {"channel": "whatsapp", "status": "queued", "detail": "Twilio not configured in .env — notification queued and logged.",
            "wa_me_link": f"https://wa.me/{number.lstrip('+')}?text={urllib.parse.quote(message)}"}


def notify_user(user, message, symbol=""):
    results = []
    if getattr(user, "telegram_chat_id", ""):
        results.append(send_telegram(user, message, symbol))
    if getattr(user, "whatsapp_number", ""):
        results.append(send_whatsapp(user, message, symbol))
    return results


def get_telegram_chat_id():
    """Helper: after user messages your bot, returns recent chat ids."""
    if not TELEGRAM_BOT_TOKEN:
        return {"error": "TELEGRAM_BOT_TOKEN not set in .env"}
    try:
        r = requests.get(f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/getUpdates", timeout=15)
        updates = r.json().get("result", [])
        chats = []
        for u in updates:
            msg = u.get("message") or {}
            chat = msg.get("chat") or {}
            if chat.get("id"):
                chats.append({"chat_id": str(chat["id"]), "username": chat.get("username", ""), "text": msg.get("text", "")})
        return {"chats": chats}
    except Exception as e:
        return {"error": str(e)}
