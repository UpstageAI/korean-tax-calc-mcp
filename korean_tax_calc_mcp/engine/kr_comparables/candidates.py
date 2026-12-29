"""kr_comparable_candidates — OpenDART로 국내 비교기업 후보 목록·3개년 재무·후보 프로필·근거를 만든다. Claude 작성(2026-11-16).

흐름
1. 회사 목록(corpCode.xml) → 상장: 종목코드 있는 회사 / 비상장: 기간 안 감사보고서 공시(list.json, 외부감사 F·기타법인 E)의 회사
2. 기업개황(company.json)으로 업종 코드(KSIC, 앞자리 일치) 거르기 — 캐시에 쌓이므로 두 번째 실행부터 빠름
3. 재무: 상장 = 단일회사 전체 재무제표 API(별도 우선, 없으면 연결), 비상장 = 감사보고서 원문 XML(그 해 보고서, 없으면 다음 해 보고서의 전기 열)
4. 매출 구성(마지막 연도): 상장 = 사업보고서 매출 표, 비상장 = 손익계산서 매출 하위 행 → 6갈래 분류(Solar 또는 규칙), 커버리지 0.8~1.2만 확보로
5. 프로필 지표(마지막 연도)와 독립성(특수관계 매출, 상장은 최대주주 지분)
호출은 순차·캐시 우선·상한 안에서만. 상한·한도에 닿으면 그때까지 만든 결과와 멈춘 이유를 돌려준다(다시 실행하면 캐시로 이어짐).
"""
import codecs
from datetime import date
import io
import os
import re
import xml.etree.ElementTree as ET
import zipfile
from ... import kst

from . import ksic as KS
from . import statements as ST
from .statements import title_sections as F_title_sections
from . import revenue_mix as RM
from . import sales_channel as SC
from . import production as PRD
from . import subclass as SUB
from . import solar_client as SOL
from .dart import DartClient, DartStop, KEY_ENV, KEY_GUIDE, mask
from .index import CorpIndex
from .schema import REL_OTHER_COLS, STATUS_NONE, STATUS_UNKNOWN, empty_profile, value

LIMIT_MAX = 100
LISTED_OPTS = ("상장", "비상장", "둘 다")
UPSTAGE_GUIDE = "UPSTAGE_API_KEY가 없어 매출 행을 이름 규칙으로 분류했습니다(정확도 낮음). 키 발급: https://console.upstage.ai"
CANDIDATE_COLS = ["company_id", "company_name", "country", "industry_code", "year", "currency", "revenue", "cogs", "opex", "operating_profit",
                  "total_assets", "inventory", "receivables", "payables", "rnd_expense", "advertising_expense", "related_party_revenue",
                  "related_party_purchase", "related_party_other_income", "related_party_other_expense", "related_party_other", "max_shareholder_pct", "owner_kind", "owner_name", "control_note",
                  "share_product", "share_merchandise", "share_service", "function_major", "function_basis", "rcept_no", "fs_div", "changed_cells"]


class DocReadError(Exception):
    """공시 원문을 선언된 인코딩으로 풀 수 없음 — 글자를 바꿔 넣고 넘어가지 않는다(깨진 글자로 낱말·표를 찾으면 '없음'으로 보이기 때문)."""


_XML_ENC = re.compile(rb'^\s*<\?xml[^>]*?encoding\s*=\s*["\']([A-Za-z0-9._-]+)["\']')
_KO_ENC = {"x-windows-949": "cp949", "windows-949": "cp949", "ms949": "cp949"}   # 파이썬이 모르는 이름. EUC-KR 계열(euc_kr로 풀리는 이름)은 아래에서 cp949로


def _decode_xml(b, label):
    """XML 선언(또는 BOM)의 인코딩으로 엄격하게 푼다. 선언이 없으면 UTF-8(XML 기본값). EUC-KR 선언은 그 상위 집합 cp949로.
    옛 공시(2002~2013년 접수분 실조회 확인)는 utf-8로 선언했지만 실제 글은 EUC-KR(cp949)이다 — 선언이 utf-8인데 utf-8로 풀리지 않으면 cp949로 엄격하게 다시 푼다."""
    if b.startswith(codecs.BOM_UTF8):
        enc = "utf-8-sig"
    elif b[:2] in (codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE):
        enc = "utf-16"
    else:
        m = _XML_ENC.match(b[:400])
        enc = m.group(1).decode("ascii").lower() if m else "utf-8"
    try:
        codec = _KO_ENC.get(enc, enc)
        if codecs.lookup(codec).name == "euc_kr":
            codec = "cp949"              # EUC-KR로 선언한 원문에 cp949에만 있는 글자(예: 똠)가 섞여도 읽게
        try:
            return b.decode(codec)
        except UnicodeDecodeError:
            if codecs.lookup(codec).name != "utf-8":
                raise
            return b.decode("cp949")
    except (LookupError, UnicodeDecodeError) as e:
        raise DocReadError(f"공시 원문 읽기 실패({label}) — 선언된 인코딩 {enc}로 풀 수 없음({type(e).__name__})") from e


def _zip_main(raw, rcept_no=None):
    z = zipfile.ZipFile(io.BytesIO(raw))
    names = z.namelist()
    main = [n for n in names if rcept_no and n == rcept_no + ".xml"] or names[:1]
    return _decode_xml(z.read(main[0]), main[0])


def _corp_list(dc):
    raw = dc.get("corpCode.xml", {}, binary=True)
    if not isinstance(raw, bytes):
        raise DartStop("회사 목록(corpCode.xml)을 받지 못했습니다: " + raw.get("message", ""))
    try:
        root = ET.fromstring(_zip_main(raw))
    except DocReadError as e:
        raise DartStop(f"회사 목록(corpCode.xml)을 읽지 못했습니다: {e}") from e
    return [{k: (e.findtext(k) or "").strip() for k in ("corp_code", "corp_name", "stock_code")} for e in root.iter("list")]


SUBCLASS_OPTS = ("거름", "표시만", "끔")


def _match_industry(code, prefixes):
    """'exact' = 등록 코드가 입력 앞자리로 시작 / 'short' = 등록 코드가 더 짧아 입력에 포함(세분류 확인 필요) / None."""
    code = code or ""
    if any(code.startswith(p) for p in prefixes):
        return "exact"
    if len(code) >= 2 and any(len(code) < len(p) and p.startswith(code) for p in prefixes):
        return "short"
    return None


def _unreadable(prof):
    return "원문 읽기 실패" in str((prof.get("business_desc") or {}).get("note") or "")


def _kw_hits(prof, kws):
    """사업 설명(사업의 개요·회사 개요 앞 1,500자)에 들어 있는 낱말 — 글자 그대로 찾기만 함(판단 아님)."""
    text = str((prof.get("business_desc") or {}).get("value") or "")
    return [k for k in kws if k and k in text]


def _ratio(a, b):
    return a / b if a is not None and b else None


def _rows_from_sections(s, biz, kw, codes):
    """주석 표의 행 — 자리는 문서 색인에 표준 코드(codes)로 묻는다(kw는 색인이 못 찾았을 수 있다고 할 때만 쓰는 낱말)."""
    sec, _, _st = ST.find_note(s, codes, kw, biz)
    out = []
    for tb, ctx in ST.tables_in(sec)[:5]:
        out += ST.parse_group(ctx)[0]
    return out


def _find(rows, pat):
    for lab, c, p in rows:
        if re.search(pat, lab) and c:
            return c[-1], lab
    return None, ""


RND = r"^(경상연구개발비|연구개발비|연구비|경상개발비)"
ADV = r"^(광고선전비|광고비|광고료|판매촉진비|판촉비)"


class _Run:
    def __init__(self, dc, upstage_key, solar_http, as_of=None):
        self.as_of = as_of
        self.dc, self.upstage_key, self.solar_http = dc, upstage_key, solar_http
        self.stat = {}
        self.methods = set()
        self.ai_used = False      # Solar가 낸 값(매출 행 분류·세분류 판정)이 결과에 들어갔는지 — 맨 위 AI 생성 표시
        self.notes = []
        self.read_failed = []     # 원문 읽기 실패한 접수번호(중복 없이) — 결과 주의에 알린다
        self.read_failed_years = {}   # 비상장 회사별 읽기 실패 [(연도, 접수번호)] — 행이 빠진 것을 그 회사 결과에 알린다

    def _failed(self, rc):
        if rc not in self.read_failed:
            self.read_failed.append(rc)

    # ---------- 상장 ----------
    def listed(self, corp, info, years, fs_pref):
        rows = []
        fin_items = {}
        for y in years:
            got = None
            for fs in (("OFS", "CFS") if fs_pref == "별도" else ("CFS", "OFS")):
                d = self.dc.get("fnlttSinglAcntAll.json", {"corp_code": corp, "bsns_year": str(y), "reprt_code": "11011", "fs_div": fs})
                if d.get("status") == "000":
                    got = (fs, d["list"])
                    break
            if not got:
                continue
            fs, items = got
            fin_items[y] = (fs, items)
            m = ST.map_api_items(items)
            r = {f: m[f][0] for f in ST.FIELDS}
            ch = [f"{f}:{m[f][1]}" for f in ST.FIELDS if m[f][1] in ("nature_total", "nature_zero")]
            rows.append({"year": y, "fs_div": "별도" if fs == "OFS" else "연결", "rcept_no": items[0].get("rcept_no", ""), **r, "changed_cells": ";".join(ch)})
        return rows, fin_items

    def listed_doc(self, corp, year):
        L = self.dc.get("list.json", {"corp_code": corp, "bgn_de": f"{year + 1}0101", "end_de": f"{year + 1}1231", "pblntf_ty": "A", "page_count": "100"})
        reps = sorted([r for r in L.get("list", []) if re.match(r"^(\[기재정정\])?사업보고서", r["report_nm"])], key=lambda x: x["rcept_no"])
        if not reps:
            return None, None
        rc = reps[0]["rcept_no"]
        raw = self.dc.get("document.xml", {"rcept_no": rc}, binary=True)
        if not isinstance(raw, bytes):
            return None, rc
        try:
            return _zip_main(raw, rc), rc
        except DocReadError:
            self._failed(rc)
            return None, rc

    # ---------- 비상장 ----------
    def unlisted_docs(self, corp, years):
        ys = sorted(years)
        start, end = f"{ys[0] + 1}0101", f"{ys[-1] + 1}1231"
        if self.as_of:
            end = self.as_of.strftime("%Y%m%d")
        if start > end:
            return {}
        params = {"corp_code": corp, "bgn_de": start, "end_de": end, "pblntf_ty": "F", "page_count": "100"}
        by = {}
        page = 1
        while True:
            if self.as_of:
                # 첫 쪽도 명시해 기준일 없이 연말까지 미리 조회한 목록과 캐시를 구분한다.
                params["page_no"] = str(page)
            filings = self.dc.get("list.json", params, cache_open_period=self.as_of is None)
            if self.as_of and filings.get("status") not in ("000", "013"):
                raise DartStop(f"회사별 감사보고서 목록 조회 실패 ({filings.get('status')})")
            for r in filings.get("list", []):
                if self.as_of and (r.get("rcept_dt") or r["rcept_no"][:8]) > end:
                    continue
                m = re.search(r"감사보고서\s*\((\d{4})\.\d{2}\)", r["report_nm"])
                if not m:
                    continue
                y, cons = int(m.group(1)), "연결" in r["report_nm"]
                # 별도 감사보고서 우선, 같은 종류면 나중 접수(정정 반영)
                rank = (0 if cons else 1, r["rcept_no"])
                if y not in by or rank > by[y][0]:
                    by[y] = (rank, r["rcept_no"])
            if not self.as_of or page >= int(filings.get("total_page") or 1):
                break
            page += 1
        return {y: v[1] for y, v in by.items()}

    def unlisted(self, corp, years):
        docs = self.unlisted_docs(corp, years)
        parsed, rows, bad = {}, [], []
        for y in sorted(years):
            src = docs.get(y)
            col, use = "cur", y
            if not src and docs.get(y + 1):
                src, col, use = docs[y + 1], "prior", y + 1
            if not src:
                continue
            if src in self.read_failed:
                bad.append((y, src))
                continue
            if src not in parsed:
                raw = self.dc.get("document.xml", {"rcept_no": src}, binary=True)
                if not isinstance(raw, bytes):
                    continue
                try:
                    s = _zip_main(raw, src)
                except DocReadError:
                    self._failed(src)
                    bad.append((y, src))
                    continue
                parsed[src] = (s, ST.audit_financials(s))
            s, af = parsed[src]
            v = af[col]
            ch = [k for k in ("abs_fixed", "ta_derived", "op_sign_fixed") if af["info"].get(k)]
            if col == "prior":
                ch.append(f"{y}년 값은 {use}년 보고서의 전기 열")
            rows.append({"year": y, "fs_div": "연결" if af["info"].get("consolidated") else "별도", "rcept_no": src,
                         **{f: v.get(f) for f in ST.FIELDS}, "changed_cells": ";".join(ch)})
        if bad:
            self.read_failed_years[corp] = bad
            if rows:                       # 빠진 해를 알린다 — 남은 해가 가장 최근 해로 쓰일 수 있음
                last = max(rows, key=lambda r: r["year"])
                miss = "; ".join(f"{y}년 보고서({rc}) 원문 읽기 실패로 그해 행 빠짐" for y, rc in bad)
                last["changed_cells"] = ";".join(x for x in (last["changed_cells"], miss) if x)
        return rows, parsed, docs


