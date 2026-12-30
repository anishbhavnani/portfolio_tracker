"""Database models. All fetched data is persisted here for reuse across users / future reference."""
from datetime import datetime, timezone
from sqlalchemy import Column, Integer, String, Float, DateTime, Text, ForeignKey, JSON, UniqueConstraint
from sqlalchemy.orm import declarative_base

Base = declarative_base()


def utcnow():
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True)
    name = Column(String(120), nullable=False)
    email = Column(String(255), unique=True, nullable=False, index=True)
    password_hash = Column(String(255), nullable=False)
    whatsapp_number = Column(String(32), default="")   # E.164 e.g. +919876543210
    telegram_chat_id = Column(String(64), default="")
    telegram_username = Column(String(64), default="")
    created_at = Column(DateTime(timezone=True), default=utcnow)


class PortfolioItem(Base):
    __tablename__ = "portfolio_items"
    __table_args__ = (UniqueConstraint("user_id", "symbol", name="uq_user_symbol"),)
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    symbol = Column(String(32), nullable=False, index=True)  # normalised e.g. RELIANCE.NS / AAPL
    company_name = Column(String(255), default="")
    added_at = Column(DateTime(timezone=True), default=utcnow)


class WishlistItem(Base):
    """Stocks a user is watching (not held). Shown with a decision, confidence and chart on the Wishlist page."""
    __tablename__ = "wishlist_items"
    __table_args__ = (UniqueConstraint("user_id", "symbol", name="uq_wishlist_user_symbol"),)
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    symbol = Column(String(32), nullable=False, index=True)
    added_at = Column(DateTime(timezone=True), default=utcnow)


class StockListing(Base):
    """Listed Indian equities the app accepts. Seeded from assets/nse_equities.csv (NSE); BSE stocks are added when
    Yahoo search finds them. Every search, stock page and portfolio add is checked against this table first."""
    __tablename__ = "stock_listings"
    id = Column(Integer, primary_key=True)
    symbol = Column(String(32), unique=True, nullable=False, index=True)  # Yahoo form, e.g. RELIANCE.NS / 500325.BO
    code = Column(String(32), nullable=False, index=True)                 # trading code, e.g. RELIANCE
    name = Column(String(255), nullable=False, default="")
    exchange = Column(String(8), nullable=False, default="NSE")           # NSE | BSE
    isin = Column(String(16), default="")
    source = Column(String(16), default="nse_list")                       # nse_list | yahoo


class EmailVerification(Base):
    """Pending / done email verification for accounts created by sign-up. No row = account made before verification
    existed (or the demo account): treated as verified. Only a hash of the code is stored. Times are naive UTC."""
    __tablename__ = "email_verifications"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), unique=True, nullable=False, index=True)
    code_hash = Column(String(64), default="")
    expires_at = Column(DateTime)
    sent_at = Column(DateTime)
    attempts = Column(Integer, default=0)       # wrong codes entered for the current code
    verified_at = Column(DateTime)


class AuthAttempt(Base):
    """Login / sign-up attempts, for rate limiting (see db/auth.py). Times are naive UTC (SQLite drops time zones)."""
    __tablename__ = "auth_attempts"
    id = Column(Integer, primary_key=True)
    kind = Column(String(16), nullable=False, index=True)   # login | signup
    email = Column(String(255), default="", index=True)
    ip = Column(String(64), default="", index=True)
    ok = Column(Integer, default=0)                          # 1 = succeeded
    created_at = Column(DateTime, nullable=False, index=True)


class PriceHistory(Base):
    __tablename__ = "price_history"
    __table_args__ = (UniqueConstraint("symbol", "trade_date", name="uq_sym_date"),)
    id = Column(Integer, primary_key=True)
    symbol = Column(String(32), index=True)
    trade_date = Column(String(16))  # YYYY-MM-DD
    open = Column(Float); high = Column(Float); low = Column(Float); close = Column(Float); volume = Column(Float)


class NewsArticle(Base):
    __tablename__ = "news_articles"
    id = Column(Integer, primary_key=True)
    symbol = Column(String(32), index=True)
    category = Column(String(48), index=True)  # stock|industry|geopolitical|peer|supplier_customer|cross_industry
    title = Column(Text)
    url = Column(String(1024), default="")
    source = Column(String(255), default="")
    published_at = Column(String(64), default="")
    summary = Column(Text, default="")
    sentiment = Column(Float, default=0.0)      # -1..1
    impact_score = Column(Float, default=0.0)   # -1..1 weighted
    fetched_at = Column(DateTime(timezone=True), default=utcnow)


class InsiderTx(Base):
    """Owner / insider / institutional shareholding transactions."""
    __tablename__ = "insider_transactions"
    id = Column(Integer, primary_key=True)
    symbol = Column(String(32), index=True)
    holder_name = Column(String(255), default="")
    holder_type = Column(String(64), default="")  # insider|institution|major_holder
    transaction_type = Column(String(32), default="")  # Buy|Sell|...
    shares = Column(Float, default=0)
    pct_after = Column(Float, default=0)
    reason = Column(Text, default="")
    transaction_date = Column(String(32), default="")


class FundamentalSnapshot(Base):
    __tablename__ = "fundamentals"
    id = Column(Integer, primary_key=True)
    symbol = Column(String(32), index=True)
    snapshot_date = Column(String(16))
    data = Column(JSON, default=dict)
    fetched_at = Column(DateTime(timezone=True), default=utcnow)


class Analysis(Base):
    """Final + per-agent reports for a symbol. Reused for all users while fresh (TTL)."""
    __tablename__ = "analyses"
    id = Column(Integer, primary_key=True)
    symbol = Column(String(32), index=True)
    company_name = Column(String(255), default="")
    current_price = Column(Float, default=0)
    currency = Column(String(16), default="")
    direction = Column(String(16), default="SIDEWAYS")  # UP|DOWN|SIDEWAYS
    predicted_price_30d = Column(Float, default=0)
    predicted_price_90d = Column(Float, default=0)
    expected_return_pct_30d = Column(Float, default=0)
    expected_return_pct_90d = Column(Float, default=0)
    target_date_30d = Column(String(16), default="")
    target_date_90d = Column(String(16), default="")
    confidence = Column(Float, default=0)  # 0..1
    recommendation = Column(String(64), default="HOLD")
    summary = Column(Text, default="")            # Portfolio Strategy Expert final summary
    why_moved = Column(JSON, default=list)         # [{date, move_pct, likely_reason, news_title}]
    score_breakdown = Column(JSON, default=dict)   # component scores -1..1 / weights
    technicals = Column(JSON, default=dict)
    fundamentals = Column(JSON, default=dict)
    risks = Column(JSON, default=list)
    agent_reports = Column(JSON, default=dict)     # {market_intelligence, technical, fundamental, risk, portfolio_strategy}
    catalysts = Column(JSON, default=list)
    generated_by = Column(String(64), default="crewai")  # crewai | fallback-engine
    analyzed_at = Column(DateTime(timezone=True), default=utcnow, index=True)


class NotificationLog(Base):
    __tablename__ = "notifications"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), index=True)
    channel = Column(String(16))  # telegram|whatsapp
    symbol = Column(String(32), default="")
    message = Column(Text)
    status = Column(String(32), default="queued")  # sent|queued|failed
    sent_at = Column(DateTime(timezone=True), default=utcnow)
