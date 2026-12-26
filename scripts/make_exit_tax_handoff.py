"""세법 MCP exit_tax_requirements_guide 출력 → tests/data/tax_mcp_exit_tax_handoff_1226.json(연결 시험 고정본).

만들기(세법 MCP 판을 정해 설치해 부름 — 시험에는 쓰지 않음):
  uv run --no-project --with korean-tax-mcp==<판> python scripts/make_exit_tax_handoff.py > tests/data/tax_mcp_exit_tax_handoff_1226.json
"""
import json, importlib.metadata as md
from korean_tax_mcp import exit_tax_requirements as E
LONG = [{"kind": "주소", "start": "2000-01-01"}]
cases = [
 ("10년 전체 주소·대주주", dict(departure_date="2026-06-30", residence_periods=LONG, major_shareholder=True)),
 ("연속 5년 딱 채움(2021-07-01~)", dict(departure_date="2026-06-30", residence_periods=[{"kind": "주소", "start": "2021-07-01"}], major_shareholder=True)),
 ("연속 5년 하루 모자람(2021-07-02~)", dict(departure_date="2026-06-30", residence_periods=[{"kind": "주소", "start": "2021-07-02"}], major_shareholder=True)),
 ("2020-02-29부터, 2025-02-27 출국(미충족)", dict(departure_date="2025-02-27", residence_periods=[{"kind": "주소", "start": "2020-02-29"}], major_shareholder=True)),
 ("2020-02-29부터, 2025-02-28 출국(충족)", dict(departure_date="2025-02-28", residence_periods=[{"kind": "주소", "start": "2020-02-29"}], major_shareholder=True)),
 ("대주주 아님", dict(departure_date="2026-06-30", residence_periods=LONG, major_shareholder=False)),
 ("2018년 출국", dict(departure_date="2018-06-30", residence_periods=LONG, major_shareholder=True)),
 ("2019년 출국", dict(departure_date="2019-06-30", residence_periods=LONG, major_shareholder=True)),
 ("2018년 전 출국", dict(departure_date="2017-12-31", residence_periods=LONG, major_shareholder=True)),
 ("흩어진 구간 1,826일(확인 필요)", None),
 ("2027 외국인근로자 제외", None),
 ("연수 직접 6.5", dict(departure_date="2026-06-30", residence_years_in_10=6.5, major_shareholder=True)),
 ("대주주 미입력(확인 필요)", dict(departure_date="2026-06-30", residence_periods=LONG)),
]
from datetime import timedelta
dep = E._d("2026-06-30", "d"); first_end = E._d("2017-12-31", "d")
second = dep - timedelta(days=1826 - (first_end - E._d("2017-01-01", "d")).days - 2)
cases[9] = (cases[9][0], dict(departure_date="2026-06-30", residence_periods=[{"kind": "주소", "start": "2017-01-01", "end": "2017-12-31"}, {"kind": "주소", "start": second.isoformat()}], major_shareholder=True))
base = dict(departure_date="2027-03-01", residence_periods=[{"kind": "거소", "start": "2020-03-01"}], major_shareholder=True, foreign_worker=True, daily_worker=False, work_end_date="2027-01-31")
total = E.guide(**base)["거주기간 계산"]["합계 일수"]
cases[10] = (cases[10][0], dict(base, work_days_in_korea=-(-total * 4 // 5)))
out = {"_출처": f"korean-tax-mcp {md.version('korean-tax-mcp')} exit_tax_requirements_guide의 '결론'과 '계산 다음 단계' — 연결 시험 고정본(판정은 세법 MCP가 정함). 다시 만들 때는 세법 MCP 새 판으로 같은 입력을 불러 바꾼다", "사례": []}
for name, kw in cases:
    r = E.guide(**kw)
    nxt = r.get("계산 다음 단계", {})
    out["사례"].append({"이름": name, "입력": kw, "결론": r["결론"], "인자": nxt.get("인자", {}), "채울 인자": nxt.get("채울 인자", []), "도구": nxt.get("도구")})
print(json.dumps(out, ensure_ascii=False, indent=1))