def _profile_listed(R, corp, name, code, rows, fin_items, last, cls_ctx):
    p = empty_profile(company_id=corp, company_name=name, listed=True, industry_code=code, year=last["year"], fs_basis=last["fs_div"], rcept_no=last["rcept_no"])
    fs, items = fin_items[last["year"]]
    rev, ta, inv = last["revenue"], last["total_assets"], last["inventory"]
    rc = last["rcept_no"]
    ppe = ST.api_account(items, "ifrs-full_PropertyPlantAndEquipment", r"^유형자산$", "BS")
    intang = ST.api_account(items, "ifrs-full_IntangibleAssetsOtherThanGoodwill", r"^무형자산$", "BS")
    has_inv_acct = any("재고" in ST.norm(i.get("account_nm")) for i in items if i.get("sj_div") == "BS")
    p["inv_to_sales"] = value(_ratio(inv, rev), rcept_no=rc, account="재고자산/매출액") if inv is not None else (
        value(0.0, STATUS_NONE, rcept_no=rc, note="재무상태표에 재고 계정 없음") if items and not has_inv_acct else value(note="재고 계정은 있으나 금액 못 읽음"))
    p["ppe_ratio"] = value(_ratio(ppe, ta), rcept_no=rc, account="유형자산/자산총계") if ppe is not None and ta else value()
    p["intang_ratio"] = value(_ratio(intang, ta), rcept_no=rc, account="무형자산/자산총계") if intang is not None and ta else value()
    p["ar_to_sales"] = value(_ratio(last["receivables"], rev), rcept_no=rc, account="매출채권/매출액") if last["receivables"] is not None and rev else value()
    if rev and None not in (last["receivables"], last["payables"]):
        p["wc_ratio"] = value(((last["receivables"] or 0) + (inv or 0) - (last["payables"] or 0)) / rev, rcept_no=rc, account="(매출채권+재고-매입채무)/매출액")
    s, brc = R.listed_doc(corp, last["year"])
    extra = {"rnd": None, "adv": None}
    if s:
        rows_mix, tinfo = RM.listed_rows(s)
        api_cogs = [(ST.norm(i.get("account_nm")), [ST.amt(i.get("thstrm_amount"))], []) for i in items
                    if i.get("sj_div") in ("IS", "CIS") and ST.amt(i.get("thstrm_amount")) is not None]
        sig = _signals(s, True, api_cogs, [], last.get("cogs"), brc)
        p["goods_merch_ratio"] = _goods_merch(sig, brc)
        ov = _overview(s, name)
        p["business_desc"] = value(ov["ctx"][:1500], rcept_no=brc, account="사업의 개요") if ov["ctx"] else value(note="사업의 개요 못 찾음")
        _mix(R, p, rows_mix, tinfo, rev, brc, True, ov["ctx"] or cls_ctx, items_cfs=(corp, last["year"]), signals=sig, ctx_problems=ov["problems"])
        sc = SC.extract(s)
        if sc["found"]:
            p["sales_channel"] = value({"topics": {k: v["text"] for k, v in sc["topics"].items()}, "shares": sc["shares"], "shares_note": sc["shares_note"]},
                                       rcept_no=brc, account="매출 및 수주상황", note="; ".join(sc["problems"] + [f"{k} 글이 길어 앞부분만" for k, v in sc["topics"].items() if v["truncated"]]))
        else:
            p["sales_channel"] = value(status=STATUS_UNKNOWN if sc["problems"] else STATUS_NONE, rcept_no=brc, account="매출 및 수주상황",
                                       note="; ".join(sc["problems"]) or "매출 및 수주상황 절에 판매경로·판매방법·판매전략·주요 매출처 소제목 없음")
        pr = PRD.extract(s)
        if pr["found"]:
            p["production"] = value({"no_own_facility": pr["no_own_facility"], "own_production": pr["own_production"], "text": pr["text"]},
                                    rcept_no=brc, account="원재료 및 생산설비", note="; ".join(pr["problems"] + (["글이 길어 앞부분만"] if pr["truncated"] else [])))
        else:
            p["production"] = value(status=STATUS_NONE, rcept_no=brc, account="원재료 및 생산설비", note="; ".join(pr["problems"]))
        sga = _rows_from_sections(s, True, r"판매비\s*와?\s*(일반)?관리비|판매비및관리비", ("D834310",)) + _rows_from_sections(s, True, r"비용의\s*성격", ("D834300",))
        sga_detail = any(re.match(r"^(급여|복리후생비|지급수수료|감가상각비)", l) for l, c, pr in sga)
        for k, pat, fld, lab in (("rnd", RND, "rnd_ratio", "연구개발비"), ("adv", ADV, "advert_ratio", "광고선전비·판매촉진비")):
            v, acc = _find(sga, pat)
            extra[k] = v
            p[fld] = value(_ratio(v, rev), rcept_no=brc, account=acc) if v is not None and rev else (
                value(0.0, STATUS_NONE, rcept_no=brc, note=f"판관비 내역에 {lab} 계정 없음") if sga_detail else value(note="판관비 내역 못 찾음"))
        inv_rows = _rows_from_sections(s, True, r"재고\s*자산", ("D826380",))
        items_inv = ST.inventory_items(inv_rows)
        p["raw_material_inv"] = value(bool(items_inv & {"원재료", "재공품"}), rcept_no=brc, account="재고자산 주석: " + "|".join(sorted(items_inv))) if items_inv else (
            value(False, STATUS_NONE, note="재고 계정 없음") if p["inv_to_sales"]["status"] == STATUS_NONE else value(note="재고 구성 주석 못 찾음"))
        extra["related_sales"] = ST.related_sales_detail(s, True, rev)
        p["related_sales_ratio"] = _related_cell(extra["related_sales"], brc)
        sig, st = ST.control_signals(s, True)
        p["control_signals"] = value(sig, rcept_no=brc, account=st) if sig is not None else value(note=st)
        extra["related_purchases"] = ST.related_purchases_detail(s, True, last.get("cogs"), rev)
        p["related_purchase_ratio"] = _related_cell(extra["related_purchases"], brc)
        p["related_note"] = _related_note_cell(s, True, extra, brc)
        p["related_amounts"] = _related_amounts_cell(extra, rev, brc)
    else:
        why = "사업보고서 원문 읽기 실패(선언된 인코딩으로 풀 수 없음) — 없음이 아니라 읽지 못함" if brc in R.read_failed else "사업보고서 원문 없음"
        p["mix_coverage"] = value(note=why)
        p["related_note"] = value(note=why)
        if brc in R.read_failed:
            p["business_desc"] = value(note=why)
    h = R.dc.get("hyslrSttus.json", {"corp_code": corp, "bsns_year": str(last["year"]), "reprt_code": "11011"})
    pct = _max_shareholder(h)
    p["max_shareholder_pct"] = value(pct[0], rcept_no=pct[1], account="최대주주 현황", sentence=pct[2]) if pct[0] is not None else value(note="최대주주 현황 못 읽음")
    return p, extra


def _max_shareholder(h):
    """최대주주 현황(hyslrSttus) → (가장 큰 보통주 지분율 %, 접수번호, 그 주주 이름). 못 읽으면 (None, None, None)."""
    if h.get("status") != "000":
        return None, None, None
    def f(x):
        try:
            return float(str(x).replace(",", ""))
        except ValueError:
            return None
    L = h["list"]
    common = [i for i in L if not any(x in (i.get("stock_knd") or "") for x in ("없는", "우선", "종류")) and (i.get("stock_knd") or "-") != "-"]
    ppl = [i for i in common if (i.get("nm") or "").replace(" ", "") not in ("계", "합계")]
    if not ppl:
        return None, None, None
    top = max(ppl, key=lambda i: f(i.get("trmend_posesn_stock_qota_rt")) or -1)
    return f(top.get("trmend_posesn_stock_qota_rt")), L[0].get("rcept_no"), (str(top.get("nm") or "").strip() or None)


