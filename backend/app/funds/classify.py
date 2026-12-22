"""Pure classification of listed funds (no I/O).

FII / FIAGRO subtype comes from what the fund holds (CVM monthly report, fractions of Total_Investido):
the dominant group with at least DOMINANT of the portfolio names it, otherwise HIBRIDO. The CVM
"Segmento_Atuacao" is self-declared and often generic (Multicategoria, Outros) or wrong (a fund of CRIs
declared as Logística), so it is only shown next to TIJOLO.

ETF category is estimated from the B3 type (ETF-RF = fixed income) and keywords of the fund name."""

import re
from decimal import Decimal
from enum import StrEnum

DOMINANT = Decimal("0.6")


class FundKind(StrEnum):
    FII = "FII"
    FIAGRO = "FIAGRO"
    FI_INFRA = "FI_INFRA"
    FIP = "FIP"
    FIDC = "FIDC"
    ETF = "ETF"
    ETF_RF = "ETF_RF"
    ETF_FII = "ETF_FII"
    ETF_CRIPTO = "ETF_CRIPTO"
    FIAGRO_FII = "FIAGRO_FII"
    FIAGRO_FIP = "FIAGRO_FIP"


# B3 listed-funds page: typeFund of each kind (the page has no list of types; these were found by hand,
# Dec/2026 — tests/fixtures/b3_funds/README.md)
B3_TYPES = {
    FundKind.FII: "FII",
    FundKind.FIAGRO: "FIAGRO",
    FundKind.FI_INFRA: "FI-INFRA",
    FundKind.FIP: "FIP",
    FundKind.FIDC: "FIDC",
    FundKind.ETF: "ETF",
    FundKind.ETF_RF: "ETF-RF",
    FundKind.ETF_FII: "ETF-FII",
    FundKind.ETF_CRIPTO: "ETF-CRIPTO",
    FundKind.FIAGRO_FII: "FIAGRO-FII",
    FundKind.FIAGRO_FIP: "FIAGRO-FIP",
}
# Types with a handful of funds (or none): an empty answer is not an error for them
SMALL_TYPES = {
    FundKind.FIP,
    FundKind.FIDC,
    FundKind.ETF_FII,
    FundKind.ETF_CRIPTO,
    FundKind.FIAGRO_FII,
    FundKind.FIAGRO_FIP,
}
ETF_KINDS = {FundKind.ETF, FundKind.ETF_RF, FundKind.ETF_FII, FundKind.ETF_CRIPTO}
FIAGRO_KINDS = {FundKind.FIAGRO, FundKind.FIAGRO_FII, FundKind.FIAGRO_FIP}

SUBTYPE_LABELS = {
    "TIJOLO": "Tijolo",
    "PAPEL": "Papel",
    "FOF": "Fundo de fundos",
    "HIBRIDO": "Híbrido",
    "ACOES": "Ações Brasil",
    "INTERNACIONAL": "Internacional",
    "RENDA_FIXA": "Renda fixa",
    "CRIPTO": "Cripto",
    "FII": "Índice de FIIs",
}

_GENERIC_SEGMENTS = {"MULTICATEGORIA", "OUTROS"}


def composition_subtype(real_estate: Decimal, credit: Decimal, funds: Decimal) -> str | None:
    """Fractions of the invested total → TIJOLO | PAPEL | FOF | HIBRIDO (None without investments)."""
    parts = {"TIJOLO": real_estate, "PAPEL": credit, "FOF": funds}
    if sum(parts.values()) <= 0:
        return None
    name, value = max(parts.items(), key=lambda kv: kv[1])
    return name if value >= DOMINANT else "HIBRIDO"


_CRYPTO = re.compile(r"BITCOIN|ETHER|CRIPTO|CRYPTO|SOLANA|\bXRP\b")
_FII_INDEX = re.compile(r"\bIFIX\b|FUNDOS IMOBILI")
_ABROAD = re.compile(
    r"\bIE\b|EXTERIOR|S&P|NASDAQ|MSCI|CHINA|EUROPA|\bEUA\b|USA|GLOBAL|WORLD|JAP[AÃ]O|ASIA|INTERNACIONAL"
)


def etf_category(kind: FundKind, name: str) -> str:
    fixed = {FundKind.ETF_RF: "RENDA_FIXA", FundKind.ETF_FII: "FII", FundKind.ETF_CRIPTO: "CRIPTO"}
    if kind in fixed:
        return fixed[kind]
    text = name.upper()
    if _CRYPTO.search(text):
        return "CRIPTO"
    if _FII_INDEX.search(text):
        return "FII"
    if _ABROAD.search(text):
        return "INTERNACIONAL"
    return "ACOES"


def sector_label(kind: str, subtype: str | None, segment: str | None) -> str:
    """Text for the asset's sector (allocation by sector, positions table)."""
    sub = SUBTYPE_LABELS.get(subtype or "")
    if kind == FundKind.FII:
        if subtype == "TIJOLO" and segment and segment.upper() not in _GENERIC_SEGMENTS:
            return f"Tijolo · {segment}"
        return sub or "FII"
    if kind in FIAGRO_KINDS:
        return f"Fiagro · {sub}" if sub else "Fiagro"
    if kind in ETF_KINDS:
        return f"ETF · {sub}" if sub else "ETF"
    return {FundKind.FI_INFRA: "FI-Infra", FundKind.FIP: "FIP", FundKind.FIDC: "FIDC"}.get(
        FundKind(kind), kind
    )
