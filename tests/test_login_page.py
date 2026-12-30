"""Login / sign-up: full page (REQUIRE_LOGIN=true) and top-right dialogs (demo mode), with the picture sum check. Network-free."""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
APP = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app.py")


def test_challenge_is_simple_add_or_subtract():
    from services.human_check import new_challenge, is_correct
    for _ in range(200):
        c = new_challenge()
        a, op, b = c["question"].split(" ")
        assert op in ("+", "−") and c["answer"] == (int(a) + int(b) if op == "+" else int(a) - int(b)) >= 0
        assert is_correct(f" {c['answer']} ", c) and not is_correct(c["answer"] + 1, c)
    assert not is_correct("abc", c) and not is_correct("", c) and not is_correct("5", None)
    assert new_challenge()["id"] != new_challenge()["id"]


@pytest.fixture
def file_db(tmp_path, monkeypatch):
    """Streamlit runs the script in another thread, so use a file DB (an in-memory one is per-connection)."""
    import db.database as dbm
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    engine = create_engine(f"sqlite:///{tmp_path}/login.db", connect_args={"check_same_thread": False})
    monkeypatch.setattr(dbm, "engine", engine)
    monkeypatch.setattr(dbm, "SessionLocal", sessionmaker(bind=engine, autoflush=False, autocommit=False))
    dbm.init_db()
    import config
    monkeypatch.setattr(config, "REQUIRE_LOGIN", True)  # these tests cover the login page; demo mode (the default) has none
    monkeypatch.setattr(config, "ALLOW_SIGNUP", False)
    from db.auth import signup
    monkeypatch.setattr(config, "EMAIL_VERIFICATION", False)
    signup("Login Tester", "tester@example.com", "correct-horse")  # an already-verified account
    monkeypatch.setattr(config, "EMAIL_VERIFICATION", True)
    return engine


@pytest.fixture
def outbox(monkeypatch):
    """Capture verification emails instead of sending them. Returns the list of (to, subject, body)."""
    import services.email_verify as ev
    sent = []
    monkeypatch.setattr(ev, "send_email", lambda to, subject, body: sent.append((to, subject, body)) or "sent")
    return sent


def _code(outbox):
    import re
    return re.search(r"code is: (\d{6})", outbox[-1][2]).group(1)


def _app():
    from streamlit.testing.v1 import AppTest
    return AppTest.from_file(APP, default_timeout=60).run()


def _submit(at, email, pw, answer):
    at.text_input[0].set_value(email)
    at.text_input[1].set_value(pw)
    at.text_input[2].set_value(str(answer))
    at.button(key="li_submit").click().run()
    return at


def test_signup_hidden_and_human_check_enforced(file_db):
    at = _app()
    assert [t.label for t in at.tabs] == []  # no "Create account" tab
    assert [b.label for b in at.button] == ["↻ New question", "Sign in"]
    q1 = at.session_state["captcha"]
    assert at.text_input[2].label == "Your answer" and len(at.get("imgs")) == 1  # the question is only shown as a picture
    page = " ".join(str(m.value) for m in at.markdown) + " ".join(t.label + str(t.placeholder) for t in at.text_input)
    assert q1["question"] not in page and q1["question"].replace("−", "-") not in page

    _submit(at, "tester@example.com", "correct-horse", q1["answer"] + 1)  # right password, wrong sum
    assert "user" not in at.session_state
    assert [e.value for e in at.error] == ["The human-check answer is wrong. Please solve the new question."]
    q2 = at.session_state["captcha"]
    assert q2["id"] != q1["id"] and at.text_input[2].value == ""  # fresh question, empty box

    _submit(at, "tester@example.com", "wrong-password", q2["answer"])
    assert "user" not in at.session_state and [e.value for e in at.error] == ["Invalid email or password."]

    q3 = at.session_state["captcha"]
    _submit(at, "tester@example.com", "correct-horse", q3["answer"])
    assert at.session_state["user"]["email"] == "tester@example.com"


def test_unexpected_login_error_shows_no_technical_details(file_db, monkeypatch):
    import db.auth
    monkeypatch.setattr(db.auth, "login", lambda e, p: (_ for _ in ()).throw(RuntimeError("OperationalError: secret DB path")))
    at = _app()
    _submit(at, "tester@example.com", "correct-horse", at.session_state["captcha"]["answer"])
    assert "user" not in at.session_state
    assert [e.value for e in at.error] == ["Sign-in is unavailable right now. Please try again later."]
    assert not at.exception  # nothing technical rendered in the page
    page = " ".join(str(m.value) for m in at.markdown)
    assert "OperationalError" not in page and "secret DB path" not in page


def test_signup_tab_returns_when_enabled(file_db, monkeypatch):
    import config
    monkeypatch.setattr(config, "ALLOW_SIGNUP", True)
    at = _app()
    assert [t.label for t in at.tabs] == ["🔐 Sign in", "✨ Create account"]


