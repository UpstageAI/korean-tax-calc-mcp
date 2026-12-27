"""내보낸 서식의 입력을 바꾼 사본과, 같은 입력을 다시 받은 도구의 핵심 결과를 비교한다."""

import copy
import json
from pathlib import Path

import openpyxl
import pytest

from korean_tax_calc_mcp.forms_workbook import _load_form_templates, tool_value
from korean_tax_calc_mcp.workbook_cache import XlError, evaluate_workbook
from tests._helpers import call
from test_form_templates import build
from test_form_kukjo31_47_1114 import CFC, OS
from test_form_old_intl_1115 import A as PARTY, LAYOUT

pytestmark = pytest.mark.usefixtures("workbook_work_dir")
DATA = Path(__file__).parent / "data"
CATALOG = _load_form_templates()
TEMPLATES = {t["key"]: t for forms in CATALOG.values() for t in forms}
SAMPLES = json.loads((DATA / "tool_contract_calls.json").read_text("utf-8"))
SETS = json.loads((DATA / "workbook_all_forms_calls.json").read_text("utf-8"))
M = 1_000_000

# 입력 이름이 없는 원장 칸은 그 칸을 직접 흔들어 합계까지 대조한다.
# 설명·수기 전용 서식에는 비교할 도구 금액이 없다. 생성·캐시는 같은 시험에서 확인한다.
KNOWN_EXCEPTIONS = {
    "국조20": "정상가격 산출방법 설명 서식. 계산 결과 금액 없음",
    "국조신고서_2015": "정상가격 산출방법 설명 서식",
    "국조신고서_2020": "정상가격 산출방법 설명 서식",
    "국조신고서_2021": "정상가격 산출방법 설명 서식",
    "국조32갑": "지주회사 자회사별 금액은 수기. 도구는 해당 여부만 받음",
    "국조16갑": "거래 원장이 서식에 직접 기재됨",
    "별지26을": "가지급금 일자별 증감액은 서식 원장에 기재됨",
    "별지15": "조정 항목은 별도 출처가 없으면 서식 원장 금액",
    "부가22매입": "판정된 불공제 매입세액이 서식 원장에 기재됨",
    "부가21간주공급": "각 자산의 평가가 끝난 과세표준 합계를 신고서로 옮김",
}
for edition in LAYOUT:
    for page in range(1, 6):
        KNOWN_EXCEPTIONS[f"국조명세서_{edition}_{page}"] = "국외특수관계인별 원장이 서식에 직접 기재됨"


def fixture_args(tool, required=None):
    return next(
        c["args"]
        for bundle in SETS
        for c in bundle["calls"]
        if c["tool"] == tool and (not required or required in c["args"])
    )


def alter(args, path, value):
    parts = path.split(".")
    dst = args
    for part in parts[:-1]:
        dst = dst[int(part)] if isinstance(dst, list) else dst[part]
    key = parts[-1]
    dst[int(key) if isinstance(dst, list) else key] = value


