import datetime as dt
from decimal import Decimal

from sqlalchemy import Boolean, Date, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, TimestampMixin


class ListedFund(TimestampMixin, Base):
    """A fund listed on B3 (FII, FIAGRO, FI-Infra, FIP, FIDC, ETF) from the B3 listed-funds page, with the
    latest CVM monthly report (FII and FIAGRO). See app/funds/."""

    __tablename__ = "listed_funds"
    __table_args__ = (UniqueConstraint("kind", "acronym"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(10))  # FundKind
    acronym: Mapped[str] = mapped_column(String(6))
    ticker: Mapped[str] = mapped_column(String(12), index=True)
    b3_id: Mapped[int | None] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(String(200))
    cnpj: Mapped[str | None] = mapped_column(String(14), index=True)  # digits only
    classification: Mapped[str | None] = mapped_column(String(120))  # B3 "Fundo Imobiliário / Multicategoria"
    listed: Mapped[bool] = mapped_column(Boolean, default=True)  # present in the last B3 list
    detail_checked: Mapped[dt.date | None] = mapped_column(Date)  # last B3 detail fetch (ticker, CNPJ)

    # Latest CVM monthly report (informe mensal) — FII and FIAGRO only
    report_date: Mapped[dt.date | None] = mapped_column(Date)
    segment: Mapped[str | None] = mapped_column(String(60))  # Segmento_Atuacao (self-declared, FII only)
    management: Mapped[str | None] = mapped_column(String(20))  # Ativa | Definida
    audience: Mapped[str | None] = mapped_column(String(60))  # Publico_Alvo
    equity: Mapped[Decimal | None]  # Patrimonio_Liquido
    shares: Mapped[Decimal | None]  # Cotas_Emitidas
    nav_per_share: Mapped[Decimal | None]  # Valor_Patrimonial_Cotas
    # Fractions of Total_Investido: properties (rural land for FIAGRO), credit (CRI/CRA/LCI…), other funds
    share_real_estate: Mapped[Decimal | None]
    share_credit: Mapped[Decimal | None]
    share_funds: Mapped[Decimal | None]
    # FII/FIAGRO: TIJOLO | PAPEL | FOF | HIBRIDO (from the composition). ETF: ACOES | INTERNACIONAL |
    # RENDA_FIXA | CRIPTO | FII (estimated from the name and the B3 type).
    subtype: Mapped[str | None] = mapped_column(String(14))


class Bdr(TimestampMixin, Base):
    """A BDR issuer listed on B3 (GetCompaniesBDR). Tickers are the root + 31–35/39."""

    __tablename__ = "bdrs"

    root: Mapped[str] = mapped_column(String(6), primary_key=True)  # issuingCompany, e.g. NVDC
    code_cvm: Mapped[str | None] = mapped_column(String(10))
    name: Mapped[str] = mapped_column(String(200))
    type_bdr: Mapped[str | None] = mapped_column(String(6))  # DRN (unsponsored) | DR1–DR3 | DRE (ETF)
    category: Mapped[str | None] = mapped_column(String(60))  # describleCategoryBVMF (DRE: Commodities…)
    listed: Mapped[bool] = mapped_column(Boolean, default=True)
