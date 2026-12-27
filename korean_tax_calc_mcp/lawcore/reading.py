"""법령 원문에서 읽을 조건의 위치와 발췌를 만든다."""
import re
from collections import Counter
from typing import Optional
from unicodedata import numeric

from .runtime import bind


_TAG = re.compile(r"<[^<>]*(?:개정|신설|삭제|제정)[^<>]*>")
_JO = re.compile(r"^(제\s*\d+(?:-\d+)?\s*조(?:의\s*\d+)?)(?![가-힣\d])\s*")
_HANG = re.compile(r"^([①-⑳㉑-㉟㊱-㊿])\s*")
_HO = re.compile(r"^(\d+)(?:의(\d+))?(?:\.(?!\d)|\))\s*")
_MOK = re.compile(r"^(?:([가-힣]{1,2})\.\s*|\(([가-힣]{1,2})\)\s*)")
_SENTENCE_END = re.compile(r"(?<=[가-힣)])\.")
_DEFINITION = re.compile(
    r"^\s*(?:이하|이\s+(?:법|영|규칙|조|항|호)에서).*?"
    r"(?:(?:이라|라)\s*한다|[\"'”’][을를]\s*말한다)\.?\s*$"
)
APPLICATION = re.compile(r"준용하지\s*아니한다|준용한다|준용하며|준용하여|준용하는")
DEEMING = re.compile(r"간주(?:하지\s*아니한다|한다|하며|하여|하는|된다|되어)")
_RULES = (
    ("단서", r"다만(?=[,，\s]|$)|그러하지\s*아니하다"),
    ("우선", r"불구하고"),
    ("제외", r"제외(?:한다|하고|하되|하며|하는|된다|되는)"),
    ("포함", r"포함(?:한다|하지\s*아니한다|하며|하여|하되|되는)"),
    ("한정", r"한정(?:한다|하여|하는|하며)|에\s*한하(?:여|며|고|는|다)|을\s*한도로"
             r"|경우(?:에)?만\b|의\s*범위에서\b"),
    ("의제", r"로\s*(?:본다|보아|보며|보고|보되|보지\s*아니한다)|없는\s*것으로\s*한다"),
    ("준용", APPLICATION.pattern + r"|준용(?:된다|하되)"),
    ("간주", DEEMING),
    ("적용", bind().profile.application_pattern),
)
_PATTERNS = [(kind, re.compile(pattern)) for kind, pattern in _RULES]


def _find_parenthesized(text: str, start: int) -> Optional[tuple[int, int]]:
    """text[start]에서 '('를 찾았을 때 짝 맞는 괄호 묶음 (start, end) 반환.

    중첩 괄호가 있으면 그 짝이 끝날 때까지 함께 건너뛴다.
    """
    depth = 0
    inner_start = -1
    for i in range(start, len(text)):
        if text[i] == "(":
            if depth == 0:
                inner_start = i
            depth += 1
        elif text[i] == ")":
            depth -= 1
            if depth == 0 and inner_start >= 0:
                return (inner_start, i + 1)
    return None


find_parenthesized = _find_parenthesized
PUBLIC_NAMES = ("find_parenthesized", "extract_reading_notes", "attach_reading_notes", "APPLICATION", "DEEMING")


def _parentheses(text):
    spans = []
    stack = []
    for index, char in enumerate(text):
        if char == "(":
            stack.append(index)
        elif char == ")" and stack:
            spans.append((stack.pop(), index + 1))
    return spans


def _sentences_with_locations(text, *, addenda=False, selected_lines=None, initial_hang=""):
    """항·호·목과 부칙 조 번호를 원문 순서대로 추적한다."""
    jo = ho = mok = ""
    hang = initial_hang
    for index, line in enumerate(text.splitlines()):
        line = line.strip()
        if match := _JO.match(line):
            jo = re.sub(r"\s", "", match[1]) if addenda else ""
            hang = ho = mok = ""
            line = line[match.end():]
            if line.startswith("(") and (title := _find_parenthesized(line, 0)):
                line = line[title[1]:].lstrip()
        if match := _HANG.match(line):
            hang, ho, mok = f"제{int(numeric(match[1]))}항", "", ""
            line = line[match.end():]
        if match := _HO.match(line):
            ho, mok = f"제{match[1]}호" + (f"의{match[2]}" if match[2] else ""), ""
            line = line[match.end():]
        if match := _MOK.match(line):
            mok = f"{match[1] or match[2]}목"
            line = line[match.end():]
        if selected_lines is not None and index not in selected_lines:
            continue
        location = " ".join(filter(None, (jo, hang, ho, mok))) or "본문"
        spans = _parentheses(line)
        start = 0
        for match in _SENTENCE_END.finditer(line):
            end = match.end()
            if not any(left < end < right for left, right in spans):
                yield line[start:end].strip(), location
                start = end
        if line[start:].strip():
            yield line[start:].strip(), location


