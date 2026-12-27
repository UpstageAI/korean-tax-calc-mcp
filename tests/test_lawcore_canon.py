"""법령 핵심 층의 사본과 함께 다른 저장소로 옮길 수 있는 시험."""
import ast
import hashlib
import importlib
import json
import os
import pkgutil
import runpy
import shutil
import subprocess
import sys
from datetime import date, datetime, timezone
from pathlib import Path


def core_directory():
    return Path(__file__).resolve().parents[1] / "korean_tax_calc_mcp" / "lawcore"


def test_manifest_covers_every_file():
    """목록 밖 숨김 파일도 검사한다. Finder가 만든 .DS_Store도 사본에서 제거해야 한다."""
    check_manifest(core_directory())


def check_manifest(core):
    manifest = core / "MANIFEST.json"
    expected = json.loads(manifest.read_text(encoding="utf-8"))
    actual = {}
    for path in core.rglob("*"):
        assert not path.is_symlink(), path
        if not path.is_file() or path == manifest:
            continue
        if path.parent.name == "__pycache__" and path.suffix == ".pyc":
            continue
        actual[path.relative_to(core).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    assert actual == expected["files"]


def check_recorded_manifest(core):
    version = runpy.run_path(str(core / "__init__.py"))["CORE_VERSION"]
    table = Path(__file__).with_name("fixtures") / "lawcore_editions.json"
    editions = json.loads(table.read_text(encoding="utf-8"))
    assert version in editions, f"새 판 {version}의 MANIFEST.json SHA-256을 {table.name}에 한 줄 추가하세요"
    digest = hashlib.sha256((core / "MANIFEST.json").read_bytes()).hexdigest()
    assert digest == editions[version], f"기록된 {version}판과 다릅니다. 정본을 바꿨다면 CORE_VERSION을 올리세요"


def test_manifest_matches_recorded_edition():
    check_recorded_manifest(core_directory())


def test_regenerated_manifest_rejects_one_byte_change_in_same_edition(tmp_path):
    import pytest

    core = shutil.copytree(core_directory(), tmp_path / "portable", ignore=shutil.ignore_patterns("__pycache__"))
    changed = core / "__init__.py"
    with changed.open("ab") as out:
        out.write(b"\n")
    with pytest.raises(AssertionError):
        check_manifest(core)

    # 파일 목록까지 새로 썼어도 이미 기록된 판의 바이트는 바꿀 수 없다.
    path = core / "MANIFEST.json"
    manifest = json.loads(path.read_bytes())
    manifest["files"][changed.name] = hashlib.sha256(changed.read_bytes()).hexdigest()
    path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    check_manifest(core)
    with pytest.raises(AssertionError, match="CORE_VERSION을 올리세요"):
        check_recorded_manifest(core)


def test_imports_stay_inside_the_copy_or_standard_library():
    core = core_directory()
    for path in core.rglob("*.py"):
        depth = len(path.relative_to(core).parts)
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ImportFrom) and node.level:
                assert node.level <= depth, (path, node.lineno)
                continue
            if isinstance(node, ast.Import):
                modules = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                modules = [node.module]
            else:
                continue
            for module in modules:
                assert module.split(".")[0] in sys.stdlib_module_names, (path, module)


def test_manifest_rejects_finder_metadata_in_copy(tmp_path):
    import pytest

    core = shutil.copytree(core_directory(), tmp_path / "portable", ignore=shutil.ignore_patterns("__pycache__"))
    (core / ".DS_Store").touch()
    with pytest.raises(AssertionError):
        check_manifest(core)


def run_copy(tmp_path, case):
    shutil.copytree(core_directory(), tmp_path / "portable", ignore=shutil.ignore_patterns("__pycache__"))
    subprocess.run([sys.executable, "-I", "-S", "-B", str(Path(__file__).resolve()), case, str(tmp_path)],
                   cwd=tmp_path, check=True, timeout=30)


def test_renamed_package_without_host(tmp_path):
    run_copy(tmp_path, "lookup")


def test_tax_and_public_clock_options(tmp_path):
    run_copy(tmp_path, "clocks")


def test_configured_runtime_in_copy(tmp_path):
    run_copy(tmp_path, "runtime")


def test_mask_contract_in_copy(tmp_path):
    run_copy(tmp_path, "mask")


def test_call_budget_in_copy(tmp_path, monkeypatch):
    monkeypatch.setenv("LAWCORE_CALL_BUDGET", "1")
    monkeypatch.setenv("LAWCORE_CALL_LOG", str(tmp_path / "calls.jsonl"))
    run_copy(tmp_path, "calls")


