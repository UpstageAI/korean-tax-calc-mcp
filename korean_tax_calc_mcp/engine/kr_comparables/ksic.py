"""한국표준산업분류(KSIC 11차) 찾아보기 — data/ksic.json(통계청 고시 제2024-203호 해설서에서 tools/build_ksic.py로 만듦).

판단 없음: 코드 ↔ 이름, 상위·하위 단계, 10차 → 11차 연계(구·신 연계표)만. OpenDART 기업개황의 업종 코드는 11차를 씀
(2026-11-17 색인 5자리 3,597개 대조: 11차에만 있는 코드 99곳, 10차에만 있는 코드 0곳). Claude 작성(2026-11-17).
"""
import json
import os
import re
from functools import lru_cache

_PATH = os.path.join(os.path.dirname(__file__), "..", "..", "data", "ksic.json")
LEVELS = ("대분류", "중분류", "소분류", "세분류", "세세분류")


@lru_cache(maxsize=1)
def data():
    d = json.load(open(_PATH, encoding="utf-8"))
    d["_by"] = {it["code"]: it for it in d["items"]}
    return d


def source():
    return data()["source"]


def item(code):
    return data()["_by"].get(str(code).strip().upper())


def parents(code):
    """'20423' → [C 제조업, 20, 204, 2042] (숫자 코드만)."""
    code = str(code)
    if not code.isdigit():
        return []
    it = item(code)
    out = [item(it["section"])] if it else []
    out += [item(code[:n]) for n in range(2, len(code)) if item(code[:n])]
    return [{"code": p["code"], "name": p["name"], "level": p["level"]} for p in out if p]


def children(code, leaf_only=False):
    code = str(code)
    by = data()["_by"]
    if not code.isdigit():   # 대분류 문자
        kids = [it for it in by.values() if it["section"] == code and it["code"] != code]
    else:
        kids = [it for c, it in by.items() if c.isdigit() and c.startswith(code) and c != code]
    if leaf_only:
        kids = [it for it in kids if it["level"] == "세세분류"]
    return [{"code": it["code"], "name": it["name"], "level": it["level"]} for it in sorted(kids, key=lambda x: x["code"])]


def from_v10(code):
    """10차 세세분류 코드가 11차에서 바뀌었으면 11차 코드 목록, 아니면 None(같은 코드 그대로)."""
    return data()["links_10_to_11"]["changed"].get(str(code))


def search(query, level=None, limit=30):
    """이름에 낱말이 모두 들어 있는 항목(띄어쓰기로 여러 낱말). 세세분류부터."""
    words = [w for w in re.split(r"\s+", str(query).strip()) if w]
    if not words:
        return []
    hits = [it for it in data()["items"] if all(w in it["name"] for w in words) and (level is None or it["level"] == level)]
    hits.sort(key=lambda it: (-LEVELS.index(it["level"]), it["code"]))
    return [{"code": it["code"], "name": it["name"], "level": it["level"]} for it in hits[:limit]]


# 기능 대분류와 한국표준산업분류 중분류 — 제조업(C)은 10~34, 도매 및 소매업(G)은 45~47(46 도매 및 상품 중개업, 47 소매업),
# 서비스는 운수(H, 49)부터 협회·수리·기타 개인 서비스(S, 96)까지. 농림어업·광업(01~08), 전기·가스·수도·폐기물·건설(35~42)은 어느 기능에도 넣지 않는다.
FUNCTION_RANGE = {"제조": (10, 34), "유통": (45, 47), "도매": (46, 46), "소매": (47, 47), "서비스": (49, 96)}


def function_of(code):
    """코드 앞 두 자리(중분류)로 제조·유통·그 밖을 가름. 두 자리 미만이면 None."""
    d = re.sub(r"\D", "", str(code or ""))[:2]
    if len(d) < 2:
        return None
    n = int(d)
    return "제조" if 10 <= n <= 34 else "유통" if 45 <= n <= 47 else "서비스" if 49 <= n <= 96 else "그 밖"


def in_function(code, function):
    """코드가 그 기능의 분류 범위 안인가 — function은 FUNCTION_RANGE의 키. 두 자리 미만(대분류 글자 포함)이면 None."""
    d = re.sub(r"\D", "", str(code or ""))[:2]
    if len(d) < 2:
        return None
    lo, hi = FUNCTION_RANGE[function]
    return lo <= int(d) <= hi


def describe(code):
    """입력 코드 하나를 풀어 씀 — 11차에 있으면 이름·단계·상위, 10차 코드면 11차 연계, 없으면 None."""
    c = str(code).strip().upper().lstrip("C") if str(code).strip().upper() != "C" else "C"
    it = item(c)
    if it:
        return {"code": c, "name": it["name"], "level": it["level"], "상위": parents(c), "세세분류_수": len(children(c, leaf_only=True)) if it["level"] != "세세분류" else 1}
    new = from_v10(c)
    if new:
        return {"code": c, "name": None, "level": "10차 코드", "11차": [{"code": n, "name": item(n)["name"]} for n in new if item(n)]}
    return None
