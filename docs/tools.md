# korean-tax-calc-mcp 도구 전체와 참고 자료

[README](https://github.com/UpstageAI/korean-tax-calc-mcp/blob/main/README.md) · [사용 안내](https://github.com/UpstageAI/korean-tax-calc-mcp/blob/main/docs/guide.md) · [English](https://github.com/UpstageAI/korean-tax-calc-mcp/blob/main/docs/tools-en.md)

## 도구 전체

묶음 이름을 누르면 도구 목록이 펼쳐집니다. 저장소에서 `python -m scripts.measure_tool_catalog`를 실행하면 프로필·묶음별 도구 수와 설명·입력 스키마 크기를 오프라인에서 확인할 수 있습니다. `--format json`을 붙이면 같은 표를 JSON으로 받습니다.

<!-- 도구표 시작 -->
<details>
<summary><b>법인세</b> (23)</summary>

| 도구 | 하는 일 |
|---|---|
| `corporate_tax` | 산출세액 |
| `entertainment_limit` | 기업업무추진비 한도 |
| `deemed_interest` | 가지급금 인정이자와 귀속자별 소득처분 |
| `unfair_transaction` | 부당행위 기준 |
| `loss_carryforward_limit` | 이월결손금 한도 |
| `nonbusiness_interest_disallowance` | 업무무관 지급이자(가지급금 제외 판정·적수·순위) |
| `business_car_expense` | 업무용승용차 |
| `donation_limit` | 기부금 한도 |
| `nonprofit_reserve_limit` | 비영리내국법인 고유목적사업준비금 손금산입 한도(법 제29조) |
| `bad_debt_allowance` | 대손충당금 한도 |
| `missing_receipt_disallowance` | 적격증빙 미수취 |
| `dividend_received_deduction` | 수입배당금 익금불산입 |
| `tax_adjustment_schedule` | 연도별 세무조정 묶음 — 여러 사업연도의 순손익·조정 → 각 사업연도 소득·이월결손금 공제·과세표준·산출세액·항목별 유보 잔액, 국외특수관계인 정상가격 조정의 임시유보·출자의 증가·이전소득 배당(법인세법 제14조·제13조·제67조, 국조령 제22조~제25조) |
| `loss_carryback_refund` | 결손금 소급공제 환급 — 직전 사업연도 법인세 환급액과 이월할 결손금(법인세법 제72조) |
| `qualified_merger_asset_adjustment` | 적격합병 자산조정계정 — 승계 자산별 자산조정계정(시가 − 피합병법인 세무상 장부가액)과 시가와 다르게 계상한 금액의 세무조정·소득처분(법인세법 제44조의3①, 영 제80조의4①) |
| `loss_carryforward_ledger` | 이월결손금 다기간 추적 — 발생 연도별 잔액, 연도별 공제액·과세표준, 공제기간 경과 소멸(법인세법 제13조①, 영 제10조②) |
| `provision_reserve_ledger` | 충당부채(포인트·마일리지, 판매보증) 세무조정 다기간 추적 — 연도별 적립·사용·유효기간 소멸에 따른 손금불산입·손금산입·유보 잔액(법인세법 제40조) |
| `asset_grant_reserve` | 일시상각충당금 |
| `corporate_deemed_rent_income` | 임대보증금 간주익금 |
| `liquidation_income` | 청산소득 |
| `disaster_loss_credit` | 재해손실세액공제 |
| `loss_carryback_reassessment` | 결손금 소급공제 뒤 경정 — 결손금 감소나 직전 연도 과세표준 변경에 따른 추가 환급·징수세액과 이자상당액(법인·개인) |
| `loss_carryback_vs_carryforward` | 결손금 소급공제 대 이월공제 비교 — 전액 이월·최대 소급·일부 소급 후보별 환급세액, 연도별 이월공제 절감액, 합계와 현재가치(법인·개인) |

</details>
<details>
<summary><b>국제조세·해외 거래</b> (28)</summary>

| 도구 | 하는 일 |
|---|---|
| `foreign_tax_credit` | 외국납부세액공제 |
| `branch_profits_tax` | 외국법인 지점세(법인세법 제96조) — 재투자 인정액·자본금상당액 증감·송금액 기준, 조약 세율 |
| `emigration_exit_tax` | 국외전출세(소득세법 제118조의9~18) — 출국일 시가 의제 양도, 연도별 세율, 신고·납부유예 안내 |
| `emigration_exit_tax_after_sale` | 국외전출세 출국 뒤 실제 양도 — 조정공제·외국납부세액공제·비거주자 세액공제, 경정청구 기한, 납부유예 이자상당액(소득세법 제118조의12~제118조의16) |
| `thin_capitalization` | 과소자본 |
| `arm_length_range` | 정상가격 범위와 조정액 — 비교대상 이익률로 사분위·전체 범위, 중위값, 분석대상 값의 범위 안 여부, 조정액과 조정 방향(국조령 제15조⑤⑥). 사분위 계산법 기본은 국세청 기본통칙 8-15…1(위치 (n+2)/4·(3n+2)/4), 엑셀 QUARTILE.INC·EXC·미국식(26 CFR §1.482-1(e)(2)(iii)(C))은 선택, 결과에 세 방식 민감도. 분석대상이 국내 법인인지 국외 법인인지는 필수 입력 |
| `tp_comparable_screen` | 비교대상 기업 선정 — 유료 데이터베이스에서 내보낸 후보 목록(CSV·엑셀)에 독립성·자료·업종·규모·손실·연구개발·광고·특수관계 매출·부문·특수 상황 기준과 사람의 판단(사유 필수)을 적용해 회사별 탈락 사유표, 최종 비교대상, 다년 가중평균 지표, 사분위 범위, 기준을 바꿨을 때의 민감도, 개별기업보고서 부록 표를 냄. 도구가 스스로 적용하는 기준은 법정(최대주주 50%, 둘 이상)뿐이고 관행 기준은 `screens`로 받은 값만(값·출처는 조문 MCP `transfer_pricing_guide`). 지속 손실은 기본 사람 확인(자동 제외는 선택), 연도별로 비교대상이 달라도 됨(전 연도 자료 필수는 선택), 다년 범위와 함께 연도별 사분위 범위, 운전자본 조정(선택)을 켜면 조정 전·후 범위 |
| `ksic_lookup` | 한국표준산업분류(11차) 코드 찾기 — 업종 이름 ↔ 코드, 상위 단계·하위 세세분류, 10차 코드 → 11차(구·신 연계표). 국내 비교기업 후보에 넣을 코드를 정할 때. 분류표는 통계청 고시 해설서 원문에서 뽑아 단계별 항목 수를 고시 표와 대조 |
| `kr_comparable_candidates` | 국내 비교기업 후보 — OpenDART 공시(상장 재무 API·비상장 감사보고서 원문)에서 업종 코드로 후보를 모아 연도별 재무와 후보 프로필(매출 구성 6갈래·재고·원재료 재고·유형/무형자산·연구개발·광고·운전자본·특수관계 매출·최대주주 지분)을 근거(접수번호·계정)와 값 상태(확보/불명-없음/불명-못찾음)로 냄. 후보 행은 `tp_comparable_screen` 입력 열 그대로. 등록 업종 코드가 입력보다 짧은 후보에는 분류표의 형제 항목 중 어디에 드는지 판정과 근거 문장을 붙임(참고용, 후보는 빼지 않음 — `short_code_subclass='거름'`이면 뺌, UPSTAGE_API_KEY 필요). 한 번 실행의 Solar 호출은 `max_solar_calls`(기본 60)까지 — 넘으면 그 뒤 후보는 규칙 분류·'확인 필요'로 남기고 다시 실행하면 이어감. 본인 DART_API_KEY 필요 |
| `kr_comparable_profile_compare` | 국내 비교기업 프로필 비교 — 분석대상 프로필(비율)과 후보 프로필을 매출 구성·재고·유형자산·연구개발·광고·판관비·품목 키워드의 차이·배수를 내고, `rules`로 받은 기준으로 가까움/다름/불명을 판정해(재고·유형자산은 하나만 다르면 사람 확인, 둘 다면 제외 후보) 특수관계 거래 비중·실질 지배 신호 문장(법정 판정 아님)·지속 손실은 사람 확인으로 돌려 포함 후보·사람 확인·제외 후보로 나누고, 사람 확인 목록(사유·근거)과 `tp_comparable_screen` manual_decisions 초안(사람 확정)을 냄. 관행 기준값은 도구에 없음 — `rules`가 없으면 법정 기준만. 사유 코드와 기준값마다 법정·법정 준용·관행·우리 규칙 구분 표시 |
| `international_transaction_statement` | 국제거래명세서(국조칙 별지 제16호서식(갑)) 칸 집계 — 국외특수관계인별 매출·매입 계, 대여금·차입금 적수(금액×일수)·평균, 국제거래명세서·요약손익계산서·정상가격 산출방법 신고서 제출 의무(국조법 제16조②·시행령 제36조)·기한, 함께 낼 서식 |
| `foreign_subsidiary_dividend` | 외국자회사 수입배당금 익금불산입·외국납부세액공제 |
| `foreign_subsidiary_liquidation` | 해외 자회사 청산 손익 — 의제배당 또는 청산손실과 손금 귀속 사업연도(법인세법 제16조①4호) |
| `cfc_deemed_dividend` | 특정외국법인(CFC) 유보소득 배당간주액 — 저율과세·지분율 10%·적용제외·배당가능 유보소득·적용되는 배당간주(전부/수동소득) 판정(국조법 제27조~제31조) |
| `cfc_actual_dividend` | 특정외국법인 실제 배당의 익금불산입 — 배당간주로 과세된 유보소득을 실제로 배당받으면 발생 순서대로 소진해 익금불산입(중간외국법인 경유 한도 포함), 세무조정 익금불산입·△유보와 원장 갱신(국조법 제32조①·영 제68조, 2016~2020 구 조문) |
| `cfc_share_disposal` | 특정외국법인 주식 양도 때 배당간주 미배당분의 익금불산입 — (양도 주식분 배당간주금액 − 실제 배당액)을 양도차익 한도로(국조법 제32조②, 2016~2020 구 조문) |
| `overseas_subsidiary_statement` | 해외현지법인 명세서·재무상황표 — 제출 대상(10%·1억원, 특수관계)·손실거래명세서·기한(6개월), 재무상황표 항등식 확인(국조법 제58조, 영 제98조) |
| `expat_cost_recharge` | 해외 파견 인건비 청구액·정상가격·손금·비과세 |
| `individual_foreign_tax_credit` | 거주자 외국납부세액공제 — 국가별 한도·조약 제한세율 상한·10년 이월·퇴직소득(소득세법 제57조) |
| `foreign_exchange_reporting` | 해외직접투자 해당 여부·외국환 신고(사전/사후) 기한·기관·서류, 사후관리 보고서 일정, 청산, 해외직접투자명세 기한 |
| `overseas_account_reporting` | 해외금융계좌 신고의무(월말 잔액 5억 초과)·면제·신고기한·미신고 과태료·수정신고 감경·소명 불이행 과태료(국조법 제53조·제90조) |
| `corporate_filing_obligations` | 외부감사·외부세무조정·국제거래 자료 제출 의무 판정 |
| `excess_interest_limits` | 지급이자 손금불산입 적용 순서 — 소득 대비 과다이자(조정소득금액 30%) 계산, 과소자본과 비교해 하나만 적용, 혼성금융상품·정상가격 조정 순서 |
| `foreign_asset_capital_gains_tax` | 국외자산 양도소득세 — 받은 날·낸 날 환율 환산, 장기보유특별공제 없음, 기본공제(2019년까지 묶음별), 외국납부세액공제 자산별 한도(A×B/C) 또는 필요경비 산입, 2019.12.31. 이전 국외 주식 10%·20% (소득세법 제118조의2~제118조의8) |
| `hybrid_instrument_interest` | 혼성금융상품 지급이자 — 상대국 미과세 금액의 손금불산입(2021.1.1. 전 지급분)·익금산입(제25조)과 이자 상당액 |
| `nonresident_income_tax_return` | 비거주자 소득세 과세방법·종합과세 신고 — 제121조 갈래 판정(대부분 원천징수로 끝남), 국내사업장·부동산소득이 있을 때만 종합과세 세액(본인 공제만, 특별·표준세액공제 없음), 근로·연금 거주자 준용(제126조⑤), 인적용역 종합과세 선택 두 금액 |
| `overseas_reporting_obligations` | 해외 자산 신고 기한 — 해외금융계좌·해외직접투자·해외부동산·해외신탁 신고·명세서의 기한, 과태료, 출처 소명 기한, 역외 제척기간 |
| `tp_adjustment_followup` | 이전가격 조정 뒤 처리 — 임시유보, 반환 확인서 기한(90일), 반환이자, 미반환 금액의 배당·출자의 증가, 대응조정 신청기한 |

</details>
<details>
<summary><b>조세범·명의신탁</b> (3)</summary>

| 도구 | 하는 일 |
|---|---|
| `tax_crime_settlement_amount` | 통고처분 벌금상당액 — 조세범 처벌절차법 시행령 별표(2014.6.30.·2019.2.12.·2026.2.27. 개정본)로 범칙행위별 1차·2차·3차 이상 금액, 상습 가중·수정신고 감경·방조·심신미약, 경합(가장 무거운 것 + 1/2 또는 합산), 10원 미만 절사, 처벌법 벌금 상한 |
| `nominee_gift_tax` | 명의신탁재산 증여의제 증여세 — 과세표준(명의신탁재산의 금액 − 감정평가수수료, 증여재산공제 없음)·산출세액·신고세액공제, 납세의무자(2019.1.1. 이후 의제분 실제소유자, 2018 이전 취득 해태분 종전), 신고기한·부과제척기간 만료일 |
| `offshore_consequences` | 역외 탈루 한 건의 부과제척기간·신고 가산세·납부지연가산세·합계와 처벌 금액 기준 대조 |

</details>
<details>
<summary><b>조세특례(세액공제·감면)·최저한세</b> (11)</summary>

| 도구 | 하는 일 |
|---|---|
| `sme_status` | 중소기업·소기업 해당 여부 — 업종별 매출 기준(2016, 2017~2024, 2025~), 자산총액, 독립성, 국내 관계기업 합산, 유예기간(조특령 제2조) |
| `startup_tax_reduction` | 창업중소기업 세액감면 — 창업일·지역·청년·업종(위탁제조·통신판매 포함)별 대상 판정·감면율·감면기간·감면세액(조특법 제6조) |
| `sme_special_tax_reduction` | 중소기업 특별세액감면 — 규모·지역·업종별 감면율, 한도 1억원, 최저한세(조특법 제7조) |
| `reduction_income_segments` | 구분경리 감면 대상 소득 — 감면 사업과 그 밖의 사업의 공통익금·공통손금 안분, 결손 사업 결손금 안분, 공제한 이월결손금 귀속, 주된 사업(조특법 제143조, 법인칙 제75조·제76조) |
| `integrated_employment_credit` | 통합고용세액공제 — 상시근로자 증가 인원 × 1인당 금액, 최초 공제 과세연도와 뒤 1~2년, 감소 시 중단·추가 납부, 정규직 전환·육아휴직 복귀, 2026 과세연도 개정 계산식(조특법 제29조의8, 2023~2026) |
| `employment_increase_credit` | 고용증대 세액공제 — 2018~2024년 증가 인원 × 1인당 금액, 2·3차 공제, 감소 시 중단·추가 납부, 2020년 사후관리 유예, 통합고용과의 선택(조특법 제29조의7·제127조⑪) |
| `integrated_investment_credit` | 통합투자세액공제 — 연도·규모·자산 구분별 기본공제율, 직전 3년 평균 초과분 추가공제, 2023~2025 임시 공제, 수도권과밀억제권역 증설투자 배제(조특법 제24조·제130조, 2021~2026) |
| `rnd_tax_credit` | 연구·인력개발비 세액공제 — 일반연구·인력개발비 당기분과 증가분 중 선택, 4년 연평균 요건(조특법 제10조①3호, 2016~2026) |
| `minimum_tax` | 최저한세 |
| `minimum_tax_adjustment` | 최저한세 조정(감면·공제 배제 순서·별지 제4호·제8호서식(갑)) |
| `rural_special_tax` | 농어촌특별세 — 조특법 감면세액 × 20%, 조문별 비과세 여부(농특세법 제4조·시행령 제4조, 2016~2026 연도별 목록과 개정 부칙 적용례) |

</details>
<details>
<summary><b>소득세·원천·양도·상속증여</b> (38)</summary>

| 도구 | 하는 일 |
|---|---|
| `income_tax` | 종합소득세 |
| `withholding_tax` | 원천징수 |
| `nonresident_withholding` | 비거주자 원천징수 |
| `nonresident_capital_gains_withholding` | 비거주자·외국법인 국내 부동산·주식 양도소득 원천징수(10%·양도차익 20% 중 적은 금액, 상장주식 25% 미만·조약 면제 제외) |
| `foreign_gift_tax` | 국외 증여 증여세(거주자가 비거주자에게 국외 재산 증여 — 증여자 납부, 외국납부세액공제 한도, 국조법 제35조) |
| `nonresident_inheritance_gift` | 비거주자 상속세(기초공제 2억원만, 신고기한 9개월)·비거주자 수증자 증여세(증여재산공제 없음, 연대납부) |
| `withholding_return` | 원천징수이행상황신고서(별지 제21호서식 제1쪽) 집계 — 코드별 가감계·총합계·조정환급·납부세액(2016~2026년 귀속, 신고일에 시행 중인 서식) |
| `retirement_income_tax` | 퇴직소득세 |
| `executive_retirement_limit` | 임원 퇴직소득 한도·근로소득 전환액 |
| `wage_income_tax` | 근로소득세 |
| `foreign_worker_flat_tax` | 외국인근로자 단일세율(17%·19%) vs 누진세율 비교 — 적용기간·시작 기한·특수관계기업·사택 이익, 지방소득세 포함 (조특법 제18조의2) |
| `foreign_expert_income_reduction` | 외국인기술자 소득세 감면 — 최초 근로일별 감면 구간과 감면세액 (조특법 제18조) |
| `daily_worker_withholding` | 일용근로자 |
| `deemed_bonus_resettlement` | 소득처분 상여 재정산 |
| `special_tax_credit` | 특별세액공제 |
| `capital_gains_income` | 양도소득 (주택 분양권 포함, 과세표준·산출세액은 `apply_basic_deduction=True`) |
| `inheritance_tax` | 상속세와 가업상속 사후관리 추징세액·이자상당액 |
| `gift_tax` | 증여세 |
| `estimated_business_income` | 추계 사업소득 |
| `personal_deduction` | 인적공제 |
| `credit_card_deduction` | 신용카드 등 사용금액 소득공제 |
| `pension_income` | 연금소득금액 |
| `income_loss_offset` | 결손금 공제 |
| `pension_account_withdrawal` | 연금계좌 인출 |
| `inheritance_gift_valuation` | 상속·증여재산 평가 |
| `capital_gains_tax` | 양도소득 산출세액 (주택 분양권은 `asset_type="분양권"`, 2018~2020년 양도는 `adjusted_area` 입력) |
| `housing_deemed_rent_income` | 주택 간주임대료 |
| `excess_withdrawal_interest` | 초과인출금 지급이자 필요경비불산입 — 개인사업자의 부채가 사업용 자산을 넘는 금액에 상당하는 지급이자, 높은 이자율 차입금부터(소득세법 시행령 제61조①2호·제78조의2, 시행규칙 제27조) |
| `housing_rental_income` | 주택임대소득(비과세·분리과세) |
| `child_tax_credit` | 자녀세액공제 |
| `rent_tax_credit` | 근로자 월세액 세액공제(2024~2026 귀속, 조세특례제한법 제95조의2) |
| `dividend_tax_credit` | 배당세액공제(비교산출세액) |
| `religious_income` | 종교인소득 |
| `individual_donation_expense` | 개인사업자 기부금 필요경비 한도 |
| `capital_gains_unfair_transaction` | 양도소득 부당행위계산 — 저가양도·고가취득 시가 재계산(3억·5% 기준), 증여 후 10년 내 양도 비교 판정(소득세법 제101조) |
| `commercial_rental_income` | 개인 비주택 임대 총수입금액 — 당기 임대료, 선세금 귀속액, 보증금 간주임대료 |
| `payment_withholding_rows` | 지급 행 묶음 원천징수 — 협찬비·용역비 등 받는 사람이 여럿인 지급을 행별 원천징수세액·지방소득세와 합계로(행마다 기존 원천징수 도구로 계산) |
| `personal_loss_carryback_refund` | 개인 결손금 소급공제 환급 — 중소기업을 경영하는 거주자가 직전 과세기간 소득세에서 돌려받는 금액과 이월할 결손금 |

</details>
<details>
<summary><b>부가세·가산세·제척기간·경정청구·환급</b> (27)</summary>

| 도구 | 하는 일 |
|---|---|
| `vat_deemed_rent` | 간주임대료 |
| `vat_housing_land_rent_split` | 주택 부수토지와 겸용주택의 임대료·보증금 과세 안분 |
| `vat_deemed_input_credit` | 의제매입세액 |
| `vat_common_input_allocation` | 공통매입세액 안분 |
| `vat_simplified_taxpayer` | 간이과세 납부세액 · 전자신고·전자세금계산서 발급세액공제 선택 적용 |
| `vat_card_sales_credit` | 카드 발행세액공제 |
| `vat_bad_debt_credit` | 대손세액공제(회수하면 매출세액 가산) |
| `underreporting_penalty` | 과소신고가산세 |
| `late_payment_penalty` | 납부지연가산세 |
| `withholding_late_payment_penalty` | 원천징수 납부지연가산세(국세기본법 제47조의5, 3%+일할, 한도). `tax="local"`이면 함께 특별징수한 지방소득세분(지방세기본법 제56조) |
| `invoice_penalty` | 세금계산서 가산세 |
| `invoice_penalty_bundle` | 세금계산서 가산세 묶음 — 한 거래에 가산세 사유가 여럿일 때 중복 배제(부가가치세법 제60조② 후문·⑨) 후 합계 |
| `assessment_limitation` | 부과제척기간 — 확정신고기한·성립일(종합부동산세·인지세)·추징 사유 발생일 기산, 예정신고·중간예납기한 알림 |
| `refund_claim_deadline` | 경정청구 기한(통상 5년·후발적 3개월·증액경정분 3개월, 토·일·공휴일 기한 특례 반영) |
| `national_tax_refund_interest` | 국세환급가산금 — 납부 다음 날부터 이율별로 계산하고 분할납부는 최근 납부일부터 소급 |
| `vat_exempt_use_deemed_supply` | 면세전용 간주공급 |
| `vat_input_tax_deduction` | 매입세액 공제 판정 |
| `vat_inventory_input_credit` | 간이과세에서 일반과세로 전환할 때 재고매입세액 계산 |
| `vat_deemed_supply_items` | 간주공급 판정 |
| `vat_tax_base_adjustments` | 과세표준 조정 — 반품(환입)·에누리·할인·장려금·대손금, 마일리지·포인트 결제 거래의 공급가액(부가가치세법 제29조, 시행령 제61조) |
| `vat_supply_timing` | 공급시기 판정(예정·확정 귀속) |
| `amended_return_timing_compare` | 수정신고·기한 후 신고 시점 비교표 — 날짜마다 감면 후 가산세·납부지연가산세·합계와 감면율 경계일 |
| `collection_prescription` | 국세징수권 소멸시효 — 5억원 이상 10년·그 밖 5년, 기산일, 중단·정지 반영 완성일 |
| `nofiling_penalty` | 무신고가산세 — 일반 20%·부정행위 40%·역외 부정행위 60%, 수입금액 기준 비교, 영세율과세표준 가산, 기한 후 신고 감면 |
| `refund_claim_benefit` | 경정청구 실익 한 장 — 청구 기한 판정, 환급 본세, 국세환급가산금, 뒤따르는 지방소득세 환급과 가산금 합계 |
| `tax_accrual_date` | 납세의무 성립일·확정 방식 — 세목별 성립시기(예정신고·중간예납·원천징수·가산세 포함)와 신고·결정·자동 확정 구분 |
| `vat_period_due` | 부가가치세 과세기간·신고기한 — 예정·확정 신고 기간과 기한(휴일 이월), 성립일, 신규·폐업 사업자의 과세기간 |

</details>
<details>
<summary><b>사실관계·원장 → 세무조정</b> (18)</summary>

| 도구 | 하는 일 |
|---|---|
| `bad_debt_adjustment` | 대손 조정 |
| `entertainment_adjustment` | 기업업무추진비 조정 |
| `deemed_dividend_bonus_shares` | 무상주 의제배당 |
| `financial_income_aggregate` | 금융소득 합산 |
| `other_income_aggregate` | 기타소득 |
| `earned_income_gross_pay` | 근로소득 총급여 |
| `simplified_vat_return` | 간이과세 확정신고 · 전자신고·전자세금계산서 발급세액공제 선택 적용 |
| `vat_return_general` | 일반과세자 부가가치세 신고서(별지 제21호서식) 집계 — 부품 도구 결과를 차가감 납부(환급)세액까지 합산 |
| `vat_foreign_currency_base` | 외화 대가 부가가치세 과세표준 환산(시행령 제59조·제95조제3항) |
| `vat_reverse_charge` | 국외사업자 용역등 대리납부(법 제52조) |
| `common_input_tax` | 공통매입세액 정산 |
| `input_tax_recalculation` | 매입세액 재계산 |
| `bundled_supply_split` | 토지·건물 안분 |
| `depreciation_adjustment` | 감가상각 시부인 |
| `retirement_allowance_adjustment` | 퇴직급여충당금 |
| `deemed_dividend_capital_reduction` | 감자 의제배당 |
| `inventory_valuation_adjustment` | 재고자산 평가 |
| `income_adjustment_total` | 차가감소득금액 |

</details>
<details>
<summary><b>주식·재산 평가</b> (7)</summary>

| 도구 | 하는 일 |
|---|---|
| `stock_major_shareholder` | 주식 양도세 대주주 판정(주주 명부로 지분율·합산 범위까지) |
| `stock_capital_gains_tax` | 주식 양도소득세(과세 대상 여부·세율·예정신고기한) |
| `unlisted_stock_valuation` | 비상장주식 상속·증여 평가(순손익·순자산 가중평균, 할증) |
| `stock_basis_income_tax` | 비상장주식 소득세법 기준시가 |
| `building_standard_price` | 건물 기준시가(국세청 고시 산식) |
| `stock_price_lookup` | 상장주식 시세 조회(KRX) |
| `official_property_price` | 부동산 공시가격 조회(브이월드, VWORLD_KEY) |

</details>
<details>
<summary><b>지방세</b> (21)</summary>

| 도구 | 하는 일 |
|---|---|
| `registration_license_tax` | 부동산·법인 등기의 등록면허세(등록분)와 지방교육세 계산 |
| `calc_acquisition_house` | 개인 주택 매매의 취득세·지방교육세·농어촌특별세, 감면액과 신고기한 계산 |
| `vehicle_ownership_tax` | 비영업용 승용 자동차세(2026·2027년) — 배기량·차령 경감·전기차 정액·지방교육세, 2026년 연납 공제 |
| `vehicle_acquisition_tax` | 자동차 일반 매매 취득세(2026년) — 신고가액·시가표준액 비교, 표준세율·면세점, 지방교육세·농어촌특별세 판정. 확인된 다자녀 감면 전후 세액 |
| `residential_property_tax` | 주택 재산세(과세표준·세부담 상한, 도시지역분, 지방교육세) |
| `acquisition_tax` | 부동산 취득세(일반) — 매매·상속·증여·원시취득·합병·공유물 분할·개수의 세율과 세율 특례, 대도시 법인 중과, 지방교육세·농어촌특별세, 신고·납부기한 |
| `corporate_local_income_tax` | 법인지방소득세 — 사업연도 개시일별 세율표, 산출세액, 사업장(시·군·구)별 안분, 신고·납부기한 |
| `deemed_acquisition_majority_shareholder` | 과점주주 간주취득세 — 취득으로 보는 지분(최초·증가·재취득), 과세표준, 취득세 2%·농어촌특별세, 신고기한 |
| `fire_facility_resource_tax` | 소방분 지역자원시설세(2016~2027년) — 건축물·주택 건축물 부분의 시가표준액, 공정시장가액비율, 누진세율, 화재위험 200%·대형 300%, 구분 사용 X+Y+Z |
| `housing_holding_tax` | 개인 일반주택의 종부세 산출내역과 농어촌특별세(2023~2026년, 원 단위). 검색어 ‘주택분 보유세’ |
| `license_registration_tax` | 등록면허세 면허분(2016~2027년) — 면허의 종·납세지 구분별 세율, 정기분·신규 신고납부, 한 번만 과세하는 면허, 지방교육세 없음 |
| `local_assessment_limitation` | 지방세 부과 제척기간 — 일반 5년·무신고 7년·부정행위 10년, 상속·증여 등 무신고 10년, 기산일과 만료일 |
| `local_comprehensive_income_tax` | 개인지방소득세 종합소득분 확정신고 — 지방세 공제·감면, 기납부액과 납부·환급액(2021~2027년, 원 단위). 2023년 1월 1일 이후 확정신고에서 `request`에 `분납` 또는 `분할납부`를 지정하면 납부액이 100만원을 초과할 때 회차별 납부액을, 100만원 이하일 때 ‘분납 대상 아님’과 확정신고 결과를 함께 표시합니다. |
| `local_refund_claim_deadline` | 지방세 경정청구 기한 — 통상 5년, 결정·경정을 안 날부터 90일, 후발적 사유 90일 |
| `local_tax_penalty` | 지방세 무신고·과소신고·납부지연 가산세와 기한 후 신고·수정신고 감면 |
| `local_tax_refund_interest` | 지방세환급가산금 — 착오·이중납부, 경정·취소 환급의 납부일 다음 날부터 이율 구간별 계산, 불복 환급 지연 시 1.5배 |
| `local_tax_relief` | 지방세 감면 세액 — 취득세 감면액, 최소납부세제(지방세특례제한법 제177조의2, 취득일 판의 제외 목록·조문별 적용 시작일), 지방교육세·농어촌특별세, 추징 이자상당액(제178조제2항) |
| `nonresidential_property_tax` | 일반 상가 건물분 및 토지 재산세(2026·2027년) — 시가표준액, 토지 과세 구분별 세율, 세부담상한 전후 본세 |
| `resident_tax_business` | 주민세 사업소분(기본세율·연면적분·지방교육세)과 종업원분(면세점·0.5%), 신고·납부기한 |
| `vehicle_tax_prepaid_refund` | 자동차세 연납 환급 — 한꺼번에 낸 뒤 이전·말소 때 일할 환급액, 지방세환급가산금, 지급결정일 기준 합계 |
| `vehicle_tax_proration` | 자동차세 일할 계산 — 신규·이전·말소 때 확인된 귀속기간과 기납부 본세로 부과액·추가납부액·환급액 정산 |

</details>
<details>
<summary><b>세무조사 판정</b> (8)</summary>

| 도구 | 하는 일 |
|---|---|
| `related_judge` | 특수관계(생계를 함께하는 친족 포함) |
| `kinship_check` | 친족관계 |
| `ownership_ratio` | 간접보유비율 |
| `dominant_shareholder` | 지배주주 |
| `tunnelling_gift` | 일감몰아주기 |
| `tunnelling_gift_nts` | 일감몰아주기(국세청 산식) |
| `return_precheck` | 신고서 사전검토 |
| `precheck_schema` | 사전검토 입력 목록 |

</details>
<details>
<summary><b>PDF 표 추출</b> (3)</summary>

| 도구 | 하는 일 |
|---|---|
| `extract_relations` | 관계표 |
| `tunnelling_from_pdf` | 일감몰아주기 자료 |
| `return_precheck_pdf` | 법인세 신고서 |

</details>
<details>
<summary><b>국세징수</b> (1)</summary>

| 도구 | 하는 일 |
|---|---|
| `tax_priority_distribution` | 국세 우선권 매각대금 배분 |

</details>
<details>
<summary><b>엑셀 내보내기·검산</b> (2)</summary>

| 도구 | 하는 일 |
|---|---|
| `export_workbook` | 한국 법정서식(별지 서식) 엑셀 |
| `verify_workbook` | 직접 만든 엑셀을 저장한 뒤 금액 칸을 계산 도구 결과와 대조(호출_id로) |

</details>
<details>
<summary><b>도구 찾기</b> (1)</summary>

| 도구 | 하는 일 |
|---|---|
| `find_tool` | 평소 말로 맞는 도구 찾기 |

</details>
<!-- 도구표 끝 -->

- **법정서식 엑셀**: 서식 목록은 [사용 안내](https://github.com/UpstageAI/korean-tax-calc-mcp/blob/main/docs/guide.md)의 '엑셀 — 직접 짠 통합 문서의 검산과 법정서식 엑셀' 참조. 기업업무추진비는 `entertainment_limit` 도구로도 별지 제23호(갑)·(을)가 나옵니다.
- **국제거래 조정의 연결**: 정상가격 범위·국외 대여 이자·파견 인건비·외국자회사 배당·배당간주·충당부채 도구는 결과에 세무조정 항목(조정·금액·소득처분·근거)을 함께 돌려주므로 `income_adjustment_total`에 그대로 넣어 소득금액조정합계표(별지 제15호서식)까지 이어집니다. 정상가격 조정은 반환 여부 확인 전까지 임시유보(코드 700)로 적습니다.
- **원장 그대로 입력**: 세무조정 도구는 장부 항목(이름·금액·증빙·성격)을 그대로 받아 항목 판단 → 세무조정 → 소득처분까지 돌려줍니다.
- **쟁점 표시**: 비거주자 원천징수·과소자본 결과에는 다툼이 될 수 있는 지점과 확인할 자료를 함께 붙입니다(결론은 내리지 않음).

## 참고 자료 — 계산 기준을 무엇으로 확인했나

계산 기준을 무엇으로 확인했는지입니다.

| 자료 | 쓰임 | 확인 방법 |
|---|---|---|
| 법령 시행본(법률·시행령·시행규칙) | 세율·한도·공제율 연도표, 요건이 바뀌는 시점 | 지원 연도마다 그 해 시행본을 받아 대조. 조문 조회는 korean-tax-mcp(법제처 Open API) |
| 개정 부칙 | 개정 규정이 어느 과세연도·어느 거래분부터 적용되는지 | 부칙의 적용례·경과조치 대조. 적용례가 없으면 해석을 검색하고, 확인하지 못하면 계산하지 않고 안내 |
| 법정서식 원문 | 서식 틀의 칸 배치·줄 번호·작성방법 | 법제처 국가법령정보센터 서식 PDF |
| 국세청 해석(질의회신·심판례) | 조문만으로 갈리는 지점의 처리, 결과의 '주의'·'판단'에 문서번호로 인용 | 국세법령정보시스템에서 요지와 본문 확인 |
| 국세청 신고안내 | 일감몰아주기 증여의제 산식 등 | 발간물 원문 |
| 사실관계 어휘(`facts_vocab.json`) | 항목별 판단 기준, 근거 조문 | 조문 대조 후 패키지에 내장 |
| KRX·브이월드 공개 데이터 | 상장주식 시세, 개별공시지가·주택 공시가격 | 조회할 때마다 |
| 외국환거래규정 | 해외직접투자 신고·사후보고 | 2015–2026 전 판 대조 |

각 도구 결과의 '근거'에 조문이, '주의'·'한계'에 확인하지 못한 범위가 적힙니다. 버전별로 무엇을 어떤 원문과 대조했는지는 [변경 이력](https://github.com/UpstageAI/korean-tax-calc-mcp/blob/main/docs/changelog/1.12.0-and-earlier.md)에 있습니다.