CTX_SKIP = re.compile(r"참고하시기|참조하시기|참고\s*바랍니다|참조\s*바랍니다|을\s*참고|를\s*참고|을\s*참조|를\s*참조|목\s*차|기재하였습니다|기재되어\s*있습니다")
CTX_MAX = 4000


def _sentences(text):
    return [x.strip() for x in re.split(r"(?<=[다요])\.\s*|(?<=니다)\s+(?=[가-힣A-Z(])", text) if len(x.strip()) >= 8]


def _company_core(name):
    return re.sub(r"\(주\)|㈜|주식회사|\s", "", name or "")


IND_HEAD = re.compile(r"업계|시장|산업")
CO_HEAD = re.compile(r"회사의\s*현황|회사\s*현황|사업의\s*개황|영업\s*개황|사업\s*부문|회사의\s*개요|당사의|회사의\s*개황|사업\s*현황|영업\s*현황|회사의\s*사업")
TOP_HEAD = re.compile(r"^\s*([가-하])\s*\.\s*")


def _units(sec):
    """절 HTML → 단위 목록 [{'t': 글, 'kind': 'sent'|'row', 'block': 'industry'|'company'|'other'}] (문서 순서).
    표는 행마다 '셀 | 셀'로 남기고, 라벨 칸 없이 숫자만 있는 행만 뺀다. '가. 업계의 현황' 같은 소제목으로 블록을 나눈다."""
    sec = re.sub(r"<TITLE[^>]*>.*?</TITLE>", " ", sec, flags=re.S)
    units, block = [], "other"
    for m in re.finditer(r"<TABLE[^>]*>.*?</TABLE>|<P[^>]*>.*?</P>|<[^>]+>|[^<]+", sec, re.S):
        piece = m.group(0)
        if piece.startswith("<") and not piece.startswith(("<TABLE", "<P")):
            continue                              # 그 밖의 태그(SECTION·IMG 등)는 건너뜀
        if piece.startswith("<TABLE"):
            for tr in re.findall(r"<TR[^>]*>(.*?)</TR>", piece, re.S):
                cells = [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", c)).replace("&nbsp;", " ").strip()
                         for c in re.findall(r"<T[DEHU][^>]*>(.*?)</T[DEHU]>", tr, re.S)]
                cells = [c for c in cells if c]
                if cells and any(re.search(r"[가-힣A-Za-z]", c) for c in cells):
                    units.append({"t": " | ".join(cells), "kind": "row", "block": block})
            continue
        text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", piece)).replace("&nbsp;", " ").strip()
        if not text:
            continue
        mh = TOP_HEAD.match(text)
        if mh:
            title = text[mh.end(): mh.end() + 25]
            block = "industry" if IND_HEAD.search(title) else ("company" if CO_HEAD.search(title) else "other")
        if len(text) < 60 and not re.search(r"(다|음|함|요|됨|임)\.?$", text):
            units.append({"t": text, "kind": "head", "block": block})   # 소제목 줄
            continue
        for x in _sentences(text):
            if CTX_SKIP.search(x):
                continue
            if len(x) < 30 and not re.search(r"(다|음|함|요|됨|임)\.?$", x):
                units.append({"t": x, "kind": "head", "block": block})   # 문단 안에 붙은 소제목 조각('나. 조직도' 등)
                continue
            x = x if re.search(r"[.!?]$", x) else (x + "." if re.search(r"(다|음|함|요|됨|임)$", x) else x)
            units.append({"t": x, "kind": "sent", "block": block})
    return units


def _overview(s, name=None):
    """사업보고서 '1. 사업의 개요' 추출 + 검사. 반환 {'ctx', 'raw', 'truncated', 'problems'}.
    ctx: 절의 문장과 표 행('셀 | 셀', 숫자만 있는 행 제외)을 4,000자까지 문서 순서대로. 넘으면 회사 블록('회사의 현황'·'영업개황'·'사업부문' 등)·
    회사가 주어인 문장·사업부문표 행을 먼저 채우고, 남는 자리에 업계·시장 현황 블록 앞부분을 채운다. 문장·행 중간에서 자르지 않는다."""
    secs = F_title_sections(s)
    sec = next((s[a:b] for a, b, t in secs if re.match(r"^\s*1\s*\.\s*(\([^)]*\))?\s*사업의\s*개요", t)), None)
    if sec is None:
        m = re.search(r"<TITLE[^>]*>\s*I{1,2}\.\s*사업의\s*내용\s*</TITLE>", s)
        if not m:
            return {"ctx": "", "raw": "", "truncated": False, "problems": ["사업의 개요 절 없음"]}
        end = re.search(r"<TITLE[^>]*>\s*2\s*\.\s*주요\s*제품", s[m.end():])
        sec = s[m.end(): m.end() + (end.start() if end else 30000)]
    raw = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", re.sub(r"<TITLE[^>]*>.*?</TITLE>", " ", sec, flags=re.S))).replace("&nbsp;", " ").strip()
    core = _company_core(name or (re.search(r"<COMPANY-NAME[^>]*>(.*?)</COMPANY-NAME>", s[:20000]) or [None, ""])[1])
    units = _units(sec)
    total = sum(len(u["t"]) + 1 for u in units)
    truncated = total > CTX_MAX
    if not truncated:
        keep = list(range(len(units)))
    else:
        subj = re.compile(SUBJ + ("|" + re.escape(core) if core else ""))
        seg = re.compile(r"\d{1,3}(,\d{3})+|\d+(\.\d+)?\s*%")
        prio = [k for k, u in enumerate(units) if u["block"] != "industry" or subj.search(u["t"]) or (u["kind"] == "row" and seg.search(u["t"]))]
        keep, n = [], 0
        for k in prio:
            L = len(units[k]["t"]) + 1
            if n + L <= CTX_MAX:
                keep.append(k)
                n += L
        for k, u in enumerate(units):          # 남는 자리에 업계·시장 현황 앞부분(이어진 앞쪽만)
            if k in keep or u["block"] != "industry":
                continue
            L = len(u["t"]) + 1
            if n + L > CTX_MAX:
                break
            keep.append(k)
            n += L
        keep.sort()
    # 뒤에 붙은 내용이 없는 소제목(맨 끝·건너뛴 단위 앞)은 뺀다
    kept, nxt_ok = [], False                # 뒤에서부터: 바로 뒤에 내용(문장·표 행)이 이어지는 소제목만 남김
    for i in range(len(keep) - 1, -1, -1):
        k = keep[i]
        if units[k]["kind"] == "head":
            follows = i + 1 < len(keep) and keep[i + 1] == k + 1 and nxt_ok
            if follows:
                kept.append(k)
            nxt_ok = follows
        else:
            kept.append(k)
            nxt_ok = True
    keep = kept[::-1]
    out, prev = [], None
    for k in keep:
        u = units[k]
        sep = "\n" if (u["kind"] == "row" or prev == "row") else " "
        out.append(("" if not out else sep) + u["t"])
        prev = u["kind"]
    ctx = "".join(out).strip()
    return {"ctx": ctx, "raw": raw, "truncated": truncated, "problems": overview_problems(ctx, raw, core, _segment_rows(sec), truncated)}


def _segment_rows(sec):
    """원문 절의 사업부문·매출 표 행 — 라벨 칸이 있고 금액 또는 비중(%) 칸이 있는 행 → [(라벨, 금액·비중 글자)]."""
    out = []
    for tb in re.findall(r"<TABLE[^>]*>(.*?)</TABLE>", sec, re.S):
        trs = re.findall(r"<TR[^>]*>(.*?)</TR>", tb, re.S)
        head = re.sub(r"\s", "", re.sub(r"<[^>]+>", " ", " ".join(trs[:2])))
        # 매출·매출비중 표만 — 머리에 매출/매출액/비중과 사업부문·품목·제품 라벨이 있고, 지분·출자 표(종속회사 지분율 등)는 뺀다
        if not (re.search(r"매출|비중", head) and re.search(r"사업부문|부문|품목|제품|구분|사업", head)) or re.search(r"지분|출자|소유|주식|의결권", head):
            continue
        for tr in re.findall(r"<TR[^>]*>(.*?)</TR>", tb, re.S):
            cells = [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", c)).strip() for c in re.findall(r"<T[DEHU][^>]*>(.*?)</T[DEHU]>", tr, re.S)]
            lab = next((c for c in cells if re.search(r"[가-힣A-Za-z]", c)), None)
            num = next((c for c in cells if re.match(r"^\(?-?\d{1,3}(,\d{3})+\)?$|^\d+(\.\d+)?\s*%$", c)), None)
            if lab and num and not re.search(r"합\s*계|소\s*계|^계$", lab):
                out.append((lab, num))
    return out


SUBJ = r"(당사는|당사의|당사가|당사\s|회사는|연결회사|지배회사|연결실체|사업부(문)?(는|은|에서))"


def overview_problems(ctx, raw, core="", seg_rows=None, truncated=True):
    """추출 실패 유형 자동 검사."""
    p = []
    if re.search(r"[·.‥…ㆍ]{6,}|-{6,}", ctx) or re.search(r"목\s*차", ctx[:200]):
        p.append("목차를 잡음(점선·쪽 번호)")
    if not ctx:
        p.append("추출 결과 없음")
    elif len(ctx) < 200 and len(raw) >= len(ctx) + 200:
        p.append(f"추출 {len(ctx)}자 < 200자인데 원문 절은 {len(raw)}자")
    if re.search(r"(^|\s)[2-9]\s*\.\s*(주요\s*제품|원재료|생산\s*및\s*설비|매출\s*및\s*수주|위험\s*관리|주요\s*계약|연구\s*개발\s*활동|기타\s*참고)", ctx):
        p.append("다른 절까지 넘어감('2. 주요 제품' 등)")
    subj = re.compile(SUBJ + ("|" + re.escape(core) if core else ""))
    if ctx and not subj.search(ctx):
        p.append("회사 설명 빠짐(회사가 주어인 문장 0개)")
    miss = [lab for lab, num in (seg_rows or []) if num not in ctx]
    if miss:
        p.append("사업부문표 손실(" + ", ".join(m[:20] for m in miss[:4]) + ")")
    last = ctx.rstrip().split("\n")[-1] if ctx else ""
    if ctx and truncated and " | " not in last and not re.search(r"(다|음|함|요|됨|임|니다)\.?\)?$", last):
        p.append("문장 중간에서 잘림")
    body = re.sub(r"\s", "", ctx)
    if body and sum(ch.isdigit() or ch in ",.%()" for ch in body) / len(body) > 0.4:
        p.append("표 숫자만 남음")
    return p


def _context(s, biz, name=None):
    """회사 맥락(모델 입력). 상장: 사업의 개요(_overview). 비상장: 감사보고서 주석 회사 개요 문장 그대로."""
    if biz:
        return _overview(s, name)["ctx"]
    t = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s)).replace("&nbsp;", " ")
    i = t.find("주석", t.find("(첨부)") + 1 if "(첨부)" in t else 0)
    for pat in (r"일\s*반\s*사\s*항", r"회\s*사\s*의\s*개\s*요", r"당사의\s*개요"):
        m = re.search(pat, t[i:]) if i >= 0 else None
        if m:
            seg = t[i + m.end(): i + m.end() + 1500]
            end = re.search(r"\s\(?2\)?\s*[.)]\s*[가-힣]|\s2\s*\.\s*[가-힣]", seg)
            return seg[: end.start() if end else 800].strip()[:800]
    return ""


