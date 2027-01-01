# korean-tax-calc-mcp 사용 안내

[README](https://github.com/UpstageAI/korean-tax-calc-mcp/blob/main/README.md) · [도구 전체 표](https://github.com/UpstageAI/korean-tax-calc-mcp/blob/main/docs/tools.md) · [English](https://github.com/UpstageAI/korean-tax-calc-mcp/blob/main/docs/guide-en.md)

## 작동 방식

```mermaid
flowchart LR
  Q["질문 — 한국어·영어"] --> F["find_tool — 처음엔 이것 하나만 보임<br/>평소 말·영어로 도구 찾기·묶음 켜기"]
  D["결산 자료<br/>원장·대장·계약서"] --> M
  F --> M["AI<br/>사실관계를 도구 입력으로 옮김"]
  M --> V["입력 확인<br/>모르는 항목·빠진 값 거부"]
  V --> T["그해 기준값<br/>세율·한도·공제율 2016–2026<br/>2027은 개정 법률과 대조한 도구만"]
  T --> E["계산·세무조정 도구<br/>법인세·소득세·부가세·원천세<br/>국제거래·상속증여"]
  T --> P["외국인·외국계 도구<br/>단일세율·외국인기술자 감면<br/>비거주자 원천징수·상속증여<br/>지점세·국외전출세"]
  E --> R["결과<br/>금액·계산 과정<br/>근거 조문·한계"]
  P --> R
  R --> X["집계·검토용 엑셀<br/>법정서식·판단 근거"]
  T -.->|표 없는 연도| N["멈춤<br/>추정 계산 안 함"]
  M -.->|요건·조약 세율| K["korean-tax-mcp<br/>조문·해석·요건 안내·PE 판정"]
  R -.->|결과의 조문 확인| K
  F -.->|계산 도구 없는 질문| K
```

**끝수 처리** — 과세표준은 1원 미만을, 세액 계산값(산출세액·공제·감면·가산세)은 원 미만만 버려 원 단위로 냅니다(원 미만 처리 규정이 없는 곳은 최종 금액에서만 버림). 국고·지방자치단체에 실제로 내거나 돌려받는 금액은 10원 미만을 버려 결과의 `납부할 금액(10원 미만 버림)`(환급뿐이면 `환급받을 금액(10원 미만 버림)`)에 따로 보여 줍니다 — 국고금 관리법 제47조, 지방세기본법 제59조. 원천징수세액은 한 소득자·한 번 지급분 합계에서 버립니다(`withholding_tax`·`nonresident_withholding`은 그 값을 바로 10원 단위로 냄).

## 질문 예 더 보기

- "퇴직금 1억, 근속 15년 퇴직소득세"
- "기업업무추진비 원장 5건 그대로 줄게 — 2025 사업연도 세무조정 뽑아줘"
- "미국 판매법인 영업이익률 7.5%, 비교대상 8곳 이익률 줄게 — 정상가격 범위 안이야?"
- 외국 기업·주재원 질문은 아래 '외국 기업·주재원·한국 자회사' 참조

## 작동 방식 자세히 — 5단계

1. **입력 확인** — 모르는 항목·빠진 값이 있으면 계산하지 않고 무엇이 필요한지 알려 줍니다.
2. **그해 기준값** — 세율·한도는 코드 안 연도표(법인세·소득세 2016–2026, 부가세 2016년 1기–2026년 2기. 2027년분은 2027.1.1. 시행 개정 법률과 조 단위로 대조해 조문이 같은 도구만 2026 표로 계산하고 결과의 `대조` 칸에 적음), 항목별 판단 기준은 `facts_vocab.json`(항목별 근거 조문 포함)에서 꺼냅니다. 연도표는 각 연도 시행본과 부칙으로 대조했습니다.
3. **계산** — 조문 순서대로 계산합니다. 예: 과세표준 → 그해 세율 구간 → 산출세액.
4. **세무조정 항목** — 조정 도구는 익금산입·손금불산입 같은 조정과 금액, 소득처분(유보·상여·기타사외유출, 국제거래는 임시유보 등), 근거 조문을 함께 돌려줍니다. 이 항목을 그대로 집계 도구에 넣습니다.
5. **집계와 서식** — 법인세는 `income_adjustment_total`, 부가가치세는 `vat_return_general`, 원천세는 `withholding_return`이 서식 칸 순서로 모으고, `export_workbook`이 같은 호출을 다시 실행해 법정서식 엑셀을 만듭니다.

요건과 과세연도별 판단(세액공제 대상 여부, 정상가격 산출방법, 국내사업장 판정 등)은 짝 서버 [korean-tax-mcp](https://github.com/UpstageAI/korean-tax-mcp)가 맡습니다. 이 서버는 요건을 갖춘 금액을 받아 계산만 하고, 결과에서 조문 확인을 안내합니다.

PDF 도구와 국내 비교기업 후보 도구를 뺀 나머지 도구는 생성형 AI 없이 코드로 동작합니다. 그중 시세·공시가격 조회 도구는 KRX·브이월드 공개 데이터를 가져오기만 합니다. PDF 도구와 국내 비교기업 후보 도구는 `UPSTAGE_API_KEY`가 있을 때만 Upstage를 씁니다(후보 도구는 OpenDART 공시를 가져오고, 키가 없으면 매출 행을 이름 규칙으로 분류).

## 세목별로 이어지는 모양

도구는 하나씩도 쓰지만, 앞 도구의 결과가 다음 도구의 입력이 되도록 이어집니다.

```mermaid
flowchart TD
  L["장부·사실관계<br/>항목 이름·금액·증빙"] --> A["항목별 세무조정<br/>기업업무추진비·감가상각·대손<br/>인정이자·지급이자·승용차"]
  L --> I["국제거래<br/>정상가격 범위·대여 이자·파견 인건비<br/>외국자회사 배당·배당간주"]
  A -->|세무조정 항목| T["차가감소득금액<br/>income_adjustment_total"]
  I -->|세무조정 항목| T
  T -->|기준소득| D["기부금 한도<br/>donation_limit"]
  D -->|한도초과액| T
  T --> B["과세표준<br/>이월결손금 한도"]
  B --> C["산출세액<br/>corporate_tax"]
  C --> G["세액공제·감면·최저한세<br/>고용·투자·연구개발·창업감면"]
  G --> X["법정서식 엑셀<br/>export_workbook"]
  V1["부가세 부품 도구<br/>과세표준·간주공급·매입세액·환산·대리납부"] --> V2["부가가치세 신고서<br/>vat_return_general"] --> X
  W1["원천징수 계산<br/>거주자·비거주자·근로·일용"] --> W2["원천징수이행상황신고서<br/>withholding_return"] --> X
  P["외국인·외국계 개별 계산<br/>외국인 단일세율·기술자 감면<br/>비거주자 양도 원천징수·상속증여<br/>지점세·국외전출세"] -->|계산 시트| X
```

## 세 서버를 함께 쓰는 흐름

```mermaid
flowchart LR
  U["세금 질문<br/>한국어·영어"] --> L["korean-tax-mcp<br/>근거: 조문·해석·조약·요건·PE"]
  U --> F["find_tool<br/>korean-tax-calc-mcp"]
  F -->|맞는 계산 도구| C
  F -.->|계산 도구 없음 → 조문 호출값| L
  L -->|"요건 충족 금액·조약 제한세율"| C["korean-tax-calc-mcp<br/>계산·세무조정·법정서식"]
  C -.->|"결과의 조문 확인 안내"| L
  C --> X["검토용 엑셀"]
  L --> H["korean-report-hwpx<br/>검토서·보고서 HWPX"]
  C --> H
```

근거는 [korean-tax-mcp](https://github.com/UpstageAI/korean-tax-mcp)가 찾고, 이 서버가 계산·세무조정·법정서식 엑셀을 만들고, [korean-report-hwpx](https://github.com/UpstageAI/korean-report-hwpx)가 검토 결과를 한글(HWPX) 보고서로 만듭니다.

## 외국 기업·주재원·한국 자회사

영어로 물어도 한국 조문 근거로 답합니다. 도구 설명 첫 줄은 영어 한 줄 뒤에 국문 용어를 붙인 형식이고(예: `Entertainment expense limit and non-deductible excess for corporate tax (기업업무추진비 한도).`), `find_tool`은 "late payment penalty", "transfer pricing arm's length range" 같은 영어 검색어도 받습니다. 영문 용어는 법제처 영문법령을 따랐고([국영문 용어집](https://github.com/UpstageAI/korean-tax-calc-mcp/blob/main/docs/glossary_ko_en.md)), 결과는 한국 조문을 인용합니다. 짝 서버와 함께 푼 사례는 [사용 사례](https://upstageai.github.io/korean-tax-mcp/use-cases/)에 있습니다.

| 질문 | 도구 |
|---|---|
| 이 사람이 한국 거주자인가? | 짝 서버 [korean-tax-mcp](https://github.com/UpstageAI/korean-tax-mcp)의 `residency_check` · `residency_report` |
| 나라별 조세조약 제한세율 | korean-tax-mcp의 `treaty_withholding_rates` · `tax_treaty` |
| 비거주자·외국법인에 지급하는 이자·배당·사용료·용역 대가의 원천징수 | `nonresident_withholding` |
| 국외사업자에게 산 용역의 부가가치세 대리납부 | `vat_reverse_charge` |
| 국외지배주주 차입금 중 배수 초과분 이자(과소자본) | `thin_capitalization` |
| 정상가격 범위, 비교대상 기업 선정, 국내 비교기업 후보·프로필 비교, 국제거래명세서 | `arm_length_range` · `tp_comparable_screen` · `kr_comparable_candidates` · `kr_comparable_profile_compare` · `ksic_lookup` · `international_transaction_statement` |
| 외국납부세액공제(법인·개인) | `foreign_tax_credit` · `individual_foreign_tax_credit` |
| 외국자회사 배당 — 익금불산입과 외국납부세액공제 비교, 2026년 수령분 100% 익금불산입(조세특례제한법 제23조의2) | `foreign_subsidiary_dividend` |
| 해외 파견 직원 — 정상가격 가산 청구액, 손금, 국외근로 비과세 | `expat_cost_recharge` |
| 저세율국 자회사의 특정외국법인(CFC) 과세 | `cfc_deemed_dividend` · `cfc_actual_dividend` · `cfc_share_disposal` |
| 해외현지법인 명세서, 해외직접투자 외국환 신고, 해외금융계좌 신고 | `overseas_subsidiary_statement` · `foreign_exchange_reporting` · `overseas_account_reporting` |
| 외국인 근로자 단일세율 19%와 누진세율 비교, 외국인기술자 감면 | `foreign_worker_flat_tax` · `foreign_expert_income_reduction` |
| 비거주자의 국내 부동산·주식 양도 원천징수, 비거주자 상속세·증여세 | `nonresident_capital_gains_withholding` · `nonresident_inheritance_gift` |
| 국내 지점이 있는 외국법인 — 지점세, 국내사업장(PE) 판정 | `branch_profits_tax` · korean-tax-mcp의 `permanent_establishment_guide` |
| 거주자 대주주의 국외 이주 — 국외전출세 | `emigration_exit_tax` |
| 본사 세무팀·외국 회계사가 읽을 영문 표기 법정서식 엑셀·검산 시트 — 라벨을 'English (국문)'으로 | `export_workbook`·`verify_workbook`에 `lang="en"` |
| 직접 짠 계산 근거·보고용 엑셀의 금액 칸을 계산 도구 결과와 대조하고, 대조하지 않은 금액을 알려 줌 | `verify_workbook` |

질문 예:

- "한국 자회사가 미국 모회사에 사용료 10만 달러를 지급해요. 원천징수 세액은 얼마이고 조약으로 무엇이 달라지나요?"
- "2026년에 베트남 자회사로 엔지니어를 파견했어요. 5% 가산해 얼마를 청구하고, 급여 중 얼마가 한국에서 손금인가요?"
- "한국 자회사가 지분 30%인 싱가포르 회사에서 2026년에 배당을 받았어요. 익금불산입과 외국납부세액공제 중 무엇이 맞나요?"
- "외국인 직원인데 2025년 총급여가 8천만 원이에요. 단일세율 19%가 일반 세율보다 싼가요?"

## 엑셀 — 직접 짠 통합 문서의 검산과 법정서식 엑셀 (서식 목록)

계산 근거·보고용 Excel은 AI가 **직접 짭니다** — 구성·시트·이름은 자유이고, 읽는 사람의 질문 단위로 필요한 줄만 넣습니다. 금액은 계산 도구를 호출해 얻고, 저장한 뒤 `verify_workbook`으로 금액 칸을 대조합니다. 대조하지 않은 금액은 사용자에게 밝힙니다.

- **`verify_workbook`** — 칸 값을 계산 도구 호출 결과와 대조해 일치·불일치와 대조하지 않은 금액을 돌려줍니다. 원본은 그대로 두고 사본에 대조 결과 시트를 붙입니다.
- **`export_workbook`** — 한국 법정서식(별지 서식) 엑셀을 만듭니다. 칸 번호·문구가 정해진 신고 서식이며, 일반 계산 근거 통합 문서에는 쓰지 않아도 됩니다. 선택 입력(`scenarios`·`sources`·`issues`·`actions`·`key_figures`·`extra_sheets`·`labels`·`detail`)은 표준 틀의 계산 근거가 필요할 때를 위해 그대로 남아 있습니다.

`export_workbook`이 만드는 서식은 다음과 같습니다.

| 세목 | 서식 |
|---|---|
| 법인세 | 별지 제3호(과세표준 및 세액조정계산서), 제4호(최저한세조정계산서), 제8호(갑)(공제감면세액), 제15호(소득금액조정합계표, 처분 코드), 제16호의2(수입배당금), 제20호(1)(2)(감가상각 정률·정액), 제21호(기부금), 제23호(갑)(을)(기업업무추진비), 제26호(갑)(을)(업무무관 지급이자), 제29호(업무용승용차), 제32호·제33호(퇴직급여·퇴직연금), 제34호(대손), 제50호(을)(유보) |
| 부가가치세 | 별지 제21호 신고서 제1쪽 (1)–(30)(2016–2024년 과세기간과 2025년 제1기 예정신고는 그 해 서식 판)과 제4쪽 가산세액 명세, 공제받지 못할 매입세액 명세서(별지 제22호), 의제매입세액 공제신고서(별지 제15호), 대손세액 공제신고서(별지 제19호(1)), 부동산임대공급가액명세서(별지 제25호), 공통매입세액 안분·일괄공급 안분 계산 근거(서식 없음, 시행령 제63조·제64조) |
| 원천세 | 원천징수이행상황신고서(소득세법 시행규칙 별지 제21호) 제1쪽, 이자·배당 원천징수영수증·지급명세서(별지 제23호(1)), 비거주자 원천징수영수증·지급명세서(별지 제23호(5)) |
| 국제조세 | 국제조세조정에 관한 법률 시행규칙 별지 제16호(갑)(국제거래명세서), 제20호(정상가격 산출방법 신고서), 제30호(갑)(특정외국법인 유보소득 계산), 제31호(갑)(을)(병)(합산과세 판정), 제32호(갑)(을)(적용범위 판정), 제47호(해외현지법인 명세서), 제48호(재무상황표) — 2021 사업연도부터. 2016–2020 사업연도는 그 해 서식 판: 국제거래명세서(구 별지 제8호(갑) 2016·2017·2018판, 별지 제16호(갑) 2021판 — 국외특수관계인별 한 장), 정상가격 산출방법 신고서(구 별지 제1호의3 2015·2020판, 별지 제20호 2021판), 해외현지법인 명세서·재무상황표(구 법인세법 시행규칙 별지 제81호·제82호, 별지 제47호·제48호 2021판) |
| 종합소득세·양도·증여 | 종합소득세 별지 제40호(1)의 이자·배당소득명세서와 근로·연금·기타소득명세서, 양도소득세 별지 제84호 신고서 세액 계산·부표1, 증여세 별지 제10호 |

`lang="en"`을 주면 시트 이름·요약 시트 라벨·표 머리글·결과 키를 'English (국문)'으로 적습니다(예: "Tax base (과세표준)", 번역표는 [용어집](https://github.com/UpstageAI/korean-tax-calc-mcp/blob/main/docs/glossary_ko_en.md)). 법정서식 시트는 한국어 그대로 두고, 번역하지 못한 라벨·구절은 국문 그대로 두어 결과에 따로 알립니다. 숫자와 수식은 국문 엑셀과 같습니다.

서식 틀은 법제처 국가법령정보센터의 서식 원문(PDF)과 칸 배치를 대조해 만들었습니다. 서식에 따라 일부 쪽·칸만 옮겼습니다(인적사항, 부표 등은 제외). 계산 과정을 보여 주는 참고 자료이며 세무조정계산서 작성·신고 대리가 아닙니다.

## 지원 연도와 처리하지 않는 경우

- **지원 연도**: 법인세 2016–2027 사업연도, 소득세 2016–2027 귀속연도, 부가가치세 2016년 1기–2027년 2기, 가산세·제척기간은 현행 조문. 2027년분은 2027.1.1. 시행 개정 법률(2026.12.22. 공포)과 조 단위로 대조한 도구만 계산하고(연도 인자가 있는 도구 가운데 `building_standard_price`만 2026까지), 대조일 뒤의 시행령·시행규칙 개정은 반영 전이라고 결과에 적습니다. 그 밖의 연도는 오류로 멈춥니다.
- **지방세·주택분 종합부동산세**: 도구마다 지원 연도가 다릅니다. 취득일·과세연도별 범위는 [지방세 지원 연도](https://github.com/UpstageAI/korean-tax-calc-mcp/blob/main/docs/local-tax-years.md), 개인지방소득세 종합소득분은 `local_comprehensive_income_tax`(2021–2027년)를 보세요.

처리하지 못하는 경우의 정확한 판단 조건과 이유는 결과와 각 도구 설명에 나옵니다.

- **지방세 감면 세액**(`local_tax_relief`): 취득일 2018.1.1.~2028.12.31.의 취득세 감면만 계산합니다(감면 요건은 판정하지 않고 입력으로 받음). 2015~2017년 취득(지방세특례제한법 부칙의 적용례가 세 겹으로 겹침), 재산세·등록면허세 감면, 환급·충당 뒤의 추징, 신고기한·가산세는 처리하지 않습니다. 최소납부세제(제177조의2)의 제외 목록과 조문별 적용 시작일은 취득일에 맞는 판(2018.1.1.·2019.1.1.·2022.1.1.·2023.1.1.·2024.1.1.·2025.1.1.·2025.12.31. 판)으로 봅니다.
- **비거주자 소득세**(`nonresident_income_tax_return`): 2016~2026 귀속. 소득세법 제121조로 갈래부터 가립니다(대부분 '종합과세 신고 대상 아님 — 지급할 때 원천징수로 끝남'). 국내사업장 해당 여부·귀속 여부·거주자 판정은 입력으로 받습니다. 처리하지 않는 것: 필요경비 계산·결손금, 국내사업장 귀속 이자·배당 2천만원 초과 금융소득 종합과세(`financial_income_aggregate`), 비거주자 구성원 일괄신고(제124조②)·공동사업 배분(제121조⑥), 중간예납 계산·가산세·결정경정.
- **법인지방소득세**(`corporate_local_income_tax`): 2023.1.1.~2027.12.31.에 개시하는 사업연도의 내국법인 각 사업연도 소득분만 표준세율로 계산합니다(산출세액, 납부할 세액, 시·군·구별 안분, 신고·납부기한). 처리하지 않는 것: 연결법인·청산소득·외국법인·동업기업, 조례로 가감한 세율, 토지등 양도소득·미환류소득분, 감면 계산(공제·감면세액은 입력으로 받음), 가산세(`local_tax_penalty`).
- 합병·분할은 적격합병 자산조정계정(`qualified_merger_asset_adjustment`)만 있습니다.

## 함께 쓰면 좋은 지침 (시스템 프롬프트 5줄)

AI가 도구를 언제 부르고, 도구의 답을 언제 믿을지 정해 주는 다섯 줄입니다. 서버 안내문(instructions)에도 같은 규칙이 들어 있지만, 클라이언트에 따라 안내문을 약하게 반영하거나 읽지 않습니다. 아래를 시스템 프롬프트에 넣으면 더 잘 지킵니다(Claude Desktop 프로젝트 지침, Claude Code의 `CLAUDE.md`, 그 밖의 맞춤 지침).

```text
세금 질문에 답할 때 korean-tax-mcp와 korean-tax-calc-mcp를 이렇게 쓴다.
1. 숫자 하나, 판단 하나마다 쓸 수 있는 도구가 있는지 먼저 찾는다. 이름을 모르면 find_tool로 찾고, 귀속·공급시기는 timing_rules를 먼저 본다.
2. 도구가 있으면 손으로 풀기 전에 도구부터 부른다.
3. 도구의 답과 내 계산이 다르면 바로 고르지 않는다. 입력을 다시 확인하고, 차이를 가르는 조문을 law_article로 열어 요건을 사실관계에 하나씩 맞춰 본다.
4. 조문에서 도구가 틀렸다는 근거를 못 찾으면 도구의 답을 따른다. 다른 값을 쓰면 그 이유(입력 오류 또는 조문 번호)를 한 줄 적는다.
5. 답이 두 개 나오면(안분 전후, 전체와 과세분 등) 질문이 묻는 하나만 답한다.
```

## 에이전트에 붙일 때 — 도구 검색

Anthropic의 BM25 도구 검색(`tool_search_tool_bm25_20251119`)으로 에이전트를 만들면 한글 검색어는 맞지 않습니다(2026-11-14 확인: 설명에 그대로 있는 한국어 낱말로 찾아도 결과 0건, 영어 낱말은 찾음). 영어 검색어로 찾거나(모든 도구 설명 첫 줄이 영어), 한국어 용어도 맞는 정규식 도구 검색(`tool_search_tool_regex_20251119`)을 쓰세요. 어떤 도구를 쓸지 모르면 `find_tool`을 먼저 부르세요 — 한국어·영어 질의를 받습니다.

## 작성 주체(Solar Pro 4·Claude·Codex)와 검토(Codex·Claude)

**작성 주체(정확한 고지)**

- 코드 작성: 처음 판(0.1.0~0.2.1)은 Anthropic Claude와 함께 짰고, 0.3.0~0.31.0(2026년 10~11월)은 Upstage Solar Pro 4(Solar Code CLI)가 계산기 뼈대를 짜고 Claude가 고치고 시험했습니다. 그 뒤로는 Claude와 OpenAI Codex가 새 도구·고침·정리를 씁니다.
- Solar Pro 4의 지금 쓰임: 코드를 짜지 않고 검증에 씁니다. 짝 서버 korean-tax-mcp의 `eval/`에서 Solar Pro 4가 두 서버의 도구로 세법 질문에 답하게 해 도구가 제대로 쓰이는지 봅니다. 실행 중에는 `UPSTAGE_API_KEY`가 있을 때 PDF 검토 도구의 표 추출과 `kr_comparable_candidates`의 사업 분류에만 씁니다.
- 코드 검토: 만든 AI와 다른 모델이 검토합니다. OpenAI Codex가 맡고, Codex가 만든 변경이거나 Codex를 쓸 수 없을 때는 만든 쪽과 다른 Claude 모델이 새 창에서 맡습니다. 2026년 12월에는 Google Antigravity도 검토했습니다. 2026년 11월까지는 Solar Pro 4 기반 PR 검토 도구 CodeSolar(서비스 종료)가 검토했습니다.
- 합치는 조건: 검토 통과와 전체 시험 통과. 동작을 바꾸지 않는 정리는 이전 판과 도구 응답을 견줘 다른 곳이 없어야 합칩니다.
- 정답·근거: 시험 정답과 세율·한도 연도표는 법제처 법령 원문(시행본·부칙)으로 정하고, 조문만으로 갈리는 곳은 국세청 해석 원문을 따릅니다.
- 버전별 변경 내용은 [CHANGELOG](https://github.com/UpstageAI/korean-tax-calc-mcp/blob/main/CHANGELOG.md)에 있습니다.

## 비교대상 선정 기준 — 0.60.x 결과를 재현할 때 넣던 예시값

0.61.0부터 `tp_comparable_screen`·`kr_comparable_profile_compare`에는 관행 기준값이 없습니다. 아래는 이전 결과를 재현할 때 넣던 값의 **예시**일 뿐 기준이 아니며, 실제 값과 출처는 짝 서버 korean-tax-mcp의 `transfer_pricing_guide`(비교대상 선정 기준)에서 받아 넣습니다.

| 도구 | 입력 | 0.60.x 값 |
|---|---|---|
| `tp_comparable_screen` | `screens` | `{"independence_pct": 25, "independence_bvd_reject": ["C", "D", "U"], "loss_years": 2, "loss_action": "exclude", "require_all_years": true, "rnd_max": 0.03, "adv_max": 0.05, "segment_min": 0.75, "special_flags": ["start_up", "bankruptcy", "restructuring", "merger", "delisted"], "outlier_k": 1.5}`, `quartile_method: "excel_inc"` |
| `kr_comparable_profile_compare` | `rules` | `{"mix_max_diff": 0.2, "coverage_min": 0.8, "coverage_max": 1.2, "ratio_low": 0.5, "ratio_high": 2.0, "ppe_abs_tol": 0.05, "rnd_abs_tol": 0.01, "advert_mult": 2.0, "advert_abs_tol": 0.01, "unknown_review_count": 3, "mix_unverified_review": 0.1}` — 값만 같고, 재고·유형자산 조합(하나만 다르면 사람 확인)은 0.61.0 규칙 |

특수관계 매출·매입 비중 상한(`related_max`·`related_purchase_max`)과 검토선(`related_review`)은 법령·판례상 비교대상의 특수관계 거래 비중 숫자 기준이 없어 0.72.0부터 예시에서도 뺐습니다. 상한·검토선은 사용자가 직접 넣을 때만 적용합니다. 독립성 기본 판정은 특수관계 수익·비용 합산(매출·매입에 외주비·지급수수료·로열티 같은 용역 대가까지) ÷ 매출 25%(`related_total_max`)입니다 — 해외 통례(인도 판례: 특수관계 거래 필터 문턱 15% 또는 25%(비교대상 수에 따라) — 예로 확인한 사건 U.L. India Pvt. Ltd. v. Dy. CIT, 인도 소득세 항소심판소(ITAT) 방갈로르 지부, 과세연도 2010-11·2011-12, (2022) 96 ITR 191 수록 — 판례 요약으로만 확인하고 결정문 원문은 보지 못함. 수익·비용을 합산해 본다는 점은 사건명을 확인하지 못한 2차 요약에서만 봄)를 따른 값이고 법령 기준이 아니며, OECD 지침에는 숫자 문턱이 없고 국내 관행은 확인하지 못했습니다. 바꾸거나 끌 수 있고, 뺀 회사는 사유와 함께 되살릴 수 있습니다. 후보를 거르거나 사람 확인으로 돌린 판정과 그 이유는 결과에 나옵니다(`tp_comparable_screen`의 `탈락_매트릭스`, `kr_comparable_profile_compare`의 `비교표`·`사람_확인_목록`).

## 개발

- ['도구 전체'](https://github.com/UpstageAI/korean-tax-calc-mcp/blob/main/docs/tools.md)의 도구 표는 손으로 고치지 않습니다. 도구를 더하거나 설명을 바꾸면 `python -m scripts.generate_tool_catalog`로 `docs/tools.md`·`docs/tools-en.md`의 도구 표를 다시 만듭니다. `tests/test_readme_tables.py`가 표와 등록된 도구가 같은지 확인합니다.
- 시험: `python -m pytest -q tests`(CI와 같은 명령).
- 엑셀 재계산 대조 시험은 `KTCM_RECALC=1`로 켭니다(맥은 Excel, 없으면 LibreOffice).
