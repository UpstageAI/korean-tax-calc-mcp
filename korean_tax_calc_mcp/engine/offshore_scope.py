"""역외거래 부정행위의 가산세 60%·부과제척기간 15년이 언제부터 '역외거래' 전체에 걸리는지 — 그 전에는 '국제거래'만.

원문(법제처 시행본, 조회일 2026-12-26):
- 국세기본법 제47조의2제1항제1호·제47조의3제1항제1호가목, 2019.1.1. 시행본: '100분의 40(국제거래에서 발생한 부정행위인 경우에는 100분의 60)'.
  2020.1.1. 시행본: '(역외거래에서 발생한 부정행위인 경우에는 100분의 60)'. 법률 제16841호(2019.12.31.) 부칙 제7조:
  '제47조의2제1항제1호 및 제47조의3제1항제1호가목의 개정규정은 이 법 시행 이후 거래하는 분부터 적용한다'(시행 2020.1.1.).
- 국세기본법 제26조의2제1항제1호, 2018.4.1. 시행본(2018-12-31 기준): '10년간[국제거래에서 발생한 부정행위로 … 15년간]'.
  2019.1.1. 시행본: '10년간[역외거래{국제거래 및 거래 당사자 양쪽이 거주자(내국법인과 외국법인의 국내사업장을 포함한다)인 거래로서
  국외에 있는 자산의 매매·임대차, 국외에서 제공하는 용역과 관련된 거래}에서 발생한 부정행위로 … 15년간]'.
  법률 제16097호(2018.12.31.) 부칙 제10조: '이 법 시행 전에 납세의무가 성립한 분에 대해서는 제26조의2제1항의 개정규정에도 불구하고 종전의 규정에 따른다'(시행 2019.1.1.).
- 국제거래: 국제조세조정에 관한 법률 제2조제1항제1호(2019.1.1. 시행본) — 거래 당사자의 어느 한 쪽이나 양쪽이 비거주자 또는 외국법인
  (그 국내사업장은 제외)인 거래.
"""
from .rate_table import rate_bounds, select_rate


PENALTY_ALL_OFFSHORE_FROM = rate_bounds("intl_filings.offshore_penalty")[0]     # 가산세 60%: 이 날 이후 거래분부터 역외거래 전체(법률 제16841호 부칙 제7조)
LIMIT_ALL_OFFSHORE_FROM = rate_bounds("intl_filings.offshore_limitation")[0]       # 제척기간 15년: 이 날 이후 성립분부터 역외거래 전체(법률 제16097호 부칙 제10조)
# 법정신고기한으로 거래일을 미루어 보는 것은 '2020.1.1. 전 기한 → 그 전 거래'만 한다. 그 뒤 기한은 2019년 이전 거래가 섞일 수 있어
# (부칙 제7조는 '거래하는 분' — 과세기간이 아니라 거래일, 예: 이월된 거래·앞선 해에 거래하고 뒤에 귀속된 소득·상속재산) 두 경우를 함께 낸다.

KINDS = ("국제거래", "국외자산·용역")
INTL = "국제거래(거래 당사자 한쪽이나 양쪽이 비거주자·외국법인 — 그 국내사업장은 제외, 국제조세조정에 관한 법률 제2조제1항제1호)"
DOMESTIC = "거주자끼리(내국법인·외국법인의 국내사업장 포함)의 국외 자산 매매·임대차나 국외에서 제공하는 용역과 관련된 거래"
KIND_DESC = ("역외거래의 종류(offshore일 때만, 선택): '국제거래'(거래 당사자 한쪽이나 양쪽이 비거주자·외국법인 — 그 국내사업장은 제외) | "
             "'국외자산·용역'(거래 당사자 양쪽이 거주자·내국법인·국내사업장이고 국외 자산의 매매·임대차나 국외 제공 용역과 관련된 거래). "
             "'국외자산·용역'은 종전 규정에서 역외거래 가중을 받지 않던 거래라 시점에 따라 결과가 갈림 — 비우면 갈리는 경우 두 결과를 함께 보임")
PENALTY_BASIS_OLD = "구 국세기본법 제47조의2제1항제1호·제47조의3제1항제1호가목(2019.12.31. 개정 전: '국제거래에서 발생한 부정행위'만 100분의 60), 법률 제16841호 부칙 제7조"
LIMIT_BASIS_OLD = "구 국세기본법 제26조의2제1항제1호(2018.12.31. 개정 전: '국제거래에서 발생한 부정행위'만 15년), 법률 제16097호 부칙 제10조"


def check_kind(offshore, kind):
    """입력 확인 — 문제 문장 목록."""
    if kind is None:
        return []
    if kind not in KINDS:
        return [f"offshore_kind={kind!r} — '국제거래' | '국외자산·용역'"]
    if not offshore:
        return [f"offshore_kind={kind!r}는 역외거래(offshore=true 또는 kind='역외_부정행위')일 때만"]
    return []


