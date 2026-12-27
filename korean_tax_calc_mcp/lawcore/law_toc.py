"""Build a table of contents from statute article units."""

import re


PUBLIC_NAMES = ("toc_data", "article_call_arguments", "toc_outline", "is_deleted_article")


_HEAD_KIND_RE = re.compile(r"^제\d+(관|장|절|편)(?:의\d+)?(?=\s|$)")  # 제2장의2 같은 가지 머리 포함


def _heading_kind(content):
    """조문내용에서 머리 종류(관·장·절·편) 판별. 아니면 None."""
    m = _HEAD_KIND_RE.match(content.strip())
    return m.group(1) if m else None


def _heading_level(kind):
    return {"편": 0, "장": 1, "절": 2, "관": 3}.get(kind, 99)


def _clean_heading_name(content):
    """머리 원문에서 개정·신설 태그와 '삭제' 접미 제거 후 trim."""
    s = content.strip()
    s = re.sub(r"<개정[^>]*>|<개정\b|<신설[^>]*>|<신설\b", "", s).strip()
    if s.endswith(" 삭제"):
        s = s[:-3].rstrip()
    return s


def is_deleted_article(content, norm):
    """조문내용이 '제N조 삭제'로 시작하면 True."""
    return content.strip().startswith(norm + " 삭제")


def toc_outline(units, article_no, max_chars, *, normalize_article, jo_label,
                law_name=None, as_of=None):
    """법령 조문단위 목록에서 목차 정보를 반환.

    units: lawService.do '법령.조문.조문단위' 목록.
    article_no: 정규화된 조 번호('제34조').
    law_name, as_of: 목차 조회에 사용한 법령명과 확정된 기준일(YYYYMMDD). 둘 다 주면 표시된
    조문 번호마다 law_article의 MCP 호출 인자를 '다음 호출'에 담는다.
    """
    outline, labels = toc_data(units, article_no, max_chars, normalize_article=normalize_article,
                               jo_label=jo_label)
    if labels and (law_name or "").strip() and str(as_of or "").strip():
        outline["다음 호출"] = [{"name": "law_article", "arguments": args}
                            for args in article_call_arguments(labels, law_name, as_of)]
    return outline


def article_call_arguments(labels, law_name, as_of):
    """표시된 조 번호 순서로 다음 조문 조회에 필요한 인자를 만든다."""
    return [{"law_name": law_name, "article": label, "as_of": as_of} for label in labels]


