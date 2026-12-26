"""칸 고정 표본 호출(tests/data/tool_contract_calls.json의 "_mock")에 쓰는 가짜 외부 응답 — 네트워크 없이 도구 출력의 칸을 보기 위함.
가짜 응답은 각 도구의 기존 시험(test_stock_price·test_official_price·test_kr_comparable_candidates)이 쓰는 것을 그대로 쓴다. Claude 작성(2026-12-26)."""
import contextlib
import functools


@contextlib.contextmanager
def _swap(module, name, new):
    old = getattr(module, name)
    setattr(module, name, new)
    try:
        yield
    finally:
        setattr(module, name, old)


@contextlib.contextmanager
def stock_fake():
    from korean_tax_calc_mcp.engine import calc_stock_price as SP
    from tests.test_stock_price import fake
    with _swap(SP, "stock_price", functools.partial(SP.stock_price, fetch=fake, name_lookup=lambda t: "가상종목")):
        yield


@contextlib.contextmanager
def vworld_fake():
    from korean_tax_calc_mcp.engine import calc_official_price as OP
    from tests.test_official_price import fake
    with _swap(OP, "official_price", functools.partial(OP.official_price, fetch=fake)):
        yield


@contextlib.contextmanager
def dart_fake():
    from korean_tax_calc_mcp.engine.kr_comparables import candidates as KRC
    from tests.test_kr_comparable_candidates import Transport, _client
    with _swap(KRC, "run", functools.partial(KRC.run, client=_client(Transport()))):
        yield


MOCKS = {"stock_fake": stock_fake, "vworld_fake": vworld_fake, "dart_fake": dart_fake}
