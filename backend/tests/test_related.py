from datetime import date, timedelta
from decimal import Decimal as D

from app.api.portfolio import get_market_provider
from app.main import app
from app.market_data.base import DailyBar, MarketDataError
from app.models import Company, CompanyTicker, PriceHistory

TODAY = date.today()


class FakeMarket:
    name = "fake"

    def __init__(self, quoted: dict[str, int], fail: bool = False):
        self.quoted, self.fail, self.calls = quoted, fail, []  # ticker → days since its last quote

    def daily_bars(self, tickers, start, end):
        self.calls.extend(tickers)
        if self.fail:
            raise MarketDataError("offline")
        out = {}
        for t in tickers:
            if t in self.quoted:
                d = TODAY - timedelta(days=self.quoted[t])
                out[t] = [DailyBar(d, D(10), D(10), D(1000))] if start <= d <= end else []
        return out

    def index_closes(self, symbol, start, end):
        return []


def _seed(session_factory):
    with session_factory() as s:
        s.add_all(
            [
                Company(cnpj="1", name="BRADESPAR"),
                Company(cnpj="2", name="ELETROBRAS"),
                Company(cnpj="3", name="TAESA"),
            ]
        )
        s.flush()
        s.add_all(
            [
                CompanyTicker(ticker="BRAP3", cnpj="1", share_class="ON"),
                CompanyTicker(ticker="BRAP4", cnpj="1", share_class="PN"),
                CompanyTicker(ticker="AXIA3", cnpj="2", share_class="ON"),
                CompanyTicker(ticker="ELET3", cnpj="2", share_class="ON"),  # old ticker still in the FCA
                CompanyTicker(ticker="TAEE11", cnpj="3", share_class="UNIT"),
                CompanyTicker(ticker="TAEE3", cnpj="3", share_class="ON"),
                CompanyTicker(ticker="TAEE4", cnpj="3", share_class="PN"),
            ]
        )
        # TAEE4 quoted yesterday (cache): no provider call needed
        s.add(
            PriceHistory(
                ticker="TAEE4",
                date=TODAY - timedelta(days=1),
                close=D(12),
                close_adjusted=D(12),
                source="fake",
            )
        )
        s.commit()


def _install(market):
    app.dependency_overrides[get_market_provider] = lambda: market


def test_other_share_classes_of_the_same_company(client, session_factory):
    _seed(session_factory)
    market = FakeMarket({"BRAP3": 1, "BRAP4": 1, "TAEE3": 2})
    _install(market)
    assert client.get("/api/assets/BRAP4/related").json() == [{"ticker": "BRAP3", "share_class": "ON"}]
    assert client.get("/api/assets/brap3/related").json() == [{"ticker": "BRAP4", "share_class": "PN"}]
    assert client.get("/api/assets/TAEE11/related").json() == [
        {"ticker": "TAEE3", "share_class": "ON"},
        {"ticker": "TAEE4", "share_class": "PN"},
    ]
    assert "TAEE4" not in market.calls  # fresh quote in the cache


def test_tickers_that_stopped_trading_are_hidden(client, session_factory):
    _seed(session_factory)
    market = FakeMarket({"AXIA3": 1, "ELET3": 400})
    _install(market)
    assert client.get("/api/assets/AXIA3/related").json() == []
    assert client.get("/api/assets/AXIA3/related").json() == []
    assert market.calls.count("ELET3") == 1  # checked once a day


def test_unknown_ticker_and_provider_failure(client, session_factory):
    _seed(session_factory)
    market = FakeMarket({}, fail=True)
    _install(market)
    assert client.get("/api/assets/HGLG11/related").json() == []
    assert client.get("/api/assets/XX/related").json() == []
    assert client.get("/api/assets/BRAP4/related").json() == []
    assert client.get("/api/assets/BRAP4/related").json() == []
    assert market.calls.count("BRAP3") == 2  # a failure is not memoized
