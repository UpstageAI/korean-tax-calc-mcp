"""시행본·기준일과 법제처 조회원."""
import re
import urllib.parse
from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
from datetime import datetime, timedelta, timezone

from . import source as lawsource
from .calls import CallBudgetExceeded
from .law_text import _list, _name_key, normalize_article
from .runtime import bind, cached

runtime = bind()
NoKey = runtime.no_key
_ttl_cache = runtime.ttl_cache

PUBLIC_NAMES = (
    "get", "versions", "jo6", "version", "version_row", "upcoming", "name_notes",
    "today", "today_date", "as_of_or_today", "edition_day", "title_key", "named_editions",
    "concurrent_version_searches", "edition_order", "is_repeal", "effective_edition", "document_matches", "record_matches",
)


def _get(path, query):
    """현재 조회원에서 인증 정보가 지워진 법제처 JSON 응답을 받는다."""
    return lawsource.get_response(path, query)


get = _get
_received_response = lawsource.received_response
_valid_document = lawsource.valid_document


def jo6(article):
    """'제52조' → '005200', '제28조의2' → '002802'."""
    norm, _ = normalize_article(article)
    m = re.fullmatch(r"제(\d+)조(?:의(\d+))?", norm)
    if not m: raise ValueError("조문은 '제52조' 형식")
    return f"{int(m.group(1)):04d}{int(m.group(2) or 0):02d}"


def _search_page_query(lookup, page):
    return f"target=eflaw&display=100&page={page}&nw=1,2,3&{lookup}"


# 병렬 검색은 갈라지는 시점의 완료된 쪽만 공유한다. 별도 하위 검색은 첫 쪽에서 확인한다.
_parallel_parent: ContextVar[tuple | None] = ContextVar("parallel_parent_search", default=None)


