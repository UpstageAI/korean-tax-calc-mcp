"""'오늘'은 한국 날짜 — 서버 시계가 UTC여도 한국 자정(UTC 15:00)을 경계로 날짜가 바뀐다."""
import datetime as dt
import pathlib
import re

import pytest

from korean_tax_calc_mcp import kst, server as S


def _clock(monkeypatch, utc: dt.datetime):
    class Fixed(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            assert tz is not None, "시간대 없이 now()를 부르면 서버 시계를 따름"
            return utc.astimezone(tz)
    monkeypatch.setattr(kst, "datetime", Fixed)


@pytest.mark.parametrize("utc, kor", [
    (dt.datetime(2026, 12, 31, 14, 59, 59, tzinfo=dt.timezone.utc), dt.date(2026, 12, 31)),   # 한국 23:59:59
    (dt.datetime(2026, 12, 31, 15, 0, 0, tzinfo=dt.timezone.utc), dt.date(2027, 1, 1)),       # 한국 00:00:00 — UTC로는 아직 12.31.
])
def test_today_follows_korea_midnight(monkeypatch, utc, kor):
    _clock(monkeypatch, utc)
    assert kst.today() == kor and kst.now().utcoffset() == dt.timedelta(hours=9)
    # 연도를 넣지 않은 계산: 한국이 새해가 된 순간부터 새해 규정
    assert S._year_or_today(None, "year", "지급연도")[0] == kor.year


def test_package_reads_today_only_through_kst():
    root = pathlib.Path(kst.__file__).parent
    pat = re.compile(r"\b(date|datetime)\.today\(\)|datetime\.now\(|time\.strftime\(|\butcnow\(|\blocaltime\(")
    hits = [f"{p.relative_to(root)}:{i}" for p in sorted(root.rglob("*.py")) if p.name != "kst.py"
            for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1) if pat.search(line)]
    assert hits == []
