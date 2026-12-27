"""법령 핵심 층의 사본과 함께 다른 저장소로 옮길 수 있는 시험."""
import ast
import hashlib
import importlib
import json
import os
import shutil
import subprocess
import sys
from datetime import date, datetime, timezone
from pathlib import Path


def core_directory():
    return Path(__file__).resolve().parents[1] / "korean_tax_calc_mcp" / "lawcore"


def test_manifest_covers_every_file():
    core = core_directory()
    manifest = core / "MANIFEST.json"
    # 사본과 목록을 함께 바꿔도 세법 정본 40d75a9와 달라진다.
    assert hashlib.sha256(manifest.read_bytes()).hexdigest() == (
        "0879006d7107943bddf6cb67f519ad768579b1e2e109b46827016196895e041c"
    )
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


def check_lookup():
    import portable
    from portable import edition, find, source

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
    {"lookup": check_lookup, "clocks": check_clocks, "runtime": check_runtime}[sys.argv[1]]()