def _parent_pages(reader, parent):
    lookup = "query=" + urllib.parse.quote(parent)

    def saved(page):
        response = _received_response("lawSearch.do", _search_page_query(lookup, page), reader=reader)
        return (response or {}).get("LawSearch", {})

    first = saved(1)
    try:
        total = int(first["totalCnt"])
    except (KeyError, TypeError, ValueError):
        return ()
    if not 0 < total <= 2000:
        return ()
    pages = (first, *(saved(page) for page in range(2, (total + 99) // 100 + 1)))
    return pages if all(pages) else ()


@contextmanager
def concurrent_version_searches(law):
    parent = re.sub(r"\s*(시행령|시행규칙)$", "", law)
    reader = lawsource.source()
    active = _parallel_parent.get()
    if active is not None and active[0] is reader and active[1] == parent:
        yield
        return
    token = _parallel_parent.set((reader, parent, _parent_pages(reader, parent)))
    try:
        yield
    finally:
        _parallel_parent.reset(token)


def _subordinate_rows(law, first, total):
    """상위 제명 검색을 끝까지 받았고, 하위 검색 첫 쪽과 총수가 맞을 때만 뒤쪽을 채운다."""
    match = re.fullmatch(r"(.+?)\s*(시행령|시행규칙)", law)
    if not match or first.get("section") != "lawNm" or first.get("키워드") != law:
        return None
    parent = match[1]
    reader = lawsource.source()
    active = _parallel_parent.get()
    pages = (active[2] if active is not None and active[0] is reader and active[1] == parent
             else _parent_pages(reader, parent))
    if not pages:
        return None
    parent_total = int(pages[0]["totalCnt"])
    if total > parent_total:
        return None
    parent_key, child_key = _name_key(parent), _name_key(law)
    selected = []
    editions = set()
    for page, data in enumerate(pages, 1):
        offset = (page - 1) * 100
        rows = _list(data.get("law"))
        if (data.get("section") != "lawNm" or data.get("키워드") != parent
                or str(data.get("totalCnt")) != str(parent_total) or str(data.get("page")) != str(page)
                or len(rows) != min(100, parent_total - offset)):
            return None
        for rank, row in enumerate(rows, offset + 1):
            if not isinstance(row, dict) or row.get("id") != str(rank):
                return None
            name = row.get("법령명한글")
            if not isinstance(name, str) or parent_key not in _name_key(name):
                return None
            if child_key in _name_key(name):
                edition = (row.get("법령일련번호"), row.get("시행일자"))
                if not all(isinstance(v, str) and v.isdigit() for v in edition) or edition in editions:
                    return None
                editions.add(edition)
                # 관련 제명도 검색 순위에 들어간다. 정확한 이름 선별은 _versions에서 한다.
                selected.append({**row, "id": str(len(selected) + 1)})
    if len(selected) == total and selected[:100] == first.get("law"):
        return deepcopy(selected)
    return None


def _version_pages(lookup, *, require_complete, law=""):
    # 연혁은 한 페이지 100건까지라 끝까지 넘겨 읽는다 — 첫 페이지만 읽으면 개정이 잦은 시행령은
    # 몇 년 전 시행본이 통째로 빠진다.
    # 2026-10-30: 법제처 eflaw 검색이 nw 없이는 현행본 1건만 돌려주게 바뀜 → nw=1,2,3(연혁·시행예정·현행) 명시.
    # 빠지면 as_of 과거 시행본 조회·article_history·article_addenda가 전부 현행본으로 답하는 조용한 오류가 난다.
    def fetch(page):
        data = _get("lawSearch.do", _search_page_query(lookup, page))
        return data.get("LawSearch", {})

    first = fetch(1)
    rows = _list(first.get("law"))
    yield rows
    try:
        total = int(first.get("totalCnt") or 0)
    except ValueError:
        total = 0
    last_page = (total + 99) // 100
    if require_complete:
        if (len(rows) < min(100, total)) or (not total and len(rows) >= 100):
            raise ValueError("법령 연혁의 전체 범위를 확인할 수 없습니다")
    else:
        last_page = min(last_page, 20)
    if len(rows) >= 100:
        if law and last_page > 1:
            reused = _subordinate_rows(law, first, total)
            if reused is not None:
                for offset in range(100, last_page * 100, 100):
                    yield reused[offset:offset + 100]
                return
        for page_start in range(2, last_page + 1, runtime.max_concurrent):
            pages = range(page_start, min(page_start + runtime.max_concurrent, last_page + 1))
            for page, (data, error) in zip(pages, runtime.batch(fetch, pages)):
                if error:
                    raise error
                page_rows = _list(data.get("law"))
                if require_complete and len(page_rows) < min(100, total - (page - 1) * 100):
                    raise ValueError("법령 연혁 페이지가 완전하지 않습니다")
                yield page_rows
                if len(page_rows) < 100:
                    return


@cached(maxsize=128)
def _versions(law, *, by_identity=False, law_id=""):
    """이름 또는 지정한 법령ID로 판을 읽는다. 식별 조회는 전체 페이지를 대조한다."""
    lookup = "LID=" + urllib.parse.quote(law_id) if law_id else "query=" + urllib.parse.quote(law)
    pages = _version_pages(lookup, require_complete=bool(law_id or by_identity), law="" if law_id else law)
    rows = [row for page in pages for row in page]
    if law_id:
        return [row for row in rows if _law_id(row) == law_id.lstrip("0")]
    if by_identity:
        return named_editions(law, rows)
    # 띄어쓰기만 다른 이름은 같은 법령으로 본다.
    return [v for v in rows if _name_key(v.get("법령명한글")) == _name_key(law)]


versions = _versions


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


def edition_day(value):
    """판 자료의 YYYYMMDD 또는 YYYY-MM-DD를 확인한다. 빈 날짜도 오류다."""
    raw = str(value).strip()
    if not re.fullmatch(r"[0-9]{8}|[0-9]{4}-[0-9]{2}-[0-9]{2}", raw):
        raise ValueError("시행본 날짜 형식이 올바르지 않습니다")
    return as_of_or_today(raw)


def title_key(title):
    """띄어쓰기와 가운뎃점 표기를 통일한 제명."""
    return _name_key(title).replace("ㆍ", "·").replace("・", "·")


def _law_id(row):
    return str(row.get("법령ID") or "").lstrip("0")


def named_editions(law, rows):
    """제명이 같은 판을 모으고, 표기만 비슷한 다른 법령은 ID로 구분한다."""
    key = title_key(law)
    candidates = [row for row in rows if title_key(row.get("법령명한글")) == key]
    exact = [row for row in candidates if row.get("법령명한글") == law]
    if exact:
        ids = {_law_id(row) for row in exact} - {""}
        return [row for row in candidates if row.get("법령명한글") == law or _law_id(row) in ids]
    if len({row.get("법령명한글") for row in candidates}) > 1:
        ids = {_law_id(row) for row in candidates}
        if len(ids) != 1 or "" in ids:
            return []
    return candidates


def _edition_key(row, day_key, serial):
    number = str(row.get("공포번호") or "")
    return (day_key(row.get("시행일자") or ""), day_key(row["공포일자"]) if row.get("공포일자") else "",
            int(number) if number.isdecimal() else 0, serial)


def edition_order(row):
    """같은 시행일이면 공포일, 숫자 공포번호, 시행본 일련번호 순으로 비교한다."""
    return _edition_key(row, edition_day, int(row["법령일련번호"]))


def _day_key(value):
    return str(value or "").replace("-", "")


def _version_order(row):
    """같은 정렬 기준을 날짜나 MST가 생략된 연혁 요약에도 적용한다."""
    serial = str(row.get("법령일련번호") or "")
    # 숫자 MST끼리는 자릿수 제한 없이 비교한다. 문자 식별자는 기존의 문자열 순서를 쓴다.
    serial_key = (0, int(serial or 0)) if not serial or serial.isdecimal() else (1, serial)
    return _edition_key(row, _day_key, serial_key)


def _group_as_of(rows, day):
    eligible = [row for row in rows if "시행일자" in row and _day_key(row["시행일자"]) <= day]
    effective = max((_day_key(row["시행일자"]) for row in eligible), default=None)
    return [row for row in eligible if _day_key(row["시행일자"]) == effective]


def is_repeal(row):
    for field in ("제개정구분명", "제개정정보", "제개정구분"):
        if row.get(field):
            return row[field] in ("폐지", "타법폐지", "일괄폐지")
    return False


def effective_edition(rows, as_of):
    """기준일까지 공포·시행된 마지막 판. 폐지판에서 끝나면 None."""
    day = edition_day(as_of)
    eligible = (row for row in rows if edition_day(row["시행일자"]) <= day
                and (not row.get("공포일자") or edition_day(row["공포일자"]) <= day))
    latest = max(eligible, key=edition_order, default=None)
    return latest if latest and not is_repeal(latest) else None


def document_matches(document, law, mst, effective):
    """본문의 MST를 대조한다. MST가 없으면 제명·시행일·법령ID가 모두 필요하다."""
    basic = document.get("기본정보") or {}
    if not isinstance(basic, dict):
        return False
    serial = basic.get("법령일련번호") or document.get("법령일련번호")
    key = str(document.get("법령키") or "")
    if not serial and 0 < len(key) <= 8:
        serial = key
    if serial:
        if str(serial) != str(mst):
            return False
    elif not all(basic.get(field) for field in ("법령명_한글", "시행일자", "법령ID")):
        return False
    return (title_key(basic.get("법령명_한글") or law) == title_key(law)
            and (not basic.get("시행일자") or edition_day(basic["시행일자"]) == edition_day(effective)))


def record_matches(row, metadata):
    """지정한 MST·시행일의 연혁 행과 본문에 함께 있는 식별 필드를 대조한다."""
    return all(str(row[key]) == str(metadata[key])
               for key in ("법령ID", "공포일자", "공포번호") if row.get(key) and metadata.get(key))


def version_row(law, as_of="", *, by_identity=False):
    """기준일(없으면 오늘)의 시행본 행. by_identity는 법령ID로 개명 전후 판을 찾아 공포·폐지도 확인한다."""
    day = as_of_or_today(as_of)
    if by_identity:
        rows = _versions(law, by_identity=True)
        ids = {_law_id(row) for row in rows}
        if len(ids) == 1 and "" not in ids:
            # 제명 검색에서 빠진 개명 전후 판은 법령이 하나로 특정될 때만 합친다.
            rows = [*rows, *_versions(law, law_id=str(rows[0]["법령ID"]))]
        return effective_edition(rows, day)
    return max(_group_as_of(_versions(law), day), key=_version_order, default=None)


def version(law, as_of="", *, by_identity=False):
    """기준일(YYYYMMDD, 없으면 오늘)에 시행 중이던 연혁본 → (MST, 시행일자)."""
    v = version_row(law, as_of, by_identity=by_identity)
    if not v: return None, None
    if by_identity:
        return str(v["법령일련번호"]), edition_day(v["시행일자"])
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
    except CallBudgetExceeded:
        raise
    except Exception: return []
    # 2026-11-15: 영문법령 검색 응답의 법령명에 검색어 강조 태그(<strong class="tbl_tx_type">)가 붙어 이름 비교가 모두 실패했음 → 태그를 떼고, 띄어쓰기만 다른 이름도 같은 법령으로 봄
    return [v for v in _list(d.get("LawSearch", {}).get("law")) if _name_key(re.sub(r"<[^>]+>", "", v.get("법령명한글") or "")) == _name_key(law)]