def _signals(s, biz, stmt_cogs_rows, stmt_inv_rows, cogs_total, rc):
    cogs_rows = list(stmt_cogs_rows) + _rows_from_sections(s, biz, r"매출\s*원가|영업\s*비용|비용의\s*성격", ("D834300",))
    inv_rows = list(stmt_inv_rows) + _rows_from_sections(s, biz, r"재고\s*자산", ("D826380",))
    return ST.goods_signals(cogs_rows, inv_rows, cogs_total, rc)


def _goods_merch(sig, rc):
    """goods_signals 결과를 프로필 값으로 — 매출 구성을 못 읽어도 기능 대분류의 대체 신호로 남긴다."""
    if not sig or sig.get("merch_ratio") is None:
        return value(note="매출원가 내역·재고 구성에서 상품·제품을 못 찾음")
    vals = "; ".join(f"{k} {v:,.0f}" for k, v in sig["values"].items() if isinstance(v, (int, float)))
    return value(round(sig["merch_ratio"], 4), rcept_no=rc, account=sig["source"], note=vals)


def _mix(R, p, rows_mix, tinfo, rev, rc, listed, ctx, items_cfs=None, signals=None, ctx_problems=None):
    if not rows_mix:
        p["mix_coverage"] = value(note=tinfo.get("note", "매출 하위 행 없음"))
        return
    if listed and ctx_problems and any(not (len(r) > 4 and r[4]) for r in rows_mix):
        # 사업의 개요 추출 실패 — 모델에 넘기지 않고 매출 구성은 사람 확인
        why = "사업의 개요 추출 실패(" + "; ".join(ctx_problems) + ") — 사람 확인"
        tot = sum(r[1] for r in rows_mix)
        p["mix_coverage"] = value(tot / rev, rcept_no=rc, note=why) if rev else value(note=why)
        for k in RM.CATS:
            p["mix_" + k] = value(note=why)
        p["mix_coverage"]["evidence"]["rows"] = [{"label": r[0], "amount": r[1], "category": "", "reason": "분류 안 함(사업의 개요 추출 실패)"} for r in rows_mix]
        R.methods.add("분류 안 함(사업의 개요 추출 실패)")
        return
    cls, method = RM.classify(rows_mix, ctx, listed, R.upstage_key, R.solar_http, R.stat)
    R.methods.add(method)
    al = RM.allocate(rows_mix, cls, signals)
    sh, tot = al["shares"], al["total"]
    covs = {"별도": tot / rev} if rev else {}
    if listed and items_cfs and (not covs or not (0.8 <= covs["별도"] <= 1.2)):
        d = R.dc.get("fnlttSinglAcntAll.json", {"corp_code": items_cfs[0], "bsns_year": str(items_cfs[1]), "reprt_code": "11011", "fs_div": "CFS"})
        if d.get("status") == "000":
            rc_rev = ST.map_api_items(d["list"])["revenue"][0]
            if rc_rev:
                covs["연결"] = tot / rc_rev
    basis, cov = min(covs.items(), key=lambda kv: abs(kv[1] - 1)) if covs else (None, None)
    ok = cov is not None and 0.8 <= cov <= 1.2
    note = f"{method}; 기준 매출 {basis}; " + ";".join(f"{k}={v}" for k, v in tinfo.items() if k != "note") + (f"; {al['goods_alloc']}" if al["goods_alloc"] else "")
    p["mix_coverage"] = value(cov, rcept_no=rc, note=note) if cov is not None else value(note="매출 없음")
    for k in RM.CATS:
        if not ok:
            p["mix_" + k] = value(note=f"커버리지 {cov:.2f} 범위 밖" if cov is not None else "커버리지 없음")
        elif al["conflict"]:
            p["mix_" + k] = value(note=al["conflict"] + " — 사람 확인")
        elif k in al["unknown"]:
            p["mix_" + k] = value(note=al["goods_alloc"] + " — 사람 확인")
        else:
            src = "회계 기준 배분" if (k in ("product", "merchandise") and al["goods_alloc"].startswith("회계")) else method
            p["mix_" + k] = value(sh.get(k, 0.0), rcept_no=rc, note=src)
    ev = p["mix_coverage"]["evidence"]
    ev["rows"] = [{"label": r[0], "amount": r[1], "category": "deduction" if i in al["contra_rows"] else cls[i][0],
                   "reason": al["contra_rows"][i] if i in al["contra_rows"] else
                   ("회계 기준 배분(모델·규칙: 재화) " if cls[i][0] == RM.GOODS and al["goods_alloc"].startswith("회계") else "") + cls[i][1]}
                  for i, r in enumerate(rows_mix)]
    ev["accounting"] = signals or {}
    if al["conflict"]:
        ev["conflict"] = al["conflict"]
    if method == RM.METHOD_SOLAR:
        ev[SOL.AI_MARK_KEY] = SOL.AI_MARK_MIX
        R.ai_used = True


def _profile_unlisted(R, corp, name, code, rows, parsed, docs, last):
    p = empty_profile(company_id=corp, company_name=name, listed=False, industry_code=code, year=last["year"], fs_basis=last["fs_div"], rcept_no=last["rcept_no"])
    s, af = parsed[last["rcept_no"]]
    col = 0 if docs.get(last["year"]) == last["rcept_no"] else 1
    bs, is_ = af["bs"], af["is"]
    rev, ta, inv = last["revenue"], last["total_assets"], last["inventory"]
    rc = last["rcept_no"]
    has_bs = bool(bs)
    p["inv_to_sales"] = value(_ratio(inv, rev), rcept_no=rc, account="재고자산/매출액") if inv is not None and rev else (
        value(0.0, STATUS_NONE, rcept_no=rc, note="재무상태표에 재고 계정 없음") if has_bs and not any("재고" in l for l, c, pr in bs) else value())
    ppe = ST.row_value(bs, r"^유형자산$", col)
    intang = ST.row_value(bs, r"^무형자산$", col)
    p["ppe_ratio"] = value(_ratio(ppe, ta), rcept_no=rc, account="유형자산/자산총계") if ppe is not None and ta else value()
    p["intang_ratio"] = value(_ratio(intang, ta), rcept_no=rc, account="무형자산/자산총계") if intang is not None and ta else (
        value(0.0, STATUS_NONE, rcept_no=rc, note="재무상태표에 무형자산 계정 없음") if has_bs else value())
    p["ar_to_sales"] = value(_ratio(last["receivables"], rev), rcept_no=rc, account="매출채권/매출액") if last["receivables"] is not None and rev else value()
    if rev and None not in (last["receivables"], last["payables"]):
        p["wc_ratio"] = value(((last["receivables"] or 0) + (inv or 0) - (last["payables"] or 0)) / rev, rcept_no=rc, account="(매출채권+재고-매입채무)/매출액")
    sga = is_ + _rows_from_sections(s, False, r"판매비\s*와?\s*(일반)?관리비|판매비및관리비", ("D834310",))
    sga_detail = any(re.match(r"^(급여|복리후생비|지급수수료|감가상각비)", l) for l, c, pr in sga)
    extra = {}
    for k, pat, fld, lab in (("rnd", RND, "rnd_ratio", "연구개발비"), ("adv", ADV, "advert_ratio", "광고선전비·판매촉진비")):
        v, acc = _find(sga, pat) if col == 0 else (None, "")
        extra[k] = v
        p[fld] = value(_ratio(v, rev), rcept_no=rc, account=acc) if v is not None and rev else (
            value(0.0, STATUS_NONE, rcept_no=rc, note=f"판관비 내역에 {lab} 계정 없음") if sga_detail and col == 0 else value(note="판관비 내역 못 찾음"))
    items_inv = ST.inventory_items(bs) or ST.inventory_items(_rows_from_sections(s, False, r"재고\s*자산", ("D826380",)))
    p["raw_material_inv"] = value(bool(items_inv & {"원재료", "재공품"}), rcept_no=rc, account="재고 구성: " + "|".join(sorted(items_inv))) if items_inv else (
        value(False, STATUS_NONE, note="재고 계정 없음") if p["inv_to_sales"]["status"] == STATUS_NONE else value(note="재고 구성 못 찾음"))
    extra["related_sales"] = ST.related_sales_detail(s, False, rev)
    p["related_sales_ratio"] = _related_cell(extra["related_sales"], rc)
    sig, st = ST.control_signals(s, False)
    p["control_signals"] = value(sig, rcept_no=rc, account=st) if sig is not None else value(note=st)
    extra["related_purchases"] = ST.related_purchases_detail(s, False, last.get("cogs"), rev)
    p["related_purchase_ratio"] = _related_cell(extra["related_purchases"], rc)
    p["related_note"] = _related_note_cell(s, False, extra, rc)
    p["related_amounts"] = _related_amounts_cell(extra, rev, rc)
    p["max_shareholder_pct"] = value(note="비상장 — OpenDART 최대주주 현황 API는 사업보고서 제출 회사만")
    op, osent = ST.owner_share(s)
    p["owner_pct"] = value(op, rcept_no=rc, sentence=osent, account="감사보고서 주석(주주 현황·지배기업)") if op is not None else value(note=osent)
    ctx = _context(s, False)
    p["business_desc"] = value(ctx[:1500], rcept_no=rc, account="감사보고서 주석 회사 개요") if ctx else value(note="회사 개요 못 찾음")
    p["sales_channel"] = value(status=STATUS_NONE, rcept_no=rc, note="감사보고서에는 '매출 및 수주상황' 절이 없음 — 계열사 경유 판매는 특수관계자 매출 비중으로 봄")
    mc = PRD.machinery(s)
    if mc["machinery_account"] == "불명":
        p["production"] = value(status=STATUS_UNKNOWN, rcept_no=rc, account="감사보고서 유형자산 주석", note=mc["evidence"])
    else:
        pv = {"machinery_account": mc["machinery_account"], "machinery_evidence": mc["evidence"]}
        note = "감사보고서에는 '원재료 및 생산설비' 절이 없어 기계장치 계정으로 봄"
        if mc["machinery_account"] == "있음":
            if col == 0:
                cst = PRD.machinery_cost(s)   # 취득원가(상각 전) — 상각은 원가 배분일 뿐 설비는 처분 전까지 남음
                pv["machinery_cost"] = cst["machinery_cost"]
                pv["machinery_cost_evidence"] = cst["evidence"]
                pv["machinery_cost_to_sales"] = (round(cst["machinery_cost"] / rev, 4)
                                                 if cst["machinery_cost"] is not None and rev else None)
            else:
                note += " — 마지막 연도 감사보고서가 없어(다음 해 보고서 전기 열) 기계장치 취득원가는 읽지 않음"
        p["production"] = value(pv, rcept_no=rc, account="감사보고서 유형자산 주석·재무상태표", note=note)
    if col == 0:
        sig = _signals(s, False, is_, bs, last.get("cogs"), rc)
        p["goods_merch_ratio"] = _goods_merch(sig, rc)
        _mix(R, p, RM.unlisted_rows(is_), {}, rev, rc, False, ctx or f"{name} 업종코드 {code}", signals=sig)
    else:
        p["mix_coverage"] = value(note="마지막 연도 감사보고서 없음(다음 해 보고서 전기 열) — 매출 구성 생략")
    return p, extra


