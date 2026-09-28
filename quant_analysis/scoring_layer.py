# -*- coding: utf-8 -*-
"""
L2 — Z-score 정규화 + 카테고리 점수.

흐름:
  macro_signals.collect_all() → 10 DataFrames
  →  각 시그널 252일 rolling Z-score
  →  시그널 가중합 (sign × weight × z)
  →  카테고리별 raw_score
  →  cross-category Z 한 번 더 (앙상블 input 정규화)

산출물:
  - category_scores_W{n}.csv  : 카테고리 raw + normalized score
  - signal_zscore_dump.csv    : 모든 시그널 z 디버깅용
"""
from __future__ import annotations
import math
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd

from macro_signals import collect_all

# ============================================================
# 시그널 가중치 정의 (매핑 매트릭스 §4 구현)
# ============================================================
#   sign = +1: 값이 높을수록 카테고리 매력 ↑  (TR, CR)
#   sign = -1: 값이 높을수록 카테고리 매력 ↓  (VL, SP·축소형, 일부 MC)
#
#   weight: 카테고리 내 합계가 1.0이 되도록 정규화
# ============================================================
SIGNAL_WEIGHTS: dict[str, dict[str, tuple[int, float]]] = {
    "국내주식_지수": {
        "KOSPI_200":  (+1, 0.40),
        "KOSDAQ_150": (+1, 0.30),
        "KR_CPI_YoY": (-1, 0.30),
    },
    "국내주식_섹터": {
        "091160": (+1, 0.40),  # KODEX 반도체
        "305720": (+1, 0.30),  # KODEX 2차전지산업
        "395160": (+1, 0.30),  # KODEX AI반도체 (KIS fallback에 의존)
    },
    "해외주식_지수": {
        "SPX":    (+1, 0.35),
        "NDX":    (+1, 0.30),
        "VIX":    (-1, 0.15),
        "VXN":    (-1, 0.10),
        "UNRATE": (-1, 0.10),
    },
    "해외주식_섹터": {
        "XLK":  (+1, 0.30),
        "SOXX": (+1, 0.25),
        "XLV":  (+1, 0.15),
        "XLE":  (+1, 0.15),
        "XLF":  (+1, 0.15),
    },
    "FX 및 원자재": {
        "WTI":    (+1, 0.20),
        "GOLD":   (+1, 0.20),
        "SILVER": (+1, 0.10),
        "DXY":    (-1, 0.10),
        "T10YIE": (+1, 0.15),  # 인플레 기대 ↑ → 원자재 매력 ↑
        "DFII10": (-1, 0.15),  # 실질금리 ↑ → 금/원자재 매력 ↓
        "USDKRW": (-1, 0.10),  # KRW 약세는 KRW 표시 원자재에는 +지만 보수적으로
    },
    "국내채권_종합": {
        "KTB_10Y":       (+1, 0.30),  # yield level 높을수록 캐리 매력
        "KTB_30Y":       (+1, 0.25),
        "curve_30y_10y_kr": (-1, 0.20),  # 너무 가파르면 장기 매도 압력
        "curve_10y_3y_kr":  (-1, 0.10),
        "KTB_3Y":        (+1, 0.15),
    },
    "국내채권_회사채": {
        "CORP_AA":          (+1, 0.40),
        "credit_spread_AA": (+1, 0.30),  # 스프레드 넓으면 캐리·평균회귀 매력
        "KTB_3Y":           (+1, 0.30),
    },
    "해외채권_종합": {
        "DGS10":         (+1, 0.25),  # yield level
        "DGS30":         (+1, 0.20),
        "curve_30y_10y": (-1, 0.15),  # 가팔라지면 장기 매도 (베어스티프닝 회피)
        "curve_10y_2y":  (-1, 0.05),
        "T10YIE":        (-1, 0.15),  # 인플레 기대 ↑ → 채권 매도
        "DFII10":        (-1, 0.10),  # 실질금리 ↑ → 듀레이션 위험
        "DFF":           (+1, 0.10),  # Fed funds 높을수록 캐리 매력
    },
    "해외채권_회사채": {
        "IG_yield":    (+1, 0.30),
        "HY_yield":    (+1, 0.20),
        "IG_OAS":      (+1, 0.15),  # 스프레드 넓을수록 캐리 매력
        "HY_OAS":      (+1, 0.10),
        "HY_minus_IG": (-1, 0.10),  # 너무 벌어지면 신용 우려
        "UNRATE":      (-1, 0.15),
    },
    "금리연계형/초단기채권": {
        "SOFR": (+1, 0.40),
        "DFF":  (+1, 0.30),
        "CD91": (+1, 0.30),
    },
}


# ============================================================
# Z-score 정규화
# ============================================================
def rolling_zscore(s: pd.Series, lookback: int = 252) -> pd.Series:
    """252거래일(=1년) 롤링 Z-score. 데이터 부족 시 expanding으로 fallback."""
    s = s.dropna()
    if len(s) < 60:
        return pd.Series(dtype=float)
    if len(s) < lookback:
        mu = s.expanding(min_periods=30).mean()
        sd = s.expanding(min_periods=30).std()
    else:
        mu = s.rolling(lookback).mean()
        sd = s.rolling(lookback).std()
    z = (s - mu) / sd
    return z.replace([np.inf, -np.inf], np.nan)


