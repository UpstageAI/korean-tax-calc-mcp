# Changelog

1.12.0까지의 변경 기록은 [docs/changelog/1.12.0-and-earlier.md](https://github.com/UpstageAI/korean-tax-calc-mcp/blob/main/docs/changelog/1.12.0-and-earlier.md)에 있습니다.
Changes up to 1.12.0 are in [docs/changelog/1.12.0-and-earlier.md](https://github.com/UpstageAI/korean-tax-calc-mcp/blob/main/docs/changelog/1.12.0-and-earlier.md) (in Korean).

## 1.12.2 (2026-12-31)

README를 설치·도구 묶음 중심으로 줄이고 도구 표·안내와 지난 변경 기록을 docs/로 옮김

- README를 설치, 처음 보이는 `find_tool`, 도구 묶음 켜기 중심으로 줄였습니다. 도구 전체 표와 참고 자료는 `docs/tools.md`(영문 `docs/tools-en.md`)로, 작동 방식·끝수 처리·질문 예 더 보기·외국 기업 안내·엑셀 서식 목록·지원 연도·시스템 프롬프트·작성 주체 등 나머지 안내와 개발 칸은 `docs/guide.md`(영문 `docs/guide-en.md`)로 옮겼습니다.
- 도구 표를 만드는 `python -m scripts.generate_tool_catalog`는 이제 `docs/tools.md`와 `docs/tools-en.md`를 고칩니다.
- 지금까지의 변경 기록은 내용 그대로 `docs/changelog/1.12.0-and-earlier.md`로 옮겼습니다.

## 1.12.1 (2026-12-31)

패키지: 다이제스트 고정 Dockerfile을 더하고 mypy 예외의 까닭을 적음

- 저장소 뿌리에 Dockerfile을 넣었습니다. 세법 서버(korean-tax-mcp)와 같은 다이제스트로 고정한 Python 3.12 이미지에 PyPI 배포판을 설치해 stdio로 띄웁니다.
