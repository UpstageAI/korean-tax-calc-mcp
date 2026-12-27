"""Registration groups and bilingual table entries for tools defined in server.py."""

LEGACY_GROUPS = {
    "corporate": {
        "titles": {"ko": "법인세", "en": "Corporate tax"},
        "rows": {
            "corporate_tax": {
                "ko": "산출세액",
                "en": "tax",
            },
            "entertainment_limit": {
                "ko": "기업업무추진비 한도",
                "en": "entertainment limit",
            },
            "deemed_interest": {
                "ko": "가지급금 인정이자와 귀속자별 소득처분",
                "en": "deemed interest and optional income disposition by recipient",
            },
            "unfair_transaction": {
                "ko": "부당행위 기준",
                "en": "unfair transaction test",
            },
            "loss_carryforward_limit": {
                "ko": "이월결손금 한도",
                "en": "loss carryforward limit",
            },
            "nonbusiness_interest_disallowance": {
                "ko": "업무무관 지급이자(가지급금 제외 판정·적수·순위)",
                "en": "non-business interest (advance exclusions, day-balances, ordering)",
            },
            "business_car_expense": {
                "ko": "업무용승용차",
                "en": "company cars",
            },
            "donation_limit": {
                "ko": "기부금 한도",
                "en": "donation limit",
            },
            "nonprofit_reserve_limit": {
                "ko": "비영리내국법인 고유목적사업준비금 손금산입 한도(법 제29조)",
                "en": "nonprofit reserve limit for inherent purpose business (Article 29)",
            },
            "bad_debt_allowance": {
                "ko": "대손충당금 한도",
                "en": "bad debt allowance",
            },
            "missing_receipt_disallowance": {
                "ko": "적격증빙 미수취",
                "en": "missing receipts",
            },
            "dividend_received_deduction": {
                "ko": "수입배당금 익금불산입",
                "en": "dividends received deduction",
            },
            "tax_adjustment_schedule": {
                "ko": "연도별 세무조정 묶음 — 여러 사업연도의 순손익·조정 → 각 사업연도 소득·이월결손금 공제·과세표준·산출세액·항목별 유보 잔액, 국외특수관계인 정상가격 조정의 임시유보·출자의 증가·이전소득 배당(법인세법 제14조·제13조·제67조, 국조령 제22조~제25조)",
                "en": "Multi-year tax adjustment schedule — book income and adjustments by year → taxable income, loss carryforward, tax base, tax, reserve balances by item",
            },
            "loss_carryback_refund": {
                "ko": "결손금 소급공제 환급 — 직전 사업연도 법인세 환급액과 이월할 결손금(법인세법 제72조)",
                "en": "Loss carryback refund for SMEs — refund of prior-year corporate tax and remaining loss to carry forward (CITA art.72)",
            },
            "qualified_merger_asset_adjustment": {
                "ko": "적격합병 자산조정계정 — 승계 자산별 자산조정계정(시가 − 피합병법인 세무상 장부가액)과 시가와 다르게 계상한 금액의 세무조정·소득처분(법인세법 제44조의3①, 영 제80조의4①)",
                "en": "Qualified merger asset adjustment account — per acquired asset, the adjustment account (fair value less the merged company's tax basis) and the adjustment for amounts booked away from fair value, with dispositions (CITA art.44-3(1), Decree art.80-4(1))",
            },
            "loss_carryforward_ledger": {
                "ko": "이월결손금 다기간 추적 — 발생 연도별 잔액, 연도별 공제액·과세표준, 공제기간 경과 소멸(법인세법 제13조①, 영 제10조②)",
                "en": "Multi-year loss carryforward ledger — balance by year of origin, annual deduction and tax base, expiry (CITA art.13(1), Decree art.10(2))",
            },
            "provision_reserve_ledger": {
                "ko": "충당부채(포인트·마일리지, 판매보증) 세무조정 다기간 추적 — 연도별 적립·사용·유효기간 소멸에 따른 손금불산입·손금산입·유보 잔액(법인세법 제40조)",
                "en": "Multi-year tax adjustments for provisions (loyalty points, warranties) — add-back on accrual, deduction on use, reversal on expiry, reserve balance (CITA art.40)",
            },
            "asset_grant_reserve": {
                "ko": "일시상각충당금",
                "en": "asset grant reserve",
            },
            "corporate_deemed_rent_income": {
                "ko": "임대보증금 간주익금",
                "en": "deemed rent income on deposits",
            },
            "liquidation_income": {
                "ko": "청산소득",
                "en": "liquidation income",
            },
            "disaster_loss_credit": {
                "ko": "재해손실세액공제",
                "en": "disaster loss credit",
            },
        },
    },
    "international": {
        "titles": {"ko": "국제조세·해외 거래", "en": "International tax and cross-border"},
        "rows": {
            "foreign_tax_credit": {
                "ko": "외국납부세액공제",
                "en": "foreign tax credit",
            },
            "branch_profits_tax": {
                "ko": "외국법인 지점세(법인세법 제96조) — 재투자 인정액·자본금상당액 증감·송금액 기준, 조약 세율",
                "en": "branch profits tax on a foreign corporation's Korean PE (CITA Art. 96)",
            },
            "emigration_exit_tax": {
                "ko": "국외전출세(소득세법 제118조의9~18) — 출국일 시가 의제 양도, 연도별 세율, 신고·납부유예 안내",
                "en": "departure tax on a resident major shareholder's Korean shares (ITA Arts. 118-9 to 118-18)",
            },
            "emigration_exit_tax_after_sale": {
                "ko": "국외전출세 출국 뒤 실제 양도 — 조정공제·외국납부세액공제·비거주자 세액공제, 경정청구 기한, 납부유예 이자상당액(소득세법 제118조의12~제118조의16)",
                "en": "exit tax adjustments after the actual sale — adjustment, foreign tax and nonresident credits, refund claim deadline, deferral interest",
            },
            "thin_capitalization": {
                "ko": "과소자본",
                "en": "thin capitalization",
            },
            "arm_length_range": {
                "ko": "정상가격 범위와 조정액 — 비교대상 이익률로 사분위·전체 범위, 중위값, 분석대상 값의 범위 안 여부, 조정액과 조정 방향(국조령 제15조⑤⑥). 사분위 계산법 기본은 국세청 기본통칙 8-15…1(위치 (n+2)/4·(3n+2)/4), 엑셀 QUARTILE.INC·EXC·미국식(26 CFR §1.482-1(e)(2)(iii)(C))은 선택, 결과에 세 방식 민감도. 분석대상이 국내 법인인지 국외 법인인지는 필수 입력",
                "en": "Arm's length range and adjustment — interquartile/full range, median, whether the tested value is inside, adjustment amount and direction (ITA Decree art.15(5)(6)). Whether the tested party is domestic or foreign is required. Quartile method: Korean NTS basic ruling 8-15…1 by default (positions (n+2)/4 and (3n+2)/4), with Excel QUARTILE.INC, EXC or the US definition (26 CFR §1.482-1(e)(2)(iii)(C)) as options and a three-method sensitivity in the output",
            },
            "tp_comparable_screen": {
                "ko": "비교대상 기업 선정 — 유료 데이터베이스에서 내보낸 후보 목록(CSV·엑셀)에 독립성·자료·업종·규모·손실·연구개발·광고·특수관계 매출·부문·특수 상황 기준과 사람의 판단(사유 필수)을 적용해 회사별 탈락 사유표, 최종 비교대상, 다년 가중평균 지표, 사분위 범위, 기준을 바꿨을 때의 민감도, 개별기업보고서 부록 표를 냄. 도구가 스스로 적용하는 기준은 법정(최대주주 50%, 둘 이상)뿐이고 관행 기준은 `screens`로 받은 값만(값·출처는 조문 MCP `transfer_pricing_guide`). 지속 손실은 기본 사람 확인(자동 제외는 선택), 연도별로 비교대상이 달라도 됨(전 연도 자료 필수는 선택), 다년 범위와 함께 연도별 사분위 범위, 운전자본 조정(선택)을 켜면 조정 전·후 범위",
                "en": "Comparable company screening — applies independence, data, industry, size, loss, R&D, advertising, related-party revenue, segment and special-situation screens plus human decisions (reason required) to a candidate list exported from a paid database (CSV/Excel); returns a per-company rejection matrix, final set, multi-year weighted PLI, interquartile range, sensitivity to screen choices and report annex tables. Statutory (50% related-party) vs. practice thresholds are labelled. Persistent losses go to human review by default (auto-exclusion optional), comparables may differ by year (all-years requirement optional), year-by-year quartile ranges alongside the multi-year range, and before/after ranges when the optional working-capital adjustment is on. Practice screens (independence %, R&D/advertising caps, loss years, outlier multiple) apply only when passed in `screens`; otherwise only the statutory 50% and two-or-more tests",
            },
            "ksic_lookup": {
                "ko": "한국표준산업분류(11차) 코드 찾기 — 업종 이름 ↔ 코드, 상위 단계·하위 세세분류, 10차 코드 → 11차(구·신 연계표). 국내 비교기업 후보에 넣을 코드를 정할 때. 분류표는 통계청 고시 해설서 원문에서 뽑아 단계별 항목 수를 고시 표와 대조",
                "en": "Korean Standard Industrial Classification (KSIC, 11th revision) lookup — industry name ↔ code, parent levels and sub-classes, 10th-revision codes mapped to the 11th. Use it to pick industry codes for the Korean comparable candidates tool. Extracted from the Statistics Korea notice's explanatory book, with item counts per level checked against the notice",
            },
            "kr_comparable_candidates": {
                "ko": "국내 비교기업 후보 — OpenDART 공시(상장 재무 API·비상장 감사보고서 원문)에서 업종 코드로 후보를 모아 연도별 재무와 후보 프로필(매출 구성 6갈래·재고·원재료 재고·유형/무형자산·연구개발·광고·운전자본·특수관계 매출·최대주주 지분)을 근거(접수번호·계정)와 값 상태(확보/불명-없음/불명-못찾음)로 냄. 후보 행은 `tp_comparable_screen` 입력 열 그대로. 등록 업종 코드가 입력보다 짧은 후보에는 분류표의 형제 항목 중 어디에 드는지 판정과 근거 문장을 붙임(참고용, 후보는 빼지 않음 — `short_code_subclass='거름'`이면 뺌, UPSTAGE_API_KEY 필요). 한 번 실행의 Solar 호출은 `max_solar_calls`(기본 60)까지 — 넘으면 그 뒤 후보는 규칙 분류·'확인 필요'로 남기고 다시 실행하면 이어감. 본인 DART_API_KEY 필요",
                "en": "Korean comparable candidates — collects candidates by industry code from OpenDART filings (financial API for listed companies, audit report originals for unlisted ones) and returns yearly financials plus a candidate profile (6-way revenue mix, inventory, raw material inventory, tangible/intangible assets, R&D, advertising, working capital, related-party revenue, largest shareholder) with evidence (filing number, account) and a status for every value (found / absent / not found). Candidate rows use the `tp_comparable_screen` input columns. Needs your own DART_API_KEY",
            },
            "kr_comparable_profile_compare": {
                "ko": "국내 비교기업 프로필 비교 — 분석대상 프로필(비율)과 후보 프로필을 매출 구성·재고·유형자산·연구개발·광고·판관비·품목 키워드의 차이·배수를 내고, `rules`로 받은 기준으로 가까움/다름/불명을 판정해(재고·유형자산은 하나만 다르면 사람 확인, 둘 다면 제외 후보) 특수관계 거래 비중·실질 지배 신호 문장(법정 판정 아님)·지속 손실은 사람 확인으로 돌려 포함 후보·사람 확인·제외 후보로 나누고, 사람 확인 목록(사유·근거)과 `tp_comparable_screen` manual_decisions 초안(사람 확정)을 냄. 관행 기준값은 도구에 없음 — `rules`가 없으면 법정 기준만. 사유 코드와 기준값마다 법정·법정 준용·관행·우리 규칙 구분 표시",
                "en": "Korean comparable profile comparison — compares the tested party's ratio profile with each candidate profile item by item (revenue mix, inventory, tangible assets, R&D, advertising) as close / different / unknown, splits candidates into include / human review / exclude, and returns the review list (reasons, evidence) and draft `tp_comparable_screen` manual_decisions for a person to confirm. Thresholds are adjustable defaults. Revenue mix is the core item; one of inventory or tangible assets differing goes to human review, both (or raw-material inventory as well) to exclusion candidates; advertising, SG&A ratio and product-keyword mismatches, related-party sales or purchases of 20%+, de facto control sentences (not a statutory related-party finding) and persistent losses go to human review; reason codes and a statutory / practice / own-rule label on every threshold. No practice thresholds are built in — they come in as `rules` (values and sources from the companion korean-tax-mcp `transfer_pricing_guide`); without them only statutory tests apply",
            },
            "international_transaction_statement": {
                "ko": "국제거래명세서(국조칙 별지 제16호서식(갑)) 칸 집계 — 국외특수관계인별 매출·매입 계, 대여금·차입금 적수(금액×일수)·평균, 국제거래명세서·요약손익계산서·정상가격 산출방법 신고서 제출 의무(국조법 제16조②·시행령 제36조)·기한, 함께 낼 서식",
                "en": "International transaction statement (Enforcement Rule Form 16(A)) — per-related-party sales/purchase totals, loan balance × days and average, filing obligation and deadline (Act art. 16(2), Decree art. 36), accompanying forms",
            },
            "foreign_subsidiary_dividend": {
                "ko": "외국자회사 수입배당금 익금불산입·외국납부세액공제",
                "en": "foreign subsidiary dividend — exclusion vs foreign tax credit",
            },
            "foreign_subsidiary_liquidation": {
                "ko": "해외 자회사 청산 손익 — 의제배당 또는 청산손실과 손금 귀속 사업연도(법인세법 제16조①4호)",
                "en": "Liquidation of a foreign subsidiary — deemed dividend or liquidation loss and the fiscal year of deduction (CITA art.16(1)4)",
            },
            "cfc_deemed_dividend": {
                "ko": "특정외국법인(CFC) 유보소득 배당간주액 — 저율과세·지분율 10%·적용제외·배당가능 유보소득·적용되는 배당간주(전부/수동소득) 판정(국조법 제27조~제31조)",
                "en": "CFC deemed dividend on retained earnings — low-tax test, 10% ownership, exclusions, distributable retained earnings, full/passive inclusion (Int'l Tax Adjustment Act arts. 27–31)",
            },
            "cfc_actual_dividend": {
                "ko": "특정외국법인 실제 배당의 익금불산입 — 배당간주로 과세된 유보소득을 실제로 배당받으면 발생 순서대로 소진해 익금불산입(중간외국법인 경유 한도 포함), 세무조정 익금불산입·△유보와 원장 갱신(국조법 제32조①·영 제68조, 2016~2020 구 조문)",
                "en": "CFC actual dividend exclusion — when previously deemed-dividend income is actually distributed, exclude it in order of accrual (incl. intermediate-company cap); returns the exclusion adjustment and updated ledger (ITA art.32(1), Decree art.68; pre-2021 articles by year)",
            },
            "cfc_share_disposal": {
                "ko": "특정외국법인 주식 양도 때 배당간주 미배당분의 익금불산입 — (양도 주식분 배당간주금액 − 실제 배당액)을 양도차익 한도로(국조법 제32조②, 2016~2020 구 조문)",
                "en": "CFC share disposal exclusion — (deemed dividends on the sold shares − actual dividends on them), capped at the gain (ITA art.32(2); pre-2021 articles by year)",
            },
            "overseas_subsidiary_statement": {
                "ko": "해외현지법인 명세서·재무상황표 — 제출 대상(10%·1억원, 특수관계)·손실거래명세서·기한(6개월), 재무상황표 항등식 확인(국조법 제58조, 영 제98조)",
                "en": "Overseas subsidiary statement & financial status (Act art. 58, Decree art. 98) — filing targets (10%/KRW 100M, related party), loss-transaction statement, 6-month deadline, accounting identity checks",
            },
            "expat_cost_recharge": {
                "ko": "해외 파견 인건비 청구액·정상가격·손금·비과세",
                "en": "expat cost recharge — arm-length fee, deduction, overseas work exemption",
            },
            "individual_foreign_tax_credit": {
                "ko": "거주자 외국납부세액공제 — 국가별 한도·조약 제한세율 상한·10년 이월·퇴직소득(소득세법 제57조)",
                "en": "individual foreign tax credit: per-country limit, treaty-rate cap, 10-year carryforward, retirement income (Income Tax Act art. 57)",
            },
            "foreign_exchange_reporting": {
                "ko": "해외직접투자 해당 여부·외국환 신고(사전/사후) 기한·기관·서류, 사후관리 보고서 일정, 청산, 해외직접투자명세 기한",
                "en": "overseas direct investment: FX reporting (prior/post) deadline, bank, documents, follow-up reports, liquidation, NTS investment statement deadline",
            },
            "overseas_account_reporting": {
                "ko": "해외금융계좌 신고의무(월말 잔액 5억 초과)·면제·신고기한·미신고 과태료·수정신고 감경·소명 불이행 과태료(국조법 제53조·제90조)",
                "en": "overseas financial account reporting: duty (month-end balance over KRW 500m), exemptions, deadline, penalties and reductions (Int'l Tax Adjustment Act arts. 53, 90)",
            },
            "corporate_filing_obligations": {
                "ko": "외부감사·외부세무조정·국제거래 자료 제출 의무 판정",
                "en": "external audit, tax adjustment, international transaction filing obligations",
            },
        },
    },
    "tax_crime": {
        "titles": {"ko": "조세범·명의신탁", "en": "Tax crimes and nominee property"},
        "rows": {
            "tax_crime_settlement_amount": {
                "ko": "통고처분 벌금상당액 — 조세범 처벌절차법 시행령 별표(2014.6.30.·2019.2.12.·2026.2.27. 개정본)로 범칙행위별 1차·2차·3차 이상 금액, 상습 가중·수정신고 감경·방조·심신미약, 경합(가장 무거운 것 + 1/2 또는 합산), 10원 미만 절사, 처벌법 벌금 상한",
                "en": "Tax-crime settlement (notice disposition) amount — per the Tax Crime Procedure Decree schedule (2014/2019/2026 versions): 1st/2nd/3rd+ amounts, habitual increase, voluntary-amendment reductions, aiding/impairment, concurrence rules, 10-won truncation and statutory fine caps",
            },
            "nominee_gift_tax": {
                "ko": "명의신탁재산 증여의제 증여세 — 과세표준(명의신탁재산의 금액 − 감정평가수수료, 증여재산공제 없음)·산출세액·신고세액공제, 납세의무자(2019.1.1. 이후 의제분 실제소유자, 2018 이전 취득 해태분 종전), 신고기한·부과제척기간 만료일",
                "en": "Gift tax on deemed gifts of nominee-held property (IGTA art. 45-2) — tax base (value less appraisal fee, no gift deduction), computed tax, filing credit, taxpayer by period, filing deadline and assessment-period expiry",
            },
        },
    },
    "incentives": {
        "titles": {"ko": "조세특례(세액공제·감면)·최저한세", "en": "Tax incentives (credits, reductions) and minimum tax"},
        "rows": {
            "sme_status": {
                "ko": "중소기업·소기업 해당 여부 — 업종별 매출 기준(2016, 2017~2024, 2025~), 자산총액, 독립성, 국내 관계기업 합산, 유예기간(조특령 제2조)",
                "en": "SME and small-enterprise status for tax purposes — revenue thresholds by industry (2016, 2017–2024, 2025–), total assets, independence, domestic affiliates, grace period (STTCA Decree art.2)",
            },
            "startup_tax_reduction": {
                "ko": "창업중소기업 세액감면 — 창업일·지역·청년·업종(위탁제조·통신판매 포함)별 대상 판정·감면율·감면기간·감면세액(조특법 제6조)",
                "en": "Startup SME tax reduction — eligibility, rate, period and amount by founding date, region, youth founder and industry incl. contract manufacturing and online retail (STTCA art.6)",
            },
            "sme_special_tax_reduction": {
                "ko": "중소기업 특별세액감면 — 규모·지역·업종별 감면율, 한도 1억원, 최저한세(조특법 제7조)",
                "en": "SME special tax reduction — rate by size, region and industry, KRW 100m cap, minimum tax (STTCA art.7)",
            },
            "reduction_income_segments": {
                "ko": "구분경리 감면 대상 소득 — 감면 사업과 그 밖의 사업의 공통익금·공통손금 안분, 결손 사업 결손금 안분, 공제한 이월결손금 귀속, 주된 사업(조특법 제143조, 법인칙 제75조·제76조)",
                "en": "Income eligible for a tax reduction when eligible and other businesses are run together — allocation of common income and expenses, loss offset across businesses, attribution of deducted loss carryforwards, main business (STTCA Art. 143; CIT Enforcement Rule Arts. 75–76)",
            },
            "integrated_employment_credit": {
                "ko": "통합고용세액공제 — 상시근로자 증가 인원 × 1인당 금액, 최초 공제 과세연도와 뒤 1~2년, 감소 시 중단·추가 납부, 정규직 전환·육아휴직 복귀, 2026 과세연도 개정 계산식(조특법 제29조의8, 2023~2026)",
                "en": "Integrated employment tax credit — increase in regular employees × per-person amount, credited in the first year and the following 1–2 years, stopped on a decrease, plus conversion to regular status and return from childcare leave, recapture on a decrease, and the revised formula for tax year 2026 (STTCA Art. 29-8, 2023–2026)",
            },
            "employment_increase_credit": {
                "ko": "고용증대 세액공제 — 2018~2024년 증가 인원 × 1인당 금액, 2·3차 공제, 감소 시 중단·추가 납부, 2020년 사후관리 유예, 통합고용과의 선택(조특법 제29조의7·제127조⑪)",
                "en": "Tax credit for increased employment — headcount increases in 2018–2024 × per-person amount, second- and third-year credits, stop and recapture on a decrease, the 2020 deferral of recapture, choice against the integrated employment credit (STTCA Arts. 29-7 and 127(11))",
            },
            "integrated_investment_credit": {
                "ko": "통합투자세액공제 — 연도·규모·자산 구분별 기본공제율, 직전 3년 평균 초과분 추가공제, 2023~2025 임시 공제, 수도권과밀억제권역 증설투자 배제(조특법 제24조·제130조, 2021~2026)",
                "en": "Integrated investment tax credit — basic rate by year, company size and asset class, additional credit on the excess over the prior three-year average, temporary credit for 2023–2025, exclusion of expansion investment in the Seoul overconcentration control zone (STTCA Arts. 24 and 130, 2021–2026)",
            },
            "rnd_tax_credit": {
                "ko": "연구·인력개발비 세액공제 — 일반연구·인력개발비 당기분과 증가분 중 선택, 4년 연평균 요건(조특법 제10조①3호, 2016~2026)",
                "en": "R&D tax credit — general research and workforce development expenses: current-year amount versus incremental amount, with the four-year average condition (STTCA Art. 10(1)(3), 2016–2026)",
            },
            "minimum_tax": {
                "ko": "최저한세",
                "en": "minimum tax",
            },
            "minimum_tax_adjustment": {
                "ko": "최저한세 조정(감면·공제 배제 순서·별지 제4호·제8호서식(갑))",
                "en": "minimum tax adjustment (exclusion order, Forms 4 and 8(a))",
            },
            "rural_special_tax": {
                "ko": "농어촌특별세 — 조특법 감면세액 × 20%, 조문별 비과세 여부(농특세법 제4조·시행령 제4조, 2016~2026 연도별 목록과 개정 부칙 적용례)",
                "en": "Special tax for rural development — 20% of income or corporate tax reduced under the STTCA, with exemption status by article (Act Art. 4 and Decree Art. 4 lists by year, 2016–2026, with the application rules of each amending decree)",
            },
        },
    },
    "income": {
        "titles": {"ko": "소득세·원천·양도·상속증여", "en": "Income, withholding, transfer, inheritance"},
        "rows": {
            "income_tax": {
                "ko": "종합소득세",
                "en": "income tax",
            },
            "withholding_tax": {
                "ko": "원천징수",
                "en": "withholding",
            },
            "nonresident_withholding": {
                "ko": "비거주자 원천징수",
                "en": "non-resident withholding",
            },
            "nonresident_capital_gains_withholding": {
                "ko": "비거주자·외국법인 국내 부동산·주식 양도소득 원천징수(10%·양도차익 20% 중 적은 금액, 상장주식 25% 미만·조약 면제 제외)",
                "en": "withholding on Korean real estate/securities gains of nonresidents and foreign corporations",
            },
            "foreign_gift_tax": {
                "ko": "국외 증여 증여세(거주자가 비거주자에게 국외 재산 증여 — 증여자 납부, 외국납부세액공제 한도, 국조법 제35조)",
                "en": "gift tax on a resident's gift of foreign property to a nonresident (LCITA Art. 35)",
            },
            "nonresident_inheritance_gift": {
                "ko": "비거주자 상속세(기초공제 2억원만, 신고기한 9개월)·비거주자 수증자 증여세(증여재산공제 없음, 연대납부)",
                "en": "inheritance tax for nonresident decedents, gift tax for nonresident donees",
            },
            "withholding_return": {
                "ko": "원천징수이행상황신고서(별지 제21호서식 제1쪽) 집계 — 코드별 가감계·총합계·조정환급·납부세액(2016~2026년 귀속, 신고일에 시행 중인 서식)",
                "en": "monthly withholding tax return (Form 21, page 1) — subtotals by income code, grand total, refund offset and tax payable (2016–2026 attribution years, using the form in force on the filing date)",
            },
            "retirement_income_tax": {
                "ko": "퇴직소득세",
                "en": "retirement income",
            },
            "executive_retirement_limit": {
                "ko": "임원 퇴직소득 한도·근로소득 전환액",
                "en": "executive retirement income limit and excess treated as wages",
            },
            "wage_income_tax": {
                "ko": "근로소득세",
                "en": "wage income",
            },
            "foreign_worker_flat_tax": {
                "ko": "외국인근로자 단일세율(17%·19%) vs 누진세율 비교 — 적용기간·시작 기한·특수관계기업·사택 이익, 지방소득세 포함 (조특법 제18조의2)",
                "en": "foreign worker flat-rate tax (17%/19%) vs progressive tax (STTCL Art. 18-2)",
            },
            "foreign_expert_income_reduction": {
                "ko": "외국인기술자 소득세 감면 — 최초 근로일별 감면 구간과 감면세액 (조특법 제18조)",
                "en": "foreign engineer/researcher income tax reduction (STTCL Art. 18)",
            },
            "daily_worker_withholding": {
                "ko": "일용근로자",
                "en": "daily workers",
            },
            "deemed_bonus_resettlement": {
                "ko": "소득처분 상여 재정산",
                "en": "deemed bonus resettlement",
            },
            "special_tax_credit": {
                "ko": "특별세액공제",
                "en": "special tax credit",
            },
            "capital_gains_income": {
                "ko": "양도소득 (주택 분양권 포함, 과세표준·산출세액은 `apply_basic_deduction=True`)",
                "en": "capital gains, including residential pre-sale rights (tax base and tax with `apply_basic_deduction=True`)",
            },
            "inheritance_tax": {
                "ko": "상속세와 가업상속 사후관리 추징세액·이자상당액",
                "en": "inheritance tax with optional family-business deduction recapture and interest",
            },
            "gift_tax": {
                "ko": "증여세",
                "en": "gift tax",
            },
            "estimated_business_income": {
                "ko": "추계 사업소득",
                "en": "estimated business income",
            },
            "personal_deduction": {
                "ko": "인적공제",
                "en": "personal deductions",
            },
            "credit_card_deduction": {
                "ko": "신용카드 등 사용금액 소득공제",
                "en": "credit card, debit card and cash receipt deduction",
            },
            "pension_income": {
                "ko": "연금소득금액",
                "en": "pension income",
            },
            "income_loss_offset": {
                "ko": "결손금 공제",
                "en": "loss offset",
            },
            "pension_account_withdrawal": {
                "ko": "연금계좌 인출",
                "en": "pension account withdrawal",
            },
            "inheritance_gift_valuation": {
                "ko": "상속·증여재산 평가",
                "en": "inheritance/gift valuation",
            },
            "capital_gains_tax": {
                "ko": "양도소득 산출세액 (주택 분양권은 `asset_type=\"분양권\"`, 2018~2020년 양도는 `adjusted_area` 입력)",
                "en": "capital gains tax (use `asset_type=\"분양권\"` for residential pre-sale rights and `adjusted_area` for 2018–2020 transfers)",
            },
            "housing_deemed_rent_income": {
                "ko": "주택 간주임대료",
                "en": "housing deemed rent",
            },
            "excess_withdrawal_interest": {
                "ko": "초과인출금 지급이자 필요경비불산입 — 개인사업자의 부채가 사업용 자산을 넘는 금액에 상당하는 지급이자, 높은 이자율 차입금부터(소득세법 시행령 제61조①2호·제78조의2, 시행규칙 제27조)",
                "en": "sole proprietor: non-deductible interest on liabilities exceeding business assets, highest interest rate first (ITA Enforcement Decree Arts. 61(1)2 and 78-2; Enforcement Rule Art. 27)",
            },
            "housing_rental_income": {
                "ko": "주택임대소득(비과세·분리과세)",
                "en": "housing rental income",
            },
            "child_tax_credit": {
                "ko": "자녀세액공제",
                "en": "child tax credit",
            },
            "rent_tax_credit": {
                "ko": "근로자 월세액 세액공제(2024~2026 귀속, 조세특례제한법 제95조의2)",
                "en": "employee monthly rent tax credit (tax years 2024–2026, STTCL Art. 95-2)",
            },
            "dividend_tax_credit": {
                "ko": "배당세액공제(비교산출세액)",
                "en": "dividend tax credit",
            },
            "religious_income": {
                "ko": "종교인소득",
                "en": "religious income",
            },
            "individual_donation_expense": {
                "ko": "개인사업자 기부금 필요경비 한도",
                "en": "donation expense limit for sole proprietors",
            },
            "capital_gains_unfair_transaction": {
                "ko": "양도소득 부당행위계산 — 저가양도·고가취득 시가 재계산(3억·5% 기준), 증여 후 10년 내 양도 비교 판정(소득세법 제101조)",
                "en": "capital-gains unfair transaction: low-price transfer / high-price acquisition at market value (KRW 300m or 5%), gift-then-transfer within 10 years (art. 101)",
            },
        },
    },
    "vat": {
        "titles": {"ko": "부가세·가산세·제척기간·경정청구·환급", "en": "VAT, penalties, limitation, refund claims and interest"},
        "rows": {
            "vat_deemed_rent": {
                "ko": "간주임대료",
                "en": "deemed rent",
            },
            "vat_housing_land_rent_split": {
                "ko": "주택 부수토지와 겸용주택의 임대료·보증금 과세 안분",
                "en": "VAT apportionment of rent and deposits for housing, appurtenant land and mixed-use buildings",
            },
            "vat_deemed_input_credit": {
                "ko": "의제매입세액",
                "en": "deemed input credit",
            },
            "vat_common_input_allocation": {
                "ko": "공통매입세액 안분",
                "en": "common input allocation",
            },
            "vat_simplified_taxpayer": {
                "ko": "간이과세 납부세액 · 전자신고·전자세금계산서 발급세액공제 선택 적용",
                "en": "simplified taxpayer with optional e-filing and e-invoice issuance tax credits",
            },
            "vat_card_sales_credit": {
                "ko": "카드 발행세액공제",
                "en": "card sales credit",
            },
            "vat_bad_debt_credit": {
                "ko": "대손세액공제(회수하면 매출세액 가산)",
                "en": "bad debt credit (added back to output tax on recovery)",
            },
            "underreporting_penalty": {
                "ko": "과소신고가산세",
                "en": "under-reporting penalty",
            },
            "late_payment_penalty": {
                "ko": "납부지연가산세",
                "en": "late payment penalty",
            },
            "withholding_late_payment_penalty": {
                "ko": "원천징수 납부지연가산세(국세기본법 제47조의5, 3%+일할, 한도). `tax=\"local\"`이면 함께 특별징수한 지방소득세분(지방세기본법 제56조)",
                "en": "withholding tax late-payment penalty (Framework Act Art. 47-5: 3% + daily, capped); `tax=\"local\"` for the local income tax collected with it (Framework Act on Local Taxes Art. 56)",
            },
            "invoice_penalty": {
                "ko": "세금계산서 가산세",
                "en": "invoice penalty",
            },
            "invoice_penalty_bundle": {
                "ko": "세금계산서 가산세 묶음 — 한 거래에 가산세 사유가 여럿일 때 중복 배제(부가가치세법 제60조② 후문·⑨) 후 합계",
                "en": "tax invoice penalties for one supply with several grounds — overlap excluded (VAT Act art. 60(2), (9)), then totals",
            },
            "assessment_limitation": {
                "ko": "부과제척기간 — 확정신고기한·성립일(종합부동산세·인지세)·추징 사유 발생일 기산, 예정신고·중간예납기한 알림",
                "en": "assessment limitation period — counted from the final return due date, the accrual date, or the clawback event date",
            },
            "refund_claim_deadline": {
                "ko": "경정청구 기한(통상 5년·후발적 3개월·증액경정분 3개월, 토·일·공휴일 기한 특례 반영)",
                "en": "refund claim (경정청구) deadline — ordinary 5 years, subsequent-event 3 months, increased-assessment 3 months; weekend/holiday rule applied",
            },
            "national_tax_refund_interest": {
                "ko": "국세환급가산금 — 납부 다음 날부터 이율별로 계산하고 분할납부는 최근 납부일부터 소급",
                "en": "national tax refund interest by rate period, allocating refunds to the latest installments first",
            },
            "vat_exempt_use_deemed_supply": {
                "ko": "면세전용 간주공급",
                "en": "exempt-use deemed supply",
            },
            "vat_input_tax_deduction": {
                "ko": "매입세액 공제 판정",
                "en": "input tax deduction check",
            },
            "vat_inventory_input_credit": {
                "ko": "간이과세에서 일반과세로 전환할 때 재고매입세액 계산",
                "en": "inventory input credit on switching to general VAT taxation",
            },
            "vat_deemed_supply_items": {
                "ko": "간주공급 판정",
                "en": "deemed supply check",
            },
            "vat_tax_base_adjustments": {
                "ko": "과세표준 조정 — 반품(환입)·에누리·할인·장려금·대손금, 마일리지·포인트 결제 거래의 공급가액(부가가치세법 제29조, 시행령 제61조)",
                "en": "VAT tax base adjustments — returns, allowances, discounts, incentives, bad debts, and sales paid with mileage/points (VAT Act art.29, Decree art.61)",
            },
            "vat_supply_timing": {
                "ko": "공급시기 판정(예정·확정 귀속)",
                "en": "supply timing",
            },
        },
    },
    "adjustments": {
        "titles": {"ko": "사실관계·원장 → 세무조정", "en": "Facts and ledgers → tax adjustments"},
        "rows": {
            "bad_debt_adjustment": {
                "ko": "대손 조정",
                "en": "bad debts",
            },
            "entertainment_adjustment": {
                "ko": "기업업무추진비 조정",
                "en": "entertainment",
            },
            "deemed_dividend_bonus_shares": {
                "ko": "무상주 의제배당",
                "en": "bonus-share deemed dividend",
            },
            "financial_income_aggregate": {
                "ko": "금융소득 합산",
                "en": "financial income",
            },
            "other_income_aggregate": {
                "ko": "기타소득",
                "en": "other income",
            },
            "earned_income_gross_pay": {
                "ko": "근로소득 총급여",
                "en": "employment gross pay",
            },
            "simplified_vat_return": {
                "ko": "간이과세 확정신고 · 전자신고·전자세금계산서 발급세액공제 선택 적용",
                "en": "simplified VAT return with optional e-filing and e-invoice issuance tax credits",
            },
            "vat_return_general": {
                "ko": "일반과세자 부가가치세 신고서(별지 제21호서식) 집계 — 부품 도구 결과를 차가감 납부(환급)세액까지 합산",
                "en": "general-taxpayer VAT return (Form 21) aggregation — sums component-tool results down to net tax payable/refundable",
            },
            "vat_foreign_currency_base": {
                "ko": "외화 대가 부가가치세 과세표준 환산(시행령 제59조·제95조제3항)",
                "en": "foreign-currency VAT base conversion (Enforcement Decree §59, §95③)",
            },
            "vat_reverse_charge": {
                "ko": "국외사업자 용역등 대리납부(법 제52조)",
                "en": "reverse charge on services from foreign businesses (Article 52)",
            },
            "common_input_tax": {
                "ko": "공통매입세액 정산",
                "en": "common input tax",
            },
            "input_tax_recalculation": {
                "ko": "매입세액 재계산",
                "en": "input tax recalculation",
            },
            "bundled_supply_split": {
                "ko": "토지·건물 안분",
                "en": "land/building split",
            },
            "depreciation_adjustment": {
                "ko": "감가상각 시부인",
                "en": "depreciation",
            },
            "retirement_allowance_adjustment": {
                "ko": "퇴직급여충당금",
                "en": "retirement allowance",
            },
            "deemed_dividend_capital_reduction": {
                "ko": "감자 의제배당",
                "en": "capital-reduction deemed dividend",
            },
            "inventory_valuation_adjustment": {
                "ko": "재고자산 평가",
                "en": "inventory valuation",
            },
            "income_adjustment_total": {
                "ko": "차가감소득금액",
                "en": "adjusted income total",
            },
        },
    },
    "valuation": {
        "titles": {"ko": "주식·재산 평가", "en": "Shares and property valuation"},
        "rows": {
            "stock_major_shareholder": {
                "ko": "주식 양도세 대주주 판정(주주 명부로 지분율·합산 범위까지)",
                "en": "major-shareholder test for share transfers (shareholder register, aggregation)",
            },
            "stock_capital_gains_tax": {
                "ko": "주식 양도소득세(과세 대상 여부·세율·예정신고기한)",
                "en": "capital gains tax on shares (taxability, rates, filing deadline)",
            },
            "unlisted_stock_valuation": {
                "ko": "비상장주식 상속·증여 평가(순손익·순자산 가중평균, 할증)",
                "en": "unlisted share valuation for inheritance/gift (earnings/net-asset weighting, premium)",
            },
            "stock_basis_income_tax": {
                "ko": "비상장주식 소득세법 기준시가",
                "en": "unlisted share standard price under the Income Tax Act",
            },
            "building_standard_price": {
                "ko": "건물 기준시가(국세청 고시 산식)",
                "en": "building standard price (NTS formula)",
            },
            "stock_price_lookup": {
                "ko": "상장주식 시세 조회(KRX)",
                "en": "listed share price lookup (KRX)",
            },
            "official_property_price": {
                "ko": "부동산 공시가격 조회(브이월드, VWORLD_KEY)",
                "en": "official land/housing price lookup (VWORLD, VWORLD_KEY)",
            },
        },
    },
    "local_tax": {
        "titles": {"ko": "지방세", "en": "Local taxes"},
        "rows": {
            "registration_license_tax": {
                "ko": "부동산·법인 등기의 등록면허세(등록분)와 지방교육세 계산",
                "en": "registration license tax and local education tax for real estate and corporate registrations",
            },
            "calc_acquisition_house": {
                "ko": "개인 주택 매매의 취득세·지방교육세·농어촌특별세, 감면액과 신고기한 계산",
                "en": "Acquisition tax, local education tax, special rural tax, relief and filing deadline for individual home purchases",
            },
            "vehicle_ownership_tax": {
                "ko": "비영업용 승용 자동차세(2026·2027년) — 배기량·차령 경감·전기차 정액·지방교육세, 2026년 연납 공제",
                "en": "Non-commercial passenger vehicle ownership tax (2026–2027), including age relief, electric cars, local education tax and 2026 prepayment discounts",
            },
            "vehicle_acquisition_tax": {
                "ko": "자동차 일반 매매 취득세(2026년) — 신고가액·시가표준액 비교, 표준세율·면세점, 지방교육세·농어촌특별세 판정. 확인된 다자녀 감면 전후 세액",
                "en": "Vehicle acquisition tax on standard sales (2026), including value-basis selection, the exemption threshold, and surtax status. Shows tax before and after confirmed multiple-child relief.",
            },
            "residential_property_tax": {
                "ko": "주택 재산세(과세표준·세부담 상한, 도시지역분, 지방교육세)",
                "en": "residential property tax with statutory caps, urban surcharge and local education tax",
            },
        },
    },
    "audit": {
        "titles": {"ko": "세무조사 판정", "en": "Tax audit checks"},
        "rows": {
            "related_judge": {
                "ko": "특수관계(생계를 함께하는 친족 포함)",
                "en": "related parties (incl. relatives sharing livelihood)",
            },
            "kinship_check": {
                "ko": "친족관계",
                "en": "kinship",
            },
            "ownership_ratio": {
                "ko": "간접보유비율",
                "en": "indirect ownership",
            },
            "dominant_shareholder": {
                "ko": "지배주주",
                "en": "dominant shareholder",
            },
            "tunnelling_gift": {
                "ko": "일감몰아주기",
                "en": "tunnelling gift",
            },
            "tunnelling_gift_nts": {
                "ko": "일감몰아주기(국세청 산식)",
                "en": "tunnelling gift (NTS formula)",
            },
            "return_precheck": {
                "ko": "신고서 사전검토",
                "en": "return pre-check",
            },
            "precheck_schema": {
                "ko": "사전검토 입력 목록",
                "en": "pre-check input schema",
            },
        },
    },
    "pdf": {
        "titles": {"ko": "PDF 표 추출", "en": "PDF table extraction"},
        "rows": {
            "extract_relations": {
                "ko": "관계표",
                "en": "relations",
            },
            "tunnelling_from_pdf": {
                "ko": "일감몰아주기 자료",
                "en": "tunnelling materials",
            },
            "return_precheck_pdf": {
                "ko": "법인세 신고서",
                "en": "corporate tax return",
            },
        },
    },
    "collection": {
        "titles": {"ko": "국세징수", "en": "Tax collection"},
        "rows": {
            "tax_priority_distribution": {
                "ko": "국세 우선권 매각대금 배분",
                "en": "national tax priority distribution",
            },
        },
    },
    "excel": {
        "titles": {"ko": "엑셀 내보내기·검산", "en": "Excel export and checking"},
        "rows": {
            "export_workbook": {
                "ko": "한국 법정서식(별지 서식) 엑셀",
                "en": "Korean statutory return forms (별지 서식) in Excel",
            },
            "verify_workbook": {
                "ko": "직접 만든 엑셀을 저장한 뒤 금액 칸을 계산 도구 결과와 대조(호출_id로)",
                "en": "after you save a workbook you built yourself, checks its amount cells against the calculation tools (by call id)",
            },
        },
    },
    "finder": {
        "titles": {"ko": "도구 찾기", "en": "Tool finder"},
        "rows": {
            "find_tool": {
                "ko": "평소 말로 맞는 도구 찾기",
                "en": "find the right tool in plain words",
            },
        },
    },
}
