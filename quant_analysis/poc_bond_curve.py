# -*- coding: utf-8 -*-
"""
C단계 PoC — 해외채권_종합 시그널 (베어스티프닝 검출).

목표:
  1. FRED에서 미국채 2Y/10Y/30Y + Fed funds rate + Core PCE 수집
  2. 커브 shape 계산: 30Y-10Y, 10Y-2Y, 10Y-3M
  3. 베어스티프닝 검출 (단기 yield Δ vs 장기 yield Δ)
  4. 현재 thesis(4.5% policy put) 부합도 확인
"""
import os
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd
import requests
from dotenv import load_dotenv

load_dotenv(Path(r"C:\Users\hsh\Desktop\DB GAPS 대회\.env"))

FRED_KEY = os.getenv("FRED_API_KEY", "")
assert FRED_KEY, "FRED_API_KEY 누락"

FRED_BASE = "https://api.stlouisfed.org/fred/series/observations"


def fred_series(series_id: str, start: str = "2022-01-01") -> pd.Series:
    """FRED 시리즈 받아 pd.Series 반환 (NaN 제거)."""
    params = {
        "series_id": series_id,
        "api_key": FRED_KEY,
        "file_type": "json",
        "observation_start": start,
    }
    r = requests.get(FRED_BASE, params=params, timeout=20)
    r.raise_for_status()
    obs = r.json().get("observations", [])
    rows = []
    for o in obs:
        v = o["value"]
        if v == "." or v == "":
            continue
        rows.append((pd.Timestamp(o["date"]), float(v)))
    s = pd.Series(dict(rows), name=series_id).sort_index()
    return s


# ============================================================
# 1. 데이터 수집
# ============================================================
print("=" * 75)
print("C단계 PoC — 해외채권_종합 시그널 (베어스티프닝)")
print("=" * 75)
print()

SERIES = {
    "DGS2":   "미국채 2년 yield",
    "DGS10":  "미국채 10년 yield",
    "DGS30":  "미국채 30년 yield",
    "DGS3MO": "미국채 3개월 yield",
    "T10Y2Y": "10Y - 2Y (공식)",
    "T10Y3M": "10Y - 3M (공식, 침체 지표)",
    "DFF":    "Fed funds effective rate",
    "PCEPILFE": "Core PCE Price Index",
    "T10YIE": "10년 인플레 기대 (BEI)",
    "DFII10": "10년 TIPS yield (실질금리)",
}

data = {}
print(f"FRED에서 {len(SERIES)}개 시리즈 수집...")
print()
for sid, name in SERIES.items():
    s = fred_series(sid, start="2022-01-01")
    data[sid] = s
    last = s.dropna().iloc[-1]
    last_dt = s.dropna().index[-1].strftime("%Y-%m-%d")
    print(f"  {sid:<10} {name:<32} 최근: {last:>7.3f}  ({last_dt})  N={len(s)}")

df = pd.DataFrame(data).sort_index().ffill()
df = df.loc["2024-01-01":]  # 최근 2년 윈도우

print()
print(f"통합 DataFrame: {df.shape}, 기간 {df.index[0].strftime('%Y-%m-%d')} ~ {df.index[-1].strftime('%Y-%m-%d')}")

# ============================================================
# 2. 커브 shape 파생 시그널
# ============================================================
df["curve_30y_10y"] = df["DGS30"] - df["DGS10"]
df["curve_10y_2y"]  = df["DGS10"] - df["DGS2"]
df["curve_10y_3m"]  = df["DGS10"] - df["DGS3MO"]

# 실질 10년 (Core PCE YoY 대비)
df["pce_yoy"] = df["PCEPILFE"].pct_change(252) * 100  # 일별 환산
df["real_10y_pce"] = df["DGS10"] - df["pce_yoy"]

# ============================================================
# 3. 베어스티프닝 검출
# ============================================================
#   Bear Steepening: 장기 yield ↑↑, 단기 yield ↑ (혹은 ↓ 약하게) → curve 가팔라짐
#   Bear Flattening: 단기 yield ↑↑, 장기 yield ↑ → curve 평탄
#   Bull Steepening: 단기 ↓↓ → curve 가팔라짐 (경기침체 직전 패턴)
#   Bull Flattening: 장기 ↓↓ → curve 평탄

LOOKBACK_DAYS = 30
print()
print("=" * 75)
print(f"커브 movement 분석 (최근 {LOOKBACK_DAYS}일)")
print("=" * 75)

end_idx = df.index[-1]
start_idx = df.loc[:end_idx].index[-LOOKBACK_DAYS]

d_2y   = df.loc[end_idx, "DGS2"]   - df.loc[start_idx, "DGS2"]
d_10y  = df.loc[end_idx, "DGS10"]  - df.loc[start_idx, "DGS10"]
d_30y  = df.loc[end_idx, "DGS30"]  - df.loc[start_idx, "DGS30"]
d_curve_30_10 = df.loc[end_idx, "curve_30y_10y"] - df.loc[start_idx, "curve_30y_10y"]
d_curve_10_2  = df.loc[end_idx, "curve_10y_2y"]  - df.loc[start_idx, "curve_10y_2y"]