def test_public_names_in_copy(tmp_path):
    run_copy(tmp_path, "names")


def test_dated_editions_in_copy(tmp_path):
    run_copy(tmp_path, "editions")


def test_document_readers_in_copy(tmp_path):
    run_copy(tmp_path, "documents")


def test_supplements_and_history_in_copy(tmp_path):
    run_copy(tmp_path, "history")


def check_names():
    import portable

    shared = {
        "edition": {"_get": "get", "_versions": "versions", "jo6": "jo6"},
        "law_text": {"_ARTICLE_RE": "ARTICLE_RE", "_list": "as_list", "_payload_units": "payload_units",
                     "_jo_str": "jo_label", "_title_compress": "title_compress", "_title_score": "title_score"},
        "text": {"_structured_units": "structured_units"},
        "reading": {"_find_parenthesized": "find_parenthesized"},
    }
    modules = [portable]
    for info in pkgutil.walk_packages(portable.__path__, portable.__name__ + "."):
        modules.append(importlib.import_module(info.name))
    for module in modules:
        names = getattr(module, "PUBLIC_NAMES", ())
        assert len(names) == len(set(names)), module.__name__
        for public in names:
            assert hasattr(module, public) and not public.startswith("_")
            if hasattr(module, "_" + public):
                assert getattr(module, public) is getattr(module, "_" + public)
    for name, pairs in shared.items():
        module = importlib.import_module("portable." + name)
        for old, public in pairs.items():
            assert public in module.PUBLIC_NAMES
            assert getattr(module, old) is getattr(module, public)


def check_editions():
    from portable import edition, source

    name = "첫째·둘째법"
    latest = {"법령명한글": name, "법령ID": "01", "법령일련번호": "29", "시행일자": "20260101",
              "공포일자": "20251201", "공포번호": "9"}
    older = {**latest, "법령명한글": "옛이름법", "법령ID": "1", "법령일련번호": "7", "시행일자": "20240101",
             "공포일자": "20231201"}
    other = {**latest, "법령명한글": "첫째ㆍ둘째법", "법령ID": "2", "법령일련번호": "31"}
    variant = {**other, "법령ID": "1"}
    assert edition.named_editions(name, [other, latest, variant]) == [latest, variant]
    assert edition.named_editions("첫째・둘째법", [other, latest]) == []
    reissued = {**other, "법령명한글": name}
    assert edition.named_editions(name, [latest, reissued]) == [latest, reissued]
    later = {**latest, "공포번호": "10", "법령일련번호": "28"}
    repeal = {**later, "시행일자": "20270101", "제개정정보": "일괄폐지", "법령일련번호": "40"}
    named = [other, latest, later, repeal]
    history = [older, {**other, "시행일자": "20240601", "공포일자": "20240101"}]
    recorded = source.RecordedSource(handler=lambda path, query: {
        "LawSearch": {"law": history if "LID=01" in query else named}})
    with source.use(source=recorded):
        assert edition.version(name, "20250101") == (None, None)
        assert edition.version(name, "20250101", by_identity=True) == ("7", "20240101")
        assert edition.version_row(name, "20260101") == later
        assert edition.version_row(name, "20260101", by_identity=True) == later
        assert edition.version_row(name, "20270101", by_identity=True) is None
    # 번호가 없는 두 판과 숫자로 읽을 수 없는 두 판 모두 MST의 숫자 순서를 쓴다.
    for first_no, last_no in [(None, ""), ("별호", "미상"), ("09", "9")]:
        first = {**latest, "공포번호": first_no, "법령일련번호": "9"}
        last = {**later, "공포번호": last_no, "법령일련번호": "10"}
        for rows in ([last, first], [first, last]):
            records = source.RecordedSource(handler=lambda path, query: {"LawSearch": {"law": rows}})
            with source.use(source=records):
                for by_identity in (False, True):
                    assert edition.version(name, "20260101", by_identity=by_identity) == ("10", "20260101")
    # 영문 조문은 별도 목록을 읽으므로 실제로 어느 MST에 JO를 요청했는지도 확인한다.
    from portable import text
    recorded = source.RecordedSource(handler=lambda path, query: (
        {"LawSearch": {"law": [latest, later]}} if path == "lawSearch.do"
        else {"조문내용": query}
    ))
    with source.use(source=recorded):
        assert "MST=28&" in text.article_en(name, "제1조")["본문"]

    assert edition.effective_edition([latest, {**later, "공포일자": "20260301"}], "2026-02-01") == latest
    # 이름이 우연히 같아 보이는 첫 쪽만으로 ID를 고르면, 다음 쪽의 다른 법령을 놓친다.
    incomplete = source.RecordedSource(handler=lambda path, query: {"LawSearch": {"law": latest, "totalCnt": 101}})
    with source.use(source=incomplete):
        try:
            edition.version(name, "20260101", by_identity=True)
        except ValueError:
            pass
        else:
            raise AssertionError("불완전한 이름 검색으로 법령을 특정했습니다")