def _unchecked(rest, IX, prefixes):
    """limit에 닿은 뒤 확인하지 않은 회사 세기 — 색인만 보고(호출 없음) 업종 코드·법인구분이 맞는 수와 색인에 없는 수."""
    n = hit = unknown = 0
    for kind, pool in rest:
        for c in pool:
            n += 1
            ix = IX.get(c["corp_code"])
            if not ix:
                unknown += 1
                continue
            cls = ix.get("c")
            if (kind == "상장" and cls not in ("Y", "K", "N")) or (kind == "비상장" and cls != "E"):
                continue
            if _match_industry(ix.get("i"), prefixes):
                hit += 1
    return {"확인_안_한_회사_수": n, "그중_업종_코드_맞음_색인기준": hit, "그중_색인_없음": unknown}


FUNCTION_OPTS = ("제조", "유통", "도매", "소매", "서비스")
FUNCTION_ALIAS = {"판매": "유통", "용역": "서비스"}
PLAN_MAX_CODES = 15
PLAN_BASIS = ("후보는 분석대상의 기능에 맞는 분류에서 찾음 — 비교가능성은 사업활동의 기능·자산·위험과 재화의 종류로 보고(국제조세조정에 관한 법률 시행령 제14조제2항), "
              "잠재 비교대상의 핵심 특성은 분석대상 거래의 기능 분석에서 정함(OECD 이전가격지침 3.4의 7단계). 분류표는 한국표준산업분류 11차")


def function_plan(tested_function, industry_codes=None, product_keywords=None):
    """분석대상 기능·제품군 → 후보를 찾을 분류. 반환 (쓸 코드 목록, 설명 dict).
    입력 코드 가운데 기능이 다른 분류(예: 판매 자회사인데 제조업 코드)는 빼고 이유를 적는다. product_keywords를 주면 그 낱말이 이름에 든
    같은 기능의 세세분류를 더한다. 어느 쪽도 남지 않으면 ValueError."""
    f = FUNCTION_ALIAS.get(str(tested_function).strip(), str(tested_function).strip())
    if f not in FUNCTION_OPTS:
        raise ValueError(f"tested_function은 {FUNCTION_OPTS} 중 하나(판매는 유통, 용역은 서비스로 읽음)")
    lo_hi = KS.FUNCTION_RANGE.get(f)
    scope = f"한국표준산업분류 중분류 {lo_hi[0]}~{lo_hi[1]}" if lo_hi[0] != lo_hi[1] else f"한국표준산업분류 중분류 {lo_hi[0]}"
    used, dropped, seen = [], [], set()
    for c in industry_codes or []:
        p_ = str(c).strip().upper().lstrip("C") or str(c).strip().upper()
        if p_ in seen:                                     # 같은 코드를 두 번 넣어도 한 번만
            continue
        d_ = KS.describe(p_)
        ok = KS.in_function(p_, f)                         # 앞 두 자리(중분류)로 봄 — 11차 분류표에 없는 코드(10차 코드 등)도 같은 방식으로 가름
        name_ = (d_ or {}).get("name") or ""
        if ok is None:                                     # 대분류 글자(G 등)나 한 자리 — 한 대분류 안에 기능이 섞여 있어(G는 도매와 소매) 가를 수 없음
            dropped.append({"code": p_, "name": name_, "이유": f"두 자리(중분류)보다 넓은 코드 — 기능을 가를 수 없어 뺌. {scope} 안의 코드를 넣으세요"})
        elif d_ is not None and d_.get("level") == "10차 코드":   # 실제 검색은 연계표의 11차 코드로 나가므로 그 코드마다 기능을 확인
            seen.add(p_)
            for n_ in d_["11차"]:
                if KS.in_function(n_["code"], f):
                    if n_["code"] not in seen:
                        used.append({"code": n_["code"], "name": n_["name"], "이유": f"10차 코드 {p_}의 11차 연계 코드 — 분석대상 기능({f})과 같은 분류"}); seen.add(n_["code"])
                else:
                    dropped.append({"code": n_["code"], "name": n_["name"], "이유": f"10차 코드 {p_}의 11차 연계 코드이나 {KS.function_of(n_['code'])} 분류 — 분석대상 기능({f}, {scope})과 달라 뺌"})
        elif d_ is None:
            if ok:
                used.append({"code": p_, "name": name_, "이유": f"입력한 코드 — 11차 분류표에 없어 앞 두 자리로만 기능({f})을 확인"}); seen.add(p_)
            else:
                dropped.append({"code": p_, "name": name_, "이유": f"앞 두 자리가 {KS.function_of(p_)} 분류 — 분석대상 기능({f}, {scope})과 달라 뺌(11차 분류표에 없는 코드)"})
        elif ok is False:
            dropped.append({"code": p_, "name": d_["name"], "이유": f"{KS.function_of(p_)} 분류 — 분석대상 기능({f}, {scope})과 달라 뺌. 이 분류의 회사는 기능이 달라 선별에서 대부분 빠짐"})
        elif p_ not in seen:
            used.append({"code": p_, "name": d_["name"], "이유": f"입력한 코드 — 분석대상 기능({f})과 같은 분류"}); seen.add(p_)
    cut = 0
    for kw in [str(k).strip() for k in (product_keywords or []) if str(k).strip()]:
        for it in KS.search(kw, level="세세분류", limit=500):
            if not KS.in_function(it["code"], f) or it["code"] in seen or any(it["code"].startswith(u["code"]) for u in used):
                continue
            if len(used) >= PLAN_MAX_CODES:
                cut += 1; continue
            used.append({"code": it["code"], "name": it["name"], "이유": f"분류 이름에 '{kw}' — 분석대상 기능({f})과 같은 분류"}); seen.add(it["code"])
    if not used:
        raise ValueError(f"분석대상 기능({f})에 맞는 분류가 남지 않음 — 뺀 코드: {[d['code'] for d in dropped]}. product_keywords에 제품군 낱말(예: ['기계'])을 주거나 "
                         f"ksic_lookup으로 {scope} 안의 코드를 찾아 industry_codes에 넣으세요")
    plan = {"분석대상_기능": f, "찾는_범위": scope, "쓴_분류": used, "뺀_분류": dropped, "근거": PLAN_BASIS,
            "읽는 법": "쓴_분류에서만 후보를 찾음. 뺀_분류를 그래도 보려면 tested_function을 비우고 다시 부름. 같은 기능 안에서 품목·거래단계가 맞는지는 앞 단계 정성 검토와 선별이 봄"}
    if cut:
        plan["잘림"] = f"낱말에 걸린 분류 {cut}개는 넣지 않음(한 번에 {PLAN_MAX_CODES}개까지) — 낱말을 좁히거나 industry_codes로 직접 지정"
    return [u["code"] for u in used], plan