# (도구, 원래 인자, 바꿀 인자, 입력 이름 또는 서식 원장 주소, 핵심 결과 칸)
# 칸만 적으면 틀의 check 경로를 사용한다. 별칭·합산·원장 칸은 도구 원래 경로를 적는다.
def cases():
    def case(tool, path, name, amount, checks, args=None):
        return tool, args if args is not None else SAMPLES[tool], [(path, name, amount)], checks

    yield case("income_adjustment_total", "net_income", "당기순이익", 500 * M, {"별지3": ["F11"]})
    yield case("income_adjustment_total", "items.0.금액", "@별지15:B8", 35 * M, {"별지15": ["B31"]})
    yield case(
        "dividend_received_deduction", "investees.0.dividend", "수입배당금액1", 50 * M, {"별지16의2": ["F28"]}
    )
    yield case("donation_limit", "base_income", "소득금액계", 200 * M, {"별지21": ["C14"]})
    yield case(
        "business_car_expense", "upkeep", "유지비", 20 * M, {"별지29": [("J12", "결과.유지비 손금불산입(상여)")]}
    )
    yield case(
        "retirement_allowance_adjustment",
        "estimate.lump_sum",
        "추계액_일시퇴직",
        850 * M,
        {"별지32": ["I20"], "별지33": ["A7"]},
        fixture_args("retirement_allowance_adjustment", "pension"),
    )
    yield case(
        "bad_debt_adjustment",
        "book.closing",
        "장부기말",
        60 * M,
        {"별지34": ["J7"]},
        fixture_args("bad_debt_adjustment"),
    )
    yield case(
        "minimum_tax_adjustment",
        "net_income",
        "당기순이익",
        120 * M,
        {"별지4": ["D30", ("D26", "결과.세율.감면후"), ("G27", "결과.조정.산출세액")]},
    )
    yield case(
        "minimum_tax_adjustment",
        "credits.0.current",
        "별지8_14Z_당기발생액",
        8 * M,
        {"별지8갑": ["G171"]},
        dict(SAMPLES["minimum_tax_adjustment"], net_income=1000 * M),
    )
    yield case(
        "entertainment_adjustment",
        "revenue.매출액",
        "일반수입금액",
        20_000 * M,
        {"별지23갑": ["D19"], "별지23을": [("C7", "계산식_입력:일반수입금액")]},
    )
    yield case(
        "entertainment_limit",
        "general_revenue",
        "일반수입금액",
        20_000 * M,
        {"별지23갑": [("D27", "결과.한도초과(기타사외유출)")], "별지23을": [("C7", "args.general_revenue")]},
        ENTERTAINMENT,
    )
    yield case(
        "entertainment_limit",
        "market",
        "전통시장등금액",
        2 * M,
        {"별지23갑": [("D25", "결과.전통시장한도"), ("D27", "결과.한도초과(기타사외유출)")]},
        ENTERTAINMENT,
    )
    yield case("nonbusiness_interest_disallowance", "loans.0.days", "차입금0_일수", 180, {"별지26갑": ["I8"]})
    yield case(
        "nonbusiness_interest_disallowance",
        "advances.0.금액",
        "@별지26을:E12",
        20 * M,
        {"별지26을": ["I28"]},
        dict(
            year=2025,
            loans=[{"interest": M, "principal": 30 * M, "days": 365}],
            advances=[{"대상": "대표이사", "사유": "업무무관대여", "금액": 10 * M, "지급일": "2025-06-01"}],
        ),
    )
    for method, key, coord in (("정률법", "별지20정률", "E27"), ("정액법", "별지20정액", "E24")):
        yield case(
            "depreciation_adjustment",
            "acquisition_cost",
            "취득가액",
            250 * M,
            {key: [coord]},
            dict(DEP, method=method),
        )
    yield case(
        "depreciation_adjustment",
        "prior_disallowed",
        "전기부인누계",
        20 * M,
        {"별지50을": [("C8", "결과.전기부인액_추인")]},
        DEP,
    )
    yield case(
        "capital_gains_income",
        "transfer_price",
        "양도가액",
        3000 * M,
        {"별지84": ["E11", "E13"], "별지84부표1": ["E30"]},
        HOUSE,
    )
    for year in (2022, 2025, 2027):
        yield case(
            "capital_gains_tax",
            "base",
            "과세표준",
            500 * M + 1,
            {"별지84세액": ["E13"]},
            dict(base=55 * M, acquisition_date="2014-03-10", transfer_date=f"{year}-06-01", asset_type="토지"),
        )
    yield case("gift_tax", "gift_value", "증여재산가액", 750 * M, {"증여10": ["D25", "D27"]})
    for y in (2016, 2017, 2018, 2019, 2020, 2021, 2022, 2023, 2025, 2026):
        k = "부가21_2025a" if y == 2025 else "부가21" if y == 2026 else f"부가21_{y}"
        yield case(
            "vat_return_general",
            "sales_invoice",
            "과세_세금계산서_발급분",
            150 * M,
            {k: ["G7"]},
            dict(year=y, period="1", kind="예정" if y == 2025 else "확정", sales_invoice=100 * M),
        )
    for k, base in (("부가15", {"base": 150 * M}), ("부가15한도없음", {})):
        yield case(
            "vat_deemed_input_credit",
            "purchase",
            "매입가액",
            55 * M,
            {k: ["B25" if base else "H11"]},
            dict(period="2026-1", industry="음식점", purchase=80 * M, **base),
        )
    yield case(
        "vat_bad_debt_credit",
        "bad_debt_incl_vat",
        "대손금액",
        33 * M,
        {"부가19": ["E12"], "부가21대손": [("G7", "-결과.대손세액")]},
    )
    yield case("vat_card_sales_credit", "amount", "발행금액", 50 * M, {"부가21카드": ["G8"]})
    yield case("vat_deemed_rent", "deposit", "보증금", 250 * M, {"부가25": [("M12", "결과.간주임대료")]})
    yield case("invoice_penalty", "supply_amount", "공급가액", 10 * M, {"부가21가산세": [("G26", "결과.가산세")]})
    yield case("bundled_supply_split", "total_price", "총거래가액", 900 * M, {"부가근거64": ["C12"]})
    common = dict(SAMPLES["common_input_tax"], ledger=[{"항목": "공통", "매입세액": 30 * M, "사용처": "공통"}])
    yield case("common_input_tax", "supplies.확정.taxable", "과세공급가액", 120, {"부가22": ["F25"]}, common)
    yield case(
        "common_input_tax", "common_asset_sales.0.sale_price", "공급가액1", 50 * M, {"부가근거63": ["D21"]}, common
    )
    yield case(
        "vat_deemed_supply_items",
        "items.0.시가",
        "간주공급_과세표준",
        80 * M,
        {"부가21간주공급": [("E10", "결과.과세표준")]},
        dict(
            period="2025-2", items=[{"항목": "물품", "거래": "개인적공급", "매입세액공제": True, "시가": 20 * M}]
        ),
    )
    yield case(
        "vat_exempt_use_deemed_supply",
        "assets.0.취득가액",
        "간주공급_과세표준",
        80 * M,
        {"부가21간주공급": [("E10", "결과.과세표준")]},
        dict(
            use_date="2025-10-01",
            mode="전부",
            assets=[{"구분": "건물", "취득일": "2025-07-10", "취득가액": 20 * M}],
        ),
    )
    yield case(
        "vat_input_tax_deduction",
        "items.0.공급가액",
        "@부가22매입:F14",
        20 * M,
        {"부가22매입": ["F20"]},
        dict(
            period="2025-1",
            filing="확정",
            items=[{"항목": "차량", "증빙": "세금계산서", "공급가액": 10 * M, "성격": "비영업용승용차"}],
        ),
    )
    for kind, suffix in (("이자", "1"), ("사용료", "5")):
        for who in ("개인", "법인"):
            key = "원천23의" + suffix + ("법인" if who == "법인" else "")
            coord = next(s["cell"] for s in TEMPLATES[key]["slots"] if s.get("check") == "결과.원천징수세액")
            yield case(
                "nonresident_withholding",
                "amount",
                "지급액",
                80 * M,
                {key: [coord]},
                dict(SAMPLES["nonresident_withholding"], income_kind=kind, recipient_type=who),
            )
    yield case(
        "withholding_tax",
        "amount",
        "지급액",
        8 * M,
        {"원천23의1국내": ["P17"]},
        dict(kind="이자", amount=5 * M, year=2025),
    )
    yield case(
        "withholding_return",
        "lines.0.소득세",
        "A01_소득세",
        2 * M,
        {"원천21": ["G15"]},
        dict(year=2025, month=5, lines=[{"코드": "A01", "총지급액": 10 * M, "인원": 1, "소득세": M}]),
    )
    yield case("earned_income_gross_pay", "items.0.amount", "항목1", 150 * M, {"종소근로": ["G8"]})
    yield case(
        "financial_income_aggregate",
        "items.0.amount",
        "배당대상소득",
        60 * M,
        {"종소배당": ["G18"]},
        dict(year=2025, items=[{"kind": "비상장법인현금배당", "amount": 35 * M}]),
    )
    for year, keys in (
        (2019, ("법인81", "법인82")),
        (2020, ("국조47_2021", "국조48_2021")),
        (2025, ("국조47", "국조48")),
    ):
        a = dict(OS, year=year, loan_investment=0)
        yield case(
            "overseas_subsidiary_statement",
            "equity_investment",
            "출자금액",
            4200 * M,
            {keys[0]: [("B17", "결과.투자금액")]},
            a,
        )
        yield (
            "overseas_subsidiary_statement",
            a,
            [("financials.01", "재무_01", 24000), ("financials.14", "재무_14", 18000)],
            {keys[1]: ["C10"]},
        )
    yield case(
        "cfc_deemed_dividend",
        "taxes_paid.0",
        "납부세액_1",
        90 * M,
        {"국조31갑": ["F17"], "국조31을": ["F14"]},
        CFC,
    )
    yield case(
        "cfc_deemed_dividend", "distributable.mandatory_reserves", "의무적립금", 60 * M, {"국조30갑": ["F28"]}, CFC
    )
    yield case(
        "cfc_deemed_dividend",
        "taxes_paid.0",
        "납부세액_1",
        90 * M,
        {"국조31갑": ["F17"], "국조32갑": []},
        dict(CFC, holding_company_exemption=True),
    )
    yield case("cfc_deemed_dividend", "ownership_chains.0.0", "직접보유비율", 0.5, {"국조31병": ["C22"]}, CFC)
    yield case(
        "cfc_deemed_dividend",
        "passive_income",
        "수동소득",
        350 * M,
        {"국조32을": ["D35"]},
        dict(CFC, fixed_facility_active_business=True, passive_income=300 * M, total_revenue=2000 * M),
    )
    parties = [dict(PARTY, name=f"법인{i}") for i in range(1, 6)]
    yield case(
        "international_transaction_statement",
        "parties.0.sales.inventory",
        "@국조16갑:I7",
        8000 * M,
        {"국조16갑": ["I12"], "국조20": []},
        dict(year=2025, parties=[dict(PARTY, sales={"inventory": 6000 * M})]),
    )
    for edition, (kw, *_) in LAYOUT.items():
        tpl = {f"국조명세서_{edition}_{i}": ["F14" if edition == 2016 else "F17"] for i in range(1, 6)}
        tp = {2016: 2015, 2017: 2015, 2018: 2020, 2021: 2021}[edition]
        changes = [
            (
                f"parties.{i - 1}.sales.inventory",
                f"@국조명세서_{edition}_{i}:F{15 if edition == 2016 else 18}",
                8000 * M,
            )
            for i in range(1, 6)
        ]
        yield (
            "international_transaction_statement",
            dict(kw, parties=parties),
            changes,
            {**tpl, f"국조신고서_{tp}": []},
        )


