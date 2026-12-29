"""신고·납부기한과 해외금융계좌 신고기한에 맞춰 처벌 조문의 금액 요건만 대조한다."""

from datetime import date

from .rate_table import RateRow, select_rate


def _row(rule: RateRow, day: date, condition: str, amounts: dict, meets: bool | None, sentence: str) -> dict:
    return {"기준": condition, "넣은 금액": amounts, "닿는지": meets, "법정형": sentence,
            "적용 판(행위일)": {"행위일": day.isoformat(), "기준표 시작일": rule.start.isoformat()}, "근거": rule.source}


def compare(due: date | None, evaded: int, due_total: int | None, annual: int, account: int | None,
            account_due: date | None, evasion: bool = True, assumed: bool = False) -> dict:
    """evasion=False(fraud=false로 넣은 건)면 조세포탈(제3조)·특가법 제8조는 부정행위가 요건이라 대조하지 않고, 해외금융계좌만 대조한다."""
    rows: dict = {"안내": "금액 요건만 대조합니다. 부정행위·고의·기수 등 범죄 성립은 판정하지 않습니다."}
    if not evasion:
        rows["조세포탈"] = "fraud=false로 넣어 대조하지 않음 — 조세범 처벌법 제3조·특가법 제8조는 사기나 그 밖의 부정한 행위가 요건"
        due = None
    elif assumed:
        rows["가정"] = "fraud를 비워 부정행위가 있다고 가정하고 제3조·특가법 제8조의 금액만 대조했습니다(부정행위 확정 입력 전)."
    rule = select_rate("proc_crime.evasion", due) if due else None
    if rule and due:
        v = rule.value
        amounts = {"포탈세액등": evaded, "신고·납부할 세액": due_total}
        ratio = None if due_total is None else evaded * 100 >= due_total * v["percent"]
        first = evaded >= v["amount_with_ratio"] and ratio
        second = evaded >= v["amount_alone"]
        rows["제3조제1항 본문"] = _row(rule, due, "단서 제1호와 제2호 모두 미달",
                                   amounts, False if second or first else (None if first is None else True), v["ordinary"])
        rows["제3조제1항 단서 제1호"] = _row(rule, due, f'{v["amount_with_ratio"]:,}원 이상이고 신고·납부할 세액의 {v["percent"]}% 이상',
                                       amounts, first, v["aggravated"])
        rows["제3조제1항 단서 제2호"] = _row(rule, due, f'{v["amount_alone"]:,}원 이상', {"포탈세액등": evaded}, second, v["aggravated"])
    annual_rule = select_rate("proc_crime.annual_evasion", due) if due else None
    if annual_rule and due:
        v = annual_rule.value
        lo, hi = v["lower"], v["upper"]
        amounts = {"연간 포탈세액등": annual}
        rows["특가법 제8조제1항제1호"] = _row(annual_rule, due, f"연간 {hi:,}원 이상", amounts, annual >= hi,
                                       v["upper_sentence"] + ", " + v["fine"])
        rows["특가법 제8조제1항제2호"] = _row(annual_rule, due, f"연간 {lo:,}원 이상 {hi:,}원 미만", amounts,
                                       lo <= annual < hi, v["lower_sentence"] + ", " + v["fine"])
    if due is None:
        if evasion:
            rows["필요한 입력"] = "제3조·특가법 제8조 대조에 사용할 행위일(act_date)"
    elif not rule or not annual_rule:
        rows["대조 범위 밖"] = f"행위일 {due.isoformat()}에 해당하는 처벌 기준 원문을 확인하세요."

    account_rule = select_rate("proc_crime.account", account_due) if account_due else None
    amounts = {"신고의무 위반금액": account}
    if account_rule and account_due:
        v = account_rule.value
        rows["해외금융계좌"] = _row(account_rule, account_due, f'{v["reporting_duty"]} 신고의무 위반금액 {v["above"]:,}원 초과', amounts,
                              None if account is None else account > v["above"], v["sentence"])
    else:
        rows["해외금융계좌"] = {"기준": "신고기한에 적용되는 해외금융계좌 신고의무 위반금액 기준", "넣은 금액": amounts,
                            "닿는지": None, "법정형": None, "적용 판(행위일)": account_due.isoformat() if account_due else None,
                            "근거": "신고기한에 해당하는 원문 대조 범위 밖" if account_due else "account_filing_due 필요"}
    return rows