def _quote(text, start, end, match, limit):
    if end - start <= limit:
        return text[start:end].strip()
    left = max(start, match.start() - (limit - 2) * 2 // 3)
    left = min(left, end - (limit - 2))
    left = max(left, match.end() - (limit - 2))
    right = left + limit - 2
    return ("…" if left > start else "") + text[left:right].strip() + ("…" if right < end else "")


def extract_reading_notes(body: str, *, addenda=False, selected_lines=None, initial_hang="") -> list[dict]:
    """조건이 있는 문장 또는 괄호를 발췌한다."""
    notes: list[dict] = []
    cleaned = _TAG.sub(lambda match: "\n" * match[0].count("\n"), body)
    for sentence, location in _sentences_with_locations(
        cleaned, addenda=addenda, selected_lines=selected_lines, initial_hang=initial_hang
    ):
        spans = _parentheses(sentence)
        definitions = [(left, right) for left, right in spans
                       if _DEFINITION.fullmatch(sentence[left + 1:right - 1])]
        clauses: dict[str, list[str]] = {}
        for kind, pattern in _PATTERNS:
            for match in pattern.finditer(sentence):
                if any(left <= match.start() < right for left, right in definitions):
                    continue
                start, end = next(((left, right) for left, right in spans
                             if left <= match.start() < right), (0, len(sentence)))
                quote = _quote(sentence, start, end, match, 120)
                clauses.setdefault(quote, [])
                if kind not in clauses[quote]:
                    clauses[quote].append(kind)
        notes.extend({"위치": location, "종류": "·".join(kinds), "원문": quote}
                     for quote, kinds in clauses.items())
    return notes


def attach_reading_notes(result, body, *, addenda=False, selected_lines=None, compact=False):
    """응답에 조건 건수, 위치별 건수와 길이 예산 안의 발췌를 붙인다."""
    if result.get("error") or not body:
        return result
    scope = re.match(r"^(제\d+항) 제\d+호", result.get("반환 범위", ""))
    options = {"addenda": addenda, "selected_lines": selected_lines,
               "initial_hang": scope[1] if scope else ""}
    notes = extract_reading_notes(body, **options)
    if not notes:
        return result
    locations = Counter(note["위치"] for note in notes)
    order = {location: index for index, location in enumerate(locations)}
    result["읽기 주의 전체 건수"] = len(notes)
    result["읽기 주의 위치별 건수"] = dict(locations)
    budget = 2300 if compact else 2600

    def cost(note):
        return sum(map(len, note.values())) + 35

    if sum(map(cost, notes)) <= budget:
        result["읽기 주의"] = sorted(notes, key=lambda note: order[note["위치"]])
        return result

    # 축약 본문에서 이미 읽을 수 있는 발췌는 생략 구간의 발췌에 자리를 양보한다.
    displayed = result.get("본문", body)
    present = Counter()
    if not addenda and displayed != body:
        present.update((n["위치"], n["원문"]) for n in extract_reading_notes(displayed, **options))
    ranks = Counter()
    ranked = []
    for index, note in enumerate(notes):
        key = (note["위치"], note["원문"])
        in_body = present[key] > 0
        if in_body:
            present[key] -= 1
        group = (in_body, note["위치"])
        ranks[group] += 1
        ranked.append((in_body, ranks[group], index))
    visible = []
    for _, _, index in sorted(ranked):
        note = notes[index]
        budget -= cost(note)
        if budget < 0:
            break
        visible.append(index)
    visible.sort(key=lambda i: (order[notes[i]["위치"]], i))
    result["읽기 주의"] = [notes[i] for i in visible]
    result["읽기 주의 다시 조회"] = (
        "이 조의 필요한 항·호를 paragraph로 지정하세요."
        if not addenda else "해당 공포일을 promulgated로 지정해 부칙을 조회하세요."
    )
    return result
