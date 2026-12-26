"""tp_comparable_screen·kr_comparable_candidates — 독립성 자료가 없는 후보(비상장)를 '통과'로 내지 않음. 가상 회사. Claude 작성(2026-11-20).
배경: 비상장은 최대주주 지분율이 후보 행에 없어 S1a·S1b가 0%로 계산돼 전부 통과했음."""
from korean_tax_calc_mcp.engine import calc_tp_screen as T
from korean_tax_calc_mcp.engine.kr_comparables import candidates as C

YEARS = [2022, 2023, 2024]


def _rows(cid, name, om=0.05, **extra):
    return [{"company_id": cid, "company_name": name, "country": "KR", "industry_code": "46539", "currency": "KRW", "year": y,
             "revenue": 1000, "operating_profit": 1000 * om, "total_assets": 800, **extra} for y in YEARS]


def _tp():
    return {"name": "분석대상", "is_resident": True, "years": {y: {"revenue": 100, "operating_profit": 3} for y in YEARS}}


def run(rows, screens=None):
    return T.comparable_screen(rows=rows, tested_party=_tp(), analysis_years=YEARS, tested_year=2024, screens=screens,
                               multi_year_reason={"code": 1, "text": "경기 변동"}, search_log={"db": "가상"})


def _mx(r):
    return {m["company_id"]: m for m in r["탈락_매트릭스"]}


BASE = (_rows("A", "가나", 0.04, max_shareholder_pct=10) + _rows("B", "다라", 0.05, max_shareholder_pct=20)
        + _rows("C", "마바", 0.06, max_shareholder_pct=30))


def test_no_shareholder_data_is_skipped_not_passed():
    r = run(BASE + _rows("U", "사아", 0.07), {"independence_pct": 25})
    m = _mx(r)
    assert m["U"]["S1a"].startswith("건너뜀") and "자료 없음" in m["U"]["S1a"]
    assert m["U"]["S1b"].startswith("건너뜀") and "자료 없음" in m["U"]["S1b"]
    assert m["U"]["최종"] == "선정"                                   # 자료가 없다는 이유로 떨어뜨리지 않음
    assert any("지분 자료 없는 후보 1곳" in w for w in r["경고"])
    assert m["U"]["칸"].startswith("미확인") and m["A"]["칸"].startswith("미확인")       # 못 해 본 검사(특수관계 거래·정성 검토)를 통과로 치지 않음


def test_parent_statement_without_shareholder_data_needs_review():
    note = "지배기업: 지배기업 가상홀딩스 AG"
    r = run(BASE + _rows("P", "자차", 0.07, control_note=note), {"independence_pct": 25})
    m = _mx(r)
    assert m["P"]["S1a"].startswith("검토 필요") and "가상홀딩스" in m["P"]["S1a"]
    assert m["P"]["최종"] == "선정"                                   # 탈락이 아니라 사람 확인
    who = [x for x in r["결과"]["사람_확인"] if x["company_id"] == "P"]
    assert who and "가상홀딩스" in who[0]["사유"]


def test_rows_with_shareholder_data_are_unchanged():
    """지분율이 있는 후보는 종전 그대로 — control_note가 있어도 지분율로 판정."""
    a = run(BASE + _rows("L", "카타", 0.07, max_shareholder_pct=30), {"independence_pct": 25})
    b = run(BASE + _rows("L", "카타", 0.07, max_shareholder_pct=30, control_note="지배기업: 지배기업 가상홀딩스"), {"independence_pct": 25})
    assert _mx(a) == _mx(b) and a["결과"]["범위"] == b["결과"]["범위"]
    assert _mx(a)["A"]["S1a"] == "통과" and _mx(a)["L"]["S1b"].startswith("검토 필요")      # 관행 지분 기준은 확인 신호(2026-12-25)
    assert _mx(a)["L"]["최종"] == "선정"
    x = run(BASE + _rows("L", "카타", 0.07, max_shareholder_pct=30), {"independence_pct": 25, "practice_action": "exclude"})
    assert _mx(x)["L"]["S1b"].startswith("탈락")                                           # 사용자가 탈락으로 정한 때만
    assert not any("지분 자료 없는" in w for w in a["경고"])


def test_database_independence_indicator_counts_as_data():
    """유료 DB 독립성 지표가 있으면 지분율이 없어도 종전처럼 지표로 판정."""
    sc = {"independence_bvd_reject": ["C", "D"]}
    r = run(BASE + _rows("X", "파하", 0.07, bvd_independence="A") + _rows("Y", "거너", 0.08, bvd_independence="D"), sc)
    m = _mx(r)
    assert m["X"]["S1a"] == "통과" and m["X"]["S1b"] == "통과" and m["Y"]["S1b"].startswith("검토 필요")
    assert not any("지분 자료 없는" in w for w in r["경고"])


