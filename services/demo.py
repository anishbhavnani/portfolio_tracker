"""Demo mode: one shared visitor account, so the app opens without a login page (config.REQUIRE_LOGIN=false)."""
import secrets

from db.auth import hash_pw
from db.database import get_session
from db.models import User, PortfolioItem, WishlistItem

DEMO_EMAIL = "demo@agentic-portfolio.local"
DEMO_NAME = "Demo visitor"
# Large, liquid NSE stocks across sectors, so the demo has data to show on first open.
DEMO_WISHLIST = ["RELIANCE.NS", "TCS.NS", "HDFCBANK.NS", "INFY.NS", "ICICIBANK.NS", "SBIN.NS", "BHARTIARTL.NS", "ITC.NS"]
DEMO_PORTFOLIO = ["LT.NS", "SUNPHARMA.NS", "MARUTI.NS"]


def ensure_demo_user():
    """The demo user as {id, name, email}; created and seeded on first use. The password is random and never shown."""
    s = get_session()
    try:
        u = s.query(User).filter_by(email=DEMO_EMAIL).first()
        if u is None:
            u = User(name=DEMO_NAME, email=DEMO_EMAIL, password_hash=hash_pw(secrets.token_urlsafe(24)))
            s.add(u); s.flush()
            s.add_all([WishlistItem(user_id=u.id, symbol=x) for x in DEMO_WISHLIST])
            s.add_all([PortfolioItem(user_id=u.id, symbol=x) for x in DEMO_PORTFOLIO])
            s.commit()
        return {"id": u.id, "name": u.name, "email": u.email}
    finally:
        s.close()


def seed_new_user(user_id):
    """Start a freshly signed-up account with the demo wishlist (portfolio stays empty: it is theirs to build)."""
    s = get_session()
    try:
        if not s.query(WishlistItem).filter_by(user_id=user_id).first():
            s.add_all([WishlistItem(user_id=user_id, symbol=x) for x in DEMO_WISHLIST]); s.commit()
    finally:
        s.close()