def check_documents():
    from portable import edition, law_text, law_toc, source, text

    unit = {"조문여부": "조문", "조문번호": "3", "조문가지번호": "0", "조문시행일자": "2025-05-01",
            "조문효력종료일자": "20250531", "조문제목": "범위 <개정>", "조문내용": "제3조(범위)",
            "항": {"항내용": "① 항", "호": {"호내용": "1. 호", "목": {"목내용": ["가. 목", "나. 목"]}}}}
    basic = {"법령명_한글": "예시·법", "시행일자": "20250101", "법령ID": "01"}
    row = {"법령명한글": "예시ㆍ법", "시행일자": "20250101", "법령일련번호": "37", "법령ID": "01"}
    doc = {"기본정보": basic, "법령키": "000000123456789", "조문": {"조문단위": [unit]}}
    assert edition.document_matches(doc, "예시ㆍ법", "37", "20250101")
    assert not edition.document_matches({**doc, "법령일련번호": "38"}, "예시ㆍ법", "37", "20250101")
    assert not edition.document_matches({"법령키": "37"}, "예시ㆍ법", "38", "20250101")
    assert not edition.document_matches({"법령키": doc["법령키"]}, "예시ㆍ법", "37", "20250101")
    assert not edition.document_matches(doc, "다른법", "37", "20250101")
    assert not edition.document_matches(doc, "예시ㆍ법", "37", "20260101")
    for field in ("법령ID", "공포일자", "공포번호"):
        assert not edition.record_matches({field: "01"}, {field: "1"})
        assert edition.record_matches({}, {field: "1"})
    def response(path, query):
        return {"LawSearch": {"law": row}} if path == "lawSearch.do" else {"법령": doc}

    assert edition.record_matches(row, basic)
    with source.use(source=source.RecordedSource(handler=response)):
        assert text.evidence_version("예시ㆍ법", "20250501") is None
        basic.update({"법령명_한글": row["법령명한글"], "법령ID": "02"})
        assert not edition.record_matches(row, basic)
        assert text.evidence_version("예시ㆍ법", "20250501")
    units = doc["조문"]["조문단위"]
    for day in ("20250430", "20250601"):
        assert not text.structured_units(units, as_of=day)
        assert not text.search_articles(doc, "20250101", as_of=day)
    assert text.article_in_force({"조시행일자": "20250502"}, "20250501") is False
    assert text.article_in_force(unit, "2025-05-01")
    assert text.structured_units(units)[0][0] == "제3조의0"
    for branch in ("0", "00", 0, None, "02"):
        assert law_text.jo_label(3, branch, zero_is_main=True) == ("제3조의2" if branch == "02" else "제3조")
    for day in ("20250501", "20250531"):
        lines = text.structured_units(units, as_of=day, zero_is_main=True)
        assert text.search_articles(doc, "20250101", as_of=day, zero_is_main=True) == [
            {"조": "제3조", "제목": "범위", "본문": "제3조(범위)\n① 항\n1. 호\n가. 목\n나. 목", "적용 시행일": "20250101"}]
        assert lines[-1] == ("제3조", "", "", "가. 목\n나. 목")
    options = dict(normalize_article=law_text.normalize_article, jo_label=law_text.jo_label)
    outline, labels = law_toc.toc_data(units, "제3조", 100, **options)
    assert labels == ["제3조의0"] and "다음 호출" not in outline
    args = law_toc.article_call_arguments(labels, "예시법", "20250501")
    assert law_toc.toc_outline(units, "제3조", 100, **options, law_name="예시법", as_of="20250501") == {
        **outline, "다음 호출": [{"name": "law_article", "arguments": args[0]}]}
    assert law_toc.toc_data(units, "제3조", 1, **options)[1] == []