DEP = dict(
    year=2025,
    method="정률법",
    acquisition_cost=200 * M,
    booked_depreciation=50 * M,
    useful_life=5,
    asset_class="건축물외_유형자산",
    accumulated_dep_begin=60 * M,
    accumulated_dep_end=110 * M,
    expensed_capex=12 * M,
    prior_book_value=140 * M,
    prior_disallowed=10 * M,
)
ENTERTAINMENT = dict(
    year=2025,
    sme=True,
    general_revenue=15000 * M,
    related_revenue=3000 * M,
    expensed=100 * M,
    culture=10 * M,
    market=5 * M,
    fy_start="2025-01-01",
    fy_end="2025-12-31",
)
HOUSE = dict(
    asset_type="주택",
    acquisition_date="2014-03-10",
    transfer_date="2025-06-20",
    transfer_price=2400 * M,
    acquisition_price=800 * M,
    acquisition_tax=9 * M,
    acquisition_brokerage=3 * M,
    capital_expenditure=30 * M,
    transfer_expenses=15 * M,
    one_house=True,
    exempt_met=True,
    residence_periods=[{"from": "2014-03-10", "to": "2017-08-31"}, {"from": "2022-02-01"}],
    apply_basic_deduction=True,
)
CASES = list(cases())


def test_every_registered_form_has_a_case():
    assert {tool for tool, *_ in CASES} == CATALOG.keys() - {"*"}
    assert {key for *_, checks in CASES for key in checks} == TEMPLATES.keys()


