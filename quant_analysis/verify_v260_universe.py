# -*- coding: utf-8 -*-
"""
v260509 권장 23종 universe에 대해 KIS API OHLCV 가용성 검증.
- 1년치 데이터 시도
- 응답 길이/시작일/종료일/결측 확인
- 사용 가능 여부 판정 (>= 200 거래일이면 OK, 100~200이면 WARN, < 100이면 FAIL)
"""
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from gaps_kis import get_ohlcv, KIS_BASE_URL, KIS_PROD_URL, KIS_REAL_BASE_URL

# 실투자 URL 강제 (모의투자는 시세 1페이지 제한)
BASE = KIS_REAL_BASE_URL or KIS_PROD_URL

# 권장 23종
UNIVERSE = [
    ("069500", "KODEX 200",                       "국내주식_지수"),
    ("229200", "KODEX 코스닥150",                 "국내주식_지수"),
    ("091160", "KODEX 반도체",                    "국내주식_섹터"),
    ("161510", "PLUS 고배당주",                   "국내주식_섹터"),
    ("102780", "KODEX 삼성그룹",                  "국내주식_섹터"),
    ("360750", "TIGER 미국S&P500",                "해외주식_지수"),
    ("379800", "KODEX 미국S&P500",                "해외주식_지수"),
    ("133690", "TIGER 미국나스닥100",             "해외주식_지수"),
    ("381170", "TIGER 미국테크TOP10 INDXX",       "해외주식_섹터"),
    ("458730", "TIGER 미국배당다우존스",          "해외주식_섹터"),
    ("487230", "KODEX 미국AI전력핵심인프라",      "해외주식_섹터"),
    ("411060", "ACE KRX금현물",                   "FX 및 원자재"),
    ("144600", "KODEX 은선물(H)",                 "FX 및 원자재"),
    ("157450", "TIGER 단기통안채",                "국내채권_종합"),
    ("114260", "KODEX 국고채3년",                 "국내채권_종합"),
    ("273130", "KODEX 종합채권(AA-이상)액티브",   "국내채권_회사채"),
    ("385540", "RISE 종합채권(A-이상)액티브",     "국내채권_회사채"),
    ("453850", "ACE 미국30년국채액티브(H)",       "해외채권_종합"),
    ("458250", "TIGER 미국30년국채스트립",        "해외채권_종합"),
    ("458260", "TIGER 미국투자등급회사채(H)",     "해외채권_회사채"),
    ("468380", "KODEX iShares미국하이일드",       "해외채권_회사채"),
    ("459580", "KODEX CD금리액티브",              "금리연계형/초단기채권"),
    ("488770", "KODEX 머니마켓액티브",            "금리연계형/초단기채권"),
]

end = datetime.now()
start = end - timedelta(days=400)  # ~1년 + 여유

start_str = start.strftime("%Y%m%d")
end_str = end.strftime("%Y%m%d")

print(f"기간: {start_str} ~ {end_str}")
print(f"대상: {len(UNIVERSE)}종\n")
print(f"{'코드':<8}{'종목명':<32}{'카테고리':<22}{'행수':>5}  {'시작일':<11}{'종료일':<11}  {'판정'}")
print("-" * 110)

results = []
for code, name, cat in UNIVERSE:
    try:
        df = get_ohlcv(code, start_str, end_str, base_url=BASE)
        n = len(df)
        if n > 0:
            sd = df.index[0].strftime("%Y-%m-%d")
            ed = df.index[-1].strftime("%Y-%m-%d")
        else:
            sd = ed = "-"

        if n >= 200:
            verdict = "OK"
        elif n >= 100:
            verdict = "WARN (단기지표만 가능)"
        elif n > 0:
            verdict = "FAIL (모멘텀 불가)"
        else:
            verdict = "NO DATA"

        print(f"{code:<8}{name:<32}{cat:<22}{n:>5}  {sd:<11}{ed:<11}  {verdict}")
        results.append((code, name, cat, n, sd, ed, verdict))
    except Exception as e:
        print(f"{code:<8}{name:<32}{cat:<22}  ERR  {e}")
        results.append((code, name, cat, 0, "-", "-", f"ERR: {e}"))

# 요약
print()
print("=" * 60)
ok = sum(1 for r in results if r[6] == "OK")
warn = sum(1 for r in results if r[6].startswith("WARN"))
fail = sum(1 for r in results if r[6].startswith("FAIL") or r[6] == "NO DATA" or r[6].startswith("ERR"))
print(f"OK: {ok} / WARN: {warn} / FAIL: {fail} / TOTAL: {len(results)}")
