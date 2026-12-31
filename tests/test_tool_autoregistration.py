"""Regression coverage for discovery and the pre-discovery tool names."""

import asyncio
import json
import sys

import pytest
from mcp.server.mcpserver import MCPServer

from korean_tax_calc_mcp import server, tools
from scripts.generate_tool_catalog import TOOL_DOCS, ROOT, SAMPLES, generate, write_generated_files


LEGACY_NAMES = frozenset("""
arm_length_range
assessment_limitation
asset_grant_reserve
bad_debt_adjustment
bad_debt_allowance
branch_profits_tax
building_standard_price
bundled_supply_split
business_car_expense
calc_acquisition_house
capital_gains_income
capital_gains_tax
capital_gains_unfair_transaction
cfc_actual_dividend
cfc_deemed_dividend
cfc_share_disposal
child_tax_credit
common_input_tax
corporate_deemed_rent_income
corporate_filing_obligations
corporate_tax
credit_card_deduction
daily_worker_withholding
deemed_bonus_resettlement
deemed_dividend_bonus_shares
deemed_dividend_capital_reduction
deemed_interest
depreciation_adjustment
disaster_loss_credit
dividend_received_deduction
dividend_tax_credit
dominant_shareholder
donation_limit
earned_income_gross_pay
emigration_exit_tax
emigration_exit_tax_after_sale
employment_increase_credit
entertainment_adjustment
entertainment_limit
estimated_business_income
excess_withdrawal_interest
executive_retirement_limit
expat_cost_recharge
export_workbook
extract_relations
financial_income_aggregate
find_tool
foreign_exchange_reporting
foreign_expert_income_reduction
foreign_subsidiary_dividend
foreign_subsidiary_liquidation
foreign_tax_credit
foreign_gift_tax
foreign_worker_flat_tax
gift_tax
housing_deemed_rent_income
housing_rental_income
income_adjustment_total
income_loss_offset
income_tax
individual_donation_expense
individual_foreign_tax_credit
inheritance_gift_valuation
inheritance_tax
input_tax_recalculation
integrated_employment_credit
integrated_investment_credit
international_transaction_statement
inventory_valuation_adjustment
invoice_penalty
invoice_penalty_bundle
kinship_check
kr_comparable_candidates
kr_comparable_profile_compare
ksic_lookup
late_payment_penalty
liquidation_income
loss_carryback_refund
loss_carryforward_ledger
loss_carryforward_limit
minimum_tax
minimum_tax_adjustment
missing_receipt_disallowance
national_tax_refund_interest
nominee_gift_tax
nonbusiness_interest_disallowance
nonprofit_reserve_limit
nonresident_capital_gains_withholding
nonresident_inheritance_gift
nonresident_withholding
official_property_price
other_income_aggregate
overseas_account_reporting
overseas_subsidiary_statement
ownership_ratio
pension_account_withdrawal
pension_income
personal_deduction
precheck_schema
provision_reserve_ledger
qualified_merger_asset_adjustment
reduction_income_segments
refund_claim_deadline
registration_license_tax
residential_property_tax
related_judge
religious_income
rent_tax_credit
retirement_allowance_adjustment
retirement_income_tax
return_precheck
return_precheck_pdf
rnd_tax_credit
rural_special_tax
simplified_vat_return
sme_special_tax_reduction
sme_status
special_tax_credit
startup_tax_reduction
stock_basis_income_tax
stock_capital_gains_tax
stock_major_shareholder
stock_price_lookup
tax_adjustment_schedule
tax_crime_settlement_amount
tax_priority_distribution
thin_capitalization
tp_comparable_screen
tunnelling_from_pdf
tunnelling_gift
tunnelling_gift_nts
underreporting_penalty
unfair_transaction
unlisted_stock_valuation
vat_bad_debt_credit
vat_card_sales_credit
vat_common_input_allocation
vat_deemed_input_credit
vat_deemed_rent
vat_deemed_supply_items
vat_exempt_use_deemed_supply
vat_foreign_currency_base
vat_housing_land_rent_split
vat_input_tax_deduction
vat_inventory_input_credit
vat_return_general
vat_reverse_charge
vat_simplified_taxpayer
vat_supply_timing
vat_tax_base_adjustments
vehicle_acquisition_tax
vehicle_ownership_tax
verify_workbook
wage_income_tax
withholding_late_payment_penalty
withholding_return
withholding_tax
""".split())