def category_score(df: pd.DataFrame, weights: dict[str, tuple[int, float]],
                   lookback: int = 252) -> tuple[float, pd.DataFrame]:
    """카테고리 raw_score + 시그널별 기여도 표 반환."""
    rows = []
    total = 0.0
    total_w = 0.0
    for sig, (sign, w) in weights.items():
        if sig not in df.columns:
            rows.append({"signal": sig, "z": np.nan, "sign": sign, "weight": w,
                         "contrib": np.nan, "status": "missing"})
            continue
        z_series = rolling_zscore(df[sig], lookback=lookback)
        if z_series.empty:
            rows.append({"signal": sig, "z": np.nan, "sign": sign, "weight": w,
                         "contrib": np.nan, "status": "insufficient"})
            continue
        z_last = z_series.iloc[-1]
        if math.isnan(z_last):
            rows.append({"signal": sig, "z": np.nan, "sign": sign, "weight": w,
                         "contrib": np.nan, "status": "nan"})
            continue
        z_clipped = float(np.clip(z_last, -3, 3))  # 극단치 winsorize
        contrib = sign * w * z_clipped
        total += contrib
        total_w += w
        rows.append({"signal": sig, "z": z_clipped, "sign": sign, "weight": w,
                     "contrib": contrib, "status": "ok"})
    breakdown = pd.DataFrame(rows)
    norm_score = total / total_w if total_w > 0 else np.nan
    return norm_score, breakdown


def score_all(signals: dict[str, pd.DataFrame],
              lookback: int = 252) -> tuple[pd.DataFrame, dict[str, pd.DataFrame]]:
    """전체 10 카테고리 점수 + 카테고리별 시그널 기여도."""
    scores = []
    breakdowns = {}
    for cat, weights in SIGNAL_WEIGHTS.items():
        df = signals.get(cat, pd.DataFrame())
        if df.empty:
            scores.append({"category": cat, "raw_score": np.nan, "valid_signals": 0})
            breakdowns[cat] = pd.DataFrame()
            continue
        raw, bd = category_score(df, weights, lookback=lookback)
        n_ok = (bd["status"] == "ok").sum()
        n_total = len(bd)
        scores.append({"category": cat, "raw_score": raw,
                       "valid_signals": f"{n_ok}/{n_total}"})
        breakdowns[cat] = bd

    score_df = pd.DataFrame(scores)

    # cross-category Z 정규화 (mean=0, std=1) — 앙상블 input 통일성
    raw_vals = score_df["raw_score"].dropna()
    if len(raw_vals) >= 2:
        mu, sd = raw_vals.mean(), raw_vals.std()
        if sd > 0:
            score_df["normalized_score"] = (score_df["raw_score"] - mu) / sd
        else:
            score_df["normalized_score"] = 0.0
    else:
        score_df["normalized_score"] = np.nan

    # 해석 라벨
    def label(z):
        if pd.isna(z): return "-"
        if z > 1.0: return "Strong Overweight"
        if z > 0.3: return "Overweight"
        if z > -0.3: return "Neutral"
        if z > -1.0: return "Underweight"
        return "Strong Underweight"
    score_df["tilt"] = score_df["normalized_score"].apply(label)

    return score_df, breakdowns


# ============================================================
# 메인
# ============================================================
if __name__ == "__main__":
    import sys
    print("=" * 75)
    print("L2 — 카테고리 점수 layer")
    print("=" * 75)
    print()
    print("[1] 시그널 수집...")
    signals = collect_all()
    print()

    print("[2] Z-score 정규화 + 점수 계산...")
    score_df, breakdowns = score_all(signals)
    print()

    print("=" * 75)
    print("카테고리 점수 (10개) — W21, 2026-05-22 기준")
    print("=" * 75)
    pd.set_option("display.max_colwidth", 30)
    pd.set_option("display.width", 120)
    print(score_df.to_string(index=False))
    print()

    print("=" * 75)
    print("카테고리별 시그널 기여 (digest)")
    print("=" * 75)
    for cat, bd in breakdowns.items():
        if bd.empty:
            continue
        ok = bd[bd["status"] == "ok"]
        if ok.empty:
            print(f"\n[{cat}] — 유효 시그널 없음")
            continue
        print(f"\n[{cat}]")
        print(ok[["signal", "z", "sign", "weight", "contrib"]].to_string(index=False, float_format="%+.3f"))

    # 저장
    out_dir = Path(__file__).parent
    score_df.to_csv(out_dir / "category_scores_W21.csv", index=False, encoding="utf-8-sig")
    full = pd.concat(
        [bd.assign(category=cat) for cat, bd in breakdowns.items() if not bd.empty],
        ignore_index=True,
    )
    full.to_csv(out_dir / "signal_zscore_dump.csv", index=False, encoding="utf-8-sig")
    print(f"\n[저장]")
    print(f"  {out_dir/'category_scores_W21.csv'}")
    print(f"  {out_dir/'signal_zscore_dump.csv'}")