def check_history():
    from portable import addenda, source

    year = "20250101"
    body = ("제정 부칙이다. 부칙 (2023. 2. 1) 제1조(시행일) 부칙 (2011. 2. 3) 제1조에 따라 시행한다."
            "부칙 <제12호, 2024. 12. 1.> 이후 적용한다.")
    sections = addenda.supplement_sections(body, edition_promulgated=year, unit_promulgated="20241201")
    assert [s.promulgated for s in sections] == ["", "20230201", "20241201"]
    assert all(s.edition_promulgated == year for s in sections)
    assert "2011. 2. 3" in sections[1].text
    assert addenda.supplement_sections(" 부칙 (2011. 1. 3) 공포일에 시행한다.")[0].promulgated == "20110103"
    assert addenda.supplement_sections("시행한다.", edition_promulgated=year)[0].promulgated == year
    undated = body.replace("제12호, 2024. 12. 1.", "제12호")
    split = addenda.supplement_sections(undated, edition_promulgated=year, unit_promulgated="20241201")
    assert sorted((s.promulgated for s in split), reverse=True) == ["20241201", "20230201", ""]
    first = {"법령명한글": "예시법", "법령일련번호": "2", "공포번호": "9", "시행일자": year}
    later = {**first, "법령일련번호": "1", "공포번호": "10"}
    assert addenda.ordered_editions([later, first, first]) == [first, later]
    assert list(addenda.body_changes(["가", None, "가", "나"])) == ["기준", "확인 불가", "그대로", "바뀜"]
    def response(path, query):
        if path == "lawSearch.do":
            return {"LawSearch": {"law": [later, first]}}
        if "JO=" in query:
            return {"법령": {"조문내용": query}}
        return {"법령": {"기본정보": {"공포일자": year}, "부칙": {"부칙단위": {"부칙내용": body, "부칙공포일자": year}}}}

    with source.use(source=source.RecordedSource(handler=response), clock=source.FixedClock(year)):
        assert len(addenda.history("예시법", "제1조")["연혁"]) == 1
        rows = addenda.history("예시법", "제1조", compare_editions=True)["연혁"]
        assert [(r["상태"], r["이 조 변경"]) for r in rows] == [("연혁", "기준"), ("현행", "바뀜")]
        assert [r["공포일"] for r in addenda.addenda("예시법")["부칙"]] == [year]


def check_mask():
    from portable import runtime, source

    def mask(text, *, literal=True):
        return "가린 오류" if literal else text.replace("original", "masked")

    runtime.configure(runtime.Runtime(mask=mask))
    assert runtime.is_configured() and not runtime.active.profile.default_laws
    from portable import find
    assert find.find_article("사건", as_of="invalid") == {"error": "가린 오류"}
    remote = source.DrfSource(oc="", base="https://example.invalid", mask=mask,
                              request=lambda *a, **kw: b'{"value":"original"}')
    assert remote.get("lookup", "") == {"value": "masked"}

    from email.message import Message
    from urllib.error import HTTPError
    def failed(request, **options):
        headers = Message()
        headers["Location"] = "old-location"
        raise HTTPError(request.full_url, 503, "unavailable", headers, None)

    remote = source.DrfSource(oc="", base="https://example.invalid", mask=mask, request=failed)
    try:
        remote.get("lookup", "")
    except HTTPError as error:
        assert error.code == 503 and error.headers.get("Location") is None
        assert not list(error.headers.items())
    else:
        raise AssertionError("HTTP 오류가 조회자에게 전달되어야 합니다")


def check_lookup():
    import portable
    from portable import runtime
    assert not runtime.is_configured()
    from portable import edition, find, source
    assert not runtime.is_configured() and edition._versions.cache_info().maxsize == 0
    try:
        runtime.configure(runtime.Runtime())
    except RuntimeError:
        assert not runtime.is_configured()
    else:
        raise AssertionError("엔진을 불러온 뒤에는 런타임을 등록할 수 없습니다")

    core = Path(portable.__file__).parent
    manifest = json.loads((core / "MANIFEST.json").read_text(encoding="utf-8"))
    assert manifest["CORE_VERSION"] == portable.CORE_VERSION
    for path in core.glob("*.py"):
        if path.stem != "__init__":
            importlib.import_module("portable." + path.stem)

    assert not (find._DEFAULT_LAWS or find._FIND_EXTRA_LAWS or find._FIND_CONCEPTS)
    response = {"법령명한글": "예시법", "법령일련번호": "1", "시행일자": "20250101"}
    recorded = source.RecordedSource(handler=lambda path, query: {"LawSearch": {"law": response}})
    with source.use(source=recorded, clock=source.FixedClock("2026-01-01")):
        assert find.find_article("사건")["error"] == "법령을 찾지 못함 — law_name 확인"
        assert not recorded.calls
        assert edition.version("예시법") == ("1", "20250101")
    assert recorded.calls[0][0] == "lawSearch.do"