def test_control_note_from_profile_signals():
    sig = [{"kind": "자금 대여·보증", "sentence": "단기대여금 100"}, {"kind": "지배기업", "sentence": "지배기업 가상홀딩스 AG"},
           {"kind": "기업집단 계열", "sentence": "가상그룹 계열회사"}, {"kind": "유의적 영향력", "sentence": "유의적 영향력 (주)가상"}]
    note = C.control_note(sig)
    assert note.startswith("지배기업: 지배기업 가상홀딩스 AG") and "기업집단 계열: 가상그룹 계열회사" in note
    assert "대여" not in note and "유의적" not in note
    assert C.control_note([{"kind": "자금 대여·보증", "sentence": "x"}]) is None and C.control_note(None) is None and C.control_note([]) is None
    assert "control_note" in C.CANDIDATE_COLS


def test_owner_kind_decides_signal_not_exclusion_1225():
    """지분 50% 이상 — 개인은 표시만, 법인·구분 모름은 검토 필요, 자기주식은 주주가 아니라 미확인. 어느 것도 지분만으로 빠지지 않음."""
    rel = {"cogs": 800, "related_party_revenue": 0, "related_party_purchase": 0}
    rows = (BASE + _rows("I", "개인소유", 0.07, max_shareholder_pct=90, owner_kind="개인", owner_name="가나다", **rel)
            + _rows("K", "법인소유", 0.08, max_shareholder_pct=100, owner_kind="법인", owner_name="가상홀딩스 유한회사", **rel)
            + _rows("M", "모름소유", 0.09, max_shareholder_pct=60, **rel) + _rows("T", "자기주식", 0.03, owner_kind="자기주식", owner_name="자기주식", **rel))
    m = _mx(run(rows))
    assert m["I"]["S1a"].startswith("표시") and "지분만으로 빼지 않음" in m["I"]["S1a"]
    assert m["K"]["S1a"].startswith("검토 필요") and "자동 탈락 아님" in m["K"]["S1a"] and m["M"]["S1a"].startswith("검토 필요")
    assert m["T"]["S1a"].startswith("미확인") and "자기주식은 주주가 아님" in m["T"]["S1a"]
    assert all(m[c]["최종"] == "선정" for c in "IKMT")
    bad = run(_rows("Z", "잘못", owner_kind="회사"))
    assert "error" in bad and any("owner_kind" in p for p in bad["문제"])


