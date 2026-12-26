"""세법 MCP 요건 도구 출력 → 연결 시험 고정본(tests/data/tax_mcp_<종류>_handoff.json).

종류: exit(exit_tax_requirements_guide → emigration_exit_tax), cfc(cfc_requirements_guide → cfc_deemed_dividend),
foreign_gift(foreign_gift_requirements_guide → foreign_gift_tax 등).

만들기(세법 MCP 판을 정해 설치해 부름 — 시험에는 쓰지 않음):
  uv run --no-project --with korean-tax-mcp==<판> python scripts/make_tax_mcp_handoff.py <종류> > tests/data/tax_mcp_<종류>_handoff.json
"""
import importlib.metadata as md
import json
import sys
from datetime import date, timedelta


def _exit():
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
     ("2026-12-31 출국(개정 전 마지막 날)", dict(departure_date="2026-12-31", residence_periods=LONG, major_shareholder=True)),
     ("2027-01-01 출국(개정 첫날)", dict(departure_date="2027-01-01", residence_periods=LONG, major_shareholder=True)),
     ("2024-02-29 출국", dict(departure_date="2024-02-29", residence_periods=LONG, major_shareholder=True)),
    ]
    dep = date.fromisoformat("2026-06-30"); first_end = date.fromisoformat("2017-12-31")
    second = dep - timedelta(days=1826 - (first_end - date.fromisoformat("2017-01-01")).days - 2)
    cases[9] = (cases[9][0], dict(departure_date="2026-06-30", residence_periods=[{"kind": "주소", "start": "2017-01-01", "end": "2017-12-31"},
                                                                                {"kind": "주소", "start": second.isoformat()}], major_shareholder=True))
    base = dict(departure_date="2027-03-01", residence_periods=[{"kind": "거소", "start": "2020-03-01"}], major_shareholder=True, foreign_worker=True,
                daily_worker=False, work_end_date="2027-01-31")
    total = E.guide(**base)["거주기간 계산"]["합계 일수"]
    cases[10] = (cases[10][0], dict(base, work_days_in_korea=-(-total * 4 // 5)))
    return "exit_tax_requirements_guide", E.guide, cases


def _cfc():
    from korean_tax_mcp import cfc_requirements as C
    B = dict(year=2025, filing_date="2027-03-31", burden_ratio=0.10, related_party=True, ownership_with_related_ratio=0.5, actual_income=5_000_000_000,
             has_fixed_facility=False, self_managed=False, mainly_local_business=False, holding_main_business=False, passive_main_business=False)
    FIX = dict(has_fixed_facility=True, self_managed=True, mainly_local_business=True, listed_industry="해당 없음", passive_income=0, total_revenue=10_000_000_000)
    cases = [
     ("2025 개시·2027 신고·부담률 10%", {}),
     ("2027 신고 부담률 15%(15% 미만 아님)", dict(burden_ratio=0.15)),
     ("2027 신고 부담률 14.99%", dict(burden_ratio=0.1499)),
     ("2026 신고 부담률 16%(최고세율 70% 기준 — 계산 MCP가 판정)", dict(filing_date="2026-03-31", burden_ratio=0.16)),
     ("2022 개시 부담률 16%(최고세율 70% 기준)", dict(year=2022, filing_date="2023-03-31", burden_ratio=0.16)),
     ("특수관계 없음", dict(related_party=False)),
     ("보유 9.99%", dict(ownership_with_related_ratio=0.0999)),
     ("보유 10% 딱", dict(ownership_with_related_ratio=0.10)),
     ("실제발생소득 2억원(소액 배제)", dict(actual_income=200_000_000)),
     ("실제발생소득 2억원+1원", dict(actual_income=200_000_001)),
     ("고정시설·실제 사업(배제)", FIX),
     ("고정시설 + 수동 주업(예외적 적용)", dict(FIX, passive_main_business=True)),
     ("고정시설 + 도매업(예외적 적용)", dict(FIX, listed_industry="도매업", listed_industry_share=0.6, listed_industry_related_share=0.6,
                                         same_country_unrelated_sales_share=0.3)),
     ("고정시설 + 수동소득 6%(그 소득만)", dict(FIX, passive_income=600_000_000)),
     ("해외지주회사(배제)", dict(holding_main_business=True, subsidiaries_held_6_months=True, subsidiary_requirements_met=True, holding_income_ratio=0.95)),
     ("2020 개시(구 조문, 확인 필요)", dict(year=2020, filing_date="2021-03-31")),
     ("부담률 미입력(확인 필요)", dict(burden_ratio=None)),
     ("2026-12-31 신고 부담률 16%(개정 전 기준)", dict(filing_date="2026-12-31", burden_ratio=0.16)),
     ("2027-01-01 신고 부담률 16%(15% 미만 기준)", dict(filing_date="2027-01-01", burden_ratio=0.16)),
     ("2021 개시(제27조 첫 해)", dict(year=2021, filing_date="2022-03-31")),
    ]
    return "cfc_requirements_guide", C.guide, [(n, {k: v for k, v in {**B, **kw}.items() if v is not None}) for n, kw in cases]


def _foreign_gift():
    from korean_tax_mcp import foreign_gift_requirements as G
    B = dict(gift_date="2025-06-10", donor_resident=True, recipient_resident=False, property_abroad=True, effective_on_death=False, related_party=True,
             foreign_gift_tax_imposed=False, relation="직계비속", gift_value=500_000_000)
    cases = [
     ("2025 직계비속(납부의무 있음)", {}),
     ("외국 납부세액 공제", dict(foreign_tax_paid=30_000_000, foreign_tax_base=400_000_000)),
     ("면제(특수관계 없음·외국 증여세 부과)", dict(related_party=False, foreign_gift_tax_imposed=True)),
     ("특수관계 없음·외국 증여세 없음", dict(related_party=False)),
     ("세대생략·미성년", dict(generation_skip=True, recipient_minor=True)),
     ("관계 미입력(기타)", dict(relation=None)),
     ("기타친족", dict(relation="기타친족")),
     ("2027-12-31 증여", dict(gift_date="2027-12-31")),
     ("2022 증여", dict(gift_date="2022-06-10")),
     ("2021-01-01 증여", dict(gift_date="2021-01-01")),
     ("2021-02-16 증여·외국 납부세액", dict(gift_date="2021-02-16", foreign_tax_paid=1_000_000, foreign_tax_base=100_000_000)),
     ("2020-12-31 증여(구 제21조)", dict(gift_date="2020-12-31")),
     ("증여자 비거주자", dict(donor_resident=False)),
     ("국내 재산(비거주자 수증)", dict(property_abroad=False)),
     ("수증자 거주자", dict(recipient_resident=True)),
     ("사인증여", dict(effective_on_death=True)),
     ("금액 미입력", dict(gift_value=None)),
     ("거주 여부 미입력(확인 필요)", dict(donor_resident=None)),
     ("2022-12-31 증여", dict(gift_date="2022-12-31")),
     ("2023-01-01 증여", dict(gift_date="2023-01-01")),
     ("2021-02-17 증여·외국 납부세액", dict(gift_date="2021-02-17", foreign_tax_paid=1_000_000, foreign_tax_base=100_000_000)),
     ("특수관계 있음·외국 증여세 부과(면제 아님)", dict(foreign_gift_tax_imposed=True)),
    ]
    return "foreign_gift_requirements_guide", G.guide, [(n, {k: v for k, v in {**B, **kw}.items() if v is not None}) for n, kw in cases]


def main(kind):
    name, guide, cases = {"exit": _exit, "cfc": _cfc, "foreign_gift": _foreign_gift}[kind]()
    out = {"_출처": f"korean-tax-mcp {md.version('korean-tax-mcp')} {name}의 '결론'·'판정'·'계산 다음 단계' — 연결 시험 고정본(판정은 세법 MCP가 정함). "
                    "다시 만들 때는 세법 MCP 새 판으로 같은 입력을 불러 바꾼다", "사례": []}
    for n, kw in cases:
        r = guide(**kw)
        if "error" in r:
            raise SystemExit(f"{n}: {r}")
        nxt = r.get("계산 다음 단계") or {}
        out["사례"].append({"이름": n, "입력": kw, "결론": r["결론"], "판정": {x["항목"]: x["판정"] for x in r.get("판정", [])},
                          "인자": nxt.get("인자", {}), "채울 인자": nxt.get("채울 인자", []), "도구": nxt.get("도구")})
    print(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main(sys.argv[1])
