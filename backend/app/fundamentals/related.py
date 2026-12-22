"""Other share classes of the same company (BRAP3 ↔ BRAP4, TAEE11 ↔ TAEE3/TAEE4).

Source: the CVM FCA ticker map (`company_tickers`, same CNPJ). The FCA keeps tickers a company stopped
using (ELET3 next to AXIA3, GUAR3 next to RIAA3), so a ticker only counts if it still trades: a quote
in the last ALIVE_DAYS, from the price cache or fetched once a day per ticker."""

import logging
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.market_data.base import MarketDataError, MarketDataProvider
from app.market_data.service import store_bars
from app.models import CompanyTicker, PriceHistory

log = logging.getLogger(__name__)

ALIVE_DAYS = 10  # calendar days: covers long holidays (Carnival, year end)

# (database, ticker) → (day, trades): one provider lookup per ticker a day for tickers not cached
_checked: dict[tuple[str, str], tuple[date, bool]] = {}


@dataclass(frozen=True)
class RelatedTicker:
    ticker: str
    share_class: str  # ON | PN | UNIT


def related_tickers(
    session: Session, ticker: str, market: MarketDataProvider | None, today: date
) -> list[RelatedTicker]:
    cnpj = session.scalar(select(CompanyTicker.cnpj).where(CompanyTicker.ticker == ticker))
    if cnpj is None:
        return []
    rows = session.execute(
        select(CompanyTicker.ticker, CompanyTicker.share_class)
        .where(CompanyTicker.cnpj == cnpj, CompanyTicker.ticker != ticker)
        .order_by(CompanyTicker.ticker)
    ).all()
    return [RelatedTicker(t, c) for t, c in rows if _trades(session, t, market, today)]


def _trades(session: Session, ticker: str, market: MarketDataProvider | None, today: date) -> bool:
    since = today - timedelta(days=ALIVE_DAYS)
    last = session.scalar(select(func.max(PriceHistory.date)).where(PriceHistory.ticker == ticker))
    if last is not None and last >= since:
        return True
    key = (session.get_bind().url.render_as_string(), ticker)
    done = _checked.get(key)
    if done is not None and done[0] == today:
        return done[1]
    if market is None:
        return False
    try:
        bars = market.daily_bars([ticker], since, today).get(ticker, [])
    except MarketDataError as err:
        log.warning("quote check for %s failed: %s", ticker, err)
        return False  # not memoized: try again on the next request
    if bars:
        store_bars(session, ticker, bars, market.name)
        session.commit()
    trades = any(b.date >= since for b in bars)
    _checked[key] = (today, trades)
    return trades
