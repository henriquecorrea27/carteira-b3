"""Map of the funds and BDRs listed on B3 (monthly, with the CVM ingestion).

1. B3 lists every listed fund by type (FII, FIAGRO, FI-Infra, FIP, FIDC, ETF, ETF-RF) and every BDR.
2. The fund detail gives the official ticker and CNPJ — fetched once for a new fund and every
   DETAIL_MAX_AGE after, in parallel (the first run is about 900 requests).
3. The CVM monthly reports (joined by CNPJ) give segment, equity, NAV per share and what the fund holds
   (→ TIJOLO / PAPEL / FOF / HIBRIDO).
4. Portfolio assets found here get the right class (a class the user set by hand is kept), the sector
   label and a clean name.
A type whose list fails keeps its stored rows; nothing is removed because of a failed fetch."""

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.parallel import fetch_all
from app.fundamentals import cvm_files
from app.funds import cvm_reports
from app.funds.b3_source import B3FundsSource, EmptyListError, FundsSourceError
from app.funds.classify import (
    B3_TYPES,
    ETF_KINDS,
    FIAGRO_KINDS,
    SMALL_TYPES,
    FundKind,
    etf_category,
    sector_label,
)
from app.market_data.service import record_status
from app.models import Asset, Bdr, ListedFund
from app.portfolio.tickers import BDR_SUFFIXES
from app.portfolio.types import AssetClass

log = logging.getLogger(__name__)
SOURCE_STATUS = "b3_funds"
DETAIL_MAX_AGE = timedelta(days=180)
DETAIL_WORKERS = 4

# The portfolio has four classes: every listed fund that is not an ETF is shown with the FIIs (the kind
# and the sector label tell them apart)
ASSET_CLASS = {kind: AssetClass.ETF if kind in ETF_KINDS else AssetClass.FII for kind in FundKind}


@dataclass
class FundsSyncResult:
    funds: int = 0
    details: int = 0
    reports: int = 0
    bdrs: int = 0
    assets: int = 0
    errors: list[str] = field(default_factory=list)


def sync_funds(
    session: Session,
    source: B3FundsSource | None = None,
    today: date | None = None,
    raw: Path | None = None,
    download: bool = True,
) -> FundsSyncResult:
    today = today or date.today()
    raw = raw or cvm_files.RAW_DIR
    source = source or B3FundsSource()
    result = FundsSyncResult()

    for kind in FundKind:
        try:
            rows = source.list_funds(B3_TYPES[kind])
        except EmptyListError as err:
            if kind not in SMALL_TYPES:
                result.errors.append(f"lista de {B3_TYPES[kind]} da B3: {err}")
            continue  # stored rows kept either way
        except FundsSourceError as err:
            result.errors.append(f"lista de {B3_TYPES[kind]} da B3: {err}")
            continue
        _store_list(session, kind, rows)
        result.funds += len(rows)
    session.commit()

    result.details = _fetch_details(session, source, today, result.errors)
    session.commit()

    if download:
        result.errors += cvm_files.download_all(today, raw_dir=raw, files=cvm_files.fund_files(today))
    try:
        result.reports = _apply_reports(session, cvm_reports.load_reports(raw))
    except Exception as err:  # noqa: BLE001 — a CVM layout change must not stop the B3 part
        session.rollback()
        log.exception("failed to read the CVM fund reports")
        result.errors.append(f"informes mensais da CVM: {err}")
    _apply_categories(session)
    session.commit()

    try:
        result.bdrs = _store_bdrs(session, source.list_bdrs())
    except FundsSourceError as err:
        result.errors.append(f"lista de BDRs da B3: {err}")
    session.commit()

    result.assets = enrich_assets(session)
    record_status(session, SOURCE_STATUS, not result.errors, "; ".join(result.errors) or None)
    session.commit()
    return result


def _store_list(session: Session, kind: FundKind, rows) -> None:
    stored = {f.acronym: f for f in session.scalars(select(ListedFund).where(ListedFund.kind == kind))}
    seen = set()
    for row in rows:
        if row.acronym in seen:
            continue
        seen.add(row.acronym)
        fund = stored.get(row.acronym)
        if fund is None:
            fund = ListedFund(kind=kind.value, acronym=row.acronym, ticker=f"{row.acronym}11", name=row.name)
            session.add(fund)
        fund.b3_id = row.b3_id
        fund.name = row.name
        fund.listed = True
    for acronym, fund in stored.items():
        if acronym not in seen:
            fund.listed = False


