import pytest

from korean_tax_calc_mcp import server
from tests._helpers import call


TOOL = "depreciation_adjustment"
BASE = dict(year=2025, method="정액법", useful_life=5,
            acquisition_cost=200_000_000, accumulated_dep_begin=90_200_000,
            booked_depreciation=27_450_000)
MINE = dict(year=2025, method="생산량비례법", asset_class="광업용_유형자산",
            acquisition_cost=500_000_000, accumulated_dep_begin=220_000_000,
            prior_disallowed=20_000_000, booked_depreciation=100_000_000,
            production_units=dict(current_output=30_000, total_estimated=200_000,
                                  prior_cumulative_output=80_000))


def calculate(defaults=BASE, **overrides):
    return call(TOOL, {**defaults, **overrides})


def test_building_and_vehicle_adjustments():
    building = calculate(asset_class="건축물", useful_life=10, acquisition_cost=300_000_000,
                         accumulated_dep_begin=37_500_000, booked_depreciation=37_500_000,
                         prior_disallowed=22_500_000, useful_life_change={"prior_useful_life": 20})
    vehicle = calculate(asset_class="건축물외_유형자산", method_change={"prior_method": "정률법"})
    assert building["계산"]["정액법_적용기준액"] == 300_000_000
    assert vehicle["계산"]["정액법_적용기준액"] == 109_800_000
    assert building["결과"]["상각범위액"] == 30_000_000
    assert vehicle["결과"]["상각범위액"] == 21_960_000
    assert building["결과"]["상각부인액"] + vehicle["결과"]["상각부인액"] == 12_990_000


def test_conversion_to_production_uses_tax_opening_and_no_monthly_proration():
    r = calculate(MINE, method_change={"prior_method": "정률법"}, in_service_date="2025-07-01")
    assert r["결과"]["상각범위액"] == 75_000_000
    assert r["결과"]["상각부인액"] == 25_000_000
    assert r["계산"]["생산량비례_내역"]["분모_기준예정량"] == 120_000
    assert any(j["결론"] == "월할 미적용" for j in r["판단"])


@pytest.mark.parametrize(("action", "amount"), [("2026-02-26", 75_000_000), ("2026.2.27", 93_750_000)])
@pytest.mark.parametrize("mode", ["무신고", "미승인"])
def test_mine_action_date_boundary(action, amount, mode):
    units = {**MINE["production_units"], "prior_cumulative_output": 104_000}
    change = None if mode == "무신고" else {"prior_method": "생산량비례법", "approved": False}
    r = calculate(MINE, method="무신고" if change is None else "정액법",
                  method_change=change, tax_action_date=action, production_units=units)
    assert r["결과"]["상각범위액"] == amount
    if action == "2026-02-26":
        assert r["계산"]["생산량비례_내역"]["기준금액"] == 500_000_000
    else:
        assert r["계산"]["생산량비례_내역"]["기준금액"] == 300_000_000


@pytest.mark.parametrize(("action", "asset", "expected"), [
    (None, "폐기물매립시설", 40_000_000),
    ("2026-02-26", "광업권", 40_000_000),
    ("2026-02-27", "광업권", 75_000_000),
])
def test_production_followup(action, asset, expected):
    r = calculate(MINE, asset_class=asset, tax_action_date=action,
                  method_change={"prior_method": "정액법", "is_change_year": False,
                                 "change_year_tax_base": 200_000_000,
                                 "change_year_remaining_estimated": 150_000})
    assert r["결과"]["상각범위액"] == expected


def test_landfill_change_year_and_final_cap():
    units = {**MINE["production_units"], "current_output": 130_000}
    r = calculate(MINE, asset_class="폐기물매립시설", production_units=units,
                  method_change={"prior_method": "정액법"})
    assert r["결과"]["상각범위액"] == 299_999_000


def test_other_conversions_and_unapproved_life():
    r = calculate(method="정률법", prior_disallowed=20_000_000,
                  method_change={"prior_method": "정액법"},
                  useful_life=10, useful_life_change={"prior_useful_life": 5, "approved": False})
    assert r["결과"]["상각범위액"] == 58_539_800
    assert r["계산"]["상각방법_변경"]["적용조문"].endswith("⑥2호")
    r = calculate(asset_class="광업권", method_change={"prior_method": "생산량비례법"},
                  useful_life=10, useful_life_change={"prior_useful_life": 5})
    assert r["결과"]["상각범위액"] == 10_980_000


@pytest.mark.parametrize("change", [
    {"prior_useful_life": 5, "reason": "부식마모", "base_useful_life": 12},
    {"prior_useful_life": 5, "reason": "KIFRS최초", "base_useful_life": 8},
    {"prior_useful_life": 6, "reason": "기준내용연수변경", "base_useful_life": 6, "book_useful_life": 6},
    {"prior_useful_life": 5, "prior_change_fy_end": "2023.12.31"},
])
def test_life_change_restrictions(change):
    r = calculate(useful_life_change=change)
    assert r["error"] == "입력 확인 필요 — 계산하지 않음"
    assert r["필요 입력"]