def test_demo_mode_opens_landing_without_login(file_db, monkeypatch):
    import config
    monkeypatch.setattr(config, "REQUIRE_LOGIN", False)
    at = _app()
    assert not at.exception and "captcha" not in at.session_state
    assert at.session_state["user"]["email"] == "demo@agentic-portfolio.local"
    page = " ".join(str(m.value) for m in at.markdown)
    assert "Agentic Portfolio" in page and "Meet the agent team" in page and "not financial advice" in page
    from services.demo import DEMO_WISHLIST, DEMO_PORTFOLIO, ensure_demo_user
    from db.database import get_session
    from db.models import WishlistItem, PortfolioItem
    uid = ensure_demo_user()["id"]  # second call reuses the same user and does not seed twice
    s = get_session()
    try:
        assert [w.symbol for w in s.query(WishlistItem).filter_by(user_id=uid).order_by(WishlistItem.id)] == DEMO_WISHLIST
        assert [p.symbol for p in s.query(PortfolioItem).filter_by(user_id=uid).order_by(PortfolioItem.id)] == DEMO_PORTFOLIO
    finally:
        s.close()


def test_demo_mode_signup_from_top_right(file_db, monkeypatch, outbox):
    import config
    monkeypatch.setattr(config, "REQUIRE_LOGIN", False); monkeypatch.setattr(config, "ALLOW_SIGNUP", True)
    at = _app()
    assert at.session_state["user"]["guest"] is True
    assert [b.label for b in at.button][:2] == ["Log in", "Sign up"]
    at.button(key="open_signup").click().run()
    assert at.session_state["auth_dialog"] == "signup" and not at.exception
    at.text_input(key="su_name").set_value("New Person")
    at.text_input(key="su_email").set_value("new@example.com")
    at.text_input(key="su_pw").set_value("long-password")
    at.text_input(key="su_pw2").set_value("long-password")
    at.checkbox(key="su_agree").check()
    q = at.session_state["captcha_signup"]
    at.text_input(key=f"captcha_signup_{q['id']}").set_value(str(q["answer"] + 1))
    at.button(key="su_submit").click().run()
    assert at.session_state["user"]["guest"] is True
    assert [e.value for e in at.error] == ["The human-check answer is wrong. Please solve the new question."]
    q = at.session_state["captcha_signup"]
    at.text_input(key=f"captcha_signup_{q['id']}").set_value(str(q["answer"]))
    at.button(key="su_submit").click().run()
    # account created, but not logged in until the emailed code is entered
    assert at.session_state["user"]["guest"] is True and at.session_state["auth_dialog"] == "verify"
    assert len(outbox) == 1 and outbox[0][0] == "new@example.com" and not at.exception
    pending = at.session_state["pending_verify"]
    from services.email_verify import needs_verification, check_code
    assert needs_verification(pending["id"])
    assert check_code(pending["id"], "000000" if _code(outbox) != "000000" else "111111")[0] is False
    assert check_code(pending["id"], _code(outbox)) == (True, "") and not needs_verification(pending["id"])
    from db.models import User
    from db.database import get_session
    s = get_session()
    try:
        u = s.query(User).filter_by(email="new@example.com").one()
        u = {"id": u.id}
    finally:
        s.close()
    from services.demo import DEMO_WISHLIST
    from db.database import get_session
    from db.models import WishlistItem
    s = get_session()
    try:
        assert [w.symbol for w in s.query(WishlistItem).filter_by(user_id=u["id"]).order_by(WishlistItem.id)] == DEMO_WISHLIST
    finally:
        s.close()


def test_logged_in_menu_and_logout(file_db, monkeypatch):
    import config
    from streamlit.testing.v1 import AppTest
    monkeypatch.setattr(config, "REQUIRE_LOGIN", False)
    at = AppTest.from_file(APP, default_timeout=60)
    at.session_state["user"] = {"id": 1, "name": "Login Tester", "email": "tester@example.com", "guest": False}
    at.run()
    assert not at.exception and "Log in" not in [b.label for b in at.button]
    at.button(key="logout").click().run()
    assert at.session_state["user"]["guest"] is True  # back to the shared demo account


def test_challenge_image_is_a_distorted_png():
    from PIL import Image
    import io
    from services.human_check import new_challenge, challenge_image
    c = new_challenge()
    png = challenge_image(c)
    img = Image.open(io.BytesIO(png))
    assert img.format == "PNG" and img.size == (340, 84)
    assert c["question"].encode() not in png and str(c["answer"]).encode() not in png[:64]  # no text chunk with the sum
    assert challenge_image(c) != png  # random distortion: each drawing differs


def test_new_question_button_swaps_the_picture(file_db):
    at = _app()
    q1 = at.session_state["captcha"]
    at.button(key="captcha_new").click().run()
    assert at.session_state["captcha"]["id"] != q1["id"] and at.text_input[2].value == ""