def check_calls():
    from portable.calls import CallBudgetExceeded
    from portable.source import DrfSource

    sent = []

    def transport(req, **kwargs):
        sent.append(req)
        return b"{}"

    secret = "example-portable-credential"
    source = DrfSource(oc=secret, base="https://example.invalid", request=transport)
    assert source.get("lawSearch.do", "target=eflaw&query=sample") == {}
    try:
        source.get("lawService.do", "target=eflaw&MST=1")
    except CallBudgetExceeded as error:
        assert (error.limit, error.used) == (1, 1)
    else:
        raise AssertionError("상한 뒤의 전송은 차단해야 합니다")
    assert len(sent) == 1
    raw = Path(os.environ["LAWCORE_CALL_LOG"]).read_text(encoding="utf-8")
    assert secret not in raw
    rows = [json.loads(line) for line in raw.splitlines()]
    assert [(row["attempt"], row["blocked"]) for row in rows] == [(1, False), (2, True)]


def check_clocks():
    from portable.source import SystemClock

    env = "EXAMPLE_CLOCK_DAY"
    instant = datetime(2025, 12, 31, 15, tzinfo=timezone.utc)
    for value in ("20240229", "2024-02-29"):
        os.environ[env] = value
        fixed = SystemClock(env)
        os.environ[env] = "2025-02-29"
        assert fixed.today() == date(2024, 2, 29)
    try:
        SystemClock(env)
    except ValueError as error:
        assert str(error) == f"{env}: 유효한 날짜를 YYYYMMDD 또는 YYYY-MM-DD 형식으로 입력하세요"
    else:
        raise AssertionError("생성 때 잘못된 날짜를 거부해야 합니다")

    public = SystemClock(env, read_each_time=True, ignore_invalid=True, parse_date=date.fromisoformat,
                         now=lambda: instant)
    assert public.today() == date(2026, 1, 1)
    for value in ("", "   "):
        os.environ[env] = value
        tax = SystemClock(env, now=lambda: instant)
        assert tax.today() == public.today() == date(2026, 1, 1)
        os.environ[env] = " 2024-02-29 "
        assert tax.today() == date(2026, 1, 1)
        assert public.today() == date(2024, 2, 29)
    os.environ[env] = "2024-W01-1"
    try:
        iso_day = date.fromisoformat(os.environ[env])
    except ValueError:  # 지원하는 ISO 표기는 파이썬 판을 따른다.
        iso_day = date(2026, 1, 1)
    assert public.today() == iso_day


def check_runtime():
    from functools import lru_cache
    from portable import runtime, source

    requests = []
    jobs = []
    def open_request(req, *, site, ctx):
        requests.append((req.full_url, site))
        return b'{"LawSearch": {}}'

    def start_job(job):
        jobs.append(job)
        return lambda: (job(), None)

    profile = runtime.Profile(default_laws=("예시법",), concepts={"가": "나"})
    runtime.configure(runtime.Runtime(open_request=open_request, start_job=start_job,
                                      ttl_cache=lru_cache, profile=profile))
    from portable import addenda, edition, find, links
    assert runtime.is_configured()

    assert find._DEFAULT_LAWS is profile.default_laws
    assert find._FIND_CONCEPTS is profile.concepts
    remote = source.DrfSource(oc="", base="https://example.invalid")
    with source.use(source=remote):
        for _ in range(2):
            assert edition.version("예시법") == (None, None)
        assert len(requests) == 1 and requests[0][1] == "law"

    row = {"법령명한글": "예시법", "법령일련번호": "1", "시행일자": "20250101"}
    fixture = source.RecordedSource(handler=lambda path, query: {"LawSearch": {"law": row}})
    with source.use(source=fixture, clock=source.FixedClock("20251231")):
        assert edition.version("예시법") == ("1", "20250101")
        assert addenda.history("예시법", "제1조")["연혁"][0]["시행일"] == "20250101"
        assert jobs
        assert links.tiers("예시법", "제1조")[0]["조"] == "제1조"
    with source.use(source=remote):
        assert edition.version("예시법") == (None, None)
        assert len(requests) == 2


if __name__ == "__main__":
    # -I -S로 작업 트리, PYTHONPATH, 설치된 패키지가 모두 없는 프로세스에서 실행한다.
    sys.path.insert(0, sys.argv[2])
    {"calls": check_calls, "lookup": check_lookup, "clocks": check_clocks, "runtime": check_runtime, "mask": check_mask,
     "names": check_names, "editions": check_editions, "documents": check_documents, "history": check_history}[sys.argv[1]]()
