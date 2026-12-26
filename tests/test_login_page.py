"""Login page (REQUIRE_LOGIN=true): sign-up hidden, arithmetic human check, no technical details on failure. Network-free."""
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
    from db.auth import signup
    signup("Login Tester", "tester@example.com", "correct-horse")
    return engine


def _app():
    from streamlit.testing.v1 import AppTest
    return AppTest.from_file(APP, default_timeout=60).run()


def _submit(at, email, pw, answer):
    at.text_input[0].set_value(email)
    at.text_input[1].set_value(pw)
    at.text_input[2].set_value(str(answer))
    at.button[0].click().run()
    return at


def test_signup_hidden_and_human_check_enforced(file_db):
    at = _app()
    assert [t.label for t in at.tabs] == []  # no "Create account" tab
    assert [b.label for b in at.button] == ["Sign in"]
    q1 = at.session_state["captcha"]
    assert at.text_input[2].label == f"Human check: what is {q1['question']}?"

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
