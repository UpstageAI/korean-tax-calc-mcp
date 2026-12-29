"""scripts/lock_audit — uv.lock 취약점 대조가 위험·높음에서만 실패하는지(네트워크 없이 가짜 OSV 응답으로)."""
from pathlib import Path

from scripts import lock_audit as L

LOCK = '''
version = 1
[[package]]
name = "pillow"
version = "12.3.0"
source = { registry = "https://pypi.org/simple" }

[[package]]
name = "pillow"
version = "13.0.0"
source = { registry = "https://pypi.org/simple" }

[[package]]
name = "korean-tax-calc-mcp"
version = "1.6.2"
source = { editable = "." }
'''

VULNS = {
    "PYSEC-1": {"id": "PYSEC-1", "aliases": ["GHSA-crit"]},
    "GHSA-crit": {"id": "GHSA-crit", "database_specific": {"severity": "CRITICAL"},
                  "affected": [{"package": {"name": "Pillow"}, "ranges": [{"events": [{"introduced": "0"}, {"fixed": "13.0.0"}]}]}]},
    "GHSA-mod": {"id": "GHSA-mod", "database_specific": {"severity": "MODERATE"},
                 "affected": [{"package": {"name": "pillow"}, "ranges": [{"events": [{"introduced": "0"}]}]}]},
    "OSV-x": {"id": "OSV-x"},
}


def fake(by_version):
    def post(url, body):
        assert url.endswith("/querybatch")
        return {"results": [{"vulns": [{"id": i} for i in by_version.get(q["version"], [])]} for q in body["queries"]]}

    def get(url):
        return VULNS[url.rsplit("/", 1)[1]]
    return get, post


def test_locked_packages_registry_only():
    assert L.locked_packages(LOCK) == [("pillow", "12.3.0"), ("pillow", "13.0.0")]


def test_critical_fails_moderate_only_reports():
    get, post = fake({"12.3.0": ["PYSEC-1", "GHSA-crit", "GHSA-mod"], "13.0.0": ["GHSA-mod"]})
    rows, fails = L.audit(L.locked_packages(LOCK), get=get, post=post)
    assert fails == 1                                    # PYSEC-1과 GHSA-crit은 같은 경고 하나로
    crit = [r for r in rows if r["등급"] == "CRITICAL"]
    assert len(crit) == 1 and crit[0]["고친 판"] == ["13.0.0"] and crit[0]["판"] == "12.3.0"
    assert {(r["판"], r["등급"]) for r in rows if r["id"] == "GHSA-mod"} == {("12.3.0", "MODERATE"), ("13.0.0", "MODERATE")}


def test_after_fix_only_moderate_passes():
    get, post = fake({"13.0.0": ["GHSA-mod"]})
    rows, fails = L.audit([("pillow", "13.0.0")], get=get, post=post)
    assert fails == 0 and rows[0]["고친 판"] == []


def test_unknown_severity_fails_unless_allowed():
    get, post = fake({"13.0.0": ["OSV-x"]})
    assert L.audit([("pillow", "13.0.0")], get=get, post=post)[1] == 1
    assert L.audit([("pillow", "13.0.0")], get=get, post=post, allow={"OSV-x"})[1] == 0


def test_allow_file_parsing(tmp_path: Path):
    p = tmp_path / "allow.txt"
    p.write_text("# 주석\nGHSA-crit 고친 판 없음, 쓰지 않는 기능  # 12/29\n\n", "utf-8")
    assert L.load_allow(p) == {"GHSA-crit"}


def test_short_osv_answer_fails_instead_of_passing():
    import pytest
    for body in ({}, {"results": []}, {"results": [{}]}):
        with pytest.raises(RuntimeError):
            L.audit([("a", "1"), ("b", "2")], get=lambda url: {}, post=lambda url, b, body=body: body)