def run(industry_codes=None, years=None, listed="둘 다", revenue_min=None, revenue_max=None, limit=30, fs_pref="별도",
        unlisted_window=None, max_calls=300, client=None, solar_http=None, upstage_key=None, build_index_only=False,
        short_code_keywords=None, short_code_subclass="표시만", max_solar_calls=None, as_of=None, tested_function=None, product_keywords=None):
    """반환 {'결과': ..., '근거': [...], '주의': [...]} 또는 키 없음 안내."""
    plan = None
    if tested_function:
        industry_codes, plan = function_plan(tested_function, industry_codes, product_keywords)
    elif product_keywords:
        raise ValueError("product_keywords는 tested_function(분석대상 기능)과 함께 줍니다 — 낱말만으로는 제조·도매·소매 가운데 어느 분류에서 찾을지 정할 수 없음")
    key = os.environ.get(KEY_ENV, "")
    if client is None and not key:
        return {"결과": {"상태": "꺼짐 — OpenDART 인증키 없음", "안내": KEY_GUIDE}, "근거": [], "주의": ["이 도구만 꺼지고 다른 도구는 그대로 씁니다."]}
    if listed not in LISTED_OPTS:
        raise ValueError(f"listed는 {LISTED_OPTS} 중 하나")
    if not industry_codes or not years:
        raise ValueError("industry_codes와 years가 필요합니다")
    limit = max(1, min(int(limit), LIMIT_MAX))
    years = sorted({int(y) for y in years})
    prefixes = [str(c).strip().upper().lstrip("C") for c in industry_codes]
    code_info, v10_notes = [], []
    for p_ in list(prefixes):
        d_ = KS.describe(p_)
        if d_ is None:
            raise ValueError(f"업종 코드 '{p_}'는 한국표준산업분류(11차·10차)에 없습니다 — ksic_lookup에 업종 이름(예: '화장품')을 넣어 코드를 찾으세요")
        if d_["level"] == "10차 코드":   # OpenDART는 11차 코드 — 10차 코드는 구·신 연계표로 바꿔 찾음
            new_ = [x["code"] for x in d_["11차"]]
            prefixes = [x for x in prefixes if x != p_] + [n for n in new_ if n not in prefixes]
            v10_notes.append(f"{p_}(10차) → {', '.join(x['code'] + ' ' + x['name'] for x in d_['11차'])}(11차)")
            code_info += [{"code": x["code"], "name": x["name"], "10차_입력": p_} for x in d_["11차"]]
        else:
            code_info.append({"code": p_, "name": d_["name"], "level": d_["level"]})
    kws = [str(k).strip() for k in (short_code_keywords or []) if str(k).strip()]
    if short_code_subclass not in SUBCLASS_OPTS:
        raise ValueError(f"short_code_subclass는 {SUBCLASS_OPTS} 중 하나")
    short_drop, sub_other, sub_unsure = [], [], []
    dc = client or DartClient(key=key, max_calls=max_calls)
    up_key = upstage_key if upstage_key is not None else os.environ.get("UPSTAGE_API_KEY", "")
    if as_of is not None:
        as_of = min(date.fromisoformat(as_of), kst.today())
    R = _Run(dc, up_key, solar_http, as_of)
    solar_cap = SOL.set_cap(R.stat, max_solar_calls)       # 매출 분류·세분류 판정이 함께 쓰는 실행당 Solar 호출 상한(캐시에서 읽는 것은 세지 않음)
    IX = CorpIndex()
    found, cand_rows, profiles, stop, skipped, short = [], [], [], None, [], []
    prog = {"left": None}
    pools = []
    cut = None       # 후보 수 상한(limit)에 닿아 확인하지 않고 남긴 회사 — 처음 닿은 자리에서 한 번만 셈
    pool_cut = False
    future_windows = []
    try:
        corps = _corp_list(dc)
        if listed in ("상장", "둘 다"):
            pools.append(("상장", sorted((c for c in corps if c["stock_code"]), key=lambda c: c["corp_code"])))
        if listed in ("비상장", "둘 다"):
            if unlisted_window:
                windows = [unlisted_window]
            elif as_of is not None:
                windows = [(f"{year + 1}0101", f"{year + 1}1231") for year in reversed(years)]
            else:
                y = max(years) + 1
                windows = [(f"{y}0301", f"{y}0331")]
            unlisted_pool = {}
            for bgn, end in windows:
                if as_of is not None and end > as_of.strftime("%Y%m%d"):
                    future_windows.append(f"{bgn}~{end}")
                for corp in IX.pool(dc, bgn, end, as_of):
                    unlisted_pool.setdefault(corp["corp_code"], corp)
                if IX.cut:
                    pool_cut = True
                    break
            pools.append(("비상장", list(unlisted_pool.values())))
            if pool_cut:
                raise DartStop(IX.cut)
        for pi, (kind, pool) in enumerate(pools):
            # 색인에 있는 회사부터(업종을 색인으로 먼저 거름), 그다음 색인에 없는 회사(기업개황을 불러 색인에 쌓음)
            ordered = [c for c in pool if IX.get(c["corp_code"])] + [c for c in pool if not IX.get(c["corp_code"])]
            for ci, c in enumerate(ordered):
                prog["left"] = sum(1 for x in ordered[ci:] if not IX.get(x["corp_code"])) + sum(
                    1 for p_ in pools[pi + 1:] for x in p_[1] if not IX.get(x["corp_code"]))
                if len(found) >= limit and not build_index_only:
                    if cut is None:
                        cut = _unchecked([(kind, ordered[ci:])] + pools[pi + 1:], IX, prefixes)
                    break
                ix = IX.get(c["corp_code"])
                if ix:
                    info = {"status": "000", "corp_name": ix["n"], "induty_code": ix["i"], "acc_mt": ix["a"], "corp_cls": ix["c"]}
                else:
                    info = dc.get("company.json", {"corp_code": c["corp_code"]})
                    if info.get("status") == "000":
                        IX.put(c["corp_code"], info)
                if info.get("status") != "000" or build_index_only:
                    continue
                cls = info.get("corp_cls")
                if (kind == "상장" and cls not in ("Y", "K", "N")) or (kind == "비상장" and cls != "E"):
                    continue
                mt = _match_industry(info.get("induty_code"), prefixes)
                if not mt:
                    continue
                res = _one(R, kind, c["corp_code"], info, years, fs_pref, revenue_min, revenue_max)
                if res is None:
                    continue
                if isinstance(res, str):
                    skipped.append({"company_id": c["corp_code"], "company_name": info.get("corp_name"), "사유": res})
                    continue
                rows, prof = res
                if mt == "short":
                    reg_ = KS.item(info.get("induty_code") or "")
                    ent = {"company_id": c["corp_code"], "company_name": info.get("corp_name"), "industry_code": info.get("induty_code"),
                           "등록코드_이름": reg_["name"] if reg_ else None}
                    if kws:
                        ent["설명_일치어"] = _kw_hits(prof, kws)
                        if not ent["설명_일치어"] and _unreadable(prof):
                            ent["설명_확인"] = "원문 읽기 실패 — 낱말을 확인하지 못해 빼지 않음"
                        elif not ent["설명_일치어"]:
                            short_drop.append({**ent, "사유": "등록 업종 코드가 입력보다 짧고 사업 설명에 short_code_keywords 낱말이 없음",
                                               "rcept_no": prof.get("rcept_no")})
                            continue
                    elif short_code_subclass != "끔":       # 낱말을 주지 않았으면 분류표의 형제 항목으로 세분류를 가름
                        jd = SUB.judge(prof, info.get("induty_code") or "", prefixes, up_key, solar_http, R.stat)
                        ent.update({"판정": jd["판정"], "판정_세분류": jd["세분류"], "근거_문장": jd["근거_문장"], "사유": jd["사유"],
                                    "rcept_no": prof.get("rcept_no")})
                        if jd.get("확인_안_된_인용"):
                            ent["확인_안_된_인용"] = jd["확인_안_된_인용"]
                        if jd.get(SOL.AI_MARK_KEY):
                            ent[SOL.AI_MARK_KEY] = jd[SOL.AI_MARK_KEY]
                            R.ai_used = True
                        if jd["판정"] == SUB.OTHER:
                            sub_other.append(ent)
                            if short_code_subclass == "거름":
                                continue
                        elif jd["판정"] == SUB.UNSURE:
                            sub_unsure.append(ent)
                    short.append(ent)
                found.append(c["corp_code"])
                cand_rows += rows
                profiles.append(prof)
    except DartStop as e:
        stop = mask(str(e), key)
    IX.save()
    if stop and listed in ("비상장", "둘 다") and not any(k == "비상장" for k, _ in pools):
        pool_cut = True
    if stop and prog["left"] is None:
        prog["left"] = sum(1 for _, pool in pools for c in pool if not IX.get(c["corp_code"]))
    ix_n = ix_N = 0
    for kind, pool in pools:
        a, b = IX.progress(pool)
        ix_n, ix_N = ix_n + a, ix_N + b
    index_complete = bool(ix_N and ix_n == ix_N and not pool_cut)
    method = sorted(R.methods)
    low_acc = any("정확도 낮음" in m for m in method)
    result = {
        **({"기능_기준_분류": plan} if plan else {}),
        "후보_수": len(found),
        "후보_행": cand_rows,
        "후보_프로필": profiles,
        "제외_목록": skipped[:50],
        "제외_목록_전체_수": len(skipped),
        "잘림": {"후보_수_상한": limit, "잘림": bool(cut and cut["확인_안_한_회사_수"]), **(cut or {"확인_안_한_회사_수": 0, "그중_업종_코드_맞음_색인기준": 0, "그중_색인_없음": 0}),
                 "순서": "상장 먼저, 그 안에서는 회사 고유번호 순 — 매출 크기·유사도 순이 아님"},
        "업종_짧은코드_포함": short,
        "업종_짧은코드_설명불일치": short_drop,
        "업종_짧은코드_다른세분류": sub_other,
        "업종_짧은코드_확인필요": sub_unsure,
        "매출_분류_방법": method or ["매출 행 없음"],
        "정확도_낮음": low_acc,
        "호출": {"OpenDART_실호출": dc.calls, "OpenDART_캐시": dc.cache_hits, "Solar_실호출": R.stat.get("solar_calls", 0),
                 "Solar_캐시": R.stat.get("solar_cached", 0), "Solar_상한": solar_cap, "Solar_상한으로_건너뜀": R.stat.get("solar_capped", 0), "오류": [mask(x, key) for x in dc.errors[:10]] + [mask(x, key) for x in R.stat.get("solar_errors", [])[:5]]},
        "멈춤": stop or "",
        "남은_회사_수": (prog["left"] if stop else 0),
        "이어서": ("같은 입력으로 다시 부르면 캐시에 쌓인 결과는 다시 부르지 않고 남은 회사부터 이어서 계속합니다."
                   + (" 비상장 공시 목록을 모으는 중에 멈춰 아직 찾지 못한 회사는 남은 수에서 빠져 있습니다." if pool_cut else "") if stop else ""),
        "입력": {"industry_codes": prefixes, "years": years, "listed": listed, "revenue_min": revenue_min, "revenue_max": revenue_max, "limit": limit,
                 "fs_pref": fs_pref, "build_index_only": build_index_only, "short_code_keywords": kws,
                 "short_code_subclass": ("낱말 방식(short_code_keywords)을 써서 적용 안 함" if kws else short_code_subclass), "업종_이름": code_info},
        "색인": {"버전": IX.data["version"], "갱신": IX.data["updated"], "색인된_회사": len(IX.data["corps"]),
                 "모집단_색인": f"{ix_n}/{ix_N}", "완료": index_complete, "비상장_모집단_일수": len(IX.data["days"]),
                 "안내": ("" if index_complete else f"색인 {ix_n}/{ix_N} — 같은 입력으로 다시 부르면 이어서 계속(하루 상한 KR_COMPARABLES_DAILY_CAP 안에서)")},
    }
    if build_index_only:
        result["후보_수"] = 0
    notes = ["후보 프로필은 숫자 신호와 근거(접수번호·계정)입니다 — 비교대상 적정성 판단은 kr_comparable_profile_compare·사람 검토로.",
             "값 상태: 확보 / 불명-없음(원문에 계정 없음 → 0으로 봄) / 불명-못찾음(0인지 모름).",
             "비상장 최대주주 지분은 OpenDART API로 얻을 수 없어 불명 — 감사보고서 주석의 주주 현황을 사람이 확인."]
    if as_of is not None:
        result["입력"]["as_of"] = as_of.isoformat()
    if future_windows:
        notes.append(f"비상장 감사보고서 접수 기간 {', '.join(future_windows)} 중 {as_of} 이후는 접수 전입니다.")
    if low_acc:
        notes.append(UPSTAGE_GUIDE)
    if v10_notes:
        notes.append("입력 업종 코드 중 10차 코드를 11차로 바꿔 찾음(OpenDART 등록 코드는 11차): " + "; ".join(v10_notes))
    if kws and short_code_subclass != "끔":
        notes.append("short_code_keywords를 주어 낱말 방식으로만 걸렀습니다 — 분류표 세분류 판정(short_code_subclass)은 하지 않음. 세분류 판정을 쓰려면 short_code_keywords를 비우세요.")
    n_short = len(short) + (len(sub_other) if short_code_subclass == "거름" else 0)
    if n_short and not kws and short_code_subclass == "끔":
        notes.append(f"등록 업종 코드가 입력보다 짧은 후보 {len(short)}개(업종_짧은코드_포함) — 세분류가 달라도 들어옴(예: '204' 기타 화학제품은 화장품·계면활성제·전자재료를 모두 포함). "
                     "short_code_subclass를 '표시만'(판정만 붙임)·'거름'(다른 세분류는 뺌)으로 두거나 short_code_keywords에 품목 낱말(예: ['화장품'])을 주면 가름.")
    if n_short and not kws and short_code_subclass != "끔":
        n_in = sum(1 for e in short if e.get("판정") == SUB.IN)
        act = "후보에서 빼고" if short_code_subclass == "거름" else "빼지 않고(후보 그대로)"
        notes.append(f"등록 업종 코드가 입력보다 짧은 후보 {n_short}개(세분류가 달라도 들어옴)에 한국표준산업분류 형제 항목 판정을 붙였습니다(Solar, 사업 설명·매출 행 이름만 보고 근거 인용이 원문에 있는지 확인): "
                     f"입력 세분류 {n_in}개, 다른 세분류 {len(sub_other)}개는 {act} 업종_짧은코드_다른세분류에 적음, 확인 필요 {len(sub_unsure)}개는 업종_짧은코드_확인필요에 적음.")
        notes.append("세분류 판정은 참고용입니다 — 업종에 따라 정확도가 크게 다르고(품목이 뚜렷이 다른 분류는 잘 가르지만 공정 단계로 나뉘거나 '기타' 항목이 큰 분류는 자주 틀림) 등록 코드가 주된 사업과 어긋난 회사도 있습니다. "
                     "근거 문장을 보고 사람이 고르세요. 다른 세분류를 자동으로 빼려면 short_code_subclass='거름'(뺀 목록은 남음)"
                     + (", 낱말로 거르려면 short_code_keywords." if short_code_subclass != "거름" else "."))
        if not up_key:
            notes.append("UPSTAGE_API_KEY가 없어 짧은 코드 후보의 세분류를 가르지 못했습니다 — 모두 '확인 필요'로 남김.")
    if R.stat.get("solar_capped"):
        notes.append(f"Solar 호출 상한({solar_cap}회)에 닿아 {R.stat['solar_capped']}건을 부르지 않았습니다 — 그 후보의 매출 분류는 규칙으로만 했고 세분류 판정은 '확인 필요'로 남김. "
                     "같은 입력으로 다시 부르면 캐시로 이어서 판정합니다(상한은 max_solar_calls).")
    if cut and cut["확인_안_한_회사_수"]:
        notes.append(f"후보 수 상한(limit {limit})에 닿아 모집단의 회사 {cut['확인_안_한_회사_수']}곳을 확인하지 않았습니다 — 그중 업종 코드가 맞는 회사 {cut['그중_업종_코드_맞음_색인기준']}곳(색인 기준, 재무·매출 범위는 보지 않은 수), "
                     f"색인에 없어 업종을 모르는 회사 {cut['그중_색인_없음']}곳. 이 결과는 업종 전체가 아니라 회사 고유번호 순으로 앞에서 {limit}곳입니다. "
                     f"limit을 올리거나(최대 {LIMIT_MAX}) 업종 코드·매출 범위를 좁혀 나눠 부르세요.")
    if len(skipped) > 50:
        notes.append(f"제외_목록은 {len(skipped)}건 중 앞 50건만 실었습니다(제외_목록_전체_수).")
    if short_drop:
        notes.append(f"짧은 코드 후보 {len(short_drop)}개를 사업 설명 낱말 불일치로 뺌(업종_짧은코드_설명불일치) — 글자 일치만 본 것이라 사람이 목록을 훑어 되살릴 수 있음.")
    if R.read_failed:
        notes.append(f"원문 읽기 실패: 공시 {len(R.read_failed)}건({', '.join(R.read_failed[:10])}{' 외' if len(R.read_failed) > 10 else ''})을 선언된 인코딩으로 풀 수 없어 "
                     "상장사는 그 보고서의 사업 설명·매출 구성·특수관계 표를, 비상장사는 그 감사보고서의 재무 행을 읽지 못했습니다(빠진 해는 그 회사 행의 changed_cells, 다 빠진 회사는 제외_목록 사유에 적음). "
                     "그 칸의 '못 찾음'은 원문에 없다는 뜻이 아닙니다 — 전자공시 원문을 직접 확인하세요.")
    if stop:
        left = "알 수 없음(후보 목록을 만드는 중 멈춤)" if prog["left"] is None else f"{prog['left']}개"
        notes.append(f"멈춤: {stop} — 아직 확인하지 않은 회사 {left}. 같은 입력으로 다시 부르면 이어서 계속합니다.")
    basis = ["OpenDART 개발가이드(공시정보·정기보고서 주요정보·재무정보·공시서류원본파일)", "국조법 시행령 제2조②(특수관계 — 지분 50%)",
             "국조칙 비교가능성 분석요소 — 기능·자산·위험(프로필 지표는 판단 보조)"]
    out = {"결과": result, "근거": basis, "주의": notes}
    return SOL.add_ai_mark(out) if R.ai_used else out


