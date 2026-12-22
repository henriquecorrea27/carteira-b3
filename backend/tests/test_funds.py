import base64
import json
from datetime import date, timedelta
from decimal import Decimal as D
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select

from app.funds import service
from app.funds.b3_source import (
    B3FundsSource,
    BdrRow,
    EmptyListError,
    FundRow,
    FundsSourceError,
    parse_bdrs,
    parse_detail,
    parse_list,
)
from app.funds.classify import FundKind, composition_subtype, etf_category, sector_label
from app.funds.cvm_reports import load_reports, parse_fiagro, parse_fii
from app.models import Asset, Bdr, ListedFund

FIXTURES = Path(__file__).parent / "fixtures"
B3 = FIXTURES / "b3_funds"
CVM = FIXTURES / "cvm_funds"
TODAY = date(2026, 12, 4)


def fixture(name: str) -> dict:
    return json.loads((B3 / f"{name}.json").read_text("utf-8"))


# ---------------------------------------------------------------- B3 parsing


def test_parse_list_and_pages():
    rows, pages, total = parse_list(fixture("list_FII_p1"))
    assert (pages, total) == (177, 531)
    assert rows[0] == FundRow(
        23336, "ADSH", "AD SHOPPING FUNDO DE INVESTIMENTO IMOBILIÁRIO RESPONSABILIDADE LIMITADA"
    )
    assert parse_list(fixture("list_empty_flaky")) == ([], 0, 0)


def test_parse_detail_ticker_cnpj_and_fallback():
    hglg = parse_detail(fixture("detail_FII_HGLG"), "HGLG")
    assert (hglg.ticker, hglg.cnpj) == ("HGLG11", "11728688000147")
    assert hglg.classification == "Fundo Imobiliário / Multicategoria"
    assert parse_detail(fixture("detail_ETF_IVVB"), "IVVB").ticker == "IVVB11"  # options in the other codes
    ntb5 = parse_detail(fixture("detail_ETF-RF_NTB5"), "NTB5")  # tradingCode null
    assert (ntb5.ticker, ntb5.cnpj) == ("NTB511", "69695461000122")


def test_parse_bdrs():
    rows, pages, total = parse_bdrs(fixture("bdr_list_p1"))
    assert (pages, total) == (382, 1145)
    assert rows[0] == BdrRow("CBTC", "21SHARES BITCOIN CORE ETP", "50110", "DRE", "Commodities")


def _client(responses):
    """Serves fixtures by the decoded request body; `responses` maps a key to a list (one per call)."""
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(base64.b64decode(request.url.path.rsplit("/", 1)[1]))
        calls.append(body)
        key = (
            request.url.path.split("/")[-2],
            body.get("typeFund"),
            body.get("pageNumber"),
            body.get("idCEM"),
        )
        queue = responses[key]
        return httpx.Response(200, json=queue.pop(0) if len(queue) > 1 else queue[0])

    return httpx.Client(transport=httpx.MockTransport(handler)), calls


def _two_pages(total: int) -> dict:
    return fixture("list_FII_p1") | {"page": {"totalPages": 2, "totalRecords": total}}


def test_source_pages_and_retries_empty_answers():
    client, calls = _client(
        {
            ("GetListFunds", "FII", 1, None): [fixture("list_empty_flaky"), _two_pages(6)],
            # an empty page in the middle of the list (seen on the real site): retried too
            ("GetListFunds", "FII", 2, None): [fixture("list_empty_flaky"), fixture("list_FII_p2")],
        }
    )
    rows = B3FundsSource(client, pause=0).list_funds("FII")
    assert [r.acronym for r in rows] == ["ADSH", "AFHI", "AFHF", "ATWN", "AJFI", "ALZC"]
    assert len(calls) == 4


def test_source_empty_list_is_a_failure():
    client, _ = _client({("GetListFunds", "FIAGRO", 1, None): [fixture("list_empty_flaky")]})
    with pytest.raises(FundsSourceError, match="vazia"):
        B3FundsSource(client, pause=0).list_funds("FIAGRO")


