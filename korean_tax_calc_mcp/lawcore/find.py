"""법령 이름과 일상어로 조문 위치 찾기."""
import json
import math
import re
from collections import Counter

from .calls import CallBudgetExceeded
from .law_text import (
    _AMEND_TAG,
    _HO_NUM,
    _article_mentioned,
    _kw_split,
    _name_key,
    _sentences_with_keywords,
    _title_compress,
    _title_score,
    _호_목_분할,
)
from .addenda import _fetch_law_articles_with_addenda
from .edition import runtime, NoKey, as_of_or_today, version
from .text import _APPENDIX_RE

_DEFAULT_LAWS = runtime.profile.default_laws
_FIND_EXTRA_LAWS = runtime.profile.extra_laws
_FIND_CONCEPTS = runtime.profile.concepts


def _fetch_law_articles(law, ef):
    return _fetch_law_articles_with_addenda(law, ef)[0]


_FIND_CACHE = _fetch_law_articles_with_addenda


def _matching_ho_excerpt(body, kw_words, weights):
    """조 안에서 검색어와 가장 잘 맞는 호의 위치와 발췌를 고른다."""
    # 질문의 '환입일' 같은 날짜 표현은 원문의 '환입된 날'과도 대조한다.
    day_forms = {
        word: re.compile(re.escape(word[:-1]) + r"(?:된|한|되는)\s+날")
        for word in kw_words if re.fullmatch(r"[가-힣]{2,}일", word)
    }
    candidates = []
    occurrences = Counter()
    for paragraph in _호_목_분할(body):
        hang = "" if paragraph["항"] == "전체" else paragraph["항"]
        for item in paragraph["호"]:
            text = _AMEND_TAG.sub("", item["본문"])
            lower = text.lower()
            hits = {}
            for word in kw_words:
                pos = lower.find(word.lower())
                if pos < 0 and word in day_forms:
                    match = day_forms[word].search(lower)
                    if match:
                        pos = match.start()
                if pos >= 0:
                    hits[word] = pos
            occurrences.update(hits.keys())
            if hits and item["호"]:
                candidates.append((f"{hang} {item['호']}".strip(), text, hits))
    if not candidates:
        return "", ""

    # 여러 항·호에 반복되는 문구보다 해당 호를 구별하는 검색어에 더 큰 비중을 둔다.
    relevance = {word: weights[word] / count for word, count in occurrences.items()}
    label, text, hits = max(candidates, key=lambda item: sum(relevance[word] for word in item[2]))
    anchor = max(hits, key=lambda word: (relevance[word], -hits[word]))
    limit = 199 - len(label)
    start = max(0, min(hits[anchor] - limit // 3, len(text) - limit))
    return f"{label} {text[start:start + limit]}", text


def _body_score(body, kw_words, weights):
    bl = body.lower()
    return sum(math.log1p(min(bl.count(w.lower()), 10)) * weights[w] for w in kw_words)


def find_article(keyword, law_name=None, as_of="", n=5, include_subordinate=True, hybrid=True):
    """키워드로 조문 위치를 찾는다. 조문 번호를 모를 때 first step.

    law_name 생략 시 호스트가 지정한 기본 법령을 조회한다.
    """
    kw_words = _kw_split(keyword)
    if not kw_words:
        return {"error": "keyword 필요"}
    if n < 1:
        n = 1
    try: ef = as_of_or_today(as_of)
    except ValueError as e: return {"error": runtime.mask(str(e))}

    if law_name is None:
        target_laws = list(_DEFAULT_LAWS)
        for pattern, extra in _FIND_EXTRA_LAWS.items():
            if re.search(pattern, keyword):
                target_laws.extend(extra)
    elif isinstance(law_name, str):
        target_laws = [law_name]
        if include_subordinate and not law_name.endswith(("시행령", "시행규칙")):
            target_laws.extend(f"{law_name} {suffix}" for suffix in ("시행령", "시행규칙"))
    else:
        target_laws = list(law_name)

    def collect(name):
        mst, _ = version(name, ef)
        return mst, _fetch_law_articles(name, ef)

    all_articles = []
    failures = {}
    no_key_raised = False
    mst_found_any = False
    names = list(dict.fromkeys(target_laws))
    for name, (result, error) in zip(names, runtime.batch(collect, names)):
        if isinstance(error, CallBudgetExceeded):
            raise error
        if isinstance(error, NoKey):
            no_key_raised = True
        elif isinstance(error, runtime.request_errors):
            failures[name] = error
        elif error is not None:
            raise error
        else:
            mst, articles = result
            mst_found_any |= bool(mst)
            all_articles.extend({"적용 시행일": ef, **article, "_law": name} for article in articles)

    if no_key_raised:
        return {"error": runtime.profile.find_key_error,
                "다음 단계": runtime.profile.find_key_hint}

    if failures and not all_articles:
        raise next(iter(failures.values()))

    partial = {"부분 결과": {name: runtime.mask(str(error)) for name, error in failures.items()}} if failures else {}

    if not mst_found_any:
        return {"error": "법령을 찾지 못함 — law_name 확인",
                "다음 단계": runtime.profile.law_name_hint}

    if not all_articles:
        return {"error": "일치하는 조문 없음 — 키워드를 줄이거나 다른 말로",
                "다음 단계": "law_article(law_name, 조, keyword=...)로 해당 항만 조회"}

    # 3. 점수 매기기
    # 제목 전부 일치(모든 키워드 단어가 제목에 있거나, 키워드 압축형이 제목 압축형에 포함)를
    # 한 묶음으로 두고 총점순 정렬, 그 뒤에 나머지를 총점순으로 둔다.
    title_full = []
    others = []
    concept = _kw_split(" ".join(value for phrase, value in _FIND_CONCEPTS.items() if phrase in keyword)) if hybrid else []
    contexts = [f"{a['_law']} {a['조']} {a['제목']} {a['적용 시행일']} {a['본문']}".lower() for a in all_articles]
    weights = {w: 1 + math.log((1 + len(contexts)) / (1 + sum(w.lower() in ctx for ctx in contexts)))
               for w in set(kw_words + concept)}
    exact_jo = re.search(r"제\s*\d+\s*조(?:\s*의\s*\d+)?", keyword)
    jo = _name_key(exact_jo[0]) if exact_jo and not keyword[exact_jo.end():].strip() else ""
    addressed_laws = {name for name in names if _name_key(name) in _name_key(keyword)}
    if addressed_laws:
        addressed_laws = {max(addressed_laws, key=lambda name: (len(name), name))}
    appendix_ref = _APPENDIX_RE.fullmatch(keyword)
    if appendix_ref and appendix_ref[1]:
        jo = f"별표 {int(appendix_ref[1])}" + (f"의{int(appendix_ref[2])}" if appendix_ref[2] else "")
    semantic = []
    for index, a in enumerate(all_articles):
        title_s = _title_score(keyword, a.get("제목", ""), kw_words)
        body_s = _body_score(a.get("본문", ""), kw_words, weights)
        context = contexts[index]
        if concept and all(w.lower() in context for w in concept):
            semantic.append((sum(weights[w] * (2 if w in a["제목"] else 1) for w in concept), index))
        exact_ref = bool(jo and a["조"] == jo and (not addressed_laws or a["_law"] in addressed_laws))
        law_match = a["_law"] in addressed_laws and not jo
        if not (title_s or body_s or exact_ref or law_match):
            continue
        title_text = a.get("제목", "")
        all_in_title = all(w.lower() in title_text.lower() for w in kw_words)
        comp_match = _title_compress(keyword) and _title_compress(keyword) in _title_compress(title_text)
        all_in_body = all(w.lower() in a.get("본문", "").lower() for w in kw_words)
        total = title_s * 5 + body_s + (800 if all_in_title or comp_match else 0) + (10 if all_in_body else 0)
        total += (2 if law_match else 0) + sum(weights[w] for w in kw_words if w.lower() in context)
        comp_title = _title_compress(title_text)
        exact_title_word = len(comp_title) >= 2 and comp_title in kw_words
        if exact_title_word:
            total += 800
        if exact_ref:
            total += 10000
        entry = (total, index)
        if exact_ref or exact_title_word or all_in_title or comp_match:
            title_full.append(entry)
        else:
            others.append(entry)

    title_full.sort(key=lambda x: -x[0])
    others.sort(key=lambda x: -x[0])
    ranked = title_full + others
    if semantic:
        # 두 검색 결과를 순위 역수로 결합한다. 명시 조 번호와 정확한 제목은 우선한다.
        fused = {}
        for stream in (ranked, sorted(semantic, key=lambda pair: -pair[0])):
            for rank, (_, index) in enumerate(stream, 1):
                fused[index] = fused.get(index, 0) + 1 / (10 + rank)
        priority = {index for score, index in ranked if score >= 1000}
        ranked = sorted(((score, index) for index, score in fused.items()),
                        key=lambda pair: (pair[1] not in priority, -pair[0]))
    top = [(score, all_articles[index]) for score, index in ranked[:n]]

    # 4. 관련 부칙 (1위 결과의 법령 부칙에서만, 조문단위 구조에서 파싱한 부칙 중 대상만)
    addenda_for_top = []
    if top and top[0][1]["조"].startswith("제"):
        top_law = top[0][1].get("_law", "")
        top_jo = top[0][1].get("조", "")
        if top_law and top_jo:
            jo_num = re.match(r"^제(\d+)조(?:의\d+)?$", top_jo)
            if jo_num:
                pat = re.compile(re.escape(top_jo) + r"(?!\s*의\s*\d|\d)")
                matched_adds = []
                try:
                    _, adds = _fetch_law_articles_with_addenda(top_law, ef)
                except CallBudgetExceeded:
                    raise
                except Exception:
                    adds = []
                for ad in adds:
                    for ln in ad["lines"]:
                        if _article_mentioned(ln, top_jo):
                            matched_adds.append((ad["date"], ad["head"], ln))
                matched_adds.sort(key=lambda x: x[0], reverse=True)
                for _, head, ln in matched_adds[:2]:
                    m = pat.search(ln)
                    if m:
                        jo_pos = m.start()
                        ctx_start = max(0, jo_pos - 150)
                        ctx_end = min(len(ln), jo_pos + 150)
                        snippet = ln[ctx_start:ctx_end]
                        s = f"{head} — …{snippet}…"
                    else:
                        s = f"{head} — {ln}"
                    if len(s) > 300:
                        s = s[:297] + "..."
                    addenda_for_top.append(s)

    # 5. 결과 구성 (top이 비었으면 "일치하는 조문 없음" 오류)
    if not top:
        return {"error": "일치하는 조문 없음 — 키워드를 줄이거나 다른 말로",
                "다음 단계": "law_article(law_name, 조, keyword=...)로 해당 항만 조회", **partial}

    results = []
    for _, a in top:
        body = a.get("본문", "")
        matched = _sentences_with_keywords(body, kw_words + concept)
        if a["조"].startswith("제"):
            ho_excerpt, ho_body = _matching_ho_excerpt(body, kw_words, weights)
            if ho_excerpt:
                matched = [ho_excerpt] + [
                    snippet for snippet in matched
                    if _HO_NUM.sub("", snippet, count=1).strip() not in ho_body
                ]
        if not matched and a.get("제목"):
            tl = a["제목"].lower()
            if all(w.lower() in tl for w in kw_words):
                matched = [a["제목"][:200]]
        results.append({
            "법령": a.get("_law", law_name or ""),
            "조": a.get("조", ""),
            "제목": a.get("제목", ""),
            "적용 시행일": a.get("적용 시행일", ef),
            "일치 문장": matched[:2] if matched else [],
            "검색 문맥": f"{a['_law']} {a['조']} {a['제목']} (시행 {a['적용 시행일']})",
        })

    out = {"결과": results}
    if addenda_for_top:
        out["관련 부칙"] = addenda_for_top
    out["다음 단계"] = "law_article(law_name, 조, keyword=...)로 해당 항만 조회"

    # 6. 크기 제한: 4000자 초과 시 일치 문장 축소 → 결과 수 축소
    raw = json.dumps(out, ensure_ascii=False)
    if len(raw) > 4000:
        # 일치 문장을 1개로 줄임
        for r in results:
            r["일치 문장"] = r["일치 문장"][:1]
        out2 = {"결과": results}
        if addenda_for_top:
            out2["관련 부칙"] = addenda_for_top
        out2["다음 단계"] = out["다음 단계"]
        raw = json.dumps(out2, ensure_ascii=False)
        if len(raw) > 4000:
            # 결과 수 줄이기
            while len(results) > 1 and len(json.dumps({"결과": results,
                                                          "다음 단계": out["다음 단계"],
                                                          **({"관련 부칙": addenda_for_top} if addenda_for_top else {})},
                                                       ensure_ascii=False)) > 4000:
                results.pop()
            out3 = {"결과": results}
            if addenda_for_top:
                out3["관련 부칙"] = addenda_for_top
            out3["다음 단계"] = out["다음 단계"]
            raw = json.dumps(out3, ensure_ascii=False)
        out = out2 if len(json.dumps(out2, ensure_ascii=False)) <= 4000 else out3

    out.update(partial)
    return out
