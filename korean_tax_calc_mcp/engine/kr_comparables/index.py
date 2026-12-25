"""회사 색인 — 기업개황(회사코드 → 업종코드·결산월·법인구분)을 캐시 폴더에 영구 파일로 쌓는다. Claude 작성(2026-11-17).

- 파일: <캐시 폴더>/corp_index_v1.json  {version, created, updated, corps: {회사코드: {n 회사명, i 업종코드, a 결산월, c 법인구분, d 확인일}},
  days: {YYYYMMDD: [그날 외부감사 공시(감사보고서)를 낸 비상장 회사코드…]}}
- 비상장 모집단: 공시검색(list.json)을 하루 단위로 쪼개 그날 모든 쪽을 넘긴다 — 한 기간에 50쪽(5,000건)이 넘어도 빠지는 회사가 없다.
  하루를 끝까지 받은 날만 days에 적으므로, 중간에 멈추면 다음 실행이 그날부터 다시 받는다(받은 쪽은 캐시).
- 다음 실행부터는 색인으로 업종을 먼저 걸러 업종이 맞는 회사만 재무를 부른다.
"""
import datetime as _dt
import json
import os
from ... import kst

from .dart import DartStop, cache_dir

VERSION = 1
MAX_WINDOW_DAYS = 92
MAX_PAGES_PER_DAY = 300


class CorpIndex:
    def __init__(self, path=None):
        self.path = path or os.path.join(cache_dir(), f"corp_index_v{VERSION}.json")
        self.data = {"version": VERSION, "created": kst.today().isoformat(), "updated": None, "corps": {}, "days": {}}
        if os.path.exists(self.path):
            try:
                d = json.load(open(self.path, encoding="utf-8"))
                if d.get("version") == VERSION:
                    self.data = d
            except (OSError, ValueError):
                pass
        self._dirty = 0
        self._names = {}            # 공시 목록에서 본 회사명(기업개황 전)

    # 회사
    def get(self, code):
        return self.data["corps"].get(code)

    def put(self, code, info):
        self.data["corps"][code] = {"n": info.get("corp_name", ""), "i": info.get("induty_code", ""), "a": info.get("acc_mt", ""),
                                    "c": info.get("corp_cls", ""), "d": kst.today().isoformat()}
        self._dirty += 1
        if self._dirty >= 50:
            self.save()

    def save(self):
        self.data["updated"] = kst.now().replace(tzinfo=None).isoformat(timespec="seconds")
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.data, f, ensure_ascii=False)
        os.replace(tmp, self.path)
        self._dirty = 0

    # 비상장 모집단
    def _filings(self, dc, days, found):
        """요청한 구간을 끝까지 읽은 뒤에만 날짜별 색인을 확정한다."""
        buckets = {day: {} for day in days}
        for page in range(1, MAX_PAGES_PER_DAY + 1):
            result = dc.get("list.json", {"bgn_de": days[0], "end_de": days[-1], "pblntf_ty": "F",
                                         "corp_cls": "E", "page_no": str(page), "page_count": "100"})
            status = result.get("status")
            if status == "013":
                break
            if status != "000":
                raise DartStop(f"비상장 감사보고서 목록 조회 실패 ({status})")
            pages = int(result.get("total_page") or 1)
            if pages > 50 and len(days) > 1:
                middle = len(days) // 2
                self._filings(dc, days[:middle], found)
                self._filings(dc, days[middle:], found)
                return
            for row in result.get("list", []):
                if "감사보고서" not in row.get("report_nm", ""):
                    continue
                day = days[0] if len(days) == 1 else row.get("rcept_dt") or row["rcept_no"][:8]
                if day in buckets:
                    code = row["corp_code"]
                    self._names[code] = row.get("corp_name", "")
                    buckets[day][code] = None
                    found.setdefault(code, None)
            if page >= pages:
                break
        else:
            raise DartStop("비상장 감사보고서 목록의 하루 조회 쪽수 상한에 닿았습니다.")
        today = kst.today().strftime("%Y%m%d")
        for day, codes in buckets.items():
            if day < today:
                self.data["days"][day] = list(codes)
                self._dirty += 1

    def pool(self, dc, bgn, end, as_of=None):
        """접수 기간의 비상장 회사. 기준일을 주면 그날까지, 연간 범위는 한 달 분량씩 조회한다."""
        start, finish = (_dt.datetime.strptime(v, "%Y%m%d").date() for v in (bgn, end))
        max_days = MAX_WINDOW_DAYS if as_of is None else 366
        if finish < start or (finish - start).days >= max_days:
            raise ValueError(f"unlisted_window는 시작 ≤ 끝, {max_days}일 이내")
        if as_of is not None:
            finish = min(finish, as_of, kst.today())
        days = [(start + _dt.timedelta(days=i)).strftime("%Y%m%d") for i in range((finish - start).days + 1)]
        found = {}
        self.cut = None
        today = kst.today().strftime("%Y%m%d")
        batch_size = 31 if as_of is not None else 1
        pos = 0
        try:
            while pos < len(days):
                day = days[pos]
                if day < today and day in self.data["days"]:
                    found.update(dict.fromkeys(self.data["days"][day]))
                    pos += 1
                    continue
                end_pos = pos + 1
                while (end_pos < min(pos + batch_size, len(days)) and days[end_pos] < today
                       and days[end_pos] not in self.data["days"]):
                    end_pos += 1
                self._filings(dc, days[pos:end_pos], found)
                pos = end_pos
        except DartStop as exc:
            self.cut = str(exc)
        return [{"corp_code": code, "corp_name": (self.get(code) or {}).get("n") or self._names.get(code, ""),
                 "stock_code": ""} for code in found]

    def progress(self, pool):
        n = sum(1 for c in pool if c["corp_code"] in self.data["corps"])
        return n, len(pool)