def _one(R, kind, corp, info, years, fs_pref, rmin, rmax):
    name, code = info.get("corp_name"), info.get("induty_code")
    if kind == "상장":
        rows, fin_items = R.listed(corp, info, years, fs_pref)
        parsed = docs = None
    else:
        rows, parsed, docs = R.unlisted(corp, years)
    if not rows:
        bad = R.read_failed_years.get(corp)
        if bad:
            return f"공시 원문 읽기 실패({', '.join(dict.fromkeys(rc for _, rc in bad))}) — 재무 자료가 없는 것이 아니라 읽지 못함"
        return "재무 자료 없음"
    last = max(rows, key=lambda r: r["year"])
    rev = last.get("revenue")
    if rmin is not None and (rev is None or rev < rmin):
        return f"매출 {rev} < 하한"
    if rmax is not None and (rev is None or rev > rmax):
        return f"매출 {rev} > 상한"
    if kind == "상장":
        prof, extra = _profile_listed(R, corp, name, code, rows, fin_items, last, f"{name} 업종코드 {code}")
    else:
        prof, extra = _profile_unlisted(R, corp, name, code, rows, parsed, docs, last)
    prof["major_label"] = None
    with_op = [r for r in rows if r.get("operating_profit") is not None]
    k = sum(1 for r in with_op if r["operating_profit"] < 0)
    opx = last.get("opex")
    prof["sga_ratio"] = value(_ratio(opx, rev), rcept_no=last.get("rcept_no"), account="판매비와관리비/매출액") if opx is not None and rev else value(note="판관비 못 읽음")
    prof["loss_years"] = value(k, rcept_no=last.get("rcept_no"), account="영업이익",
                               note=f"분석 연도 {len(with_op)}년 중 {k}년 영업손실") if with_op else value(note="영업이익 자료 없음")
    out = []
    ms, okind, oname = owner_cells(prof)
    cn = control_note((prof.get("control_signals") or {}).get("value"))
    fn = function_cells(prof)
    gaps = gap_cells(prof)
    for r in rows:
        is_last = r["year"] == last["year"]
        out.append({"company_id": corp, "company_name": name, "country": "KR", "industry_code": code, "currency": "KRW",
                    **{k: r.get(k) for k in ("year", "revenue", "cogs", "opex", "operating_profit", "total_assets", "inventory", "receivables", "payables", "rcept_no", "fs_div", "changed_cells")},
                    "rnd_expense": expense_cell(prof, "rnd_ratio", extra.get("rnd")) if is_last else None,
                    "advertising_expense": expense_cell(prof, "advert_ratio", extra.get("adv")) if is_last else None,
                    "related_party_revenue": related_amount(extra.get("related_sales"), r) if is_last else None,
                    "related_party_purchase": related_amount(extra.get("related_purchases"), r) if is_last else None,
                    **{k: None for k in REL_OTHER_COLS},     # 그 밖의 수익·비용(외주비·수수료 등) — 도구가 읽지 않음. 주석 원문(related_note)을 모델이 읽어 조문 MCP를 거쳐 넣음
                    "max_shareholder_pct": ms, "owner_kind": okind, "owner_name": oname, "control_note": cn, **fn, **({"data_gaps": gaps} if gaps else {})})
    return out, prof


GAP_CELLS = (("related_party_revenue", "related_sales_ratio"), ("related_party_purchase", "related_purchase_ratio"), ("relevant_segment_share", "mix_coverage"),
             ("rnd_expense", "rnd_ratio"), ("advertising_expense", "advert_ratio"), ("max_shareholder_pct", "owner_pct"))


REL_OTHER_UNREAD = "그 밖의 수익·비용(외주비·지급수수료·로열티·임차료 등)은 도구가 읽지 않음 — 주석 원문(related_note)을 실음"


def gap_cells(prof):
    """프로필 → 후보 행의 data_gaps: 공시에서 값을 못 읽은 칸과 그 까닭(예: '특수관계자 절 못 찾음', '매출 열 못 찾음'). 선별(tp_comparable_screen)이 미확인 회사의
    막는 사유에 '공개 자료에 없음'인지 '있으나 읽지 못함'인지 나눠 적는 데 쓴다. 특수관계 그 밖의 수익·비용(related_party_other)은 도구가 읽지 않으므로
    늘 까닭을 적는다 — 주석 절이 없으면 '특수관계자 절 못 찾음', 있으면 '도구가 읽지 않음'(모델이 원문을 읽어 넣으면 이 칸이 빠짐)."""
    out = {}
    for col, key in GAP_CELLS:
        cell = prof.get(key) or {}
        if cell.get("value") is None and cell.get("note") and not (key == "owner_pct" and (prof.get("max_shareholder_pct") or {}).get("value") is not None):
            out[col] = str(cell["note"])[:80]
    rn = prof.get("related_note") or {}
    if rn.get("value") is not None:
        out["related_party_other"] = REL_OTHER_UNREAD
    elif rn.get("note"):
        out["related_party_other"] = str(rn["note"])[:80]
    return out


def expense_cell(prof, key, amount):
    """연구개발비·광고선전비 금액. 판관비 내역은 읽었는데 그 계정이 없는 회사(프로필 값 0, 상태 '해당없음')는 0원으로 싣는다 —
    비워 두면 선별이 '자료 없음(미확인)'으로 읽는다. 판관비 내역을 못 찾은 회사는 그대로 비움."""
    if amount is not None:
        return amount
    cell = prof.get(key) or {}
    return 0 if cell.get("status") == STATUS_NONE and cell.get("value") == 0 else None


