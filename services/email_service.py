"""Outgoing email over SMTP (verification codes). TLS is always on and the server certificate is checked.

send_email() returns "sent", "logged" (no SMTP_HOST configured: the message is written to the server log, for local
development) or "failed". It never raises and never puts the SMTP password in logs.
"""
import logging
import smtplib
import ssl
from email.message import EmailMessage

import config

log = logging.getLogger("track_stocks")


def email_configured() -> bool:
    return bool(config.SMTP_HOST and config.SMTP_FROM)


def send_email(to, subject, body) -> str:
    if not email_configured():
        log.warning("SMTP is not configured; email to %s not sent. Subject: %s\n%s", to, subject, body)
        return "logged"
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = config.SMTP_FROM, to, subject
    msg.set_content(body)
    try:
        ctx = ssl.create_default_context()  # uses the CA bundle from certs.py; verification stays on
        if config.SMTP_SSL:
            server = smtplib.SMTP_SSL(config.SMTP_HOST, config.SMTP_PORT, timeout=20, context=ctx)
        else:
            server = smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT, timeout=20)
            server.starttls(context=ctx)
        with server:
            if config.SMTP_USER:
                server.login(config.SMTP_USER, config.SMTP_PASSWORD)
            server.send_message(msg)
        return "sent"
    except Exception as e:
        log.error("Sending email to %s failed: %s", to, type(e).__name__)
        return "failed"
