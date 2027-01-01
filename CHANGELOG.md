# Changelog

1.12.0까지의 변경 기록은 [docs/changelog/1.12.0-and-earlier.md](https://github.com/UpstageAI/korean-tax-calc-mcp/blob/main/docs/changelog/1.12.0-and-earlier.md)에 있습니다.
Changes up to 1.12.0 are in [docs/changelog/1.12.0-and-earlier.md](https://github.com/UpstageAI/korean-tax-calc-mcp/blob/main/docs/changelog/1.12.0-and-earlier.md) (in Korean).

## 1.13.0 (2027-01-01)

fix: cite paragraph 10 main text for the no-child card limit in credit_card_deduction

### 바뀐 것

- 신용카드 등 사용금액 소득공제(`credit_card_deduction`)의 답만 보고 금액의 근거와 전제를 옮겨 적을 수 있습니다. 금액은 그대로이고 `계산`에 세 칸이 더해집니다.
  - `적용_조문`: 계산에 실제로 쓴 조세특례제한법 제126조의2의 항·호·목(구분별 공제율, 최저사용금액 차감, 소비증가분, 기본한도, 추가한도). 쓰지 않은 호는 넣지 않습니다. 2022년 귀속의 차감액 일부와 2023년 귀속의 추가한도는 원문으로 가를 수 있는 단계까지만 적습니다.
  - `총급여`와 `구분별_공제율`: 계산에 쓴 값입니다.
- 2026년 귀속부터 `eligible_children`을 넣지 않으면 0명으로 계산했다는 말과 자녀등 수에 따른 기본한도, 그 조문이 `주의`에 나옵니다.
- 소득공제 종합한도(조세특례제한법 제132조의2)에 걸리면 최종 공제액이 줄어들 수 있다는 안내가 `한계`에 나옵니다.

## 1.12.3 (2027-01-01)

새 CHANGELOG.md를 두어 1.12.1부터 담고, HTTP 새 규약의 서버 안내 글과 사용 안내의 틀린 곳을 고침

- 저장소 뿌리에 `CHANGELOG.md`를 다시 두었습니다. 1.12.0보다 뒤에 나온 판만 담고, 그 전 기록은 `docs/changelog/1.12.0-and-earlier.md`에 있습니다. README·문서·패키지 정보의 변경 기록 링크도 새 파일을 가리킵니다.
- HTTP로 MCP 2026-07-28 규약에 붙은 클라이언트가 받는 서버 안내 글을 실제 동작에 맞췄습니다. 대화 중에 묶음을 켤 수 없고, 서버를 띄울 때 `KTCM_TOOL_GROUPS`나 `--tool-profile full`로 정한다고 알립니다. stdio와 그 전 규약의 안내 글은 그대로입니다.
- 사용 안내의 틀린 곳을 고쳤습니다. `local_comprehensive_income_tax`의 지원 연도는 2021–2027년이고, 법인지방소득세는 `corporate_local_income_tax`로 계산합니다(지원 범위와 처리하지 않는 경우를 적음). `CONTRIBUTING.md`의 면책 링크도 고쳤습니다.

## 1.12.2 (2026-12-31)

README를 설치·도구 묶음 중심으로 줄이고 도구 표·안내와 지난 변경 기록을 docs/로 옮김

- README를 설치, 처음 보이는 `find_tool`, 도구 묶음 켜기 중심으로 줄였습니다. 도구 전체 표와 참고 자료는 `docs/tools.md`(영문 `docs/tools-en.md`)로, 작동 방식·끝수 처리·질문 예 더 보기·외국 기업 안내·엑셀 서식 목록·지원 연도·시스템 프롬프트·작성 주체 등 나머지 안내와 개발 칸은 `docs/guide.md`(영문 `docs/guide-en.md`)로 옮겼습니다.
- 도구 표를 만드는 `python -m scripts.generate_tool_catalog`는 이제 `docs/tools.md`와 `docs/tools-en.md`를 고칩니다.
- 지금까지의 변경 기록은 내용 그대로 `docs/changelog/1.12.0-and-earlier.md`로 옮겼습니다.

## 1.12.1 (2026-12-31)

패키지: 다이제스트 고정 Dockerfile을 더하고 mypy 예외의 까닭을 적음

- 저장소 뿌리에 Dockerfile을 넣었습니다. 세법 서버(korean-tax-mcp)와 같은 다이제스트로 고정한 Python 3.12 이미지에 PyPI 배포판을 설치해 stdio로 띄웁니다.