def expected(result, path, args):
    if path.startswith("-"):
        return -expected(result, path[1:], args)
    if path.startswith("args."):
        return tool_value(args, path[5:])
    if path.startswith("계산식_입력:"):
        return next(x["값"] for x in result["계산식_입력"] if x["이름"] == path.split(":")[1])
    return tool_value(result, path)


def set_name(book, name, value):
    sheet, address = next(book.defined_names["호출1_" + name].destinations)
    assert sheet == "입력·가정"
    book[sheet][address] = value


@pytest.mark.parametrize("tool,args,changes,checks", CASES, ids=["+".join(c[-1]) for c in CASES])
def test_form_follows_edit(tmp_path, tool, args, changes, checks):
    path = build(tmp_path, [{"tool": tool, "args": args}])
    assert_saved_caches(path)
    original = openpyxl.load_workbook(path, data_only=True)
    book = openpyxl.load_workbook(path)
    changed = copy.deepcopy(args)
    for arg, _, value in changes:
        alter(changed, arg, value)
    baseline = call(tool, args)
    result = call(tool, changed)
    assert "결과" in result, result
    for arg, name, value in changes:
        if tool == "entertainment_adjustment":
            value -= changed["revenue"]["특수관계매출"]
        if tool == "vat_input_tax_deduction":
            value //= 10
        if name.startswith("@"):
            key, cell = name[1:].split(":")
            assert key in KNOWN_EXCEPTIONS
            book[TEMPLATES[key]["sheet"]][cell] = value
        else:
            set_name(book, name, value)
    book.save(tmp_path / "변경.xlsx")
    values, missing = evaluate_workbook(openpyxl.load_workbook(tmp_path / "변경.xlsx"))
    for key, targets in checks.items():
        tpl = TEMPLATES[key]
        sheet = tpl["sheet"]
        assert sheet in book.sheetnames
        assert not [e for e in missing if e[0] == sheet]
        assert not any(isinstance(v, XlError) for v in values[sheet].values())
        assert targets or key in KNOWN_EXCEPTIONS
        for target in targets:
            if isinstance(target, tuple):
                addr, ref = target
            else:
                addr = target
                ref = next(s["check"] for s in tpl["slots"] if s["cell"] == addr)
            want = expected(result, ref, changed)
            assert isinstance(want, (float, int)), ref
            assert original[sheet][addr].value == pytest.approx(expected(baseline, ref, args), rel=0, abs=0.000001)
            assert original[sheet][addr].value != want, (key, addr, "구간·금액 변화 없음")
            assert values[sheet][addr] == pytest.approx(want, rel=0, abs=0.000001), (key, ref)


def assert_saved_caches(path):
    from xml.etree import ElementTree
    from zipfile import ZipFile

    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    with ZipFile(path) as archive:
        for part in archive.namelist():
            if not part.startswith("xl/worksheets/sheet") or not part.endswith(".xml"):
                continue
            for c in ElementTree.fromstring(archive.read(part)).iter(ns + "c"):
                if c.find(ns + "f") is not None:
                    value = c.find(ns + "v")
                    assert value is not None and (value.text is not None or c.get("t") == "str"), (part, c.attrib)
                    assert c.get("t") != "e", (part, c.attrib, value.text)


def edit_and_read(tmp_path, book, changes):
    for index, name, value in changes:
        sheet, address = next(book.defined_names[f"호출{index}_{name}"].destinations)
        assert sheet == "입력·가정"
        book[sheet][address] = value
    path = tmp_path / "변경.xlsx"
    book.save(path)
    result, skipped = evaluate_workbook(openpyxl.load_workbook(path))
    assert not skipped
    assert not [
        (sheet, addr) for sheet, cells in result.items() for addr, v in cells.items() if isinstance(v, XlError)
    ]
    return result