def test_source_incomplete_list_is_a_failure():
    client, _ = _client(
        {
            ("GetListFunds", "FII", 1, None): [_two_pages(531)],
            ("GetListFunds", "FII", 2, None): [fixture("list_FII_p2")],
        }
    )
    with pytest.raises(FundsSourceError, match="incompleta \(6 de 531\)"):
        B3FundsSource(client, pause=0).list_funds("FII")


def test_source_detail_retries_an_empty_answer():
    client, calls = _client({("GetDetailFund", "FII", None, "HGLG"): [{}, fixture("detail_FII_HGLG")]})
    assert B3FundsSource(client, pause=0).fund_detail("FII", 305, "HGLG").cnpj == "11728688000147"
    assert len(calls) == 2
    client, _ = _client({("GetDetailFund", "FII", None, "HGLG"): [{}]})
    with pytest.raises(FundsSourceError, match="sem detalhe para HGLG"):
        B3FundsSource(client, pause=0).fund_detail("FII", 305, "HGLG")


# ---------------------------------------------------------------- classification


def test_composition_subtype():
    assert composition_subtype(D("0.98"), D("0"), D("0.02")) == "TIJOLO"
    assert composition_subtype(D("0"), D("0.6"), D("0.4")) == "PAPEL"  # 60% is enough
    assert composition_subtype(D("0.2"), D("0.1"), D("0.7")) == "FOF"
    assert composition_subtype(D("0"), D("0.55"), D("0.45")) == "HIBRIDO"
    assert composition_subtype(D("0"), D("0"), D("0")) is None


@pytest.mark.parametrize(
    ("kind", "name", "category"),
    [
        (FundKind.ETF, "ISHARES IBOVESPA CLASSE DE ÍNDICE - RESPONSABILIDADE LIMITADA", "ACOES"),
        (FundKind.ETF, "ISHARES S&P 500 CLASSE DE ÍNDICE EM COTAS DE CLASSES DE ÍNDICE IE", "INTERNACIONAL"),
        (
            FundKind.ETF,
            "TREND ETF BLOOMBERG CHINA CLASSE DE ÍNDICE - INVESTIMENTO NO EXTERIOR",
            "INTERNACIONAL",
        ),
        (FundKind.ETF, "HASHDEX NASDAQ BITCOIN FUNDO DE ÍNDICE", "CRIPTO"),
        (FundKind.ETF, "XP ETF IFIX FUNDO DE ÍNDICE", "FII"),
        (FundKind.ETF_RF, "BB ETF IMA-B 5 P2 FUNDO DE ÍNDICE", "RENDA_FIXA"),
        (FundKind.ETF_FII, "HEDGE BRASIL EQUITY REITS FUNDO DE ÍNDICE", "FII"),
        (FundKind.ETF_CRIPTO, "BTG PACTUAL TEVA AUVP FEAR ARBITRAGE FUNDO DE ÍNDICE", "CRIPTO"),
    ],
)
def test_etf_category(kind, name, category):
    assert etf_category(kind, name) == category


def test_sector_label():
    assert sector_label("FII", "TIJOLO", "Logística") == "Tijolo · Logística"
    assert sector_label("FII", "TIJOLO", "Multicategoria") == "Tijolo"
    assert sector_label("FII", "PAPEL", "Logística") == "Papel"  # self-declared segment ignored
    assert sector_label("FIAGRO", "PAPEL", None) == "Fiagro · Papel"
    assert sector_label("FIAGRO_FII", "TIJOLO", None) == "Fiagro · Tijolo"
    assert sector_label("ETF", "INTERNACIONAL", None) == "ETF · Internacional"
    assert sector_label("FI_INFRA", None, None) == "FI-Infra"


# ---------------------------------------------------------------- CVM monthly reports


def test_parse_fii_report():
    reports = {r.cnpj: r for r in parse_fii(CVM / "inf_mensal_fii_2026.zip")}
    hglg = reports["11728688000147"]
    assert hglg.report_date == date(2026, 10, 1)  # latest month of the fixture
    assert hglg.nav_per_share == D("165.02474631029")
    assert hglg.equity == D("7656899371.48")
    assert (hglg.segment, hglg.management, hglg.subtype) == ("Multicategoria", "Ativa", "TIJOLO")
    assert reports["16706958000132"].subtype == "PAPEL"  # KNCR, CRIs
    assert reports["37295919000160"].subtype == "FOF"  # GARE, mostly other FIIs
    mxrf = reports["97521225000125"]
    assert (mxrf.segment, mxrf.subtype) == ("Logística", "PAPEL")  # declared Logística, holds CRIs