print(f"{'  ':<4}{'시작':<14}{'현재':<14}{'Δ (bp)':>10}")
print("-" * 50)
for sid, label in [("DGS2","2Y"), ("DGS10","10Y"), ("DGS30","30Y"),
                    ("curve_30y_10y","30Y-10Y"), ("curve_10y_2y","10Y-2Y"),
                    ("DFF","Fed funds"), ("T10YIE","10Y BEI"), ("DFII10","10Y TIPS")]:
    sv = df.loc[start_idx, sid]
    ev = df.loc[end_idx, sid]
    delta_bp = (ev - sv) * 100
    print(f"  {label:<10}{sv:>7.3f}%      {ev:>7.3f}%      {delta_bp:>+7.1f}")

# 베어스티프닝 판정
print()
print("[Regime 판정]")
if d_30y > d_2y + 0.10:  # 장기 30bp 이상 더 오름
    regime = "Bear Steepening (장기금리 우위 상승)"
elif d_2y > d_30y + 0.10:  # 단기 30bp 이상 더 오름
    regime = "Bear Flattening (단기금리 우위 상승)"
elif d_30y < d_2y - 0.10 and d_30y < 0:
    regime = "Bull Flattening (장기금리 우위 하락 — 경기둔화)"
elif d_2y < d_30y - 0.10 and d_2y < 0:
    regime = "Bull Steepening (단기금리 우위 하락 — Fed pivot)"
else:
    regime = "Sideways / 혼조"

print(f"  → {regime}")
print(f"  • 단기(2Y) Δ {d_2y*100:+.0f}bp, 장기(30Y) Δ {d_30y*100:+.0f}bp")
print(f"  • 30Y-10Y 스프레드: {df.loc[start_idx,'curve_30y_10y']*100:.0f}bp → {df.loc[end_idx,'curve_30y_10y']*100:.0f}bp")

# ============================================================
# 4. Thesis 부합도: 4.5% policy put
# ============================================================
print()
print("=" * 75)
print("Thesis 부합도: 10Y UST가 4.5% policy put을 돌파했는가")
print("=" * 75)
cur_10y = df["DGS10"].iloc[-1]
cur_30y = df["DGS30"].iloc[-1]
print(f"  현재 10Y: {cur_10y:.3f}%  (policy put 4.5% {'돌파' if cur_10y > 4.5 else '미달'})")
print(f"  현재 30Y: {cur_30y:.3f}%  (policy put 5.0% {'돌파' if cur_30y > 5.0 else '미달'})")
print()

# 4.5% 돌파일 카운트 (지난 60일)
recent60 = df["DGS10"].iloc[-60:]
above_45 = (recent60 > 4.5).sum()
print(f"  지난 60거래일 중 10Y가 4.5% 위에 머문 일수: {above_45}/60 ({above_45/60*100:.0f}%)")

# ============================================================
# 5. Z-score 정규화 (PoC 수준)
# ============================================================
print()
print("=" * 75)
print("Z-score 정규화 (lookback 252일)")
print("=" * 75)

zscore_signals = {}
for sid in ["DGS10", "DGS30", "curve_30y_10y", "curve_10y_2y", "T10YIE", "DFII10"]:
    s = df[sid].dropna()
    mu = s.rolling(252).mean()
    sd = s.rolling(252).std()
    z = (s - mu) / sd
    cur_z = z.iloc[-1]
    zscore_signals[sid] = cur_z
    print(f"  {sid:<16}: z = {cur_z:+.2f}")

# ============================================================
# 6. 카테고리 점수 (해외채권_종합)
# ============================================================
print()
print("=" * 75)
print("해외채권_종합 카테고리 점수 (sample)")
print("=" * 75)

# 시그널 가중치 (임시 균등)
weights = {
    "CR_10Y":    ("DGS10",          +1, 0.20),  # CR positive (yield 높을수록 캐리 좋음 → 매수 매력)
    "CR_30Y":    ("DGS30",          +1, 0.15),
    "SP_30_10":  ("curve_30y_10y",  -1, 0.20),  # 스프레드가 너무 가팔라지면 장기 매도 압력 → 카테고리 비중 ↓
    "SP_10_2":   ("curve_10y_2y",   -1, 0.10),
    "MC_BEI":    ("T10YIE",         -1, 0.20),  # 인플레 기대 ↑ → 채권 매도
    "MC_TIPS":   ("DFII10",         -1, 0.15),  # 실질금리 ↑ → 듀레이션 위험
}

score = 0
print(f"{'시그널':<14}{'series':<18}{'z':>7}{'sign':>6}{'weight':>8}{'기여':>10}")
print("-" * 70)
for name, (sid, sign, w) in weights.items():
    z = zscore_signals[sid]
    contrib = sign * w * z
    score += contrib
    print(f"  {name:<12}{sid:<18}{z:>+7.2f}{sign:>+6}{w:>8.2f}{contrib:>+10.3f}")

print(f"\n  ➡ 카테고리 raw score: {score:+.3f}")
print(f"     (해석: 양수 → 카테고리 비중 ↑, 음수 → 비중 ↓)")
print(f"     {'채권 매수 우호' if score > 0 else '채권 매수 비우호 — 비중 축소'}")

# 결과 CSV 저장
out_csv = Path(__file__).parent / "poc_bond_curve_output.csv"
df.to_csv(out_csv, encoding="utf-8-sig")
print(f"\n[저장] {out_csv}")
