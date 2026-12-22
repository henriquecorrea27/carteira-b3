"""B3 listed funds and BDRs (public, undocumented — the pages of sistemaswebb3-listados.b3.com.br).
Real responses are saved and described in tests/fixtures/b3_funds/README.md.

Funds:  GET .../fundsListedProxy/Search/GetListFunds/{base64 {"language","typeFund","pageNumber","pageSize"}}
        → {"page": {totalRecords, totalPages}, "results": [{id, acronym, fundName, tradingName}]}
        GET .../fundsListedProxy/Search/GetDetailFund/{base64 {"language","idFNET","idCEM","typeFund"}}
        → {tradingCode ("HGLG11", null for some ETF-RF), cnpj (digits), classification, fundName, …}
BDRs:   GET .../listedCompaniesProxy/CompanyCall/GetCompaniesBDR/{base64 {"language","pageNumber","pageSize"}}
        → {"page": …, "results": [{issuingCompany (root), companyName, codeCVM, typeBDR,
           describleCategoryBVMF}]}

Both endpoints sometimes answer 200 with nothing (zero records for a type that has hundreds, an empty
page in the middle of a list, an empty detail) and work on the next try. So every empty answer is retried
(RETRIES), and a list is only accepted when it has page.totalRecords rows: a partial list would mark the
missing funds as no longer listed."""

import base64
import json
import re
import time
from dataclasses import dataclass

import httpx

FUNDS_URL = "https://sistemaswebb3-listados.b3.com.br/fundsListedProxy/Search/{}/{}"
BDR_URL = "https://sistemaswebb3-listados.b3.com.br/listedCompaniesProxy/CompanyCall/GetCompaniesBDR/{}"
PAGE_SIZE = 120
RETRIES = 3
_TICKER = re.compile(r"^[A-Z0-9]{4}\d{2}$")


class FundsSourceError(Exception):
    pass


class EmptyListError(FundsSourceError):
    """The first page stayed empty after the retries (a real failure, or a type with no funds)."""


@dataclass(frozen=True)
class FundRow:
    b3_id: int
    acronym: str
    name: str


@dataclass(frozen=True)
class FundDetail:
    ticker: str
    cnpj: str | None
    classification: str | None
    name: str | None


@dataclass(frozen=True)
class BdrRow:
    root: str
    name: str
    code_cvm: str | None
    type_bdr: str | None
    category: str | None


def _token(payload: dict) -> str:
    return base64.b64encode(json.dumps(payload, separators=(",", ":")).encode()).decode()


def _text(value) -> str | None:
    return value.strip() or None if isinstance(value, str) else None


def _page(payload: dict) -> tuple[int, int]:
    page = payload.get("page") or {}
    return int(page.get("totalPages") or 0), int(page.get("totalRecords") or 0)


def parse_list(payload: dict) -> tuple[list[FundRow], int, int]:
    """Rows, total pages, total records."""
    rows = [
        FundRow(int(r["id"]), r["acronym"].strip().upper(), (r.get("fundName") or r["acronym"]).strip())
        for r in payload.get("results") or []
        if r.get("acronym")
    ]
    return rows, *_page(payload)


def parse_detail(payload: dict, acronym: str) -> FundDetail:
    code = _text(payload.get("tradingCode"))
    cnpj = re.sub(r"\D", "", payload.get("cnpj") or "") or None
    return FundDetail(
        ticker=code.upper() if code and _TICKER.match(code.upper()) else f"{acronym}11",
        cnpj=cnpj,
        classification=_text(payload.get("classification")),
        name=_text(payload.get("fundName")),
    )


def parse_bdrs(payload: dict) -> tuple[list[BdrRow], int, int]:
    rows = [
        BdrRow(
            root=r["issuingCompany"].strip().upper(),
            name=(r.get("companyName") or r["issuingCompany"]).strip(),
            code_cvm=_text(r.get("codeCVM")),
            type_bdr=_text(r.get("typeBDR")),
            category=_text(r.get("describleCategoryBVMF")),
        )
        for r in payload.get("results") or []
        if r.get("issuingCompany")
    ]
    return rows, *_page(payload)


class B3FundsSource:
    name = "b3"

    def __init__(self, client: httpx.Client | None = None, pause: float = 1.0):
        self._client = client or httpx.Client(timeout=30, headers={"User-Agent": "Mozilla/5.0"})
        self._pause = pause

    def _get(self, url: str) -> dict:
        try:
            response = self._client.get(url)
        except httpx.HTTPError as err:
            raise FundsSourceError(f"B3 indisponível: {err}") from err
        if response.status_code != 200:
            raise FundsSourceError(f"B3 respondeu {response.status_code}")
        try:
            payload = response.json()
        except ValueError as err:
            raise FundsSourceError("resposta inesperada da B3") from err
        if not isinstance(payload, dict):
            raise FundsSourceError("formato inesperado da B3")
        return payload

    def _retrying(self, fetch, empty: str):
        """`fetch()` until it returns something (empty answers and failures are retried)."""
        error: FundsSourceError | None = None
        for attempt in range(RETRIES):
            if attempt:
                time.sleep(self._pause)
            try:
                result = fetch()
            except FundsSourceError as err:
                error = err
                continue
            if result:
                return result
        raise error or FundsSourceError(empty)

    def _pages(self, url_for, parse, what: str) -> list:
        """Every page, each retried when empty; the row count must match the total B3 announces."""

        def page(number: int):
            def fetch():
                rows, pages, total = parse(self._get(url_for(number)))
                return (rows, pages, total) if rows else None

            return self._retrying(fetch, f"B3 devolveu a lista de {what} vazia")

        try:
            rows, pages, total = page(1)
        except FundsSourceError as err:
            if str(err).endswith("vazia"):
                raise EmptyListError(str(err)) from err
            raise
        for number in range(2, pages + 1):
            rows = rows + page(number)[0]
        if len(rows) < total:
            raise FundsSourceError(f"B3 devolveu a lista de {what} incompleta ({len(rows)} de {total})")
        return rows

    def list_funds(self, b3_type: str) -> list[FundRow]:
        def url(page: int) -> str:
            body = {"language": "pt-br", "typeFund": b3_type, "pageNumber": page, "pageSize": PAGE_SIZE}
            return FUNDS_URL.format("GetListFunds", _token(body))

        return self._pages(url, parse_list, b3_type)

    def fund_detail(self, b3_type: str, b3_id: int, acronym: str) -> FundDetail:
        body = {"language": "pt-br", "idFNET": str(b3_id), "idCEM": acronym, "typeFund": b3_type}
        url = FUNDS_URL.format("GetDetailFund", _token(body))
        return parse_detail(self._retrying(lambda: self._get(url), f"B3 sem detalhe para {acronym}"), acronym)

    def list_bdrs(self) -> list[BdrRow]:
        def url(page: int) -> str:
            return BDR_URL.format(_token({"language": "pt-br", "pageNumber": page, "pageSize": PAGE_SIZE}))

        return self._pages(url, parse_bdrs, "BDRs")