def test_owner_cells_pass_unlisted_share_and_skip_treasury_1225():
    from korean_tax_calc_mcp.engine.kr_comparables import statements as ST
    from korean_tax_calc_mcp.engine.kr_comparables.schema import empty_profile, value
    p = empty_profile(company_id="1", company_name="가")
    p["owner_pct"] = value(89.47, sentence="주주 표: 가나다 89.47%")
    assert C.owner_cells(p) == (89.47, "개인", "가나다")                       # 비상장 — 주석에서 읽은 지분을 선별로 넘김
    p["owner_pct"] = value(100.0, sentence="주주 표: 가상홀딩스 유한회사 100%")
    assert C.owner_cells(p)[:2] == (100.0, "법인")
    p["owner_pct"] = value(44.55, sentence="주주 표: 자기주식 44.55%")
    assert C.owner_cells(p)[:2] == (None, "자기주식")                          # 옛 자료의 자기주식 칸 — 지분율로 넘기지 않음
    p["owner_pct"] = value(100.0, sentence="당사의 발행주식은 Gasang Holding AG가 100% 소유하고 있습니다")
    assert C.owner_cells(p)[1] == "법인"
    p["owner_pct"] = value(87.35, sentence="대표이사 가나다가 87.35%, 기타 개인주주가 12.65%의 지분을 소유하고 있습니다")
    assert C.owner_cells(p)[1] == "개인"
    assert ST.owner_kind("주주 표: 가나다외 특수관계자 100%") == "개인" and ST.owner_kind("주주 표: 기타 12%") == "모름" and ST.owner_kind("") == "모름"
    # '대표이사 및 특수관계자가 100%' — 특수관계자 현황에 회사를 지배하거나 지분을 가진 법인이 없으면 개인으로 추론(2026-12-26)
    p["owner_pct"] = value(100.0, sentence="회사의 주식은 대표이사 및 특수관계자가 100%의 지분을 소유하고 있습니다")
    assert C.owner_cells(p)[1] == "모름"                                       # 현황 표가 없으면 추론하지 않음
    roster = "(1) 당기말 현재 특수관계자 현황은 다음과 같습니다.\n특수관계자의 명칭 | 구 분 | 비 고\n(주)가상판넬 | 종속회사 | 지분율 85%\n대표이사 | 대표이사 | 가나다"
    p["related_note"] = value({"text": roster, "truncated": False})
    k = C.owner_cells(p)
    assert k[1] == "개인" and "개인으로 추론" in k[2]
    p["related_note"] = value({"text": roster + "\n가상홀딩스(주) | 최대주주 | 지분율 60%", "truncated": False})
    assert C.owner_cells(p)[1] == "모름"                                       # 주주 법인이 있으면 추론하지 않음
    p["related_note"] = value({"text": roster, "truncated": True})
    assert C.owner_cells(p)[1] == "모름"                                       # 잘린 주석으로는 추론하지 않음
    p["owner_pct"] = value(100.0, sentence="회사의 주식은 특수관계자가 100%의 지분을 소유하고 있습니다")
    p["related_note"] = value({"text": roster, "truncated": False})
    assert C.owner_cells(p)[1] == "모름"                                       # 대표이사가 함께 적히지 않으면 추론하지 않음
    p["owner_pct"] = value(100.0, sentence="회사의 주식은 대표이사 및 특수관계자가 100%의 지분을 소유하고 있습니다")
    p["related_note"] = value({"text": "(1) 당기말 현재 특수관계자 현황은 다음과 같습니다.\n(2) 거래 내역은 없습니다.", "truncated": False})
    assert C.owner_cells(p)[1] == "모름"                                       # 현황 문장만 있고 표 행이 없으면 추론하지 않음
    after = roster + "\n(2) 거래 내역은 다음과 같습니다.\n| (단위: 원)\n특수관계자 | 임대료 수입\n(주)가상판넬 | 60,000,000"
    p["related_note"] = value({"text": after, "truncated": False})
    assert C.owner_cells(p)[1] == "개인"                                       # 현황 표 뒤 거래 표의 법인 행은 현황으로 보지 않음
    p["related_note"] = value({"text": "(1) 당기말 현재 특수관계자 현황은 다음과 같습니다.\n특수관계자는 종속회사와 대표이사입니다.\n(2) 거래 내역\n| (단위: 원)\n특수관계자 | 임대료 수입\n(주)가상판넬(종속회사) | 60,000,000", "truncated": False})
    assert C.owner_cells(p)[1] == "모름"                                       # 현황 제목 뒤가 문장이고 거래 표만 있으면 추론하지 않음
    p["related_note"] = value({"text": roster + "\n[기타 특수관계자]\n(주)가상상사 | 기타특수관계자 | -", "truncated": False})
    assert C.owner_cells(p)[1] == "모름"                                       # 표 안 묶음 소제목 뒤의 법인 행도 봄
    for line in ("가상지주 | 지주회사 | -", "(주)가상 | 모기업 | -", "가상그룹(주) | 그룹사 | -", "(주)가상 | 최종지배기업 | -", "(주)가상 | 기타특수관계자 | 지분율 30%"):
        p["related_note"] = value({"text": roster + "\n" + line, "truncated": False})
        assert C.owner_cells(p)[1] == "모름", line                               # 지주·모기업·그룹 법인이 있으면 추론하지 않음
    tbl = ("<TABLE><TR><TH>주주명</TH><TH>주식수</TH><TH>지분율</TH></TR><TR><TD>자기주식</TD><TD>445</TD><TD>44.55%</TD></TR>"
           "<TR><TD>가나다</TD><TD>300</TD><TD>30.00%</TD></TR><TR><TD>합계</TD><TD>1000</TD><TD>100%</TD></TR></TABLE>")
    pct, ev = ST.owner_share("<DOCUMENT>주석 1. 일반사항 당기말 현재 주주 현황은 다음과 같습니다." + tbl + "</DOCUMENT>")
    assert pct == 30.0 and "가나다" in ev                                       # 자기주식을 최대주주로 읽지 않음


def test_function_cells_from_profile_1225():
    from korean_tax_calc_mcp.engine.kr_comparables.schema import empty_profile, value
    p = empty_profile(company_id="1", company_name="가")
    assert C.function_cells(p)["function_major"] is None and C.function_cells(p)["share_product"] is None      # 자료 없음 — 비워 둠(선별에서 미확인)
    p.update({"mix_product": value(0.9), "mix_merchandise": value(0.1), "mix_service": value(0.0)})
    assert C.function_cells(p)["share_product"] == 0.9 and C.function_cells(p)["function_major"] is None       # 비율이 있으면 선별이 가름
    q = empty_profile(company_id="2", company_name="나")
    q["goods_merch_ratio"] = value(0.8)
    f = C.function_cells(q)
    assert f["function_major"] == "유통" and "상품 비율 80%" in f["function_basis"]
    from korean_tax_calc_mcp.engine.kr_comparables.schema import STATUS_NONE
    assert C.expense_cell({"rnd_ratio": value(0.0, STATUS_NONE)}, "rnd_ratio", None) == 0 and C.expense_cell({"rnd_ratio": value()}, "rnd_ratio", None) is None
    assert {"owner_kind", "share_merchandise", "function_major"} <= set(C.CANDIDATE_COLS)