def test_combined_corporate_return(tmp_path):
    interest = dict(
        movements=[
            {"date": "2024-01-01", "amount": 300 * M},
            {"date": "2024-07-01", "amount": 200 * M},
            {"date": "2024-10-01", "amount": -100 * M},
        ],
        year_end="2024-12-31",
        fiscal_start="2024-01-01",
        rate_mode="당좌선택",
        charged_rate=0,
    )
    principal_days = 137_400 * M
    nonbiz = dict(
        loans=[
            {"interest": 25 * M, "principal": 500 * M, "days": 366},
            {"interest": 3 * M, "kind": "채권자불분명", "withholding": 1_485_000},
        ],
        nonbusiness_jeoksu=principal_days,
        year=2024,
    )
    calls = [
        {"tool": t, "args": a}
        for t, a in (
            ("deemed_interest", interest),
            ("nonbusiness_interest_disallowance", nonbiz),
            ("entertainment_limit", ENTERTAINMENT),
            ("depreciation_adjustment", DEP),
        )
    ]
    p = build(tmp_path, calls, period="2024~2026")
    assert_saved_caches(p)
    book = openpyxl.load_workbook(p)
    original = openpyxl.load_workbook(p, data_only=True)
    ent, dep, ledger = (TEMPLATES[key]["sheet"] for key in ("별지23갑", "별지20정률", "별지26을"))
    assert original[ent]["D27"].value == 8_400_000
    assert original[ent]["D25"].value == 5 * M
    assert original[ent]["B2"].value.split() == ["2024", "~", "2026"]
    assert (
        original[ledger]["I12"].value
        == principal_days
        == call("deemed_interest", interest)["결과"]["가지급금적수"]
    )
    assert original[ledger]["I28"].value == principal_days
    assert original[ledger]["I8"].value == 0
    result = edit_and_read(tmp_path, book, [(3, "일반수입금액", 20_000 * M), (4, "취득가액", 250 * M)])
    updated = call("depreciation_adjustment", dict(DEP, acquisition_cost=250 * M))["결과"]
    assert (
        result[ent]["D26"]
        == call("entertainment_limit", dict(ENTERTAINMENT, general_revenue=20_000 * M))["결과"]["한도"]
        == 101_600_000
    )
    assert result[ent]["D27"] == 0
    assert result[dep]["E17"] == result["계산 4"]["B16"] == 212 * M
    assert (
        result[dep]["E19"] == result[dep]["E27"] == result["계산 4"]["B17"] == updated["상각범위액"] == 95_612_000
    )
    assert result[dep]["E29"] == updated["회사계상액"] - updated["상각범위액"] == -33_612_000


def test_transfer_across_income_bracket(tmp_path):
    other = dict(
        acquisition_date="2019-05-02",
        transfer_date="2026-06-15",
        base=300 * M,
        asset_type="주택",
        houses_count=3,
        adjusted_area=True,
    )
    p = build(
        tmp_path, [{"tool": "capital_gains_income", "args": HOUSE}, {"tool": "capital_gains_tax", "args": other}]
    )
    assert_saved_caches(p)
    book = openpyxl.load_workbook(p)
    assert "고정" in book[TEMPLATES["별지84세액"]["sheet"]]["F12"].value
    assert any("고정" in str(c.value) for row in book["요약"] for c in row)
    result = edit_and_read(tmp_path, book, [(1, "양도가액", 3000 * M)])
    sheet = result[TEMPLATES["별지84"]["sheet"]]
    assert result[TEMPLATES["별지84부표1"]["sheet"]]["E30"] == 462_888_000
    assert (sheet["E11"], sheet["E12"], sheet["P14"]) == (460_388_000, 0.40, 25_940_000)
    assert (
        sheet["E13"]
        == call("capital_gains_income", dict(HOUSE, transfer_price=3000 * M))["결과"]["산출세액"]
        == 158_215_200
    )


ASSET_CALLS = [
    (
        "inheritance_tax",
        dict(
            year=2023,
            death_date="2023-04-10",
            estate_value=50_000 * M,
            debts=2000 * M,
            funeral_cost=15 * M,
            spouse={"actual": 0, "legal_share": "3/7"},
            children=2,
            net_financial_assets=1000 * M,
            business_farm_deduction=25_000 * M,
            filed=True,
        ),
        "estate_value",
        "estate_value",
        29_000 * M,
        "",
        10_435 * M,
    ),
    (
        "foreign_gift_tax",
        dict(
            gift_date="2025-05-01",
            gift_value=2000 * M,
            relation="직계존속",
            foreign_tax_paid=150 * M,
            foreign_tax_base=2000 * M,
        ),
        "gift_value",
        "gift_value",
        300 * M,
        "증여재산공제_적용.",
        620 * M,
    ),
    (
        "emigration_exit_tax",
        dict(
            departure_date="2025-03-01",
            residence_years_in_10=10,
            major_shareholder=True,
            holdings=[{"market_value": 5000 * M, "acquisition_cost": 1000 * M}],
        ),
        "holdings.0.market_value",
        "주식1_시가",
        1200 * M,
        "",
        984_375_000,
    ),
]


@pytest.mark.parametrize("tool,args,path,name,amount,prefix,old_tax", ASSET_CALLS)
def test_asset_tax_follows_edit(tmp_path, tool, args, path, name, amount, prefix, old_tax):
    p = build(tmp_path, [{"tool": tool, "args": args}])
    assert_saved_caches(p)
    book = openpyxl.load_workbook(p)
    calc = book["계산 1"]
    cells = {a.value: b.coordinate for a, b in calc.iter_rows(max_col=2)}
    original = openpyxl.load_workbook(p, data_only=True)["계산 1"]
    assert original[cells[prefix + "산출세액"]].value == old_tax
    changed = copy.deepcopy(args)
    alter(changed, path, amount)
    expected = call(tool, changed)
    values = edit_and_read(tmp_path, book, [(1, name, amount)])["계산 1"]
    for branch in ["증여재산공제_적용.", "증여재산공제_미적용."] if prefix else [""]:
        for key in ["과세표준", "산출세액"]:
            addr = cells[branch + key]
            assert calc[addr].data_type == "f"
            assert values[addr] == tool_value(expected, "결과." + branch + key)
            assert original[addr].value != values[addr]