def owner_cells(prof):
    """프로필 → 후보 행의 (최대주주 지분율 %, 법인·개인·자기주식·모름, 주주 이름). 상장은 최대주주 현황, 비상장은 감사보고서 주석에서 읽은 owner_pct —
    읽어 둔 지분을 선별(tp_comparable_screen)로 넘긴다(2026-12-25: 비상장은 읽고도 넘기지 않았음). 자기주식 칸은 지분율을 넘기지 않고 '자기주식'만 알린다."""
    ms_cell = prof.get("max_shareholder_pct") or {}
    if ms_cell.get("value") is not None:
        name = (ms_cell.get("evidence") or {}).get("sentence")
        return ms_cell["value"], (ST.owner_kind(f"주주 표: {name} {ms_cell['value']:g}%") if name else "모름"), name
    op = prof.get("owner_pct") or {}
    if op.get("value") is None:
        return None, None, None
    sent = (op.get("evidence") or {}).get("sentence") or ""
    kind = ST.owner_kind(sent)
    m = re.match(r"^주주 표:\s*(.*?)\s*\d{1,3}(?:\.\d+)?%$", sent)
    name = (m.group(1) if m else sent)[:60] or None
    if kind == "모름" and _OWNER_REP_REL.search(sent) and (why := _no_corp_owner(prof)):
        kind, name = "개인", f"{_OWNER_REP_REL.search(sent).group(0)} ({why})"
    return (None if kind == "자기주식" else op["value"]), kind, name


# '대표이사 및 특수관계자가 100% 소유'처럼 이름 없이 대표이사와 그 특수관계자가 가진 회사(2026-12-26) — 감사보고서 주석의 특수관계자 현황에
# 회사를 지배하거나 지분을 가진 법인(지배기업·최대주주·주주 법인)이 없으면 그 특수관계자는 개인으로 추론. 현황 표가 없거나 잘렸으면 추론하지 않음.
_OWNER_REP_REL = re.compile(r"대표이사\s*(?:및|와|과|외)\s*(?:그\s*)?(?:특수관계자|특수관계인|가족)")
_REL_ROSTER = re.compile(r"특수관계자\s*현황|특수관계자의\s*(?:명칭|내역)|특수관계자명|특수관계\s*구분")
_REL_OWNER_WORD = re.compile(r"지배|최상위|모회사|모기업|상위\s*회사|지주|최대주주|주주|유의적|투자자|그룹|계열")


def _no_corp_owner(prof):
    note = (prof.get("related_note") or {}).get("value") or {}
    text = str(note.get("text") or "") if isinstance(note, dict) else ""
    if not text or (isinstance(note, dict) and note.get("truncated")) or not _REL_ROSTER.search(text):
        return ""
    i = _REL_ROSTER.search(text).start()                  # 현황 제목 뒤에 '이름 | 구분' 표 행이 실제로 있어야 함(문장만 있고 표가 비었으면 추론하지 않음)
    rows, started = [], False
    for ln in text[i:].split("\n")[1:40]:                # 현황 표 — 제목 바로 뒤에서 시작해 이어진 '|' 행만(뒤 문단의 거래 표는 현황이 아님)
        t = ln.strip()
        if not t or (not started and "단위" in t):         # 빈 줄·제목 바로 뒤 단위 줄은 건너뜀
            continue
        if "|" not in t:
            if not started or re.match(r"^\(?\s*\d{1,2}\s*[).]|^[①-⑳]|^[가-하]\s*[.)]", t) or "거래" in t:
                break                                     # 표가 시작하지 않았거나 다음 문단(번호 소제목·거래) — 멈춤
            continue                                      # 표 안의 묶음 소제목('[지배기업]' 같은)은 건너뜀
        started = True
        if not _REL_ROSTER.search(t):
            rows.append(t)
    if not rows:
        return ""
    for ln in text.split("\n"):
        if _REL_OWNER_WORD.search(ln) and ST._OWNER_CORP.search(ln):
            return ""
    for ln in rows:                                       # 현황 표의 법인 행은 종속·관계·공동기업(회사가 지분을 가진 쪽)일 때만 넘어감 — '기타특수관계자' 법인 등은 지분을 가졌을 수 있어 추론하지 않음
        if ST._OWNER_CORP.search(ln) and not re.search(r"종속|관계기업|공동기업|공동지배", ln):
            return ""
    return "특수관계자 현황에 회사를 지배하거나 지분을 가진 법인이 없음 — 개인으로 추론, 사람 확인 가능"


FUNCTION_MIX = (("share_product", "mix_product", "제조"), ("share_merchandise", "mix_merchandise", "유통"), ("share_service", "mix_service", "서비스"))


def function_cells(prof):
    """프로필 → 후보 행의 기능 대분류 재료(선별 S0이 분석대상 기능과 맞춰 봄). 매출 구성(제품·상품·용역 비율)이 읽혔으면 그 비율을,
    못 읽었으면 재화 원가·재고의 상품 비율(goods_merch_ratio: 0.5 이상 유통, 미만 제조)로 function_major를 채운다. 둘 다 없으면 비워 둔다(선별에서 미확인)."""
    cell = lambda k: (prof.get(k) or {}).get("value")
    out = {"share_product": None, "share_merchandise": None, "share_service": None, "function_major": None, "function_basis": None}
    if any(cell(m) is not None for _r, m, _f in FUNCTION_MIX):
        for r, m, _f in FUNCTION_MIX:
            out[r] = cell(m) or 0.0
        top = max(FUNCTION_MIX, key=lambda x: out[x[0]])
        if out[top[0]] >= 0.5:
            return out
        if out["share_product"] + out["share_merchandise"] < 0.5:
            return out                                  # 재화가 절반이 안 되는 혼합 — 선별이 '혼합'으로 읽음
    g = cell("goods_merch_ratio")
    if g is not None:
        out["function_major"] = "유통" if g >= 0.5 else "제조"
        out["function_basis"] = f"매출원가·재고의 상품 비율 {g:.0%}(상품 ÷ 상품·제품) — 매출 구성을 못 읽었거나 제품·상품이 반반이라 대신 씀"
    return out


def _related_cell(detail, rcept_no):
    """특수관계 매출·매입 읽기 결과(ST.related_*_detail) → 프로필 값 칸. 비율이 있으면 근거에 접수번호·근거 문구, 없으면 사유를 note에."""
    if detail["ratio"] is None:
        return value(note=detail["why"])
    return value(detail["ratio"], rcept_no=rcept_no, account=detail["why"])


def _related_note_cell(s, is_bizrep, extra, rcept_no):
    """특수관계자 거래 주석 원문을 프로필에 싣는다 — 읽는 것은 모델 몫(금액을 인용문과 함께 뽑아 조문 MCP에 넣음). need는 도구가 못 읽은 것:
    매출·매입 가운데 못 읽은 것과, 늘 '그 밖의 수익·비용'(외주비·지급수수료·로열티·경영지원비·임차료 등 — 특수관계 거래 합산에 들어가는데 도구는 읽지 않음, 2026-12-26)."""
    need = [lab for lab, k in (("매출", "related_sales"), ("매입", "related_purchases")) if (extra.get(k) or {}).get("ratio") is None] + ["그 밖의 수익·비용"]
    n = ST.related_note(s, is_bizrep)
    if not n:
        return value(note="특수관계자 절 못 찾음")
    return value({"text": n["text"], "truncated": n["truncated"], "chars": n["chars"], "need": need}, rcept_no=rcept_no, account=n["title"])


def _related_amounts_cell(extra, revenue, rcept_no):
    """도구가 읽은 특수관계 매출·매입 금액과 매출액 — 프로필 비교(kr_comparable_profile_compare)·조문 MCP 검토가 합산 ÷ 매출(그 밖의 수익·비용 빼고 아는 것만)을 내는 데 씀.
    매입 비율의 분모가 매출원가여도 금액은 원문 표 금액 그대로. 둘 다 못 읽었거나 매출이 없으면 비움."""
    amt = lambda k: (extra.get(k) or {}).get("amount") if (extra.get(k) or {}).get("ratio") is not None else None
    sa, pa = amt("related_sales"), amt("related_purchases")
    if not revenue or (sa is None and pa is None):
        return value(note="특수관계 매출·매입 금액을 읽지 못함" if revenue else "매출 없음")
    return value({"매출액": revenue, "특수관계 매출": sa, "특수관계 매입": pa}, rcept_no=rcept_no, account="특수관계자 주석 표 금액(그 밖의 수익·비용은 읽지 않음)")


RELATED_BASE_FIELD = {"매출": "revenue", "매출원가": "cogs"}


def related_amount(detail, row):
    """특수관계 매출·매입 읽기 결과(ST.related_*_detail) → 후보 행에 실을 금액. 분모가 매출인지 매출원가인지는 결과의 base_kind로 안다
    (근거 문구를 되읽지 않음). 읽기 결과가 없거나, 비율이 없거나, 분모 종류를 모르거나, 그 분모 금액이 행에 없으면 None(추정하지 않음).
    싣는 값은 종전과 같은 비율 × 행의 분모(반올림) — 원문 표 금액(amount)과 같으면 그 금액이고, 1원이라도 다르면 종전 값을 둔다."""
    d = detail or {}
    if d.get("ratio") is None:
        return None
    if d["ratio"] == 0:
        return 0                       # 특수관계자 거래 없음 — 분모와 무관하게 0(종전과 같음)
    base = row.get(RELATED_BASE_FIELD.get(d.get("base_kind")))
    if not base:
        return None
    back = round(d["ratio"] * base)
    return d["amount"] if d.get("amount") == back else back


CONTROL_NOTE_KINDS = ("지배기업", "기업집단 계열")


def control_note(signals, limit=160):
    """프로필의 실질 지배 신호 중 지배기업·기업집단 계열 문장만 후보 행에 실을 한 줄로 — 선별(tp_comparable_screen)이 지분율 자료가 없는 후보를
    '검토 필요'로 표시하는 근거. 자금 대여·유의적 영향력 문장은 싣지 않음. 해당 문장이 없으면 None."""
    parts = [f"{s.get('kind')}: {' '.join(str(s.get('sentence') or '').split())}" for s in (signals or [])
             if isinstance(s, dict) and s.get("kind") in CONTROL_NOTE_KINDS and s.get("sentence")]
    parts = list(dict.fromkeys(parts))
    return ("; ".join(parts)[:limit] or None) if parts else None