def test_parse_fiagro_report():
    reports = {r.cnpj: r for r in parse_fiagro(CVM / "inf_mensal_fiagro_202610.zip")}
    xpca = reports["41269527000101"]
    assert xpca.nav_per_share == D("9.62")
    assert xpca.subtype == "PAPEL"
    assert round(xpca.share_credit, 3) == D("0.706")


def test_load_reports_keeps_the_latest_per_cnpj():
    reports = load_reports(CVM)
    assert reports["28548288000152"].report_date == date(2026, 9, 1)  # TRXF (B3's CNPJ)
    assert reports["63134454000175"].report_date == date(2026, 10, 1)  # another class, same ISIN root
    assert "42479593000160" in reports  # FIAGRO file read too


# ---------------------------------------------------------------- sync


class FakeSource:
    name = "fake"

    def __init__(self, lists=None, details=None, bdrs=None, fail_details=()):
        self.lists = lists or {}
        self.details = details or {}
        self.bdrs = bdrs
        self.fail_details = set(fail_details)
        self.detail_calls = []

    def list_funds(self, b3_type):
        if b3_type not in self.lists:
            raise EmptyListError("B3 devolveu a lista vazia")
        return self.lists[b3_type]

    def fund_detail(self, b3_type, b3_id, acronym):
        self.detail_calls.append(acronym)
        if acronym in self.fail_details:
            raise FundsSourceError("timeout")
        return parse_detail(fixture(self.details[acronym]), acronym)

    def list_bdrs(self):
        if self.bdrs is None:
            raise FundsSourceError("B3 devolveu a lista de BDRs vazia")
        return self.bdrs


def _source(**kwargs):
    return FakeSource(
        lists={
            "FII": [
                FundRow(305, "HGLG", "PÁTRIA LOG - FII"),
                FundRow(321, "KNCR", "KINEA RENDIMENTOS IMOBILIÁRIOS - FII"),
            ],
            "FIAGRO": [FundRow(7012, "RURA", "ITAÚ ASSET RURAL FIAGRO")],
            "ETF": [FundRow(5555, "XINA", "TREND ETF BLOOMBERG CHINA - INVESTIMENTO NO EXTERIOR")],
            "ETF-FII": [FundRow(3822, "XFIX", "TREND ETF IFIX-L CLASSE DE ÍNDICE")],
        },
        details={
            "HGLG": "detail_FII_HGLG",
            "KNCR": "detail_FII_KNCR",
            "RURA": "detail_FIAGRO_RURA",
            "XINA": "detail_ETF_XINA",
            "XFIX": "detail_ETF-FII_XFIX",
        },
        bdrs=[BdrRow("NVDC", "NVIDIA CORP", "52019", "DRN", None)],
        **kwargs,
    )


def _assets(session_factory, *rows):
    with session_factory() as s:
        s.add_all(Asset(**r) for r in rows)
        s.commit()