def penalty_offshore(kind, traded_on, due):
    """역외거래 부정행위의 무신고·과소신고 가산세율. → (60 | 40 | None, 판단 dict). None이면 입력만으로 갈리지 않아 두 금액을 함께 보인다.
    traded_on: 부정행위가 생긴 거래의 거래일(date 또는 None), due: 법정신고기한(date 또는 None)."""
    if kind == "국제거래":
        return 60, {"항목": "역외거래 가산세율", "결론": "국제거래에서 발생한 부정행위 — 거래일과 상관없이 100분의 60(2019.12.31. 개정 전 문언 '국제거래', 그 뒤 '역외거래'에 포함)",
                    "근거": "국세기본법 제47조의2제1항제1호·제47조의3제1항제1호가목, " + PENALTY_BASIS_OLD}
    rate = select_rate("intl_filings.offshore_penalty", traded_on) if traded_on is not None else None
    if rate:
        return rate.value, {"항목": "역외거래 가산세율", "결론": f"거래일 {traded_on.isoformat()} — 2020.1.1. 이후 거래분이라 역외거래 전체가 100분의 60",
                    "근거": "국세기본법 제47조의2제1항제1호·제47조의3제1항제1호가목, 법률 제16841호 부칙 제7조"}
    old = (traded_on is not None) or (due is not None and select_rate("intl_filings.offshore_due", due) is None)
    if old and kind == "국외자산·용역":
        when = f"거래일 {traded_on.isoformat()}" if traded_on is not None else f"법정신고기한 {due.isoformat()}(기한이 2020.1.1. 전이라 신고 대상 거래도 그 전으로 봄)"
        return 40, {"항목": "역외거래 가산세율", "결론": f"{when} — 2019.12.31.까지 거래분은 국제거래에서 발생한 부정행위만 100분의 60이라, "
                    f"{DOMESTIC}에서 생긴 부정행위는 일반 부정행위 100분의 40",
                    "근거": PENALTY_BASIS_OLD}
    if old:
        why = (f"거래일 {traded_on.isoformat()}" if traded_on is not None else f"법정신고기한 {due.isoformat()}") + \
              " — 2019.12.31.까지 거래분은 국제거래에서 발생한 부정행위만 100분의 60"
        need = "offshore_kind(거래 상대가 비거주자·외국법인이면 '국제거래', 거주자끼리의 국외 자산·용역 거래면 '국외자산·용역')"
    else:
        why = ("거래일을 넣지 않았고 법정신고기한이 " + (f"{due.isoformat()}이라" if due is not None else "없어") +
               " 2020.1.1. 전 거래분인지 가를 수 없음 — 2020.1.1. 이후 거래분은 역외거래 전체 100분의 60, 그 전 거래분은 국제거래에서 발생한 부정행위만 100분의 60")
        need = "traded_on(부정행위가 생긴 거래의 거래일)" + ("" if kind == "국외자산·용역" else "과 offshore_kind")
    return None, {"항목": "역외거래 가산세율", "결론": f"확인 필요 — {why}. 두 금액을 함께 보임. 가르려면 {need}를 넣어 다시 계산",
                  "근거": "국세기본법 제47조의2제1항제1호·제47조의3제1항제1호가목, " + PENALTY_BASIS_OLD,
                  "확인할 것": [f"거래 상대방이 비거주자·외국법인(그 국내사업장 제외)인지 — 그렇다면 {INTL}라 언제나 100분의 60",
                              "부정행위가 생긴 거래의 거래일이 2020.1.1. 이후인지 — 그렇다면 거주자끼리의 국외 자산·용역 거래도 100분의 60"]}


CASE60 = "60%: 국제거래에서 발생한 부정행위(또는 2020.1.1. 이후 거래한 역외거래)"
CASE40 = "40%: 2019.12.31.까지 거래한 거주자끼리의 국외 자산·용역 거래에서 발생한 부정행위"
CASE15 = "15년: 국제거래에서 발생한 부정행위"
CASE10 = "10년: 거주자끼리의 국외 자산·용역 거래에서 발생한 부정행위(2018.12.31.까지 성립분)"


def both(case_a, out_a, case_b, out_b, judgment):
    """두 경우의 결과를 한 응답으로 — 결과는 경우별로, 판단 첫 줄에 무엇을 확인해야 갈리는지."""
    basis = out_a["근거"] if out_a.get("근거") == out_b.get("근거") else {case_a: out_a.get("근거"), case_b: out_b.get("근거")}
    out = {"결과": {"경우별": {case_a: out_a["결과"], case_b: out_b["결과"]}}, "근거": basis}
    for key in ("계산",):
        if key in out_a:
            out[key] = {case_a: out_a[key], case_b: out_b[key]}
    for key, value in out_a.items():        # 한계 등 두 경우에 같은 나머지 칸은 그대로 옮긴다
        if key not in out and key not in ("결과", "계산", "주의", "판단", "근거"):
            out[key] = value if out_b.get(key) == value else {case_a: value, case_b: out_b.get(key)}
    notes = list(out_a.get("주의") or [])
    for n in out_b.get("주의") or []:
        if n not in notes:
            notes.append(n)
    if notes:
        out["주의"] = notes
    out["판단"] = [judgment] + [j for j in (out_a.get("판단") or []) if j.get("항목") != judgment["항목"]]
    if "확인할 것" in judgment:
        out["확인할 것"] = judgment["확인할 것"]
    return out