def _fetch_details(session: Session, source, today: date, errors: list[str]) -> int:
    due = [
        f
        for f in session.scalars(select(ListedFund).where(ListedFund.listed.is_(True)))
        if f.b3_id is not None and (f.detail_checked is None or today - f.detail_checked >= DETAIL_MAX_AGE)
    ]
    by_key = {(f.kind, f.acronym): f for f in due}

    def fetch(key: tuple[str, str]):
        fund = by_key[key]
        return source.fund_detail(B3_TYPES[FundKind(fund.kind)], fund.b3_id, fund.acronym)

    fetched = fetch_all(fetch, by_key, workers=DETAIL_WORKERS)
    failed = 0
    for key, detail in fetched.items():
        if isinstance(detail, Exception):
            failed += 1
            continue
        fund = by_key[key]
        fund.ticker = detail.ticker
        fund.cnpj = detail.cnpj or fund.cnpj
        fund.classification = detail.classification
        fund.name = detail.name or fund.name
        fund.detail_checked = today
    if failed:
        errors.append(f"detalhe de {failed} fundo(s) na B3 falhou (tentado de novo na próxima vez)")
    return len(fetched) - failed


def _apply_reports(session: Session, reports: dict[str, cvm_reports.FundReport]) -> int:
    applied = 0
    for fund in session.scalars(select(ListedFund).where(ListedFund.kind.in_([FundKind.FII, *FIAGRO_KINDS]))):
        report = reports.get(fund.cnpj or "")
        if report is None:
            continue
        fund.report_date = report.report_date
        fund.segment = report.segment
        fund.management = report.management
        fund.audience = report.audience
        fund.equity = report.equity
        fund.shares = report.shares
        fund.nav_per_share = report.nav_per_share
        fund.share_real_estate = report.share_real_estate
        fund.share_credit = report.share_credit
        fund.share_funds = report.share_funds
        fund.subtype = report.subtype
        applied += 1
    return applied


def _apply_categories(session: Session) -> None:
    for fund in session.scalars(select(ListedFund).where(ListedFund.kind.in_(ETF_KINDS))):
        fund.subtype = etf_category(FundKind(fund.kind), fund.name)


def _store_bdrs(session: Session, rows) -> int:
    stored = {b.root: b for b in session.scalars(select(Bdr))}
    seen = set()
    for row in rows:
        if row.root in seen:
            continue
        seen.add(row.root)
        bdr = stored.get(row.root) or Bdr(root=row.root)
        bdr.name = row.name
        bdr.code_cvm = row.code_cvm
        bdr.type_bdr = row.type_bdr
        bdr.category = row.category
        bdr.listed = True
        session.add(bdr)
    for root, bdr in stored.items():
        if root not in seen:
            bdr.listed = False
    return len(seen)


def _needs_name(name: str | None) -> bool:
    return not name or "�" in name  # empty or broken accents (latin-1 read as UTF-8 in an import)


def fund_for_ticker(session: Session) -> Callable[[str], ListedFund | None]:
    """Lookup by ticker; with two rows for a ticker (a fund relisted as a new class) the listed one wins."""
    funds: dict[str, ListedFund] = {}
    for f in session.scalars(select(ListedFund).order_by(ListedFund.listed, ListedFund.id)):
        funds[f.ticker] = f
    return funds.get


def enrich_assets(session: Session) -> int:
    """Class, sector and name of the portfolio's funds and BDRs. Returns how many assets matched."""
    find = fund_for_ticker(session)
    bdrs = {b.root: b for b in session.scalars(select(Bdr))}
    matched = 0
    for asset in session.scalars(select(Asset)):
        fund = find(asset.ticker)
        if fund is not None:
            asset_class = ASSET_CLASS[FundKind(fund.kind)]
            asset.sector = sector_label(fund.kind, fund.subtype, fund.segment)
            name = fund.name
        elif asset.ticker.endswith(BDR_SUFFIXES) and asset.ticker[:4] in bdrs:
            bdr = bdrs[asset.ticker[:4]]
            asset_class = AssetClass.BDR
            asset.sector = "BDR de ETF" if bdr.type_bdr == "DRE" else "BDR"
            name = bdr.name
        else:
            continue
        matched += 1
        if _needs_name(asset.name):
            asset.name = name
        if not asset.class_confirmed:
            asset.asset_class = asset_class.value
            asset.class_confirmed = True
    return matched