def toc_data(units, article_no, max_chars, *, normalize_article, jo_label):
    """목차와 화면에 실제 표시된 조 번호를 반환한다. 생략한 조 번호는 제외한다."""
    norm, _ = normalize_article(article_no)

    # 1. 머리(편·장·절·관)와 조문을 분리
    heads = []       # [{"i", "level", "name", "start", "end", "articles"}]
    article_map = {} # norm → {"번호", "제목", "쪽"}
    for i, u in enumerate(units):
        if u.get("조문여부") == "전문":
            content = u.get("조문내용") or ""
            kind = _heading_kind(content)
            if kind is None:
                continue
            name = _clean_heading_name(content)
            level = _heading_level(kind)
            jo_str = jo_label(u.get("조문번호", "0"), u.get("조문가지번호") or "00")
            try:
                no = int(re.search(r"\d+", jo_str).group())
            except Exception:
                continue
            heads.append({"i": i, "level": level, "name": name,
                          "jo_no": no, "articles": []})
        elif u.get("조문여부") == "조문" and u.get("조문번호"):
            jo_str = jo_label(u["조문번호"], u.get("조문가지번호") or "00")
            try:
                no = int(re.search(r"\d+", jo_str).group())
            except Exception:
                continue
            content = u.get("조문내용") or ""
            if is_deleted_article(content, jo_str):
                continue
            title = u.get("조문제목") or ""
            article_map[jo_str] = {"번호": no, "쪽": jo_str, "제목": title,
                                   "content": content}

    if not article_map:
        return {}, []

    # 2. 각 머리의 범위(구간) 결정: 다음 같은수준 이상 머리 직전까지의 조문(삭제 제외)
    for idx, h in enumerate(heads):
        end_idx = len(units)
        for j in range(idx + 1, len(heads)):
            if heads[j]["level"] <= h["level"]:
                end_idx = heads[j]["i"]
                break
        lo = h["i"] + 1
        articles = []
        first_no = None
        last_no = None
        for k in range(lo, end_idx):
            u = units[k]
            if u.get("조문여부") != "조문" or not u.get("조문번호"):
                continue
            js = jo_label(u["조문번호"], u.get("조문가지번호") or "00")
            if js not in article_map:
                continue
            a = article_map[js]
            articles.append(a)
            if first_no is None:
                first_no = a["번호"]
            last_no = a["번호"]
        h["articles"] = articles
        h["first_no"] = first_no
        h["last_no"] = last_no

    # 3. 전체 목차(모든 조)
    items = []
    for a in sorted(article_map.values(), key=lambda x: tuple(map(int, re.findall(r"\d+", x["쪽"])))):
        item = f"{a['쪽']} {a['제목']}" if a["제목"] else a["쪽"]
        items.append(item)
    전체 = " · ".join(items)

    def window(entries):
        full = " · ".join(entries)
        if len(full) <= max_chars:
            return full, entries
        center = next((i for i, item in enumerate(entries) if item.split()[0] == norm), 0)
        lo, hi = center, center + 1

        def render(start, end):
            visible = entries[start:end]
            if start:
                visible = [f"… {entries[0].split()[0]}~{entries[start-1].split()[0]} 생략", *visible]
            if end < len(entries):
                visible = [*visible, f"… {entries[end].split()[0]}~{entries[-1].split()[0]} 생략"]
            return " · ".join(visible)

        while True:
            choices = [(lo - 1, hi), (lo, hi + 1)]
            if center - lo > hi - center - 1:
                choices.reverse()
            fits = next(((a, b) for a, b in choices
                         if 0 <= a and b <= len(entries) and len(render(a, b)) <= max_chars), None)
            if not fits:
                result = render(lo, hi)
                if len(result) <= max_chars:
                    return result, entries[lo:hi]
                entry = entries[center]
                prefix = entry[:max(0, max_chars - 1)]
                visible = [entry] if prefix.startswith(entry.split()[0]) else []
                return prefix + "…", visible
            lo, hi = fits

    def listing(key, entries):
        text, visible = window(entries)
        return {key: text}, [entry.split()[0] for entry in visible]

    # 4. 조가 있는 머리만 유지
    hits = [h for h in heads if h["articles"]]
    if not hits or len(전체) <= max_chars:
        return listing("전체", items)

    # 5. 개요: "이름(첫조~끝조)", 가지번호 포함. 길면 관→절 순으로 빼고, 그래도 넘으면 자름
    def _join(maxlev):
        return " · ".join(f"{h['name']}({h['articles'][0]['쪽']}~{h['articles'][-1]['쪽']})"
                          for h in hits if h["level"] <= maxlev)
    개요 = _join(99)
    for lev in (2, 1):
        if len(개요) <= max_chars:
            break
        개요 = _join(lev)
    if len(개요) > max_chars:
        개요 = 개요[:max(0, max_chars - 7)] + "… 일부 생략"

    # 6. 요청 조가 목록에 있으면 가장 낮은 수준 머리 + 그 범위
    요청 = None
    for h in hits:
        for a in h["articles"]:
            if a["쪽"] == norm:
                if 요청 is None or h["level"] > 요청["level"]:
                    요청 = {"level": h["level"], "name": h["name"], "articles": h["articles"]}
                break

    if 요청:
        same_items = []
        for a in sorted(요청["articles"], key=lambda x: tuple(map(int, re.findall(r"\d+", x["쪽"])))):
            item = f"{a['쪽']} {a['제목']}" if a["제목"] else a["쪽"]
            same_items.append(item)
        section, labels = listing("같은 곳 조문", same_items)
        return {"개요": 개요, "이 조가 속한 곳": 요청["name"], **section}, labels

    return {"개요": 개요}, []