@pytest.mark.parametrize("year,foreign", [(2018, False), (2019, False), (2027, True)])
def test_exit_tax_groups_and_losses(tmp_path, year, foreign):
    args = dict(
        departure_date=f"{year}-09-01",
        residence_years_in_10=9,
        major_shareholder=True,
        holdings=[
            {"market_value": 900 * M, "acquisition_cost": 100 * M},
            {"market_value": 450 * M, "acquisition_cost": 700 * M, "sme": True, "foreign": foreign},
            {"market_value": 100 * M, "acquisition_cost": 50 * M, "foreign": foreign},
        ],
    )
    p = build(tmp_path, [{"tool": "emigration_exit_tax", "args": args}])
    book = openpyxl.load_workbook(p)
    cells = {a.value: b.coordinate for a, b in book["계산 1"].iter_rows(max_col=2)}
    want = copy.deepcopy(args)
    for value in (150 * M, 950 * M):
        want["holdings"][1]["market_value"] = value
        changed = edit_and_read(tmp_path, book, [(1, "주식2_시가", value)])
        result = call("emigration_exit_tax", want)["결과"]
        for key in ("양도가액 합계", "과세표준", "산출세액"):
            assert changed["계산 1"][cells[key]] == result[key]


@pytest.mark.parametrize("method,cost", [("정률법", 250 * M), ("정액법", 42 * M)])
def test_steps_use_the_same_depreciation_inputs(tmp_path, method, cost):
    args = dict(DEP, method=method)
    path = build(tmp_path, [{"tool": "depreciation_adjustment", "args": args}], layout="steps")
    assert_saved_caches(path)
    book = openpyxl.load_workbook(path)
    result = edit_and_read(tmp_path, book, [(1, "취득가액", cost)])
    rows = [b.coordinate for a, b in book["계산 1"].iter_rows(max_col=2) if a.value == "상각범위액"]
    expected = call("depreciation_adjustment", dict(args, acquisition_cost=cost))["결과"]["상각범위액"]
    assert all(result["계산 1"][cell] == expected for cell in rows)


def test_holding_period_labels():
    data = call("capital_gains_income", HOUSE)
    for key, text in data["키_설명"].items():
        assert key[:-3] in text
        if key.endswith("_미만"):
            assert f"연수({data['계산'][key[:-3] + '_이상']})" in text


@pytest.mark.parametrize("base", [300_000_000, 300_000_001, 500_000_000, 500_000_001])
def test_rate_and_deduction_at_bracket_edges(tmp_path, base):
    args = dict(base=150 * M, acquisition_date="2013-01-02", transfer_date="2025-07-12", asset_type="토지")
    p = build(tmp_path, [{"tool": "capital_gains_tax", "args": args}])
    book = openpyxl.load_workbook(p)
    values = edit_and_read(tmp_path, book, [(1, "과세표준", base)])[TEMPLATES["별지84세액"]["sheet"]]
    expected = call("capital_gains_tax", dict(args, base=base))
    assert values["O14"] == expected["계산"]["세율"]
    assert values["P14"] == expected["계산"]["누진공제"]
    assert values["E13"] == expected["결과"]["산출세액"]


def test_depreciation_production_method_change(tmp_path):
    from test_gaps_medium_g09 import MINE

    args = dict(MINE, method_change={"prior_method": "정률법"})
    p = build(tmp_path, [{"tool": "depreciation_adjustment", "args": args}])
    book = openpyxl.load_workbook(p)
    changed = edit_and_read(tmp_path, book, [(1, "당기생산량", 33_001), (1, "취득가액", 510 * M)])
    args = dict(
        args, acquisition_cost=510 * M, production_units=dict(args["production_units"], current_output=33_001)
    )
    amount = call("depreciation_adjustment", args)["결과"]["상각범위액"]
    assert changed[TEMPLATES["별지20정률"]["sheet"]]["E27"] == amount


def _calc_sheet_step(book, values, prefix, step):
    """'계산 N' 시트의 단계 행(A열 이름) B열 값을 찾는다."""
    for ws in book.worksheets:
        if not ws.title.startswith("계산 "):
            continue
        for row in range(1, ws.max_row + 1):
            if ws.cell(row, 1).value == step and str(ws.cell(row, 2).value or "").startswith("="):
                text = str(ws.cell(row, 2).value)
                if prefix in text or step == "상각범위액":
                    return values[ws.title][f"B{row}"]
    raise AssertionError(step)


def test_calc_sheet_inputs_follow_input_sheet(tmp_path):
    """서식 모드의 '계산 N' 입력 칸은 '입력·가정'의 같은 이름을 가리킨다 — 한 곳을 고치면 계산 시트 단계도 따라간다."""
    args = {**SAMPLES["capital_gains_tax"], "base": 300 * M}
    path = build(tmp_path, [{"tool": "capital_gains_tax", "args": args}])
    book = openpyxl.load_workbook(path)
    calc = next(ws for ws in book.worksheets if ws.title.startswith("계산 "))
    linked = [calc.cell(r, 2).value for r in range(2, calc.max_row + 1)
              if calc.cell(r, 1).value == "과세표준"]
    assert linked and linked[0] == "=호출1_과세표준"
    changed = {**args, "base": 900 * M}
    want = call("capital_gains_tax", changed)["결과"]["산출세액"]
    values = edit_and_read(tmp_path, book, [(1, "과세표준", 900 * M)])
    assert _calc_sheet_step(book, values, "호출1_", "산출세액") == want


