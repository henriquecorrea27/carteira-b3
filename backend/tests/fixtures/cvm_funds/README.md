# Fixtures — informes mensais de FII e FIAGRO (CVM)

Recortes **reais e públicos** do Portal de Dados Abertos da CVM (baixados em 04/12/2026): mesmos arquivos, colunas,
codificação (latin-1, `;`) e nomes de membro do zip, só com as linhas de alguns fundos. Leitura em
`app/funds/cvm_reports.py`; testes em `tests/test_funds.py`.

| Arquivo | Origem | Linhas mantidas |
|---|---|---|
| `inf_mensal_fii_2026.zip` | `FII/DOC/INF_MENSAL/DADOS/inf_mensal_fii_2026.zip` | HGLG, KNCR, TRXF (2 CNPJs), GARE, MXRF — 09 e 10/2026 |
| `inf_mensal_fiagro_202610.zip` | `FIAGRO/DOC/INF_MENSAL/DADOS/inf_mensal_fiagro_202610.zip` | RURA (2 CNPJs), XPCA |

## FII — zip anual com 3 CSVs
Chave: `CNPJ_Fundo_Classe` (formatado, `11.728.688/0001-47`) + `Data_Referencia` (1º dia do mês) + `Versao`
(reapresentações). O arquivo do ano corrente só existe a partir de fevereiro.

- `inf_mensal_fii_geral_AAAA.csv` (37 colunas): `Nome_Fundo_Classe`, `Codigo_ISIN` (`BRHGLGCTF004`), `Publico_Alvo`,
  `Segmento_Atuacao` (Multicategoria, Outros, Logística, Escritórios, Shoppings… — **autodeclarado**: MXRF diz
  "Logística" e tem 75% em CRI), `Tipo_Gestao` (Ativa/Definida), `Mandato` (**vazio em todos** em 2026),
  `Mercado_Negociacao_Bolsa` (S/N), administrador.
- `inf_mensal_fii_complemento_AAAA.csv` (30): `Total_Numero_Cotistas` (+ por tipo), `Valor_Ativo`,
  `Patrimonio_Liquido`, `Cotas_Emitidas`, `Valor_Patrimonial_Cotas`, `Percentual_Despesas_Taxa_Administracao`,
  `Percentual_Rentabilidade_Efetiva_Mes`, `Percentual_Rentabilidade_Patrimonial_Mes`, `Percentual_Dividend_Yield_Mes`,
  `Percentual_Amortizacao_Cotas_Mes` — **frações** (`0.006943` = 0,69%), às vezes em notação E.
- `inf_mensal_fii_ativo_passivo_AAAA.csv` (52): liquidez (`Disponibilidades`, `Titulos_Publicos`, `Fundos_Renda_Fixa`…),
  `Total_Investido` e seus grupos — imóveis (`Direitos_Bens_Imoveis`, `Imoveis_Renda_Acabados`…, ações/cotas de
  sociedades do FII), crédito (`CRI`, `CRI_CRA`, `LCI`, `LCI_LCA`, `LIG`, `Debentures`…), fundos (`FII`, `FIP`…) — e
  passivos (`Obrigacoes_Aquisicao_Imoveis`, `Obrigacoes_Securitizacao_Recebiveis`, `Total_Passivo`).
  Há colunas detalhadas e agregadas (`CRI` e `CRI_CRA`): usa-se a maior, para não somar duas vezes.

**Mesma raiz de ISIN, dois CNPJs:** TRXF tem o fundo da B3 (28.548.288/0001-52) e outra classe (63.134.454/0001-75);
RURA também. Por isso o casamento com a B3 é pelo **CNPJ** do detalhe da B3, nunca pela raiz do ISIN.

## FIAGRO — um zip por mês (desde 05/2026 no portal)
- `inf_mensal_fiagro_AAAAMM.csv` (133 colunas, uma linha por classe): `CNPJ_Classe` (**só dígitos**), `Codigo_ISIN`,
  `Mercado_Negociacao` (BOLSA / BALCAO…), cotistas, `Patrimonio_Liquido`, `Cotas_Emitidas`, `Valor_Patrimonial_Cotas`,
  taxas, `Rentabilidade_Efetiva_Mes`, `Dividend_Yield_Mes` — **em %** (`0.93` = 0,93%, escala diferente do FII) —,
  composição (`Imoveis_Rurais`, `Titulos_Securitizacao` = CRA + CRI, `Valor_Titulos_Credito` = CPR/CDCA, `LCA`,
  `Cotas_Fundos_Investimento`…), **prazos dos créditos** (`A_Vencer_*`) e **vencidos** (`Vencidos_*`, inadimplência).
- `inf_mensal_fiagro_subclasse_AAAAMM.csv`: cotas e VPA por subclasse.

## Não usados ainda (para as regras)
`FII/DOC/INF_TRIMESTRAL` (zip anual, 16 CSVs): por imóvel `Percentual_Vacancia`, `Percentual_Inadimplencia`,
`Percentual_Receitas_FII`, área; inquilinos por setor; resultado contábil × financeiro, rendimentos declarados e
`Percentual_Resultado_Financeiro_Liquido_Declarado` (quanto do resultado foi distribuído).
