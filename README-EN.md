# korean-tax-calc-mcp — Korea Tax Calculator MCP

<!-- mcp-name: io.github.UpstageAI/korean-tax-calc-mcp -->

![Demo: a folder of closing files (ledgers, registers, contracts) → corporate tax adjustments with cross-border review → VAT return → withholding tax return, a review workbook with one statutory form per sheet](https://raw.githubusercontent.com/UpstageAI/korean-tax-calc-mcp/main/docs/demo.gif)

<sub>Video: the Claude app with this server and its companion korean-tax-mcp. Three one-line requests on a folder of closing files produce corporate tax adjustments, a VAT return and a withholding tax return as statutory-form workbooks (2026-11-13; the company, people and amounts are fictional).</sub>

[![PyPI](https://img.shields.io/pypi/v/korean-tax-calc-mcp)](https://pypi.org/project/korean-tax-calc-mcp/) [![MCP Registry](https://img.shields.io/badge/MCP%20Registry-korean--tax--calc--mcp-blue)](https://registry.modelcontextprotocol.io/v0/servers?search=korean-tax-calc-mcp) [![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](https://github.com/UpstageAI/korean-tax-calc-mcp/blob/main/LICENSE) [![Built with Upstage Solar Pro 4](https://img.shields.io/badge/Built%20with-Upstage%20Solar%20Pro%204-7A3FF2)](https://www.upstage.ai/) · [한국어](https://github.com/UpstageAI/korean-tax-calc-mcp/blob/main/README.md)

**Korean tax calculations for AI agents — code, not guesses.**

AI models often get tax arithmetic wrong. This server computes Korean corporate, income, VAT, withholding, international, inheritance and gift tax — and the tax adjustments behind them — in code, and attaches the statutory basis to every result. Rate and limit tables cover 2016–2026; 2027 is computed only by the tools checked article by article against the amending acts in force from 2027-01-01 (promulgated 2026-12-22) — most tools with a year argument, including corporate tax, income tax, VAT returns and inheritance tax — and their results carry the check record. Other years stop rather than guess. It covers foreign companies, expats and Korean subsidiaries (foreign worker flat tax, non-resident withholding, branch profits tax, exit tax and more). Ask in English: every tool description starts with an English line, and `find_tool` takes English queries. Results can be exported to a review workbook laid out as the statutory forms.

> Not tax advice. Results show sources and computations for review; confirm filings and appeals with a tax professional. Generative AI is used only by the PDF tools and the Korean comparable candidates tool, only when `UPSTAGE_API_KEY` is set, and their results say so — [full notices](#disclaimer)

Stuck, or missing a calculation you need? [Open a GitHub issue](https://github.com/UpstageAI/korean-tax-calc-mcp/issues/new/choose) (do not include personal data or API keys).

## Install

```bash
claude mcp add korean-tax-calc -- uvx korean-tax-calc-mcp
```

```json
{
  "mcpServers": {
    "korean-tax-calc": { "command": "uvx", "args": ["korean-tax-calc-mcp"] },
    "korean-tax":      { "command": "uvx", "args": ["korean-tax-mcp"], "env": { "LAW_OC": "law.go.kr OC (free, optional)" } }
  }
}
```

No key needed. The second entry is the companion server [korean-tax-mcp](https://github.com/UpstageAI/korean-tax-mcp) for statutes and rulings; the first line alone is enough if you only need calculations.

Connect with the default settings. Your AI finds and calls the tools it needs with `find_tool`.

## How it works

Tax is computed in code, and every result carries the amount, the calculation steps, the statutory basis and its limits. Requirements and year-specific judgments are handled by the companion server korean-tax-mcp.

```mermaid
flowchart LR
  Q["Question in English or Korean"] --> F["find_tool<br/>your AI finds the right tool from plain words or English"]
  D["Closing files<br/>ledgers, registers, contracts"] --> M
  F --> M["AI<br/>maps the facts to tool inputs"]
  M --> V["Check input<br/>reject unknown or missing fields"]
  V --> T["Values for that year<br/>rates, limits, credit rates 2016–2026<br/>2027 only in tools checked against the amendments"]
  T --> E["Calculation and adjustment tools<br/>corporate, income, VAT, withholding<br/>cross-border, inheritance and gift"]
  T --> P["Foreign workers and foreign companies<br/>flat tax, foreign expert reduction<br/>non-resident withholding, inheritance and gift<br/>branch profits tax, exit tax"]
  E --> R["Result<br/>amounts, steps<br/>statute citations, limits"]
  P --> R
  R --> X["Aggregation and review workbook<br/>statutory forms, basis"]
  T -.->|no table for the year| N["Stop<br/>no guessed calculation"]
  M -.->|requirements, treaty rates| K["korean-tax-mcp<br/>statutes, rulings, requirement guides, PE test"]
  R -.->|statute check| K
  F -.->|no calculator for the question| K
```

Step-by-step details and how the tools chain by tax type are in the [guide](https://github.com/UpstageAI/korean-tax-calc-mcp/blob/main/docs/guide-en.md).

## Try asking

| Question | Tools |
|---|---|
| "Corporate tax on a 500M KRW tax base for fiscal year 2025?" | `corporate_tax` |
| "Shareholder loan of 200M on Mar 1, 100M repaid Sep 30 — deemed interest?" | `deemed_interest` |
| "Under-reported 10M KRW of tax, paying on Oct 7 — what are the penalties?" | `underreporting_penalty` · `late_payment_penalty` |
| "Here is our closing folder — do the FY2025 corporate tax adjustments as statutory-form Excel, including transactions with our overseas subsidiary" | adjustment tools → `income_adjustment_total` → `export_workbook` |
| "Review our second-period VAT final return and give it to me in the statutory return form" | VAT part tools → `vat_return_general` → `export_workbook` |
| "Make this month's withholding tax return from these withholding records" | `withholding_tax` etc. → `withholding_return` |
| "I'm a foreign employee with KRW 80 million salary in 2025. Is the 19% flat tax option cheaper than the regular rates?" | `foreign_worker_flat_tax` |
| "How much Korean withholding tax applies to a USD 100,000 royalty paid to our US parent?" | `nonresident_withholding` (treaty cap: korean-tax-mcp `treaty_withholding_rates`) |

**More**

- [All tools and sources](https://github.com/UpstageAI/korean-tax-calc-mcp/blob/main/docs/tools-en.md)
- [Guide](https://github.com/UpstageAI/korean-tax-calc-mcp/blob/main/docs/guide-en.md): how it works and rounding · more example questions · how the tools chain by tax type · using the three servers together · foreign companies, expats and Korean subsidiaries · Excel and the list of forms · supported years and what it does not handle · recommended system prompt · tool search · authorship and review · comparable screening criteria · development

**Links:** [Korean README](https://github.com/UpstageAI/korean-tax-calc-mcp/blob/main/README.md) · [Use cases](https://upstageai.github.io/korean-tax-mcp/use-cases/) · [Site](https://upstageai.github.io/korean-tax-mcp/) · [Korean–English glossary](https://github.com/UpstageAI/korean-tax-calc-mcp/blob/main/docs/glossary_ko_en.md) · [llms.txt](https://github.com/UpstageAI/korean-tax-calc-mcp/blob/main/llms.txt) · [Changelog](https://github.com/UpstageAI/korean-tax-calc-mcp/blob/main/CHANGELOG.md) · companions [korean-tax-mcp](https://github.com/UpstageAI/korean-tax-mcp) (legal basis) · [korean-report-hwpx](https://github.com/UpstageAI/korean-report-hwpx) (government documents as HWPX)

---

<details>
<summary><b>Install in detail — companion server, new releases, optional keys</b></summary>

[korean-tax-mcp](https://github.com/UpstageAI/korean-tax-mcp) is the companion server for statutes, addenda, rulings and cases. With both installed, "find the basis → compute → fill the form" runs in one conversation, and for some questions it has no calculator for — such as the earned income incentive (근로장려금), the child incentive (자녀장려금) and the pension-account credit (연금계좌 세액공제), searched with those Korean terms — this server's `find_tool` returns ready-to-call statute lookups for the companion server.

- **New releases**: to pick one up right away, run `uvx --refresh korean-tax-calc-mcp` (uvx caches the downloaded version). Pin with `uvx korean-tax-calc-mcp@<version>`.
- **Optional keys**: `LAW_OC` (law.go.kr lookups in the tax audit tools), `UPSTAGE_API_KEY` (PDF table extraction, filing revenue-row classification), `VWORLD_KEY` (official property price lookup), `DART_API_KEY` (Korean comparable candidates, `kr_comparable_candidates` — your own free key from [OpenDART](https://opendart.fss.or.kr); the terms allow only the key holder to use it). Put key values in the server's `env`.
- **File paths**: tools that read or write files (`export_workbook`, `verify_workbook`, the PDF tools, the candidate list file of `tp_comparable_screen`) accept only paths inside the work folder. Set it with `KTCM_WORK_DIR`.
- **Remote (HTTP)**: `korean-tax-calc-mcp --http` serves at `http://127.0.0.1:8001/mcp` (change with `--host`, `--port` or `PORT`). To bind to an address other than 127.0.0.1, localhost or ::1 you need `KTCM_HTTP_TOKEN` (Bearer token) and `KTCM_HTTP_HOSTS` (allowed hosts, comma-separated); list allowed origins in `KTCM_HTTP_ORIGINS`. Over HTTP, inputs that take a server file path are not available.
- **PDF parsing time limit**: `KTCM_PDF_PARSE_TIMEOUT` (seconds, default 15) — the time limit for parsing a PDF's content on this computer. When it is exceeded, parsing stops with an error.

</details>

<a name="disclaimer"></a>

<details>
<summary><b>Disclaimer, not a tax agent service, AI use and data transmission (full text)</b></summary>

- **Disclaimer:** Results are a review aid, not tax advice. Verify statutes and rulings with a tax accountant, CPA or attorney before filing, during a tax audit, or in appeals. Check the statute text and case law in the original source.
- **Not a tax agent service:** This tool does not perform **tax agent services under Article 2 of the Certified Tax Accountant Act** (preparing tax adjustment statements, filing on behalf of a taxpayer, tax consultation); only certified tax accountants and registered CPAs or attorneys may do so (Article 20). It is software that turns statutory formulas into code and shows the computation for the inputs given; please verify the facts and make the final judgment together with a tax professional (tax accountant, CPA or attorney).
- **AI use notice:** All computation, judgment and lookup tools other than the 3 PDF review tools and `kr_comparable_candidates` run in code and do not use generative AI. The 3 PDF review tools (`extract_relations`, `tunnelling_from_pdf`, `return_precheck_pdf`) use generative AI (Upstage Solar Pro 4) when UPSTAGE_API_KEY is set, and mark that fact in their results. Without a key, they use pypdf for local text extraction (host_ai mode) and provide 정리 안내 (cleanup guidance) so the next tool input can be prepared manually. `kr_comparable_candidates` sends only the row names of filing revenue tables and the filed business overview section (up to 4,000 characters; the company-overview note for unlisted companies) to generative AI (Upstage Solar Pro 4) when UPSTAGE_API_KEY is set, to classify rows as goods / services / software / platform / other (amounts stay as filed; product vs. merchandise is split by the filed cost-of-sales and inventory figures) and states the method in its result, adding the 'AI 생성 표시' (AI generation notice) field at the top of the result and on each item whose classification or sub-class judgment came from Solar; without the key it classifies by name rules and marks the result as low accuracy.
- **Data transmission:** Document content is sent to the Upstage API (api.upstage.ai) only when UPSTAGE_API_KEY is set and the PDF tools are used. The price lookups send only a ticker and date to KRX (`stock_price_lookup`) or an address, parcel number and year to VWORLD (`official_property_price`, needs VWORLD_KEY). The Korean comparable candidates tool (`kr_comparable_candidates`, needs DART_API_KEY) sends company codes, years and filing numbers to OpenDART, and, when UPSTAGE_API_KEY is set, revenue-row names (no amounts) and the filed business overview (up to 4,000 characters) to Upstage. Without a key (pypdf local extraction), no data is transmitted externally. Do not submit documents containing personal or sensitive information when using the API-based flow.

</details>

## Advanced and developer settings

Most users can skip this. Read it only if you want to fix the initial tool list in advance or serve over HTTP.

### Tool groups — only `find_tool` is listed at first

- By default the tool list shows only `find_tool`. You can still call any tool directly by name.
- `find_tool("plain words")` finds the right tool. English queries work too.
- `find_tool()` shows the group names and the number of tools in each.
- `find_tool(group="local_tax")` turns that group on during a conversation. Refresh the tool list and its tools appear. Only the last group you turned on is listed, so turning on another group removes the previous one from the list. `group="full"` shows everything. The choice applies to that connection only.
- `find_tool(group="default")` turns the group off and returns to the default list with only `find_tool`.
- The two lines above (turning groups on and off during a conversation) work only over stdio and the older HTTP protocol. **Over the new HTTP protocol (2026-07-28)** no connection state carries between requests, so groups cannot be turned on during a conversation. You still start with only `find_tool`; if you need more, start the server with the startup settings below (group names in `KTCM_TOOL_GROUPS`, or `--tool-profile full`). Tools not in the list can still be found with `find_tool("plain words")` and called by name.
- With the companion server korean-tax-mcp: if both servers are set to `full`, there are more than 256 tools. Models that accept at most 256 tools per request, such as Solar, may reject the request, so turn on only the groups you need.
- When a tool does not calculate a case or handles it differently, the exact conditions and reasons come back in that result (fields such as `판단`, `주의`, `한계` or `error`; field names differ by tool).

| Group name | Tools in it |
|---|---|
| `corporate` | Corporate tax |
| `international` | International tax and cross-border |
| `tax_crime` | Tax crimes and nominee property |
| `incentives` | Tax incentives (credits, reductions) and minimum tax |
| `income` | Income, withholding, transfer, inheritance |
| `vat` | VAT, penalties, limitation, refund claims and interest |
| `adjustments` | Facts and ledgers → tax adjustments |
| `valuation` | Shares and property valuation |
| `local_tax` | Local taxes (acquisition, registration, vehicle, property, individual local income tax on global income, local tax penalties) and the housing comprehensive real estate holding tax |
| `audit` | Tax audit checks |
| `pdf` | PDF table extraction |
| `collection` | Tax collection |
| `excel` | Excel export and checking |
| `finder` | Tool finder (`find_tool`, always listed) |

Tool names and counts per group are in the ["All tools" tables](https://github.com/UpstageAI/korean-tax-calc-mcp/blob/main/docs/tools-en.md).

To turn groups on at startup, set them in the server's `env`. This startup setting is the only way to choose several groups together. This example opens two groups along with `find_tool`.

```json
{"env": {"KTCM_TOOL_GROUPS": "local_tax,valuation"}}
```

To list every tool from the start, add `--tool-profile full` to the arguments.

```json
{"command": "uvx", "args": ["korean-tax-calc-mcp", "--tool-profile", "full"]}
```

The two profiles are `default` (finder only) and `full` (all tools). The startup selection is taken from the first of: the `--tool-profile` argument, the `KTCM_TOOL_GROUPS` environment variable (comma-separated group names), then `KTCM_TOOL_PROFILE`.

- **Startup settings of the companion server**: korean-tax-mcp reads `KOREAN_TAX_MCP_TOOL_GROUPS`, and its group names differ too. Do not copy the same value to both servers; give each server its own group names.

## License

MIT © 2026 Upstage · Created by Mia (Seungmi Yoon)

## Maintainer / Contact

Maintainer / Contact: Seungmi Yoon (Upstage) · seungmi.yoon@upstage.ai  
Bug reports and feature requests: GitHub Issues; business inquiries: email
