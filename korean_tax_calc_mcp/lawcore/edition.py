"""시행본·기준일과 법제처 조회원."""
import re
import urllib.parse
from datetime import datetime, timedelta, timezone

from . import source as lawsource
from .law_text import _list, _name_key, normalize_article
from .runtime import bind, cached

runtime = bind()
NoKey = runtime.no_key
_ttl_cache = runtime.ttl_cache


def _get(path, query):
    """현재 조회원에서 인증 정보가 지워진 법제처 JSON 응답을 받는다."""
    return lawsource.source().get(path, query)


def jo6(article):
    """'제52조' → '005200', '제28조의2' → '002802'."""
    norm, _ = normalize_article(article)
    m = re.fullmatch(r"제(\d+)조(?:의(\d+))?", norm)
    if not m: raise ValueError("조문은 '제52조' 형식")
    return f"{int(m.group(1)):04d}{int(m.group(2) or 0):02d}"


@cached(maxsize=128)
def _versions(law):
    # 연혁은 한 페이지 100건까지라 끝까지 넘겨 읽는다 — 첫 페이지만 읽으면 개정이 잦은 시행령은
    # 몇 년 전 시행본이 통째로 빠진다.
    # 2026-10-30: 법제처 eflaw 검색이 nw 없이는 현행본 1건만 돌려주게 바뀜 → nw=1,2,3(연혁·시행예정·현행) 명시.
    # 빠지면 as_of 과거 시행본 조회·article_history·article_addenda가 전부 현행본으로 답하는 조용한 오류가 난다.
    def fetch(page):
        data = _get("lawSearch.do", f"target=eflaw&display=100&page={page}&nw=1,2,3&query=" + urllib.parse.quote(law))
        return data.get("LawSearch", {})

    first = fetch(1)
    rows = _list(first.get("law"))
    try:
        total = int(first.get("totalCnt") or 0)
    except ValueError:
        total = 0
    if len(rows) >= 100:
        for page_start in range(2, min(20, (total + 99) // 100) + 1, runtime.max_concurrent):
            pages = range(page_start, min(page_start + runtime.max_concurrent, 21, (total + 99) // 100 + 1))
            for data, error in runtime.batch(fetch, pages):
                if error:
                    raise error
                page_rows = _list(data.get("law"))
                rows += page_rows
                if len(page_rows) < 100:
                    return [v for v in rows if _name_key(v.get("법령명한글")) == _name_key(law)]
    # 띄어쓰기만 다른 이름은 같은 법령으로 본다.
    return [v for v in rows if _name_key(v.get("법령명한글")) == _name_key(law)]


KST = timezone(timedelta(hours=9))


def today():
    """오늘(한국 표준시) YYYYMMDD — 법령 시행일은 한국 날짜 기준."""
    return lawsource.clock().today().strftime("%Y%m%d")


def today_date():
    """오늘(한국 표준시)을 date로 — 이 패키지에서 '오늘'을 읽는 곳은 today()와 이 함수뿐이다(시험이 지킨다)."""
    return datetime.strptime(today(), "%Y%m%d").date()


def as_of_or_today(raw=None):
    """기준일 정규화 — '2025-03-01'·'2025.03.01'·'20250301' → '20250301'. 비면 오늘(KST).
    날짜 형식 또는 달력 날짜가 유효하지 않으면 ValueError."""
    value = "" if raw is None else str(raw).strip()
    if not value:
        return today()
    if re.fullmatch(r"[0-9]{8}|[0-9]{4}([.-])[0-9]{2}\1[0-9]{2}", value):
        day = re.sub(r"[.-]", "", value)
        try:
            parsed = datetime.strptime(day, "%Y%m%d")
        except ValueError:
            pass
        else:
            if parsed.date().isoformat().replace("-", "") == day:
                return day
    raise ValueError(f"as_of는 유효한 날짜 YYYYMMDD 또는 YYYY-MM-DD — '{raw}'은(는) 날짜로 읽을 수 없음. 월만 지정했다면 일까지 입력하세요")


def version_row(law, as_of=""):
    """기준일(YYYYMMDD, 없으면 오늘)에 시행 중이던 연혁본 행(법령명한글·법령일련번호·시행일자 …). 없으면 None."""
    day = as_of_or_today(as_of)
    vs = [v for v in _versions(law) if v.get("시행일자", "99999999") <= day]
    return max(vs, key=lambda x: (x["시행일자"], x.get("공포일자") or "",
                                  (str(x.get("법령일련번호") or "")).zfill(16))) if vs else None


def version(law, as_of=""):
    """기준일(YYYYMMDD, 없으면 오늘)에 시행 중이던 연혁본 → (MST, 시행일자)."""
    v = version_row(law, as_of)
    if not v: return None, None
    return v["법령일련번호"], v["시행일자"]


def upcoming(law, as_of=""):
    """기준일(없으면 오늘)에 공포돼 있지만 아직 시행 전인 개정본(공포일 ≤ 기준일 < 시행일)의 [(시행일자, 가장 늦은 공포일자)], 시행일 순.
    기준일 뒤에 공포된 개정은 세지 않는다 — 지난 기준일로 물으면 그날에는 없던 개정이기 때문이다. 날짜가 8자리 숫자가 아닌 줄은 건너뛴다.
    연혁 표시(현행·연혁·시행예정)가 아니라 시행일로 판단한다 — 오래전에 공포돼 시행일만 먼 줄이 '연혁'으로 표시된 경우가 있다. 조회에 쓰는 판은 바꾸지 않는다 — 알림용."""
    day = as_of_or_today(as_of)
    out = {}
    for v in _versions(law):
        ef, pub = str(v.get("시행일자") or ""), str(v.get("공포일자") or "")
        if re.fullmatch(r"\d{8}", ef) and re.fullmatch(r"\d{8}", pub) and pub <= day < ef:
            out[ef] = max(out.get(ef, ""), pub)
    return sorted(out.items())


def name_notes(law, as_of=""):
    """입력한 법령명과 실제로 고른 시행본의 정식 명칭이 다르거나, 그 이름의 현행본이 없으면(개명·폐지) 알림."""
    out = {}
    v = version_row(law, as_of)
    if v and v.get("법령명한글") and v["법령명한글"] != law:
        out["법령명 안내"] = f"'{law}'을(를) 기준일 시행본의 정식 명칭 '{v['법령명한글']}'으로 조회"
    rows = _versions(law)
    codes = [r.get("현행연혁코드") for r in rows]
    if rows and all(codes) and not any(c in ("현행", "시행예정") for c in codes):
        last = max(r.get("시행일자", "") for r in rows)
        out["법령명 경고"] = (f"'{law}'의 마지막 시행본이 {last} — 현행본이 없음(개명·폐지 가능). "
                            "기준일 조문이 아닐 수 있으니 현행 정식 법령명으로 다시 조회")
    return out


@cached(maxsize=128)
def _en_versions(law):
    try: d = _get("lawSearch.do", "target=elaw&display=20&query=" + urllib.parse.quote(law))
    except Exception: return []
    # 2026-11-15: 영문법령 검색 응답의 법령명에 검색어 강조 태그(<strong class="tbl_tx_type">)가 붙어 이름 비교가 모두 실패했음 → 태그를 떼고, 띄어쓰기만 다른 이름도 같은 법령으로 봄
    return [v for v in _list(d.get("LawSearch", {}).get("law")) if _name_key(re.sub(r"<[^>]+>", "", v.get("법령명한글") or "")) == _name_key(law)]