def test_unverified_account_must_enter_code_before_login(file_db, monkeypatch, outbox):
    import config
    from streamlit.testing.v1 import AppTest
    from db.auth import signup
    monkeypatch.setattr(config, "REQUIRE_LOGIN", True)
    u, _ = signup("Unverified", "unverified@example.com", "long-password")
    at = _app()
    _submit(at, "unverified@example.com", "long-password", at.session_state["captcha"]["answer"])
    assert "user" not in at.session_state and at.session_state["pending_verify"]["id"] == u.id and len(outbox) == 1
    at = AppTest.from_file(APP, default_timeout=60)  # fresh tree (AppTest keeps replaced widgets around otherwise)
    at.session_state["pending_verify"] = {"id": u.id, "name": "Unverified", "email": "unverified@example.com"}
    at.run()
    at.text_input(key="vf_code_0").set_value("12345x")
    at.button(key="vf_submit").click().run()
    assert "user" not in at.session_state and "wrong" in at.error[0].value
    at.text_input(key="vf_code_1").set_value(_code(outbox))
    at.button(key="vf_submit").click().run()
    assert at.session_state["user"]["email"] == "unverified@example.com" and at.session_state["user"]["guest"] is False


def test_verification_code_rules(file_db, monkeypatch, outbox):
    import config
    from db.auth import signup
    import services.email_verify as ev
    u, _ = signup("Rules", "rules@example.com", "long-password")
    assert ev.send_code(u.id, u.email)[0] == "sent"
    assert ev.send_code(u.id, u.email)[0] == "wait" and len(outbox) == 1  # resend cooldown
    code = _code(outbox)
    wrong = "000000" if code != "000000" else "111111"
    for _ in range(ev.MAX_TRIES):
        assert ev.check_code(u.id, wrong)[0] is False
    assert ev.check_code(u.id, code) == (False, "Too many wrong codes. Please ask for a new code.")  # burned after 5 tries
    s_now = ev._now
    monkeypatch.setattr(ev, "_now", lambda: s_now() + __import__("datetime").timedelta(seconds=ev.RESEND_SECONDS + 1))
    assert ev.send_code(u.id, u.email)[0] == "sent"
    monkeypatch.setattr(ev, "_now", lambda: s_now() + __import__("datetime").timedelta(minutes=config.VERIFY_CODE_MINUTES + 5))
    assert ev.check_code(u.id, _code(outbox)) == (False, "This code has expired. Please ask for a new code.")
    from db.database import get_session
    from db.models import EmailVerification
    s = get_session()
    try:
        assert _code(outbox) not in s.query(EmailVerification).filter_by(user_id=u.id).one().code_hash  # only a hash is stored
    finally:
        s.close()


def test_login_lock_after_repeated_failures(file_db, monkeypatch):
    import config
    from db.auth import login, login_lock_minutes
    monkeypatch.setattr(config, "LOGIN_MAX_FAILURES", 3); monkeypatch.setattr(config, "LOGIN_LOCK_MINUTES", 15)
    for _ in range(3):
        assert login("tester@example.com", "nope", "1.2.3.4") == (None, "Invalid email or password.")
    assert login_lock_minutes("tester@example.com") == 15
    u, err = login("tester@example.com", "correct-horse", "5.6.7.8")  # right password, still locked
    assert u is None and err == "Too many failed sign-in attempts. Please try again in 15 minutes."
    assert login("other@example.com", "x", "9.9.9.9")[1] == "Invalid email or password."  # other emails unaffected
    import db.auth as auth
    real_now = auth._now
    monkeypatch.setattr(auth, "_now", lambda: real_now() + __import__("datetime").timedelta(minutes=16))
    assert login("tester@example.com", "correct-horse", "5.6.7.8")[0] is not None  # unlocked after the window
    assert login_lock_minutes("tester@example.com") == 0  # success cleared the failures


def test_login_lock_shown_in_app(file_db, monkeypatch):
    import config
    from db.auth import record_attempt
    monkeypatch.setattr(config, "LOGIN_MAX_FAILURES", 2)
    for _ in range(2):
        record_attempt("login", "tester@example.com", "x", ok=False)
    at = _app()
    _submit(at, "tester@example.com", "correct-horse", at.session_state["captcha"]["answer"])
    assert "user" not in at.session_state
    assert at.error[0].value.startswith("Too many failed sign-in attempts.")


def test_signup_cap_per_connection(file_db, monkeypatch):
    import config
    from db.auth import signup
    monkeypatch.setattr(config, "SIGNUP_MAX_PER_HOUR", 2)
    assert signup("A", "a1@example.com", "long-password", "1.1.1.1")[0]
    assert signup("A", "a2@example.com", "long-password", "1.1.1.1")[0]
    u, err = signup("A", "a3@example.com", "long-password", "1.1.1.1")
    assert u is None and err.startswith("Too many new accounts")
    assert signup("A", "a3@example.com", "long-password", "2.2.2.2")[0]  # a different connection is fine
