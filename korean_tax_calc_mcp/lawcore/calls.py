"""법제처·국세청 전송 직전의 프로세스 공용 호출 기록과 상한."""
from __future__ import annotations

import json
import os
import re
import sys
import time
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from threading import Lock
from typing import TypeVar
from urllib.parse import parse_qsl, urlsplit
from urllib.request import Request

PUBLIC_NAMES = ("attempt", "counts_own_attempts", "CallBudgetExceeded", "reset_for_tests")
_KST = timezone(timedelta(hours=9))
_Transport = TypeVar("_Transport", bound=Callable)


class CallBudgetExceeded(Exception):
    def __init__(self, limit: int, used: int):
        self.limit = limit
        self.used = used
        super().__init__(f"조회 상한 도달 (상한 {limit}회, 사용 {used}회) — "
                         "같은 상한에서는 다시 시도해도 같습니다. 추가 조회는 승인된 상한을 올려야 합니다.")


def _read_budget() -> int | None:
    value = os.environ.get("LAWCORE_CALL_BUDGET")
    if value is None:
        return None
    if re.fullmatch(r"\+?[0-9]+", value.strip()):
        try:
            return int(value)
        except ValueError:  # 인터프리터가 허용하는 정수 자릿수를 넘었다.
            pass
    raise ValueError("LAWCORE_CALL_BUDGET에는 0 이상의 정수를 지정하세요")


_lock = Lock()
_budget = _read_budget()
_log_path = os.environ.get("LAWCORE_CALL_LOG")
_used = _attempts = 0
_warned = False


def reset_for_tests() -> None:
    """시험 사이에 시작 환경을 다시 읽고 횟수와 기록 실패 경고를 초기화한다."""
    global _budget, _log_path, _used, _attempts, _warned
    with _lock:
        _budget = _read_budget()
        _log_path = os.environ.get("LAWCORE_CALL_LOG")
        _used = _attempts = 0
        _warned = False


def counts_own_attempts(transport: _Transport) -> _Transport:
    """재시도를 포함해 직접 attempt를 부르는 전송 함수에 표시한다."""
    transport.lawcore_counts_attempts = True  # type: ignore[attr-defined]
    return transport


def _identifiers(site: str, request: Request | str) -> dict[str, str]:
    url = urlsplit(request if isinstance(request, str) else request.full_url)
    pairs = parse_qsl(url.query)
    query = dict(pairs)
    endpoint = url.path.rsplit("/", 1)[-1]
    fields = {}
    if site == "law":
        if endpoint in ("lawSearch.do", "lawService.do"):
            fields["endpoint"] = endpoint
        for key in ("target", "query", "MST", "efYd", "JO", "ID", "LID", "page"):
            value = query.get(key, "")
            # 식별 칸에 주소나 인증 변수가 섞여도 그대로 기록하지 않는다.
            if re.fullmatch(r"[\w ·ㆍ().,-]+", value):
                fields[key] = value
    elif site == "nts":
        data = request.data if isinstance(request, Request) else None
        form = dict(parse_qsl(data.decode("utf-8", "replace"))) if isinstance(data, bytes) else query
        action = form.get("actionId", "")
        if re.fullmatch(r"[A-Za-z0-9_]+", action):
            fields["target"] = action
        # 검색 본문과 헤더는 기록하지 않고 문서·법령 식별 번호만 고른다.
        try:
            params = json.loads(form.get("paramData", "{}"))
        except (ValueError, RecursionError):
            params = {}
        if isinstance(params, dict):
            document = params.get("dcmDVO")
            ids = {**params, "ntstDcmId": document.get("ntstDcmId")} if isinstance(document, dict) else params
            for key in ("ntstDcmId", "ntstBscId", "txaAgrmBscId"):
                identifier = ids.get(key)
                if isinstance(identifier, (int, str)) and re.fullmatch(r"[0-9]+", str(identifier)):
                    fields[key] = str(identifier)
    # 인증값이 식별 칸에도 반복된 경우를 가린다. 원래 주소와 헤더는 출력하지 않는다.
    private_keys = {"oc", "servicekey", "apikey", "api_key", "access_token", "token", "password"}
    secrets = [value for key, value in pairs if key.lower() in private_keys]
    if isinstance(request, Request):
        for key, value in request.header_items():
            if key.lower() in ("authorization", "proxy-authorization", "x-api-key"):
                secrets.append(value.rsplit(" ", 1)[-1])
    for secret in secrets:
        if secret:
            fields = {k: v.replace(secret, "***") for k, v in fields.items()}
    return fields


def _write_log(path: str, stamp: float, site: str, request: Request | str, blocked: bool) -> None:
    global _warned
    row = {"time": datetime.fromtimestamp(stamp, _KST).isoformat(), "site": site,
           **_identifiers(site, request), "attempt": _attempts, "blocked": blocked}
    try:
        with open(path, "a", encoding="utf-8") as stream:
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")
    except (OSError, ValueError):
        if not _warned:
            _warned = True
            print("LAWCORE_CALL_LOG에 기록할 수 없습니다. 로그 경로와 쓰기 권한을 확인하세요.", file=sys.stderr)


def attempt(site: str, request: Request | str) -> None:
    """전송할 자리를 한 번 확보하거나 CallBudgetExceeded를 낸다. 두 설정은 시작 때 읽는다."""
    global _used, _attempts
    if _budget is None and not _log_path:
        return
    with _lock:
        _attempts += 1
        blocked = _budget is not None and _used >= _budget
        if _log_path:
            _write_log(_log_path, time.time(), site, request, blocked)
        if _budget is not None and blocked:
            raise CallBudgetExceeded(_budget, _used)
        _used += 1
