# korean-tax-calc-mcp: all tools and sources

[README](https://github.com/UpstageAI/korean-tax-calc-mcp/blob/main/README-EN.md) · [Guide](https://github.com/UpstageAI/korean-tax-calc-mcp/blob/main/docs/guide-en.md) · [한국어](https://github.com/UpstageAI/korean-tax-calc-mcp/blob/main/docs/tools.md)

## All tools

Click a group to expand its tools. From the repository, run `python -m scripts.measure_tool_catalog` to measure tool counts, descriptions and input schemas for each profile and group offline. Add `--format json` for machine-readable output.

<!-- 도구표 시작 -->
<details>
<summary><b>Corporate tax</b> (23)</summary>

| Tool | What it does |
|---|---|
| `corporate_tax` | tax |
| `entertainment_limit` | entertainment limit |
| `deemed_interest` | deemed interest and optional income disposition by recipient |
| `unfair_transaction` | unfair transaction test |
| `loss_carryforward_limit` | loss carryforward limit |
| `nonbusiness_interest_disallowance` | non-business interest (advance exclusions, day-balances, ordering) |
| `business_car_expense` | company cars |
| `donation_limit` | donation limit |
| `nonprofit_reserve_limit` | nonprofit reserve limit for inherent purpose business (Article 29) |
| `bad_debt_allowance` | bad debt allowance |
| `missing_receipt_disallowance` | missing receipts |
| `dividend_received_deduction` | dividends received deduction |
| `tax_adjustment_schedule` | Multi-year tax adjustment schedule — book income and adjustments by year → taxable income, loss carryforward, tax base, tax, reserve balances by item |
| `loss_carryback_refund` | Loss carryback refund for SMEs — refund of prior-year corporate tax and remaining loss to carry forward (CITA art.72) |
| `qualified_merger_asset_adjustment` | Qualified merger asset adjustment account — per acquired asset, the adjustment account (fair value less the merged company's tax basis) and the adjustment for amounts booked away from fair value, with dispositions (CITA art.44-3(1), Decree art.80-4(1)) |
| `loss_carryforward_ledger` | Multi-year loss carryforward ledger — balance by year of origin, annual deduction and tax base, expiry (CITA art.13(1), Decree art.10(2)) |
| `provision_reserve_ledger` | Multi-year tax adjustments for provisions (loyalty points, warranties) — add-back on accrual, deduction on use, reversal on expiry, reserve balance (CITA art.40) |
| `asset_grant_reserve` | asset grant reserve |
| `corporate_deemed_rent_income` | deemed rent income on deposits |
| `liquidation_income` | liquidation income |
| `disaster_loss_credit` | disaster loss credit |
| `loss_carryback_reassessment` | Loss carryback after reassessment: additional refund or clawback with interest (corporate and individual) |
| `loss_carryback_vs_carryforward` | Loss carryback versus carryforward: refund, year-by-year carryforward savings, total and present value per option (corporate and individual) |

</details>
<details>
<summary><b>International tax and cross-border</b> (28)</summary>

| Tool | What it does |
|---|---|
| `foreign_tax_credit` | foreign tax credit |
| `branch_profits_tax` | branch profits tax on a foreign corporation's Korean PE (CITA Art. 96) |
| `emigration_exit_tax` | departure tax on a resident major shareholder's Korean shares (ITA Arts. 118-9 to 118-18) |
| `emigration_exit_tax_after_sale` | exit tax adjustments after the actual sale — adjustment, foreign tax and nonresident credits, refund claim deadline, deferral interest |
| `thin_capitalization` | thin capitalization |
| `arm_length_range` | Arm's length range and adjustment — interquartile/full range, median, whether the tested value is inside, adjustment amount and direction (ITA Decree art.15(5)(6)). Whether the tested party is domestic or foreign is required. Quartile method: Korean NTS basic ruling 8-15…1 by default (positions (n+2)/4 and (3n+2)/4), with Excel QUARTILE.INC, EXC or the US definition (26 CFR §1.482-1(e)(2)(iii)(C)) as options and a three-method sensitivity in the output |
| `tp_comparable_screen` | Comparable company screening — applies independence, data, industry, size, loss, R&D, advertising, related-party revenue, segment and special-situation screens plus human decisions (reason required) to a candidate list exported from a paid database (CSV/Excel); returns a per-company rejection matrix, final set, multi-year weighted PLI, interquartile range, sensitivity to screen choices and report annex tables. Statutory (50% related-party) vs. practice thresholds are labelled. Persistent losses go to human review by default (auto-exclusion optional), comparables may differ by year (all-years requirement optional), year-by-year quartile ranges alongside the multi-year range, and before/after ranges when the optional working-capital adjustment is on. Practice screens (independence %, R&D/advertising caps, loss years, outlier multiple) apply only when passed in `screens`; otherwise only the statutory 50% and two-or-more tests |
| `ksic_lookup` | Korean Standard Industrial Classification (KSIC, 11th revision) lookup — industry name ↔ code, parent levels and sub-classes, 10th-revision codes mapped to the 11th. Use it to pick industry codes for the Korean comparable candidates tool. Extracted from the Statistics Korea notice's explanatory book, with item counts per level checked against the notice |
| `kr_comparable_candidates` | Korean comparable candidates — collects candidates by industry code from OpenDART filings (financial API for listed companies, audit report originals for unlisted ones) and returns yearly financials plus a candidate profile (6-way revenue mix, inventory, raw material inventory, tangible/intangible assets, R&D, advertising, working capital, related-party revenue, largest shareholder) with evidence (filing number, account) and a status for every value (found / absent / not found). Candidate rows use the `tp_comparable_screen` input columns. Needs your own DART_API_KEY |
| `kr_comparable_profile_compare` | Korean comparable profile comparison — compares the tested party's ratio profile with each candidate profile item by item (revenue mix, inventory, tangible assets, R&D, advertising) as close / different / unknown, splits candidates into include / human review / exclude, and returns the review list (reasons, evidence) and draft `tp_comparable_screen` manual_decisions for a person to confirm. Thresholds are adjustable defaults. Revenue mix is the core item; one of inventory or tangible assets differing goes to human review, both (or raw-material inventory as well) to exclusion candidates; advertising, SG&A ratio and product-keyword mismatches, related-party sales or purchases of 20%+, de facto control sentences (not a statutory related-party finding) and persistent losses go to human review; reason codes and a statutory / practice / own-rule label on every threshold. No practice thresholds are built in — they come in as `rules` (values and sources from the companion korean-tax-mcp `transfer_pricing_guide`); without them only statutory tests apply |
| `international_transaction_statement` | International transaction statement (Enforcement Rule Form 16(A)) — per-related-party sales/purchase totals, loan balance × days and average, filing obligation and deadline (Act art. 16(2), Decree art. 36), accompanying forms |
| `foreign_subsidiary_dividend` | foreign subsidiary dividend — exclusion vs foreign tax credit |
| `foreign_subsidiary_liquidation` | Liquidation of a foreign subsidiary — deemed dividend or liquidation loss and the fiscal year of deduction (CITA art.16(1)4) |
| `cfc_deemed_dividend` | CFC deemed dividend on retained earnings — low-tax test, 10% ownership, exclusions, distributable retained earnings, full/passive inclusion (Int'l Tax Adjustment Act arts. 27–31) |
| `cfc_actual_dividend` | CFC actual dividend exclusion — when previously deemed-dividend income is actually distributed, exclude it in order of accrual (incl. intermediate-company cap); returns the exclusion adjustment and updated ledger (ITA art.32(1), Decree art.68; pre-2021 articles by year) |
| `cfc_share_disposal` | CFC share disposal exclusion — (deemed dividends on the sold shares − actual dividends on them), capped at the gain (ITA art.32(2); pre-2021 articles by year) |
| `overseas_subsidiary_statement` | Overseas subsidiary statement & financial status (Act art. 58, Decree art. 98) — filing targets (10%/KRW 100M, related party), loss-transaction statement, 6-month deadline, accounting identity checks |
| `expat_cost_recharge` | expat cost recharge — arm-length fee, deduction, overseas work exemption |
| `individual_foreign_tax_credit` | individual foreign tax credit: per-country limit, treaty-rate cap, 10-year carryforward, retirement income (Income Tax Act art. 57) |
| `foreign_exchange_reporting` | overseas direct investment: FX reporting (prior/post) deadline, bank, documents, follow-up reports, liquidation, NTS investment statement deadline |
| `overseas_account_reporting` | overseas financial account reporting: duty (month-end balance over KRW 500m), exemptions, deadline, penalties and reductions (Int'l Tax Adjustment Act arts. 53, 90) |
| `corporate_filing_obligations` | external audit, tax adjustment, international transaction filing obligations |
| `excess_interest_limits` | Order of interest-deduction limits: 30% earnings-stripping cap versus thin capitalization, then hybrids and transfer pricing |
| `foreign_asset_capital_gains_tax` | Capital gains tax on a resident's foreign assets — FX at receipt/payment dates, no long-term holding deduction, basic deduction (by group through 2019), per-asset foreign tax credit limit (A×B/C) or expense deduction, pre-2020 foreign shares at 10%/20% (ITA Arts. 118-2 to 118-8) |
| `hybrid_instrument_interest` | Anti-hybrid interest: disallowed or added-back amount for interest untaxed abroad, and the daily interest charge |
| `nonresident_income_tax_return` | Nonresident income tax — taxation method under ITA Art. 121 (mostly final withholding), global income tax only with a domestic place of business or real-estate income (own personal deduction only, no special or standard credits), wages and pensions under Art. 126(5), personal-services election |
| `overseas_reporting_obligations` | Overseas asset filing due dates: accounts, direct investment, real estate, trusts, penalties, explanation deadline and limitation period |
| `tp_adjustment_followup` | After a transfer-pricing adjustment: provisional reserve, repatriation certificate deadline, interest, deemed dividend or contribution |

</details>
<details>
<summary><b>Tax crimes and nominee property</b> (3)</summary>

| Tool | What it does |
|---|---|
| `tax_crime_settlement_amount` | Tax-crime settlement (notice disposition) amount — per the Tax Crime Procedure Decree schedule (2014/2019/2026 versions): 1st/2nd/3rd+ amounts, habitual increase, voluntary-amendment reductions, aiding/impairment, concurrence rules, 10-won truncation and statutory fine caps |
| `nominee_gift_tax` | Gift tax on deemed gifts of nominee-held property (IGTA art. 45-2) — tax base (value less appraisal fee, no gift deduction), computed tax, filing credit, taxpayer by period, filing deadline and assessment-period expiry |
| `offshore_consequences` | Assessment period, filing and late-payment penalties, total and criminal thresholds for one offshore case |

</details>
<details>
<summary><b>Tax incentives (credits, reductions) and minimum tax</b> (11)</summary>

| Tool | What it does |
|---|---|
| `sme_status` | SME and small-enterprise status for tax purposes — revenue thresholds by industry (2016, 2017–2024, 2025–), total assets, independence, domestic affiliates, grace period (STTCA Decree art.2) |
| `startup_tax_reduction` | Startup SME tax reduction — eligibility, rate, period and amount by founding date, region, youth founder and industry incl. contract manufacturing and online retail (STTCA art.6) |
| `sme_special_tax_reduction` | SME special tax reduction — rate by size, region and industry, KRW 100m cap, minimum tax (STTCA art.7) |
| `reduction_income_segments` | Income eligible for a tax reduction when eligible and other businesses are run together — allocation of common income and expenses, loss offset across businesses, attribution of deducted loss carryforwards, main business (STTCA Art. 143; CIT Enforcement Rule Arts. 75–76) |
| `integrated_employment_credit` | Integrated employment tax credit — increase in regular employees × per-person amount, credited in the first year and the following 1–2 years, stopped on a decrease, plus conversion to regular status and return from childcare leave, recapture on a decrease, and the revised formula for tax year 2026 (STTCA Art. 29-8, 2023–2026) |
| `employment_increase_credit` | Tax credit for increased employment — headcount increases in 2018–2024 × per-person amount, second- and third-year credits, stop and recapture on a decrease, the 2020 deferral of recapture, choice against the integrated employment credit (STTCA Arts. 29-7 and 127(11)) |
| `integrated_investment_credit` | Integrated investment tax credit — basic rate by year, company size and asset class, additional credit on the excess over the prior three-year average, temporary credit for 2023–2025, exclusion of expansion investment in the Seoul overconcentration control zone (STTCA Arts. 24 and 130, 2021–2026) |
| `rnd_tax_credit` | R&D tax credit — general research and workforce development expenses: current-year amount versus incremental amount, with the four-year average condition (STTCA Art. 10(1)(3), 2016–2026) |
| `minimum_tax` | minimum tax |
| `minimum_tax_adjustment` | minimum tax adjustment (exclusion order, Forms 4 and 8(a)) |
| `rural_special_tax` | Special tax for rural development — 20% of income or corporate tax reduced under the STTCA, with exemption status by article (Act Art. 4 and Decree Art. 4 lists by year, 2016–2026, with the application rules of each amending decree) |

</details>
<details>
<summary><b>Income, withholding, transfer, inheritance</b> (38)</summary>

| Tool | What it does |
|---|---|
| `income_tax` | income tax |
| `withholding_tax` | withholding |
| `nonresident_withholding` | non-resident withholding |
| `nonresident_capital_gains_withholding` | withholding on Korean real estate/securities gains of nonresidents and foreign corporations |
| `foreign_gift_tax` | gift tax on a resident's gift of foreign property to a nonresident (LCITA Art. 35) |
| `nonresident_inheritance_gift` | inheritance tax for nonresident decedents, gift tax for nonresident donees |
| `withholding_return` | monthly withholding tax return (Form 21, page 1) — subtotals by income code, grand total, refund offset and tax payable (2016–2026 attribution years, using the form in force on the filing date) |
| `retirement_income_tax` | retirement income |
| `executive_retirement_limit` | executive retirement income limit and excess treated as wages |
| `wage_income_tax` | wage income |
| `foreign_worker_flat_tax` | foreign worker flat-rate tax (17%/19%) vs progressive tax (STTCL Art. 18-2) |
| `foreign_expert_income_reduction` | foreign engineer/researcher income tax reduction (STTCL Art. 18) |
| `daily_worker_withholding` | daily workers |
| `deemed_bonus_resettlement` | deemed bonus resettlement |
| `special_tax_credit` | special tax credit |
| `capital_gains_income` | capital gains, including residential pre-sale rights (tax base and tax with `apply_basic_deduction=True`) |
| `inheritance_tax` | inheritance tax with optional family-business deduction recapture and interest |
| `gift_tax` | gift tax |
| `estimated_business_income` | estimated business income |
| `personal_deduction` | personal deductions |
| `credit_card_deduction` | credit card, debit card and cash receipt deduction |
| `pension_income` | pension income |
| `income_loss_offset` | loss offset |
| `pension_account_withdrawal` | pension account withdrawal |
| `inheritance_gift_valuation` | inheritance/gift valuation |
| `capital_gains_tax` | capital gains tax (use `asset_type="분양권"` for residential pre-sale rights and `adjusted_area` for 2018–2020 transfers) |
| `housing_deemed_rent_income` | housing deemed rent |
| `excess_withdrawal_interest` | sole proprietor: non-deductible interest on liabilities exceeding business assets, highest interest rate first (ITA Enforcement Decree Arts. 61(1)2 and 78-2; Enforcement Rule Art. 27) |
| `housing_rental_income` | housing rental income |
| `child_tax_credit` | child tax credit |
| `rent_tax_credit` | employee monthly rent tax credit (tax years 2024–2026, STTCL Art. 95-2) |
| `dividend_tax_credit` | dividend tax credit |
| `religious_income` | religious income |
| `individual_donation_expense` | donation expense limit for sole proprietors |
| `capital_gains_unfair_transaction` | capital-gains unfair transaction: low-price transfer / high-price acquisition at market value (KRW 300m or 5%), gift-then-transfer within 10 years (art. 101) |
| `commercial_rental_income` | Individual non-residential rental income, including allocated prepaid rent and deemed rent on deposits |
| `payment_withholding_rows` | Withholding on several payment rows at once (sponsorship or service fees), each computed by the existing withholding tool, with totals |
| `personal_loss_carryback_refund` | Loss carryback refund of prior-year income tax for a sole proprietor SME, with loss left to carry forward |

</details>
<details>
<summary><b>VAT, penalties, limitation, refund claims and interest</b> (27)</summary>

| Tool | What it does |
|---|---|
| `vat_deemed_rent` | deemed rent |
| `vat_housing_land_rent_split` | VAT apportionment of rent and deposits for housing, appurtenant land and mixed-use buildings |
| `vat_deemed_input_credit` | deemed input credit |
| `vat_common_input_allocation` | common input allocation |
| `vat_simplified_taxpayer` | simplified taxpayer with optional e-filing and e-invoice issuance tax credits |
| `vat_card_sales_credit` | card sales credit |
| `vat_bad_debt_credit` | bad debt credit (added back to output tax on recovery) |
| `underreporting_penalty` | under-reporting penalty |
| `late_payment_penalty` | late payment penalty |
| `withholding_late_payment_penalty` | withholding tax late-payment penalty (Framework Act Art. 47-5: 3% + daily, capped); `tax="local"` for the local income tax collected with it (Framework Act on Local Taxes Art. 56) |
| `invoice_penalty` | invoice penalty |
| `invoice_penalty_bundle` | tax invoice penalties for one supply with several grounds — overlap excluded (VAT Act art. 60(2), (9)), then totals |
| `assessment_limitation` | assessment limitation period — counted from the final return due date, the accrual date, or the clawback event date |
| `refund_claim_deadline` | refund claim (경정청구) deadline — ordinary 5 years, subsequent-event 3 months, increased-assessment 3 months; weekend/holiday rule applied |
| `national_tax_refund_interest` | national tax refund interest by rate period, allocating refunds to the latest installments first |
| `vat_exempt_use_deemed_supply` | exempt-use deemed supply |
| `vat_input_tax_deduction` | input tax deduction check |
| `vat_inventory_input_credit` | inventory input credit on switching to general VAT taxation |
| `vat_deemed_supply_items` | deemed supply check |
| `vat_tax_base_adjustments` | VAT tax base adjustments — returns, allowances, discounts, incentives, bad debts, and sales paid with mileage/points (VAT Act art.29, Decree art.61) |
| `vat_supply_timing` | supply timing |
| `amended_return_timing_compare` | Amended or late return timing table: reduced filing penalty, late payment penalty and relief cut-off dates per filing date |
| `collection_prescription` | Extinctive prescription of national tax collection (5 or 10 years) with interruption and suspension |
| `nofiling_penalty` | No-filing penalty tax with revenue-based floor, zero-rated base add-on and late-filing reduction |
| `refund_claim_benefit` | Refund claim benefit sheet: deadline check, refund of tax, refund interest and linked local income tax refund |
| `tax_accrual_date` | When a national tax liability accrues and how it becomes fixed, by tax type |
| `vat_period_due` | VAT taxable period, preliminary and final return due dates, accrual dates; first period and closure |

</details>
<details>
<summary><b>Facts and ledgers → tax adjustments</b> (18)</summary>

| Tool | What it does |
|---|---|
| `bad_debt_adjustment` | bad debts |
| `entertainment_adjustment` | entertainment |
| `deemed_dividend_bonus_shares` | bonus-share deemed dividend |
| `financial_income_aggregate` | financial income |
| `other_income_aggregate` | other income |
| `earned_income_gross_pay` | employment gross pay |
| `simplified_vat_return` | simplified VAT return with optional e-filing and e-invoice issuance tax credits |
| `vat_return_general` | general-taxpayer VAT return (Form 21) aggregation — sums component-tool results down to net tax payable/refundable |
| `vat_foreign_currency_base` | foreign-currency VAT base conversion (Enforcement Decree §59, §95③) |
| `vat_reverse_charge` | reverse charge on services from foreign businesses (Article 52) |
| `common_input_tax` | common input tax |
| `input_tax_recalculation` | input tax recalculation |
| `bundled_supply_split` | land/building split |
| `depreciation_adjustment` | depreciation |
| `retirement_allowance_adjustment` | retirement allowance |
| `deemed_dividend_capital_reduction` | capital-reduction deemed dividend |
| `inventory_valuation_adjustment` | inventory valuation |
| `income_adjustment_total` | adjusted income total |

</details>
<details>
<summary><b>Shares and property valuation</b> (7)</summary>

| Tool | What it does |
|---|---|
| `stock_major_shareholder` | major-shareholder test for share transfers (shareholder register, aggregation) |
| `stock_capital_gains_tax` | capital gains tax on shares (taxability, rates, filing deadline) |
| `unlisted_stock_valuation` | unlisted share valuation for inheritance/gift (earnings/net-asset weighting, premium) |
| `stock_basis_income_tax` | unlisted share standard price under the Income Tax Act |
| `building_standard_price` | building standard price (NTS formula) |
| `stock_price_lookup` | listed share price lookup (KRX) |
| `official_property_price` | official land/housing price lookup (VWORLD, VWORLD_KEY) |

</details>
<details>
<summary><b>Local taxes</b> (21)</summary>

| Tool | What it does |
|---|---|
| `registration_license_tax` | registration license tax and local education tax for real estate and corporate registrations |
| `calc_acquisition_house` | Acquisition tax, local education tax, special rural tax, relief and filing deadline for individual home purchases |
| `vehicle_ownership_tax` | Non-commercial passenger vehicle ownership tax (2026–2027), including age relief, electric cars, local education tax and 2026 prepayment discounts |
| `vehicle_acquisition_tax` | Vehicle acquisition tax on standard sales (2026), including value-basis selection, the exemption threshold, and surtax status. Shows tax before and after confirmed multiple-child relief. |
| `residential_property_tax` | residential property tax with statutory caps, urban surcharge and local education tax |
| `acquisition_tax` | Real-estate acquisition tax at standard rates by cause, with optional metropolitan corporate surcharge, local education tax, rural special tax and due date |
| `corporate_local_income_tax` | Corporate local income tax by fiscal-year rate table, apportionment among municipalities and due date |
| `deemed_acquisition_majority_shareholder` | Deemed acquisition tax for majority shareholders: deemed share, tax base, 2% tax, rural special tax and due date |
| `fire_facility_resource_tax` | Local resource and facility tax for fire services on buildings (2016–2027): progressive rates, fire-risk 200%/300% and mixed-use split |
| `housing_holding_tax` | Housing comprehensive real estate holding tax and rural surtax for individuals (2023–2026, KRW) |
| `license_registration_tax` | Registration and license tax on licenses (2016–2027): rate by license class and municipality type, annual vs. new licenses |
| `local_assessment_limitation` | Local tax assessment limitation period (5, 7 or 10 years) with start date and expiry date |
| `local_comprehensive_income_tax` | Individual local income tax on comprehensive income, including local relief, prepayments and refunds (2021–2027, KRW). For final returns filed on or after January 1, 2023, set `request` to `분납` or `분할납부` to see each installment when the amount payable exceeds KRW 1,000,000. At or below that amount, the tool returns the full final return calculation with `분납 대상 아님` (ineligible for installments). |
| `local_refund_claim_deadline` | Local tax refund claim deadline: 5 years, 90 days after assessment notice, 90-day subsequent claim |
| `local_tax_penalty` | Local tax penalties for nonfiling, underreporting and late payment, including filing relief |
| `local_tax_refund_interest` | Local tax refund interest by rate period from the day after payment, with 1.5x rate for late refunds after appeal |
| `local_tax_relief` | Acquisition-tax relief under the Special Local Taxation Act — relief, 85% minimum-tax limit by edition, education and rural special tax effects, clawback interest |
| `nonresidential_property_tax` | Property tax on commercial buildings and land (2026–2027), using assessed values, land classifications and the tax burden cap |
| `resident_tax_business` | Resident tax for businesses: annual site levy and monthly payroll levy with due dates |
| `vehicle_tax_prepaid_refund` | Refund of prepaid annual vehicle tax after transfer or deregistration with local tax refund interest |
| `vehicle_tax_proration` | Prorated vehicle ownership tax, additional payment and refund for confirmed dates and principal paid |

</details>
<details>
<summary><b>Tax audit checks</b> (8)</summary>

| Tool | What it does |
|---|---|
| `related_judge` | related parties (incl. relatives sharing livelihood) |
| `kinship_check` | kinship |
| `ownership_ratio` | indirect ownership |
| `dominant_shareholder` | dominant shareholder |
| `tunnelling_gift` | tunnelling gift |
| `tunnelling_gift_nts` | tunnelling gift (NTS formula) |
| `return_precheck` | return pre-check |
| `precheck_schema` | pre-check input schema |

</details>
<details>
<summary><b>PDF table extraction</b> (3)</summary>

| Tool | What it does |
|---|---|
| `extract_relations` | relations |
| `tunnelling_from_pdf` | tunnelling materials |
| `return_precheck_pdf` | corporate tax return |

</details>
<details>
<summary><b>Tax collection</b> (1)</summary>

| Tool | What it does |
|---|---|
| `tax_priority_distribution` | national tax priority distribution |

</details>
<details>
<summary><b>Excel export and checking</b> (2)</summary>

| Tool | What it does |
|---|---|
| `export_workbook` | Korean statutory return forms (별지 서식) in Excel |
| `verify_workbook` | after you save a workbook you built yourself, checks its amount cells against the calculation tools (by call id) |

</details>
<details>
<summary><b>Tool finder</b> (1)</summary>

| Tool | What it does |
|---|---|
| `find_tool` | find the right tool in plain words |

</details>
<!-- 도구표 끝 -->

- **Statutory-form Excel**: see 'Excel — checking a workbook you built, and the statutory-form workbook' in the [guide](https://github.com/UpstageAI/korean-tax-calc-mcp/blob/main/docs/guide-en.md) for the forms. `entertainment_limit` also produces Form 23(a) and (b).
- **Cross-border adjustments chain on**: the arm's-length range, outbound loan interest, secondee cost, foreign subsidiary dividend, CFC and provision tools return adjustment items (type, amount, disposition, basis) with their results, so they go straight into `income_adjustment_total` and on to the statement of adjustments (Form 15). Arm's-length adjustments are recorded as provisional reserve (code 700) until repatriation is confirmed.
- **Ledger input**: adjustment tools take ledger lines as written (name, amount, receipt, nature) and return item judgments, adjustments and income dispositions.
- **Issue flags**: non-resident withholding and thin capitalization results list points that may be disputed and what to check (no conclusion).

## Sources — what the calculations were checked against

| Source | Used for | How it was checked |
|---|---|---|
| Statutes in force (Acts, Decrees, Rules) | year tables of rates, limits and credit rates; when requirements change | the version in force for each supported year; lookups go through korean-tax-mcp (law.go.kr Open API) |
| Addenda of amendments | from which tax year or transaction an amendment applies | application and transitional clauses; where none exists, rulings are searched, and if still unconfirmed the tool refuses and says so |
| Official forms | cell layout, line numbers and instructions for form templates | form PDFs on law.go.kr |
| NTS rulings and tribunal decisions | points the statute alone does not settle, cited by document number in the output | summary and full text on taxlaw.nts.go.kr |
| NTS filing guides | e.g. the formula for deemed gifts from related-party transactions | the published guide |
| Fact vocabulary (`facts_vocab.json`) | criteria and statutory basis for each item | bundled after checking against the statute |
| KRX and VWORLD public data | listed share prices, official land and housing prices | per call |
| Foreign Exchange Transactions Regulation | outbound investment filing and follow-up reports | all editions 2015–2026 |

Each result carries its statutory basis, and its notes say what could not be confirmed. The [changelog](https://github.com/UpstageAI/korean-tax-calc-mcp/blob/main/docs/changelog/1.12.0-and-earlier.md) records what each version was checked against.
