"""CVM monthly reports of FII (informe mensal, yearly zip) and FIAGRO (one zip a month).
Layout checked on the real files (Dec/2026) — tests/fixtures/cvm_funds/README.md.

FII zip: inf_mensal_fii_{geral,complemento,ativo_passivo}_{YYYY}.csv, keyed by CNPJ_Fundo_Classe
("11.728.688/0001-47") + Data_Referencia (first day of the month) + Versao (refilings).
FIAGRO zip: inf_mensal_fiagro_{YYYYMM}.csv, one row per class (CNPJ_Classe in digits).
Numbers use "." as the decimal separator (sometimes in E notation); files are latin-1 with ";"."""

import io
import re
import zipfile
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

import pandas as pd

from app.funds.classify import composition_subtype

ZERO = Decimal(0)

# Groups of Total_Investido. Where the report has both a detailed and an aggregated column (CRI and
# CRI_CRA, LCI and LCI_LCA) the larger one is taken, so a fund that fills both is not counted twice.
FII_REAL_ESTATE = (
    "Direitos_Bens_Imoveis",
    "Acoes_Sociedades_Atividades_FII",
    "Cotas_Sociedades_Atividades_FII",
)
FII_CREDIT_PAIRS = (("CRI", "CRI_CRA"), ("LCI", "LCI_LCA"))
FII_CREDIT = ("LIG", "Letras_Hipotecarias", "Debentures", "Cedulas_Debentures", "Notas_Promissorias")
FII_FUNDS = ("FII",)

FIAGRO_REAL_ESTATE = ("Imoveis_Rurais",)
FIAGRO_CREDIT = (
    "Titulos_Securitizacao",  # CRA, CRI
    "Valor_Titulos_Credito",  # CPR, CDCA, CDA/WA
    "Demais_Direitos_Creditorios",
    "LCA",
    "Titulos_Divida_Corporativa",
)
FIAGRO_FUNDS = ("Cotas_Fundos_Investimento",)


@dataclass(frozen=True)
class FundReport:
    cnpj: str  # digits
    report_date: date
    segment: str | None
    management: str | None
    audience: str | None
    equity: Decimal | None
    shares: Decimal | None
    nav_per_share: Decimal | None
    share_real_estate: Decimal | None
    share_credit: Decimal | None
    share_funds: Decimal | None

    @property
    def subtype(self) -> str | None:
        if self.share_real_estate is None:
            return None
        return composition_subtype(
            self.share_real_estate, self.share_credit or ZERO, self.share_funds or ZERO
        )


def _dec(value) -> Decimal | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return Decimal(value.strip())
    except InvalidOperation:
        return None


def _text(value) -> str | None:
    return value.strip() or None if isinstance(value, str) else None


def _digits(cnpj: str) -> str:
    return re.sub(r"\D", "", cnpj)


def _read(z: zipfile.ZipFile, member: str) -> pd.DataFrame:
    return pd.read_csv(io.BytesIO(z.read(member)), sep=";", encoding="latin-1", dtype=str)


def _latest(df: pd.DataFrame, key: str) -> pd.DataFrame:
    """Last month of each fund, highest version."""
    version = pd.to_numeric(df["Versao"], errors="coerce").fillna(0).rename("_version")
    df = pd.concat([df, version], axis=1)  # one concat: a column insert fragments the wide FIAGRO frame
    # drop_duplicates, not groupby().last(): that one takes the last non-empty value of each column
    # and would mix months
    return df.sort_values([key, "Data_Referencia", "_version"]).drop_duplicates(key, keep="last")


def _composition(row, real_estate, credit, funds, pairs=()) -> tuple[Decimal | None, ...]:
    total = _dec(row.get("Total_Investido"))
    if not total or total <= 0:
        return None, None, None

    def total_of(columns) -> Decimal:
        return sum((_dec(row.get(c)) or ZERO for c in columns), ZERO)

    paired = sum((max(_dec(row.get(a)) or ZERO, _dec(row.get(b)) or ZERO) for a, b in pairs), ZERO)
    return (
        total_of(real_estate) / total,
        (total_of(credit) + paired) / total,
        total_of(funds) / total,
    )


def parse_fii(path: Path) -> list[FundReport]:
    with zipfile.ZipFile(path) as z:
        names = {m.split("_")[3]: m for m in z.namelist() if m.startswith("inf_mensal_fii_")}
        general = _latest(_read(z, names["geral"]), "CNPJ_Fundo_Classe")
        extra = _read(z, names["complemento"])
        assets = _read(z, names["ativo"])
    key = ["CNPJ_Fundo_Classe", "Data_Referencia"]
    extra = _latest(extra, "CNPJ_Fundo_Classe")[
        key + ["Patrimonio_Liquido", "Cotas_Emitidas", "Valor_Patrimonial_Cotas"]
    ]
    assets = _latest(assets, "CNPJ_Fundo_Classe").drop(columns=["Versao", "_version"])
    df = general.merge(extra, on=key, how="left").merge(assets, on=key, how="left")
    reports = []
    for row in df.to_dict("records"):
        real_estate, credit, funds = _composition(
            row, FII_REAL_ESTATE, FII_CREDIT, FII_FUNDS, FII_CREDIT_PAIRS
        )
        reports.append(
            FundReport(
                cnpj=_digits(row["CNPJ_Fundo_Classe"]),
                report_date=date.fromisoformat(row["Data_Referencia"]),
                segment=_text(row.get("Segmento_Atuacao")),
                management=_text(row.get("Tipo_Gestao")),
                audience=_text(row.get("Publico_Alvo")),
                equity=_dec(row.get("Patrimonio_Liquido")),
                shares=_dec(row.get("Cotas_Emitidas")),
                nav_per_share=_dec(row.get("Valor_Patrimonial_Cotas")),
                share_real_estate=real_estate,
                share_credit=credit,
                share_funds=funds,
            )
        )
    return reports


def parse_fiagro(path: Path) -> list[FundReport]:
    with zipfile.ZipFile(path) as z:
        member = next(m for m in z.namelist() if m.startswith("inf_mensal_fiagro_") and "subclasse" not in m)
        df = _latest(_read(z, member), "CNPJ_Classe")
    reports = []
    for row in df.to_dict("records"):
        real_estate, credit, funds = _composition(row, FIAGRO_REAL_ESTATE, FIAGRO_CREDIT, FIAGRO_FUNDS)
        reports.append(
            FundReport(
                cnpj=_digits(row["CNPJ_Classe"]),
                report_date=date.fromisoformat(row["Data_Referencia"]),
                segment=None,
                management=None,
                audience=_text(row.get("Publico_Alvo")),
                equity=_dec(row.get("Patrimonio_Liquido")),
                shares=_dec(row.get("Cotas_Emitidas")),
                nav_per_share=_dec(row.get("Valor_Patrimonial_Cotas")),
                share_real_estate=real_estate,
                share_credit=credit,
                share_funds=funds,
            )
        )
    return reports


def load_reports(raw: Path) -> dict[str, FundReport]:
    """Latest report per CNPJ across the FII zips and the most recent FIAGRO zip found in `raw`."""
    out: dict[str, FundReport] = {}
    files = [(p, parse_fii) for p in sorted(raw.glob("inf_mensal_fii_*.zip"))]
    fiagro = sorted(raw.glob("inf_mensal_fiagro_*.zip"))
    if fiagro:
        files.append((fiagro[-1], parse_fiagro))
    for path, parse in files:
        for report in parse(path):
            current = out.get(report.cnpj)
            if current is None or report.report_date >= current.report_date:
                out[report.cnpj] = report
    return out
