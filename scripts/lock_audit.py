"""uv.lock에 잠긴 모든 패키지·판을 OSV(https://osv.dev) 취약점 DB와 대조한다.

위험(CRITICAL)·높음(HIGH) 등급이 하나라도 있으면 종료 코드 1(CI 빨간 불), 중간·낮음은 표로만 알린다.
Python 판 표지와 상관없이 잠긴 판 전부를 본다(Dependabot이 uv.lock을 보는 방식과 같음).
등급은 GitHub 보안 권고(GHSA) 기록의 database_specific.severity를 쓴다. GHSA 별칭이 없는 기록은 '모름'으로 두고 실패로 친다.
고친 판이 없어 당장 할 일이 없는 경고를 검토해 두는 곳: .github/vuln_allow.txt(줄마다 'GHSA-… 사유', #으로 주석).

사용: python -m scripts.lock_audit [uv.lock]
"""
from __future__ import annotations

import json
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any

OSV = "https://api.osv.dev/v1"
FAIL = {"CRITICAL", "HIGH"}
ALLOW_FILE = Path(".github/vuln_allow.txt")


def locked_packages(lock_text: str) -> list[tuple[str, str]]:
    """uv.lock의 [[package]] 이름·판(레지스트리에서 받은 것만, 이 프로젝트 자신은 뺀다)."""
    try:
        import tomllib
    except ModuleNotFoundError:  # Python 3.10
        import tomli as tomllib  # type: ignore[no-redef,import-not-found]
    data = tomllib.loads(lock_text)
    out = []
    for p in data.get("package", []):
        if "registry" in (p.get("source") or {}):
            out.append((p["name"], p["version"]))
    return sorted(set(out))


def _post(url: str, body: dict) -> dict:
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    return _open(req)


def _get(url: str) -> dict:
    return _open(urllib.request.Request(url))


def _open(req) -> dict:
    last: Exception | None = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.loads(r.read().decode())
        except Exception as e:  # noqa: BLE001 — 네트워크 실패는 세 번까지 다시
            last = e
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"OSV 조회 실패({req.full_url}): {last}")


def severity(vuln: dict) -> str:
    """GHSA 기록이면 그 등급, 아니면 '모름'."""
    sev = (vuln.get("database_specific") or {}).get("severity")
    return str(sev).upper() if sev else "모름"


def ghsa_id(vuln: dict) -> str | None:
    if vuln.get("id", "").startswith("GHSA-"):
        return vuln["id"]
    return next((a for a in vuln.get("aliases") or [] if a.startswith("GHSA-")), None)


def fixed_versions(vuln: dict, name: str) -> list[str]:
    out = []
    for aff in vuln.get("affected") or []:
        if (aff.get("package") or {}).get("name", "").lower() != name.lower():
            continue
        for rng in aff.get("ranges") or []:
            out += [ev["fixed"] for ev in rng.get("events") or [] if "fixed" in ev]
    return sorted(set(out))


def load_allow(path: Path = ALLOW_FILE) -> set[str]:
    if not path.exists():
        return set()
    ids = set()
    for line in path.read_text("utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if line:
            ids.add(line.split()[0])
    return ids


def audit(packages: list[tuple[str, str]], get=_get, post=_post, allow: set[str] | None = None) -> tuple[list[dict], int]:
    """(찾은 경고 목록, 실패 수). get·post는 시험에서 바꿔 끼운다."""
    allow = allow or set()
    queries: list[dict[str, Any]] = [{"package": {"name": n, "ecosystem": "PyPI"}, "version": v} for n, v in packages]
    found: list[dict] = []
    for i in range(0, len(queries), 500):
        chunk = queries[i:i + 500]
        res = post(f"{OSV}/querybatch", {"queries": chunk})
        results = res.get("results") if isinstance(res, dict) else None
        if not isinstance(results, list) or len(results) != len(chunk):   # 답이 모자라면 '경고 0'으로 통과하지 않고 실패
            raise RuntimeError(f"OSV querybatch 답의 개수가 질의와 다름({0 if not isinstance(results, list) else len(results)}/{len(chunk)})")
        for q, r in zip(chunk, results):
            for v in r.get("vulns") or []:
                rec = get(f"{OSV}/vulns/{v['id']}")
                gid = ghsa_id(rec)
                if gid and gid != rec.get("id"):
                    rec = get(f"{OSV}/vulns/{gid}")
                found.append({"패키지": q["package"]["name"], "판": q["version"], "id": gid or rec.get("id"),
                              "등급": severity(rec), "고친 판": fixed_versions(rec, q["package"]["name"]),
                              "허용": (gid or rec.get("id")) in allow})
    uniq = {(f["패키지"], f["판"], f["id"]): f for f in found}
    rows = sorted(uniq.values(), key=lambda f: (f["등급"] not in FAIL, f["패키지"], f["id"]))
    fails = sum(1 for f in rows if (f["등급"] in FAIL or f["등급"] == "모름") and not f["허용"])
    return rows, fails


def main(argv: list[str]) -> int:
    lock = Path(argv[1] if len(argv) > 1 else "uv.lock")
    pkgs = locked_packages(lock.read_text("utf-8"))
    rows, fails = audit(pkgs, allow=load_allow())
    print(f"잠긴 패키지 {len(pkgs)}개, 경고 {len(rows)}건, 실패로 치는 것(위험·높음·등급 모름, 허용 목록 밖) {fails}건")
    for f in rows:
        mark = "허용" if f["허용"] else ("실패" if f["등급"] in FAIL or f["등급"] == "모름" else "알림")
        print(f"  [{mark}] {f['등급']:<8} {f['패키지']} {f['판']} {f['id']} 고친 판: {', '.join(f['고친 판']) or '없음'}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
