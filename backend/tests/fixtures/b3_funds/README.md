# Fixtures — fundos listados e BDRs da B3

Respostas **reais e públicas** (04/12/2026) das páginas de fundos e de BDRs de `sistemaswebb3-listados.b3.com.br`
(endpoints não documentados; achados pela aba de rede da própria página). Os JSON foram salvos como vieram (as
listas com `pageSize` 3 para ficarem pequenas). Usadas por `tests/test_funds.py`; adapter em `app/funds/b3_source.py`.

## Lista de fundos
`GET .../fundsListedProxy/Search/GetListFunds/{base64}` com
`{"language":"pt-br","typeFund":"FII","pageNumber":1,"pageSize":120}` (opcional `"keyword"`).

| Campo | Observado |
|---|---|
| `page` | `pageNumber`, `pageSize`, `totalRecords`, `totalPages` |
| `results[]` | `id` (idFNET), `acronym` (raiz do ticker, `HGLG`), `fundName`, `tradingName`, `typeName` (quase sempre null) |

`typeFund` aceitos (a página não lista os tipos; achados um a um em 12/2026):

| typeFund | Fundos | Observação |
|---|---|---|
| `FII` | 531 | |
| `FIAGRO` | 51 | |
| `FIAGRO-FII` | 1 | AMAZ |
| `FIAGRO-FIP` | 1 | RZNE |
| `FI-INFRA` | 39 | negociados como "11" (KDIF, BODB…) |
| `FIP` | 24 | |
| `FIDC` | 3 | |
| `ETF` | 138 | ETFs de ações (Brasil e exterior) |
| `ETF-RF` | 80 | renda fixa |
| `ETF-FII` | 2 | índice de FIIs (XFIX, HERT) — **não** aparecem em `ETF` |
| `ETF-CRIPTO` | 27 | |

Outros nomes testados voltaram vazios (`BDR`, `FIINFRA`, `ETF RF`, `FIIM`, `ETF-INTER`…).

**Instabilidade:** a mesma chamada às vezes volta **200 com `totalRecords: 0`** (`list_empty_flaky.json`, FIAGRO que
tem 51 fundos) ou com **uma página do meio vazia** (uma lista de FII veio com 411 de 531). Por isso toda resposta
vazia é repetida e a lista só é aceita com `totalRecords` linhas; tipo pequeno vazio não é erro.
O `id` não é único entre tipos (KDIF e BODB têm `id` 27): a chave é tipo + `acronym`.

## Detalhe do fundo
`GET .../fundsListedProxy/Search/GetDetailFund/{base64}` com
`{"language":"pt-br","idFNET":"305","idCEM":"HGLG","typeFund":"FII"}`.

| Campo | Observado |
|---|---|
| `tradingCode` | ticker oficial (`HGLG11`); **null** em alguns ETF-RF novos (`NTB5`) → usar `acronym` + `11` |
| `tradingCodeOthers` | recibos e opções (`HGLG13`, `IVVBA423…`) — ignorado |
| `cnpj` | só dígitos (`11728688000147`) — chave para os informes da CVM |
| `classification` | FII: `"Fundo Imobiliário / Multicategoria"`; FI-Infra: `"Financeiro/Fundos/FI-INFRA"`; ETF e FIAGRO: null |
| `typeName` | `FII`, `FIAGRO`, `ETF`, `ETF-RF`, `ETF-FII`, `FI-INFRA` |
| `quotaCount`, `fundName`, administrador, endereço | informativos |

Também volta às vezes como `{}` (repetido).

## Lista de BDRs
`GET .../listedCompaniesProxy/CompanyCall/GetCompaniesBDR/{base64}` com
`{"language":"pt-br","pageNumber":1,"pageSize":120}` — 1.145 BDRs.

| Campo | Observado |
|---|---|
| `issuingCompany` | raiz do ticker (`NVDC`); o ticker é raiz + 31–35/39 (`NVDC34`) |
| `companyName`, `codeCVM` | |
| `typeBDR` | `DRN` (não patrocinado), `DR1`–`DR3`, `DRE` (BDR de ETF) |
| `describleCategoryBVMF` | só nos `DRE` (`Commodities`…) |
| `sector`, `subSector`, `segment` | quase sempre "Não Classificados" |

**Não vem o ativo-lastro** (ticker no exterior): o detalhe (`GetDetail/{codeCVM}`) traz só `code`
(`NVDC34`) e `otherCodes` com ISIN.