def test_existing_tool_names_are_preserved():
    actual = {tool.name for tool in asyncio.run(server.mcp.list_tools())}
    assert actual == LEGACY_NAMES | server._DISCOVERED_TOOLS.keys()


@pytest.fixture
def tool_modules(tmp_path, monkeypatch):
    monkeypatch.setattr(tools, "__path__", [str(tmp_path)])

    def write(module, name, amount):
        (tmp_path / f"{module}.py").write_text(
            "from korean_tax_calc_mcp.tools import Tool\n"
            f"def {name}(value: int) -> int:\n"
            '    """Return the adjusted amount."""\n'
            f"    return value + {amount}\n"
            f'TOOLS = (Tool({name}, "local_tax", "표본 계산", '
            '"Sample calculation", {"value": 4}),)\n',
            encoding="utf-8",
        )

    yield write
    for path in tmp_path.glob("*.py"):
        sys.modules.pop(f"{tools.__name__}.{path.stem}", None)


def test_package_modules_register_and_feed_generated_files(tool_modules, monkeypatch):
    tool_modules("z_fixture", "sample_second", 2)
    tool_modules("a_fixture", "sample_first", 1)
    fixture_server = MCPServer("test")
    discovered = tools.register_tools(fixture_server)
    assert list(discovered) == ["sample_first", "sample_second"]
    listed = asyncio.run(fixture_server.list_tools())
    assert [tool.name for tool in listed] == list(discovered)
    assert listed[0].description == "Return the adjusted amount."
    result = asyncio.run(fixture_server.call_tool("sample_first", {"value": 4}))
    content = result.content if hasattr(result, "content") else result[0]
    assert content[0].text == "5"

    original_list_tools = server.mcp.list_tools

    async def list_with_fixtures():
        return await original_list_tools() + listed

    monkeypatch.setattr(server.mcp, "list_tools", list_with_fixtures)
    actual = server._DISCOVERED_TOOLS
    assert "commercial_rental_income" in actual
    monkeypatch.setattr(server, "_DISCOVERED_TOOLS", actual | discovered)
    generated = generate()
    assert "| `sample_first` | 표본 계산 |" in generated["docs/tools.md"].decode()
    assert b"| `sample_first` | Sample calculation |" in generated["docs/tools-en.md"]
    assert json.loads(generated[SAMPLES])["sample_first"] == {"value": 4}
    samples = json.loads(generated[SAMPLES])
    for name, tool in actual.items():
        assert f"| `{name}` | {tool.ko} |" in generated["docs/tools.md"].decode()
        assert f"| `{name}` | {tool.en} |" in generated["docs/tools-en.md"].decode()
        assert samples[name] == tool.sample


@pytest.mark.parametrize("existing_tool", [False, True])
def test_duplicate_tool_names_stop_registration(tool_modules, existing_tool):
    mcp = MCPServer("test")
    tool_modules("a_fixture", "sample_tool", 1)
    if existing_tool:
        @mcp.tool()
        def sample_tool() -> int:
            return 0
    else:
        tool_modules("b_fixture", "sample_tool", 2)

    with pytest.raises(ValueError, match="Duplicate MCP tool name: sample_tool"):
        tools.register_tools(mcp)
    assert [tool.name for tool in asyncio.run(mcp.list_tools())] == (
        ["sample_tool"] if existing_tool else []
    )


def test_tool_catalog_generation_is_idempotent(tmp_path):
    for path, _ in TOOL_DOCS.values():
        (tmp_path / path).parent.mkdir(exist_ok=True)
        (tmp_path / path).write_bytes((ROOT / path).read_bytes())
    (tmp_path / SAMPLES).parent.mkdir(parents=True)
    write_generated_files(tmp_path)
    paths = [path for path, _ in TOOL_DOCS.values()] + [SAMPLES]
    first = {path: (tmp_path / path).read_bytes() for path in paths}
    write_generated_files(tmp_path)
    assert first == {path: (tmp_path / path).read_bytes() for path in paths}
