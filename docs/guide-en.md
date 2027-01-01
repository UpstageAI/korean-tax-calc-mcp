# korean-tax-calc-mcp guide

[README](https://github.com/UpstageAI/korean-tax-calc-mcp/blob/main/README-EN.md) · [All tools](https://github.com/UpstageAI/korean-tax-calc-mcp/blob/main/docs/tools-en.md) · [한국어](https://github.com/UpstageAI/korean-tax-calc-mcp/blob/main/docs/guide.md)

## How it works

```mermaid
flowchart LR
  Q["Question in English or Korean"] --> F["find_tool — the only tool shown at first<br/>plain-language or English search, turn on a group"]
  D["Closing files<br/>ledgers, registers, contracts"] --> M
  F --> M["AI<br/>maps the facts to tool inputs"]
  M --> V["Check input<br/>reject unknown or missing fields"]
  V --> T["Values for that year<br/>rates, limits, credit rates 2016–2026<br/>2027 only in tools checked against the amendments"]
  T --> E["Calculation and adjustment tools<br/>corporate, income, VAT, withholding<br/>cross-border, inheritance and gift"]
  T --> P["Foreign workers and foreign companies<br/>flat tax, foreign expert reduction<br/>non-resident withholding, inheritance and gift<br/>branch profits tax, exit tax"]
  E --> R["Result<br/>amounts, steps<br/>statute citations, limits"]
  P --> R
  R --> X["Aggregation and review workbook<br/>statutory forms, basis"]
  T -.->|no table for the year| N["Stop<br/>no guessed calculation"]
  M -.->|requirements, treaty rates| K["korean-tax-mcp<br/>statutes, rulings, requirement guides, PE test"]
  R -.->|statute check| K
  F -.->|no calculator for the question| K
```

**Rounding** — tax bases drop fractions of a won; computed tax figures (calculated tax, credits, reductions, penalties) are kept in whole won, truncated only at the final amount where no rule says otherwise. Amounts actually paid to or refunded by the Treasury or a local government drop anything under 10 won and are shown separately as `납부할 금액(10원 미만 버림)` (or `환급받을 금액(10원 미만 버림)` for refund-only results) — Management of the National Funds Act (국고금 관리법) Article 47; local taxes follow it through 지방세기본법 Article 59. Withholding tax is truncated on the total for one payee and one payment (`withholding_tax` and `nonresident_withholding` return that 10-won figure directly).

## More example questions

- "Retirement income tax on 100M KRW after 15 years of service"
- "Here are five entertainment-expense ledger lines — give me the FY2025 adjustments"
- "Our US sales subsidiary has a 7.5% operating margin; here are the margins of 8 comparables — is it within the arm's length range?"
- For foreign companies and expats, see "For foreign companies, expats and Korean subsidiaries" below

## How it works in detail — 5 steps

1. **Check input** — if a field is unknown or missing, it does not calculate and says what is needed.
2. **Values for that year** — rates and limits come from year tables in code (corporate and income tax 2016–2026, VAT 2016 H1–2026 H2; for 2027, tools whose articles were checked unchanged against the amendments in force from 2027-01-01 use the 2026 table and record this in the result's `대조` field); item-level criteria come from `facts_vocab.json` (each item with its statutory basis). The tables were checked against each year's statute and addenda.
3. **Calculate** — in the order of the statute, e.g. tax base → that year's brackets → tax.
4. **Adjustment items** — adjustment tools return the adjustment type and amount, the income disposition (reserve, bonus, other outflow; provisional reserve for cross-border adjustments) and the statutory basis. These items go straight into the aggregation tools.
5. **Aggregation and forms** — `income_adjustment_total` for corporate tax, `vat_return_general` for VAT and `withholding_return` for withholding tax collect the figures in form order, and `export_workbook` re-runs the same calls to build a review workbook.

Requirements and year-specific judgments (credit eligibility, arm's-length methods, permanent establishment) belong to the companion server [korean-tax-mcp](https://github.com/UpstageAI/korean-tax-mcp). This server computes from amounts that meet the requirements and points to the statute check in its output.

Tools other than the 3 PDF tools and the Korean comparable candidates tool run in code without generative AI; two of them (price lookups) only fetch public data from KRX and VWORLD. The 3 PDF tools and the candidates tool use Upstage only when `UPSTAGE_API_KEY` is set (the candidates tool fetches OpenDART filings and, without the key, classifies revenue rows by name rules).

## How the tools chain by tax type

Tools work on their own, but each one's output is shaped to be the next one's input.

```mermaid
flowchart TD
  L["Ledger and facts<br/>item, amount, evidence"] --> A["Item adjustments<br/>entertainment, depreciation, bad debts<br/>deemed interest, interest, cars"]
  L --> I["Cross-border<br/>arm's-length range, loan interest, secondees<br/>foreign dividends, CFC"]
  A -->|adjustment items| T["Adjusted income<br/>income_adjustment_total"]
  I -->|adjustment items| T
  T -->|base income| D["Donation limit<br/>donation_limit"]
  D -->|excess| T
  T --> B["Tax base<br/>loss carryforward limit"]
  B --> C["Tax<br/>corporate_tax"]
  C --> G["Credits, reductions, minimum tax<br/>employment, investment, R and D, startup"]
  G --> X["Statutory-form workbook<br/>export_workbook"]
  V1["VAT parts<br/>tax base, deemed supply, input tax, FX, reverse charge"] --> V2["VAT return<br/>vat_return_general"] --> X
  W1["Withholding<br/>residents, non-residents, wages, daily workers"] --> W2["Withholding return<br/>withholding_return"] --> X
  P["Foreign workers and foreign companies<br/>flat tax, foreign expert reduction<br/>non-resident gains withholding, inheritance and gift<br/>branch profits tax, exit tax"] -->|calculation sheet| X
```

## Using the three servers together

```mermaid
flowchart LR
  U["Tax question<br/>English or Korean"] --> L["korean-tax-mcp<br/>basis: statutes, rulings, treaties, requirements, PE"]
  U --> F["find_tool<br/>korean-tax-calc-mcp"]
  F -->|matching calculator| C
  F -.->|no calculator: ready statute lookup| L
  L -->|"qualifying amounts, treaty caps"| C["korean-tax-calc-mcp<br/>calculation, adjustments, statutory forms"]
  C -.->|"statute check pointers"| L
  C --> X["Review workbook"]
  L --> H["korean-report-hwpx<br/>review memo as HWPX"]
  C --> H
```

[korean-tax-mcp](https://github.com/UpstageAI/korean-tax-mcp) finds the legal basis, this server computes the amounts, adjustments and statutory-form workbook, and [korean-report-hwpx](https://github.com/UpstageAI/korean-report-hwpx) turns the review into a Korean government-format (HWPX) report.

## For foreign companies, expats and Korean subsidiaries

Ask in English, get Korean statute-backed answers. Every tool description starts with an English line followed by the Korean term (for example `Entertainment expense limit and non-deductible excess for corporate tax (기업업무추진비 한도).`), and `find_tool` accepts English queries such as "late payment penalty" or "transfer pricing arm's length range". The English terms follow the official English translations of Korean tax laws where they exist ([glossary](https://github.com/UpstageAI/korean-tax-calc-mcp/blob/main/docs/glossary_ko_en.md)); results cite the Korean statute articles. Worked examples with the companion server: [use cases](https://upstageai.github.io/korean-tax-mcp/use-cases/).

| Question | Tool |
|---|---|
| Is this person a Korean tax resident? | `residency_check` · `residency_report` in the companion [korean-tax-mcp](https://github.com/UpstageAI/korean-tax-mcp) |
| Treaty withholding rate for a country | `treaty_withholding_rates` · `tax_treaty` in korean-tax-mcp |
| Withholding on interest, dividends, royalties or services paid to a nonresident or foreign company | `nonresident_withholding` |
| Reverse-charge VAT on services bought from a foreign business | `vat_reverse_charge` |
| Interest on loans from a foreign parent beyond the debt-equity limit | `thin_capitalization` |
| Arm's length range, comparable screening, Korean comparable candidates and profile comparison, international transaction statement | `arm_length_range` · `tp_comparable_screen` · `kr_comparable_candidates` · `kr_comparable_profile_compare` · `ksic_lookup` · `international_transaction_statement` |
| Foreign tax credit (company / individual) | `foreign_tax_credit` · `individual_foreign_tax_credit` |
| Dividends from a foreign subsidiary — exclusion vs. credit, including the 100% exclusion for dividends received in 2026 (RSTA Art. 23-2) | `foreign_subsidiary_dividend` |
| Seconded employees — recharge with arm's length markup, deduction, overseas work exemption | `expat_cost_recharge` |
| CFC rules for low-tax subsidiaries | `cfc_deemed_dividend` · `cfc_actual_dividend` · `cfc_share_disposal` |
| Overseas subsidiary reporting, outbound investment FX reporting, overseas financial accounts | `overseas_subsidiary_statement` · `foreign_exchange_reporting` · `overseas_account_reporting` |
| Foreign worker: 19% flat tax option vs regular progressive tax; foreign engineer/researcher reduction | `foreign_worker_flat_tax` · `foreign_expert_income_reduction` |
| Nonresident selling Korean real estate or shares — withholding; inheritance/gift tax for nonresidents | `nonresident_capital_gains_withholding` · `nonresident_inheritance_gift` |
| Foreign company with a Korean branch — branch profits tax; Korean PE test | `branch_profits_tax` · `permanent_establishment_guide` (korean-tax-mcp) |
| Resident major shareholder emigrating — departure (exit) tax | `emigration_exit_tax` |
| Statutory-form workbook or check sheet in English for a head-office tax team or a foreign accountant — labels as "English (Korean)" | `export_workbook` / `verify_workbook` with `lang="en"` |
| Check the amount cells of a workings or report workbook you built yourself against the calculation tools, and list the amounts not checked | `verify_workbook` |

Example questions:

- "Our Korean subsidiary pays a USD 100,000 royalty to its US parent. How much Korean withholding tax applies, and what does the treaty change?"
- "We seconded an engineer to our Vietnam subsidiary for 2026. How much should we recharge with a 5% markup, and how much of the salary is deductible in Korea?"
- "Our Korean subsidiary received a dividend from its 30%-owned Singapore company in 2026. Exclusion or foreign tax credit?"
- "I'm a foreign employee with KRW 80 million salary in 2025. Is the 19% flat tax option cheaper than the regular rates?"

## Excel — checking a workbook you built, and the statutory-form workbook (forms)

Workings and report workbooks are **built by the AI itself** — layout, sheets and names are free, organised around the reader's questions with only the lines that matter. Every amount comes from a calculation tool call, and after saving, `verify_workbook` checks the amount cells. Amounts that were not checked are disclosed to the user.

- **`verify_workbook`** — compares cells with calculation tool call results and returns match / mismatch and the amounts no check covers. The original is untouched; the copy gets a check sheet.
- **`export_workbook`** builds Korean statutory return forms (별지 서식) in Excel — filing forms with fixed box numbers and wording. It is not needed for a general workings workbook. Its optional inputs (`scenarios`, `sources`, `issues`, `actions`, `key_figures`, `extra_sheets`, `labels`, `detail`) remain for when a standard-layout workings file is wanted.

The forms `export_workbook` produces:

| Tax | Forms |
|---|---|
| Corporate tax | Forms 3, 4, 8(a), 15 (with disposition codes), 16-2, 20(1)(2), 21, 23(a)(b), 26(a)(b), 29, 32, 33, 34, 50(b) of the Corporate Tax Act Enforcement Rule |
| VAT | Form 21 return page 1 lines 1–30 (the form edition of that year for 2016–2024 periods and the 2025 first-period preliminary return) and page 4 penalty schedule, Form 22, Form 15, Form 19(1), Form 25, and calculation sheets for common input tax and bundled supply (no statutory form) |
| Withholding | withholding tax return (Income Tax Act Enforcement Rule Form 21) page 1, Form 23(1) interest and dividend statement, Form 23(5) non-resident statement |
| International tax | Adjustment of International Taxes Act Enforcement Rule Forms 16(a) (international transactions), 20 (transfer-pricing method report), 30(a) (CFC retained earnings), 31(a)(b)(c) (CFC inclusion test), 32(a)(b) (scope test), 47 (overseas subsidiary statement), 48 (financial status) — fiscal years from 2021. Fiscal years 2016–2020 use the form edition of that year: international transaction statement (former Form 8(a), 2016/2017/2018 editions, and Form 16(a) 2021 edition — one sheet per foreign related party), transfer-pricing method report (former Form 1-3, 2015/2020 editions, and Form 20 2021 edition), overseas subsidiary statement and financial status (former Corporate Tax Act Enforcement Rule Forms 81 and 82, and Forms 47 and 48 2021 edition) |
| Income, capital gains, gift | Form 40(1) schedules for interest, dividend, wage, pension and other income; Form 84 capital gains tax calculation and Schedule 1; gift tax Form 10 |

With `lang="en"` the sheet names, summary labels, table headers and result keys are written as "English (Korean)" — for example "Tax base (과세표준)", using [the glossary](https://github.com/UpstageAI/korean-tax-calc-mcp/blob/main/docs/glossary_ko_en.md). Statutory form sheets stay in Korean; labels and phrases that could not be translated stay in Korean and are reported in the result. Numbers and formulas are the same as in the Korean workbook.

Form templates were built by checking cell layout against the official form PDFs on law.go.kr. Some pages and cells are not carried over (personal details, sub-schedules). The workbook is a reference for review, not a filed return.

## Supported years and what it does not handle

- **Years**: corporate tax FY2016–2027, income tax 2016–2027, VAT 2016-1 to 2027-2; penalties and limitation periods follow current law. 2027 is computed only by tools checked article by article against the amending acts in force from 2027-01-01 (promulgated 2026-12-22) — every tool with a year argument except `building_standard_price`, which stops at 2026 — and results note that decree and rule amendments after the check date are not yet reflected. Other years stop with an error.
- **Local taxes and the housing comprehensive real estate holding tax**: supported years differ by tool. See [local tax years](https://github.com/UpstageAI/korean-tax-calc-mcp/blob/main/docs/local-tax-years.md) (in Korean) for acquisition dates and tax years, and `local_comprehensive_income_tax` (2021–2027) for individual local income tax on global income.

For cases out of scope, the exact conditions and reasons are in the result and in each tool's description.

- **Local tax relief amounts** (`local_tax_relief`): acquisition-tax relief for acquisitions dated 2018-01-01 to 2028-12-31 only (eligibility is an input, not judged). Not handled: acquisitions in 2015–2017 (three overlapping layers of transitional rules), property tax and registration and licence tax relief, clawback after a refund or offset, and filing deadlines and penalties. The minimum-payment rule (Art. 177-2) exclusion list and per-article start dates follow the edition in force on the acquisition date (editions from 2018-01-01, 2019-01-01, 2022-01-01, 2023-01-01, 2024-01-01, 2025-01-01 and 2025-12-31).
- **Nonresident income tax** (`nonresident_income_tax_return`): tax years 2016–2026. It first decides the taxation method under ITA Art. 121 (usually 'no global return — final withholding at payment'). Domestic place of business, attribution and residence status are inputs. Not handled: computing expenses and losses, PE-attributable interest and dividends over KRW 20 million (`financial_income_aggregate`), group filing for nonresident members (Art. 124(2)), joint business allocation (Art. 121(6)), interim prepayment, penalties and assessments.
- **Corporate local income tax** (`corporate_local_income_tax`): only a domestic corporation's income for fiscal years beginning 2023-01-01 to 2027-12-31, at the standard rates (computed tax, tax payable, apportionment among municipalities, filing and payment due date). Not handled: consolidated groups, liquidation income, foreign corporations, partnership firms, rates adjusted by local ordinance, the tax on gains from land and on unreinvested income, computing reductions (credits and reductions are inputs), and penalties (`local_tax_penalty`).
- For mergers and splits there is only the qualified-merger asset adjustment account (`qualified_merger_asset_adjustment`).

## Recommended system prompt (5 rules)

Five rules that tell the AI when to call the tools and when to trust their answers. The server instructions carry the same rules, but some clients weight them lightly or ignore them. Adding the block below to your system prompt (Claude Desktop project instructions, Claude Code `CLAUDE.md`, or other custom instructions) makes the AI follow them more closely.

```text
When answering Korean tax questions, use korean-tax-mcp and korean-tax-calc-mcp as follows.
1. For every amount and every judgment, first check whether a tool exists. If you do not know the name, use find_tool; for timing of income or supply, check timing_rules first.
2. If a tool exists, call it before calculating by hand.
3. If the tool result differs from your own calculation, do not pick one right away. Recheck the inputs, open the deciding provision with law_article, and match its requirements to the facts one by one.
4. If no provision shows the tool is wrong, use the tool result. If you use a different value, state the reason (input error or article number) in one line.
5. If two values come out (before/after apportionment, total vs. taxable part, etc.), answer only the one the question asks for.
```

## Building an agent — tool search

If you build an agent with Anthropic's BM25 tool search (`tool_search_tool_bm25_20251119`), it does not match Hangul queries (checked 2026-11-14: Korean words present verbatim in the descriptions returned 0 results; English words matched). Search with English keywords — every tool description starts with an English line — or use the regex tool search (`tool_search_tool_regex_20251119`), which matches Korean terms. If unsure which tool to use, call `find_tool` first — it accepts Korean and English queries.

## Authorship (Solar Pro 4, Claude, Codex) and review (Codex, Claude)

**Authorship notice**

- Code: the first releases (0.1.0–0.2.1) were written with Anthropic Claude. From 0.3.0 to 0.31.0 (October–November 2026), Upstage Solar Pro 4 (Solar Code CLI) wrote the calculator skeletons and Claude fixed and tested them. Since then Claude and OpenAI Codex write new tools, fixes and cleanups.
- Solar Pro 4 today: it no longer writes code; it is used for verification. In the `eval/` folder of the companion korean-tax-mcp, Solar Pro 4 answers tax questions with both servers' tools, which checks that the tools are used correctly. At run time it is used only when `UPSTAGE_API_KEY` is set, for table extraction in the PDF review tools and business classification in `kr_comparable_candidates`.
- Code review: a model other than the one that wrote the change reviews it. OpenAI Codex does this; when Codex wrote the change or is unavailable, a Claude model other than the author reviews it in a fresh session. Google Antigravity also reviewed in December 2026. Until November 2026, CodeSolar, a Solar Pro 4-based PR review tool (since discontinued), did the review.
- Merge conditions: the review passes and the full test suite passes. Changes that should not alter behavior are merged only when tool responses match the previous version.
- Answer keys and sources: test answers and the year-by-year rate and limit tables come from the original texts of Korean statutes (in-force versions and addenda) from the Ministry of Government Legislation; where the statute alone does not settle a point, National Tax Service rulings are followed.
- Per-version changes are in the [CHANGELOG](https://github.com/UpstageAI/korean-tax-calc-mcp/blob/main/CHANGELOG.md).

## Comparable screening criteria — example values used to reproduce 0.60.x results

From 0.61.0, `tp_comparable_screen` and `kr_comparable_profile_compare` carry no practice-based default criteria. The values below are only **examples** of what was entered to reproduce earlier results, not a standard; take the actual values and their sources from `transfer_pricing_guide` (comparable selection criteria) in the companion korean-tax-mcp.

| Tool | Input | 0.60.x value |
|---|---|---|
| `tp_comparable_screen` | `screens` | `{"independence_pct": 25, "independence_bvd_reject": ["C", "D", "U"], "loss_years": 2, "loss_action": "exclude", "require_all_years": true, "rnd_max": 0.03, "adv_max": 0.05, "segment_min": 0.75, "special_flags": ["start_up", "bankruptcy", "restructuring", "merger", "delisted"], "outlier_k": 1.5}`, `quartile_method: "excel_inc"` |
| `kr_comparable_profile_compare` | `rules` | `{"mix_max_diff": 0.2, "coverage_min": 0.8, "coverage_max": 1.2, "ratio_low": 0.5, "ratio_high": 2.0, "ppe_abs_tol": 0.05, "rnd_abs_tol": 0.01, "advert_mult": 2.0, "advert_abs_tol": 0.01, "unknown_review_count": 3, "mix_unverified_review": 0.1}` — same values; the inventory and fixed-asset combination (one differing goes to human review) is the 0.61.0 rule |

The caps on related-party sales and purchase shares (`related_max`, `related_purchase_max`) and the review line (`related_review`) were dropped even from the examples in 0.72.0, because statutes and case law set no numeric related-party share threshold for comparables. Caps and review lines apply only when you enter them. The default independence test is related-party income plus expenses (sales, purchases and service charges such as outsourcing fees, commissions and royalties) divided by sales, at 25% (`related_total_max`). The 25% follows overseas practice (Indian case law: an RPT filter threshold of 15% or 25% depending on how many comparables are available — example case U.L. India Pvt. Ltd. v. Dy. CIT, ITAT Bangalore, AY 2010-11 and 2011-12, reported at (2022) 96 ITR 191; checked only through a case digest, the order itself was not read. That income and expense are aggregated was seen only in a secondary summary whose case name could not be confirmed); it is not a statutory threshold, the OECD Guidelines set no number, and Korean practice could not be confirmed. You can change or turn it off, and excluded companies can be restored with a reason. Which candidates were screened out or sent to human review, and why, is shown in the result (`탈락_매트릭스` of `tp_comparable_screen`; `비교표` and `사람_확인_목록` of `kr_comparable_profile_compare`).

## Development

- Do not edit the tool tables under ["All tools"](https://github.com/UpstageAI/korean-tax-calc-mcp/blob/main/docs/tools-en.md) by hand. After adding a tool or changing a description, run `python -m scripts.generate_tool_catalog` to rebuild the tool tables in `docs/tools.md` and `docs/tools-en.md`. `tests/test_readme_tables.py` checks that the tables match the registered tools.
- Tests: `python -m pytest -q tests` (the same command CI runs).
- Spreadsheet recalculation tests are opt-in with `KTCM_RECALC=1` (Excel on macOS, otherwise LibreOffice).