def test_compact_blend_keeps_tool_values_only(tmp_path):
    """통합 문서 compact는 '계산 상세'에 도구 값만 싣는다 — 입력 연결 수식 때문에 '입력·가정'을 통째로 붙이지 않는다."""
    calls = [{"label": "a", "tool": "capital_gains_tax", "args": {**SAMPLES["capital_gains_tax"], "base": 300 * M}},
             {"label": "b", "tool": "emigration_exit_tax", "args": SAMPLES["emigration_exit_tax"]}]
    path = build(tmp_path, calls, scenarios=[{"sheet": "s", "columns": ["a"]}, {"sheet": "s", "columns": ["b"]}],
                 detail="compact")
    book = openpyxl.load_workbook(path)
    assert "입력·가정" not in book.sheetnames
    detail = book[book.sheetnames[-1]]
    assert not any(detail.cell(r, 1).value == "call" and detail.cell(r, 2).value == "경로"
                   for r in range(1, detail.max_row + 1))


@pytest.mark.parametrize("layout", ["steps", "forms"])
@pytest.mark.parametrize("tool,args,key,name,value,fields", [
    ("entertainment_limit", ENTERTAINMENT, "general_revenue", "일반수입금액", 20000 * M,
     {"수입금액한도": "수입금액한도", "한도초과": "한도초과(기타사외유출)"}),
    ("donation_limit", SAMPLES["donation_limit"], "base_income", "소득금액계", 80 * M,
     {"한도초과": "한도초과(기타사외유출)"}),
    ("business_car_expense", SAMPLES["business_car_expense"], "upkeep", "유지비", 41 * M,
     {"유지비_업무외사용": "유지비 손금불산입(상여)"}),
    ("business_car_expense", dict(year=2027, acquired_on="2027-01-02", vehicle_type="전기", upkeep=18 * M,
                                  depreciation=20 * M, booked_depreciation=20 * M, log_kept=False),
     "upkeep", "유지비", 25 * M, {"유지비_업무외사용": "유지비 손금불산입(상여)", "감가상각_한도초과": "감가상각 한도초과(유보)"}),
    ("capital_gains_income", dict(HOUSE, transfer_price=1000 * M), "transfer_price", "양도가액", 1300 * M,
     {"양도소득금액": "양도소득금액", "과세표준": "양도소득_과세표준", "산출세액": "산출세액"}),
])
def test_step_amounts_after_edit(tmp_path, layout, tool, args, key, name, value, fields):
    book = openpyxl.load_workbook(build(tmp_path, [{"tool": tool, "args": args}], layout=layout))
    values = edit_and_read(tmp_path, book, [(1, name, value)])["계산 1"]
    want = call(tool, dict(args, **{key: value}))["결과"]
    for label, key in fields.items():
        rows = [b for a, b in book["계산 1"].iter_rows(max_col=2) if a.value == label]
        assert rows
        assert all(b.data_type == "f" and values[b.coordinate] == want[key] for b in rows)


@pytest.mark.parametrize("year,filed,foreign", [(2016, True, False), (2018, True, True),
                                               (2026, True, False), (2026, False, True)])
def test_inheritance_payable_after_edit(tmp_path, year, filed, foreign):
    args = dict(year=year, estate_value=3000 * M, spouse={"actual": 1000 * M, "legal_share": "3/5"},
                children=2, filed=filed)
    if foreign:
        args.update(gift_tax_credit=20 * M, generation_skip_surcharge=12 * M, other_credits=1 * M,
                    foreign_tax_imposed=100 * M, foreign_tax_base=200 * M)
    tool = "inheritance_tax"
    book = openpyxl.load_workbook(build(tmp_path, [{"tool": tool, "args": args}]))
    cells = {a.value: b.coordinate for a, b in book["계산 1"].iter_rows(max_col=2)}
    for estate in (3100 * M + 523, 400 * M):
        values = edit_and_read(tmp_path, book, [(1, "estate_value", estate)])["계산 1"]
        want = call(tool, dict(args, estate_value=estate))["결과"]
        for key in ("산출세액", "증여세액공제", "외국납부세액공제", "신고세액공제", "납부할세액"):
            assert values[cells[key]] == want[key]


@pytest.mark.parametrize("filed,prior_base", [(True, None), (False, 295 * M)])
def test_foreign_gift_payable_after_edit(tmp_path, filed, prior_base):
    args = dict(gift_date="2025-05-01", gift_value=2000 * M, relation="직계존속", recipient_minor=True,
                generation_skip=True, prior_gifts_same_donor=300 * M, prior_deduction_same_donor=20 * M,
                prior_gift_tax_paid=80 * M, foreign_tax_paid=65 * M, foreign_tax_base=400 * M, filed=filed,
                prior_tax_base_same_donor=prior_base)
    tool = "foreign_gift_tax"
    book = openpyxl.load_workbook(build(tmp_path, [{"tool": tool, "args": args}]))
    cells = {a.value: b.coordinate for a, b in book["계산 1"].iter_rows(max_col=2)}
    for gift in (100 * M + 13, 1200 * M, 2001 * M):
        values = edit_and_read(tmp_path, book, [(1, "gift_value", gift)])["계산 1"]
        want = call(tool, dict(args, gift_value=gift))["결과"]
        for branch in ("증여재산공제_적용", "증여재산공제_미적용"):
            for key in ("할증세액", "기납부세액공제", "외국납부세액공제_한도", "외국납부세액공제", "신고세액공제", "납부할세액"):
                assert values[cells[f"{branch}.{key}"]] == want[branch][key]


