"""Simple arithmetic challenge (add / subtract) shown on the login form to filter out basic bots.

The expected answer is kept server-side (Streamlit session state), never sent to the browser.
A fresh challenge is issued after every login attempt, so an answer can't be reused.
"""
import secrets


def new_challenge():
    """Returns {"id": "9f2c1a7b", "question": "7 + 5", "answer": 12}. Subtraction never goes negative.
    The id gives each challenge its own input widget, so a new question always starts with an empty box."""
    a, b, cid = secrets.randbelow(20) + 1, secrets.randbelow(20) + 1, secrets.token_hex(4)
    if secrets.randbelow(2):
        return {"id": cid, "question": f"{a} + {b}", "answer": a + b}
    a, b = max(a, b), min(a, b)
    return {"id": cid, "question": f"{a} − {b}", "answer": a - b}


def is_correct(given, challenge) -> bool:
    try:
        return challenge is not None and int(str(given).strip()) == challenge["answer"]
    except (TypeError, ValueError):
        return False