def test_sync_maps_funds_and_fixes_the_portfolio_assets(session_factory):
    _assets(
        session_factory,
        {"ticker": "HGLG11", "name": "P�TRIA LOG", "asset_class": "FII"},
        {"ticker": "XINA11", "name": None, "asset_class": "FII"},  # suffix 11 guessed as FII
        {"ticker": "RURA11", "name": "RURAL", "asset_class": "STOCK", "class_confirmed": True},  # user's
        {"ticker": "NVDC34", "name": None, "asset_class": "BDR"},
        {"ticker": "XFIX11", "name": "TREND IFIX", "asset_class": "FII"},  # ETF of the FII index
        {"ticker": "GALG11", "name": "GUARDIAN", "asset_class": "FII"},  # merged: not on the B3 lists
    )
    with session_factory() as s:
        result = service.sync_funds(s, _source(), TODAY, raw=CVM, download=False)
    assert (result.funds, result.details, result.bdrs, result.assets) == (5, 5, 1, 5)
    assert result.errors == [  # empty small types (FIP, FIDC, ETF-CRIPTO…) are not errors
        "lista de FI-INFRA da B3: B3 devolveu a lista vazia",
        "lista de ETF-RF da B3: B3 devolveu a lista vazia",
    ]
    with session_factory() as s:
        funds = {f.acronym: f for f in s.scalars(select(ListedFund))}
        assert (funds["HGLG"].ticker, funds["HGLG"].cnpj, funds["HGLG"].subtype) == (
            "HGLG11",
            "11728688000147",
            "TIJOLO",
        )
        assert funds["HGLG"].nav_per_share == D("165.02474631")  # NUMERIC(24, 8)
        assert funds["KNCR"].subtype == "PAPEL"
        assert funds["XINA"].subtype == "INTERNACIONAL"
        assets = {a.ticker: a for a in s.scalars(select(Asset))}
        assert (assets["HGLG11"].asset_class, assets["HGLG11"].class_confirmed) == ("FII", True)
        assert (
            assets["HGLG11"].name
            == "PÁTRIA LOG - FUNDO DE INVESTIMENTO IMOBILIÁRIO - RESPONSABILIDADE LIMITADA"
        )
        assert assets["HGLG11"].sector == "Tijolo"
        assert (assets["XINA11"].asset_class, assets["XINA11"].sector) == ("ETF", "ETF · Internacional")
        assert assets["RURA11"].asset_class == "STOCK"  # set by hand: kept
        assert assets["RURA11"].name == "RURAL"
        assert assets["RURA11"].sector == "Fiagro · Híbrido"
        assert (assets["NVDC34"].asset_class, assets["NVDC34"].name) == ("BDR", "NVIDIA CORP")
        assert (assets["XFIX11"].asset_class, assets["XFIX11"].sector) == ("ETF", "ETF · Índice de FIIs")
        assert (assets["GALG11"].asset_class, assets["GALG11"].class_confirmed) == ("FII", False)


def test_sync_is_idempotent_and_fetches_details_only_when_due(session_factory):
    source = _source(fail_details={"KNCR"})
    with session_factory() as s:
        first = service.sync_funds(s, source, TODAY, raw=CVM, download=False)
    assert first.details == 4
    assert "detalhe de 1 fundo(s) na B3 falhou (tentado de novo na próxima vez)" in first.errors
    source.detail_calls.clear()
    source.fail_details.clear()
    with session_factory() as s:
        service.sync_funds(s, source, TODAY + timedelta(days=1), raw=CVM, download=False)
        assert source.detail_calls == ["KNCR"]  # only the one that failed
        assert s.scalar(select(ListedFund).where(ListedFund.acronym == "KNCR")).cnpj == "16706958000132"
        assert len(s.scalars(select(ListedFund)).all()) == 5
    source.detail_calls.clear()
    with session_factory() as s:
        service.sync_funds(s, source, TODAY + service.DETAIL_MAX_AGE, raw=CVM, download=False)
    assert sorted(source.detail_calls) == ["HGLG", "RURA", "XFIX", "XINA"]  # due again after DETAIL_MAX_AGE


def test_failed_list_keeps_the_stored_funds(session_factory):
    with session_factory() as s:
        service.sync_funds(s, _source(), TODAY, raw=CVM, download=False)
    broken = _source()
    broken.lists.pop("FII")
    broken.bdrs = None
    with session_factory() as s:
        result = service.sync_funds(s, broken, TODAY, raw=CVM, download=False)
        assert "lista de FII da B3: B3 devolveu a lista vazia" in result.errors
        assert "lista de BDRs da B3: B3 devolveu a lista de BDRs vazia" in result.errors
        assert s.scalar(select(ListedFund).where(ListedFund.acronym == "HGLG")).listed is True
        assert s.get(Bdr, "NVDC").listed is True
    gone = _source()
    gone.lists["FII"] = [gone.lists["FII"][0]]  # KNCR left the list
    with session_factory() as s:
        service.sync_funds(s, gone, TODAY, raw=CVM, download=False)
        assert s.scalar(select(ListedFund).where(ListedFund.acronym == "KNCR")).listed is False