@pytest.mark.parametrize("kind", ["credits", "income", "filing_order"])
def test_minimum_tax_exclusions_after_edit(tmp_path, kind):
    from test_form_4_8 import CASE_A, CASE_B, S4, S8

    args = dict(CASE_A if kind == "income" else CASE_B)
    if kind == "filing_order":
        args.update(exclusion_order=["112"], months=7)
    tool = "minimum_tax_adjustment"
    book = openpyxl.load_workbook(build(tmp_path, [{"tool": tool, "args": args}]))
    for income in (100 * M, 200 * M + 191, 520 * M, 1000 * M):
        values = edit_and_read(tmp_path, book, [(1, "당기순이익", income)])
        want = call(tool, dict(args, net_income=income))["결과"]
        for addr, key in (("F11", "특별상각"), ("F28", "감면세액"), ("F29", "세액공제")):
            assert values[S4][addr] == (want["조정감"][key] if want["최저한세_미달"] else "")
        assert values[S4]["G30"] == (want["차감세액"] if want["최저한세_미달"] else "")
        assert values[S8]["G160"] == want["별지8"]["13W"]["공제세액"]
        assert values[S8]["G171"] == want["공제감면세액_총계"]


@pytest.mark.parametrize("initial,price", [(2400, 1000 * M), (1000, 2400 * M), (1000, 1300 * M),
                                           (2400, 1200 * M), (1000, 1_300_006_889)])
def test_one_house_threshold_after_edit(tmp_path, initial, price):
    args = dict(HOUSE, transfer_price=initial * M)
    tool = "capital_gains_income"
    book = openpyxl.load_workbook(build(tmp_path, [{"tool": tool, "args": args}]))
    values = edit_and_read(tmp_path, book, [(1, "양도가액", price)])
    want = call(tool, dict(args, transfer_price=price))
    calc, result = want["계산"], want["결과"]
    form = values[TEMPLATES["별지84부표1"]["sheet"]]
    for col in "DE":
        assert form[col + "26"] == calc["비과세_양도차익"]
        assert form[col + "27"] == result["과세대상_양도차익"]
    assert form["F28"] == result["장기보유특별공제액"]
    assert form["E8"] == f"( {calc['자산종류_코드']} )"
    assert form["E28"] == f"( {calc['장기보유특별공제_코드']} )"
    assert form["E29"] == f"{calc.get('장기공제_거주기간_이상', '')}년 이상"
    main = values[TEMPLATES["별지84"]["sheet"]]
    for col in "CDE":
        for row, name in [(7, "양도소득금액"), (10, "양도소득_기본공제"), (11, "양도소득_과세표준"), (13, "산출세액")]:
            assert main[f"{col}{row}"] == result[name]


@pytest.mark.parametrize("layout", ["forms", "steps"])
def test_converted_acquisition_reselects_expenses(tmp_path, layout):
    tool = "capital_gains_income"
    args = dict(HOUSE, acquisition_price=0, acquisition_standard_price=400 * M, transfer_standard_price=800 * M,
                transfer_price=1000 * M, capital_expenditure=840 * M)
    book = openpyxl.load_workbook(build(tmp_path, [{"tool": tool, "args": args}], layout=layout))
    cells = {a.value: b.coordinate for a, b in book["계산 1"].iter_rows(max_col=2)}
    for price in (1300 * M, 2400 * M):
        values = edit_and_read(tmp_path, book, [(1, "양도가액", price)])["계산 1"]
        result = call(tool, dict(args, transfer_price=price))["결과"]
        for k in ("과세대상_양도차익", "장기보유특별공제액", "양도소득금액", "산출세액"):
            assert values[cells[k]] == result[k]


def test_inheritance_filing_flag_changes_personal_and_filing_deductions(tmp_path):
    tool = "inheritance_tax"
    args = dict(year=2026, estate_value=1000 * M, children=8, filed="false")
    book = openpyxl.load_workbook(build(tmp_path, [{"tool": tool, "args": args}]))
    cells = {a.value: b.coordinate for a, b in book["계산 1"].iter_rows(max_col=2)}
    values = edit_and_read(tmp_path, book, [(1, "filed", True)])["계산 1"]
    assert "다시 내보내야 맞음" in book["계산 1"][cells["신고세액공제율"]].offset(column=1).value
    result = call(tool, dict(args, filed=True))["결과"]
    for k in ("과세표준", "신고세액공제", "납부할세액"):
        assert values[cells[k]] == result[k]


@pytest.mark.parametrize("base", ["Abc", "Long" * 64])
def test_defined_name_collisions_ignore_case(tmp_path, base):
    from korean_tax_calc_mcp.workbook_export.formulas import _sanitize_dname, define_row_name

    book = openpyxl.Workbook()
    for row, candidate in enumerate((base, base.lower(), base.upper()), 1):
        name = _sanitize_dname(candidate, wb=book)
        assert len(name) <= 255
        if row > 1:
            assert name.endswith(f"_{row}")
        define_row_name(book, name, book.active.title, row)
    path = tmp_path / "이름.xlsx"
    book.save(path)
    names = openpyxl.load_workbook(path).defined_names
    assert len({name.lower() for name in names}) == len(names) == 3