@pytest.mark.parametrize("overrides", [
    {"asset_class": "건축물"},
    {"asset_class": "광업권", "method": "정률법"},
    {"production_units": None},
    {"tax_action_date": None},
    {"production_units": {"current_output": 1, "total_estimated": 100, "prior_cumulative_output": 100}},
    {"method_change": {"prior_method": "정률법", "approved": "false"}},
])
def test_production_invalid_inputs(overrides):
    r = calculate({**MINE, "tax_action_date": "2026-02-27"}, **overrides)
    assert r["error"] == "입력 확인 필요 — 계산하지 않음"


@pytest.mark.parametrize(("method", "change"), [
    ("생산량비례법", None),
    ("정액법", {"prior_method": "생산량비례법"}),
    ("생산량비례법", {"prior_method": "정액법", "approved": False}),
])
def test_production_method_requires_eligible_asset_class(method, change):
    units = {**MINE["production_units"], "unit_basis": "광구"}
    r = calculate(method=method, method_change=change, production_units=units,
                  tax_action_date="2025-12-31")
    assert r["필요 입력"] == ["method, prior_method, asset_class"]


@pytest.mark.parametrize(("asset_class", "method"), [
    ("광업용_유형자산", "정액법"),
    ("광업용_유형자산", "정률법"),
    ("폐기물매립시설", "정액법"),
])
def test_reverse_repair_uses_reported_rate_method(asset_class, method):
    args = dict(method=method, asset_class=asset_class, prior_book_value=109_800_000)
    repair = 12_000_000
    forward = calculate(**args, expensed_capex=repair)
    reverse = calculate(**args, observed_disallowed=forward["결과"]["상각부인액"])
    result = reverse["결과"]
    assert result["가능_최소"] <= repair <= result["가능_최대"]


@pytest.mark.parametrize("method", ["생산량비례법", "무신고"])
def test_reverse_repair_rejects_production_method(method):
    r = calculate(method=method, asset_class="광업용_유형자산",
                  prior_book_value=109_800_000, observed_disallowed=0)
    assert r["필요 입력"] == ["observed_disallowed 생략"]


@pytest.mark.usefixtures("workbook_work_dir")
def test_followup_workbook_matches_engine(tmp_path):
    openpyxl = pytest.importorskip("openpyxl")
    followup = {**BASE, "accumulated_dep_begin": 179_000_000,
                "expensed_capex": 7_000_000, "prior_book_value": 21_000_000,
                "method_change": {"prior_method": "정률법", "is_change_year": False,
                                  "change_year_tax_base": 140_000_000}}
    r = calculate(followup)
    assert r["계산"]["정액법_적용기준액"] == 147_000_000
    assert r["결과"]["상각범위액"] == 27_999_000
    exported = server.export_workbook("감가상각", [{"tool": TOOL, "args": followup}],
                                      output_dir=str(tmp_path))
    assert "error" not in exported, exported
    path = exported["결과"]["파일"]
    wb = openpyxl.load_workbook(path)
    ws = wb["계산 1"]
    cells = {row[0].value: row[1] for row in ws.iter_rows(min_col=1, max_col=2)
             if row[1].data_type == "f"}
    assert "변경연도_기준액" in cells["정액법_적용기준액"].value
    checks = [{"cell": f"계산 1!{cells['상각범위액'].coordinate}", "call": r["호출_id"],
               "key": "결과.상각범위액"}]
    form = "별지20(2) 감가상각비(정액법)"
    checks.append({"cell": f"{form}!E24", "call": r["호출_id"], "key": "결과.상각범위액"})
    verified = server.verify_workbook(path, checks=checks)
    assert "error" not in verified, verified
    assert verified["결과"]["요약"]["일치"] == 2


def test_revised_standard_life_book_floor_only_inside_statutory_range():
    change = {"prior_useful_life": 6, "reason": "기준내용연수변경",
              "base_useful_life": 6, "book_useful_life": 8,
              "prior_change_fy_end": "2021.12.31"}
    r = calculate(useful_life_change=change)
    assert r["계산"]["내용연수_변경"]["법정범위"] == [4.5, 7.5]
    assert r["결과"]["상각범위액"] == 40_000_000


@pytest.mark.usefixtures("workbook_work_dir")
@pytest.mark.parametrize(("args", "amount"), [
    ({**MINE, "method_change": {"prior_method": "정률법"}}, 75_000_000),
    ({**MINE, "asset_class": "폐기물매립시설",
      "method_change": {"prior_method": "정액법", "is_change_year": False,
                        "change_year_tax_base": 200_000_000,
                        "change_year_remaining_estimated": 150_000}}, 40_000_000),
    ({**BASE, "method": "정률법", "accumulated_dep_begin": 185_000_000,
      "method_change": {"prior_method": "정액법"}}, 14_999_000),
])
def test_export_production_and_declining_balance_limits(tmp_path, args, amount):
    openpyxl = pytest.importorskip("openpyxl")
    exported = server.export_workbook("감가상각", [{"tool": TOOL, "args": args}],
                                      output_dir=str(tmp_path))
    assert "error" not in exported, exported
    wb = openpyxl.load_workbook(exported["결과"]["파일"], data_only=True)
    assert wb["별지20(1) 감가상각비(정률법)"]["E27"].value == amount
    sheet = wb["계산 1"]
    assert next(row[1].value for row in sheet.iter_rows(max_col=2)
                if row[0].value == "상각범위액") == amount
