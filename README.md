# korean-tax-calc-mcp — Korea Tax Calculator MCP (한국 세금 계산)

<!-- mcp-name: io.github.UpstageAI/korean-tax-calc-mcp -->

![데모: 결산 자료 폴더(계정별 원장·대장·계약서) → 법인세 세무조정과 해외법인 거래 검토 → 부가가치세 신고서 → 원천징수이행상황신고서, 탭마다 법정서식인 검토용 엑셀](https://raw.githubusercontent.com/UpstageAI/korean-tax-calc-mcp/main/docs/demo.gif)

<sub>영상: Claude 앱 + 이 서버와 짝 서버 korean-tax-mcp. 결산 자료 폴더를 주고 한 줄씩 세 번 요청하면 법인세 세무조정, 부가가치세 신고서, 원천징수이행상황신고서가 법정서식 엑셀로 나옵니다(2026-11-13, 회사·인물·금액은 가상 예시).</sub>

[![PyPI](https://img.shields.io/pypi/v/korean-tax-calc-mcp)](https://pypi.org/project/korean-tax-calc-mcp/) [![MCP Registry](https://img.shields.io/badge/MCP%20Registry-korean--tax--calc--mcp-blue)](https://registry.modelcontextprotocol.io/v0/servers?search=korean-tax-calc-mcp) [![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](https://github.com/UpstageAI/korean-tax-calc-mcp/blob/main/LICENSE) [![Built with Upstage Solar Pro 4](https://img.shields.io/badge/Built%20with-Upstage%20Solar%20Pro%204-7A3FF2)](https://www.upstage.ai/) · [English](https://github.com/UpstageAI/korean-tax-calc-mcp/blob/main/README-EN.md)

**Korean tax calculations for AI agents — code, not guesses.**

세금 계산은 AI가 자주 틀립니다. 이 서버는 법인세·소득세·부가가치세·원천세·국제조세·상속증여세 계산과 세무조정을 코드로 하고, 결과마다 근거 조문을 붙입니다. 세율·한도 연도표는 2016–2026년이고, 2027년분은 2027.1.1. 시행 개정 법률(2026.12.22. 공포)과 조 단위로 대조한 도구(법인세·소득세·부가가치세 신고서·상속세 등 연도 인자가 있는 도구 대부분)만 계산하며 결과에 대조 기록을 붙입니다. 그 밖의 해는 추정하지 않고 멈춥니다. 외국 기업·주재원·한국 자회사용 계산(외국인 근로자 단일세율, 비거주자 원천징수, 외국법인 지점세, 국외전출세 등)도 있고, 영어로 물어도 됩니다 — 도구 설명 첫 줄이 영어이고 `find_tool`은 영어 검색어도 받습니다. 결과는 법정서식 검토용 엑셀로 내보낼 수 있습니다.

> 세무 자문이 아닙니다. 결과는 근거·계산 과정을 보여 주는 참고 자료이며, 신고·불복 판단은 세무 전문가와 확인하세요. 생성형 AI는 PDF 도구와 국내 비교기업 후보 도구에서만, `UPSTAGE_API_KEY`를 넣었을 때 쓰며 결과에 표시합니다 — [면책·AI 고지 전문](#disclaimer)

쓰다가 막히거나 필요한 계산이 없으면 [GitHub 이슈로 알려 주세요](https://github.com/UpstageAI/korean-tax-calc-mcp/issues/new/choose)(개인정보·API 키는 넣지 마세요).

## 설치

```bash
claude mcp add korean-tax-calc -- uvx korean-tax-calc-mcp
```

```json
{
  "mcpServers": {
    "korean-tax-calc": { "command": "uvx", "args": ["korean-tax-calc-mcp"] },
    "korean-tax":      { "command": "uvx", "args": ["korean-tax-mcp"], "env": { "LAW_OC": "법제처 OC(무료, 선택)" } }
  }
}
```

키 없이 동작합니다. 두 번째 줄은 조문·해석을 찾는 짝 서버 [korean-tax-mcp](https://github.com/UpstageAI/korean-tax-mcp)이고, 계산만 쓰려면 첫 줄만 넣어도 됩니다.

기본 설정 그대로 연결하면 됩니다. 필요한 도구는 AI가 `find_tool`로 알아서 찾아 부릅니다.

## 작동 방식

세금은 코드로 계산하고, 결과마다 금액·계산 과정·근거 조문·한계를 붙입니다. 요건과 과세연도별 판단은 짝 서버 korean-tax-mcp가 맡습니다.

```mermaid
flowchart LR
  Q["질문 — 한국어·영어"] --> F["find_tool<br/>AI가 평소 말·영어로 맞는 도구를 찾아 부름"]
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

단계별 설명과 세목별로 도구가 이어지는 모양은 [사용 안내](https://github.com/UpstageAI/korean-tax-calc-mcp/blob/main/docs/guide.md)에 있습니다.

## 이렇게 물어보세요

| 질문 | 쓰는 도구 |
|---|---|
| "2025 사업연도 과세표준 5억 법인세 산출세액은?" | `corporate_tax` |
| "가지급금 3월 1일 2억 대여, 9월 30일 1억 회수 — 인정이자 계산해줘" | `deemed_interest` |
| "과소신고 1천만 원을 10월 7일에 납부하면 가산세는?" | `underreporting_penalty` · `late_payment_penalty` |
| "결산자료 폴더 보고 2025 사업연도 법인세 세무조정해서 법정서식 엑셀로 줘. 해외법인 거래도 같이 봐줘" | 세무조정 도구 → `income_adjustment_total` → `export_workbook` |
| "2기 부가세 확정신고도 검토해서 신고서 서식으로 줘" | 부가세 부품 도구 → `vat_return_general` → `export_workbook` |
| "이번 달 원천징수 내역으로 원천징수이행상황신고서 만들어줘" | `withholding_tax` 등 → `withholding_return` |
| "외국인 직원 2025년 총급여 8천만 원 — 단일세율 19%가 누진세율보다 유리해?" | `foreign_worker_flat_tax` |
| "미국 모회사에 사용료 10만 달러를 보내면 원천징수 세액은?" | `nonresident_withholding` (조약 제한세율은 korean-tax-mcp `treaty_withholding_rates`) |

**더 보기**

- [도구 전체 표와 참고 자료](https://github.com/UpstageAI/korean-tax-calc-mcp/blob/main/docs/tools.md)
- [사용 안내](https://github.com/UpstageAI/korean-tax-calc-mcp/blob/main/docs/guide.md): 작동 방식과 끝수 처리 · 질문 예 더 보기 · 세목별로 이어지는 모양 · 세 서버를 함께 쓰는 흐름 · 외국 기업·주재원·한국 자회사 · 엑셀과 서식 목록 · 지원 연도와 처리하지 않는 경우 · 시스템 프롬프트 5줄 · 도구 검색 · 작성 주체와 검토 · 비교대상 선정 기준 · 개발

**링크:** [English README](https://github.com/UpstageAI/korean-tax-calc-mcp/blob/main/README-EN.md) · [사용 사례](https://upstageai.github.io/korean-tax-mcp/use-cases/) · [소개 페이지](https://upstageai.github.io/korean-tax-mcp/) · [국영문 용어집](https://github.com/UpstageAI/korean-tax-calc-mcp/blob/main/docs/glossary_ko_en.md) · [llms.txt](https://github.com/UpstageAI/korean-tax-calc-mcp/blob/main/llms.txt) · [변경 이력](https://github.com/UpstageAI/korean-tax-calc-mcp/blob/main/CHANGELOG.md) · 짝 서버 [korean-tax-mcp](https://github.com/UpstageAI/korean-tax-mcp)(근거) · [korean-report-hwpx](https://github.com/UpstageAI/korean-report-hwpx)(공문서 HWPX)

---

<details>
<summary><b>설치 자세히 — 짝 서버, 새 버전, 선택 키</b></summary>

[korean-tax-mcp](https://github.com/UpstageAI/korean-tax-mcp)는 조문·부칙·해석·판례를 찾는 짝 서버입니다. 같이 두면 **근거 찾기 → 계산 → 서식**이 한 대화에서 이어지고, 이 서버의 `find_tool`은 계산 도구가 없는 질문 가운데 근로장려금·자녀장려금·연금계좌 세액공제 같은 항목에는 짝 서버에서 바로 부를 조문 호출값을 돌려줍니다.

- **새 버전**: 바로 바꾸려면 `uvx --refresh korean-tax-calc-mcp`(uvx는 받은 버전을 캐시합니다). 특정 버전 고정은 `uvx korean-tax-calc-mcp@<버전>`.
- **선택 키**: `LAW_OC`(세무조사 판정 도구의 법제처 조문 조회), `UPSTAGE_API_KEY`(PDF 표 추출·공시 매출 행 분류), `VWORLD_KEY`(부동산 공시가격 조회), `DART_API_KEY`(국내 비교기업 후보 `kr_comparable_candidates` — [OpenDART](https://opendart.fss.or.kr)에서 본인 키를 무료 발급, 약관상 본인만 사용). 키 값은 서버 설정의 `env`에 넣습니다.
- **파일 경로**: 파일을 읽거나 쓰는 도구(`export_workbook`·`verify_workbook`, PDF 도구, `tp_comparable_screen`의 후보 목록 파일)는 작업 폴더 안의 경로만 받습니다. 작업 폴더는 `KTCM_WORK_DIR`로 정합니다.
- **원격 실행(HTTP)**: `korean-tax-calc-mcp --http`로 시작하면 `http://127.0.0.1:8001/mcp`에서 받습니다(`--host`·`--port` 또는 `PORT`로 변경). 127.0.0.1·localhost·::1 밖의 주소로 열려면 `KTCM_HTTP_TOKEN`(Bearer 토큰)과 `KTCM_HTTP_HOSTS`(허용 호스트, 쉼표로 구분)가 필요하고, 허용할 Origin은 `KTCM_HTTP_ORIGINS`에 적습니다. HTTP로 연결하면 서버의 파일 경로를 받는 입력은 쓸 수 없습니다.
- **PDF 해석 제한 시간**: `KTCM_PDF_PARSE_TIMEOUT`(초, 기본 15) — 이 컴퓨터에서 PDF 내용을 해석하는 작업의 시간 상한입니다. 넘으면 해석을 멈추고 오류로 알립니다.

</details>

<a name="disclaimer"></a>

<details>
<summary><b>면책·세무대리 아님·AI 사용·데이터 전송 고지 전문</b></summary>

- **면책:** 이 도구의 결과는 세무 자문이 아닙니다. 법령·해석을 바탕으로 계산·판정 과정을 보여 주는 참고 자료이며, 실제 신고·세무조사·불복 판단은 세무사·회계사·변호사 등 전문가에게 확인하세요. 근거 조문·판례는 원문으로 확인하세요.
- **세무대리 아님:** 이 도구는 **세무사법 제2조의 세무대리**(세무조정계산서 작성, 신고 대리, 세무상담 등)를 수행하지 않으며, 그 업무는 세무사와 등록한 공인회계사·변호사만 할 수 있습니다(세무사법 제20조). 법령에 적힌 산식을 코드로 옮겨 입력값에 대한 계산 과정을 보여 주는 소프트웨어이고, 입력 사실관계의 확인과 최종 판단은 세무 전문가(세무사·회계사·변호사)와 함께 해 주세요.
- **AI 사용 고지:** PDF 검토 도구와 `kr_comparable_candidates`를 뺀 계산·판정·조회 도구는 모두 코드로 동작하며 생성형 AI를 쓰지 않습니다. PDF 검토 도구(`extract_relations`, `tunnelling_from_pdf`, `return_precheck_pdf`)는 UPSTAGE_API_KEY가 있으면 생성형 AI(Upstage Solar Pro 4)로 표를 추출하며 결과에 그 사실을 표시합니다. 키가 없으면 pypdf로 로컬 텍스트 추출(host_ai 모드) 후 정리 안내에 따라 다음 도구 입력으로 직접 정리할 수 있습니다. `kr_comparable_candidates`는 UPSTAGE_API_KEY가 있으면 공시 매출 표의 행 이름과 사업보고서 '사업의 개요'(최대 4,000자, 비상장은 감사보고서 회사 개요 주석)만 생성형 AI(Upstage Solar Pro 4)에 보내 재화·용역·SW·플랫폼·기타로 분류하고(금액은 원문 숫자 그대로, 제품/상품 구분은 원문 매출원가·재고 숫자로) 결과에 분류 방법을 표시합니다. 등록 업종 코드가 입력보다 짧은 후보는 같은 글(사업 설명 앞 1,500자, 매출 행 이름·비중)을 보내 한국표준산업분류 항목 중 주된 사업이 드는 곳을 고르게 하고, 근거 인용이 원문에 그대로 있을 때만 판정을 씁니다. Solar가 낸 분류·판정이 있으면 결과 맨 위와 그 항목에 'AI 생성 표시'를 붙입니다. 키가 없으면 이름 규칙으로 분류하고 '정확도 낮음'으로 표시합니다.
- **데이터 전송:** UPSTAGE_API_KEY를 설정해 PDF 도구를 사용할 때만 문서 내용이 Upstage API(api.upstage.ai)로 전송됩니다. 시세 조회(`stock_price_lookup`)는 KRX로 종목코드·날짜를, 공시가격 조회(`official_property_price`, VWORLD_KEY 필요)는 브이월드로 주소·필지번호·연도를 보냅니다. 국내 비교기업 후보(`kr_comparable_candidates`, DART_API_KEY 필요)는 OpenDART로 회사 고유번호·연도·접수번호를 보내고, UPSTAGE_API_KEY가 있으면 공시 매출 행 이름(금액 제외)과 공시된 사업의 개요(최대 4,000자)를 Upstage로 보냅니다. 키 없이 사용하면(pypdf 로컬 추출) 외부 전송이 없습니다. 민감정보가 담긴 문서는 API 전송 시 넣지 마세요.

</details>

## 고급·개발자 설정

대부분은 볼 필요가 없습니다. 처음 보이는 도구 목록을 미리 고정하고 싶을 때, HTTP로 서버를 띄울 때만 보세요.

### 도구 묶음 — 처음에는 `find_tool`만 보입니다

- 기본 설정에서는 도구 목록에 `find_tool` 하나만 보입니다. 이름을 아는 도구는 목록에 없어도 바로 호출할 수 있습니다.
- `find_tool("평소 쓰는 말")` — 맞는 도구를 찾아 줍니다. 영어 검색어도 받습니다.
- `find_tool()` — 묶음 이름과 묶음별 도구 수를 보여 줍니다.
- `find_tool(group="local_tax")` — 대화 중에 그 묶음을 켭니다. 도구 목록을 새로 고치면 그 묶음의 도구가 나타납니다. 대화 중에는 마지막에 켠 묶음 하나만 보이므로, 다른 묶음을 켜면 앞의 묶음은 목록에서 빠집니다. `group="full"`은 전체를 보이게 합니다. 선택은 그 연결에만 적용됩니다.
- `find_tool(group="default")` — 켠 묶음을 끄고 `find_tool`만 보이는 기본 목록으로 되돌립니다.
- 위 두 줄(대화 중 켜기·끄기)은 stdio와 HTTP 옛 규약에서만 됩니다. **HTTP 새 규약(2026-07-28)으로 붙을 때**는 요청 사이에 연결 상태가 남지 않아 대화 중에 묶음을 켤 수 없습니다. 처음에는 똑같이 `find_tool`만 보이니, 더 필요하면 아래 시작 설정(`KTCM_TOOL_GROUPS`에 묶음 이름, 또는 `--tool-profile full`)으로 서버를 띄우세요. 목록에 없는 도구도 `find_tool("평소 쓰는 말")`로 찾아 이름으로 부를 수 있습니다.
- 짝 서버 korean-tax-mcp와 함께 쓸 때: 두 서버를 모두 `full`로 켜면 도구가 256개를 넘습니다. Solar처럼 한 요청에 실을 수 있는 도구가 256개까지인 모델에서는 요청이 거절될 수 있으니 필요한 묶음만 켜세요.
- 도구가 계산하지 않거나 다르게 처리하는 경우의 정확한 조건과 이유는 그 결과에 함께 나옵니다(`판단`·`주의`·`한계`·`error` 같은 칸, 도구마다 칸 이름은 다름).

| 묶음 이름 | 들어 있는 도구 |
|---|---|
| `corporate` | 법인세 |
| `international` | 국제조세·해외 거래 |
| `tax_crime` | 조세범·명의신탁 |
| `incentives` | 조세특례(세액공제·감면)·최저한세 |
| `income` | 소득세·원천·양도·상속증여 |
| `vat` | 부가세·가산세·제척기간·경정청구·환급 |
| `adjustments` | 사실관계·원장 → 세무조정 |
| `valuation` | 주식·재산 평가 |
| `local_tax` | 지방세(취득세·등록면허세·자동차세·재산세·개인지방소득세 종합소득분·지방세 가산세), 주택분 종합부동산세 |
| `audit` | 세무조사 판정 |
| `pdf` | PDF 표 추출 |
| `collection` | 국세징수 |
| `excel` | 엑셀 내보내기·검산 |
| `finder` | 도구 찾기(`find_tool`, 늘 보임) |

묶음별 도구 이름과 도구 수는 ['도구 전체' 표](https://github.com/UpstageAI/korean-tax-calc-mcp/blob/main/docs/tools.md)에 있습니다.

시작할 때부터 묶음을 켜려면 서버 설정의 `env`에 적습니다. 묶음 여러 개를 골라 함께 켜는 방법은 이 시작 설정뿐입니다. 다음 예는 두 묶음과 `find_tool`을 함께 엽니다.

```json
{"env": {"KTCM_TOOL_GROUPS": "local_tax,valuation"}}
```

처음부터 전체 목록을 쓰려면 실행 인자에 `--tool-profile full`을 붙입니다.

```json
{"command": "uvx", "args": ["korean-tax-calc-mcp", "--tool-profile", "full"]}
```

프로필은 `default`(검색만)와 `full`(전체) 두 가지입니다. 시작할 때 보일 묶음은 `--tool-profile` 인자 → 환경변수 `KTCM_TOOL_GROUPS`(묶음 이름을 쉼표로 구분) → `KTCM_TOOL_PROFILE` 순으로 먼저 지정한 값을 씁니다.

- **짝 서버의 시작 설정**: korean-tax-mcp는 환경변수 이름이 `KOREAN_TAX_MCP_TOOL_GROUPS`이고 묶음 이름도 다릅니다. 같은 값을 두 서버에 넣지 말고 서버마다 그 서버의 묶음 이름을 적으세요.

## 라이선스

MIT © 2026 Upstage · Created by Mia(윤승미)

## 만든 사람·문의

만든 사람·문의: 윤승미(업스테이지) · seungmi.yoon@upstage.ai  
버그·기능 요청은 GitHub 이슈, 업무 협의는 메일
