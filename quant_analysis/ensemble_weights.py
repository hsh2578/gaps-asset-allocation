# -*- coding: utf-8 -*-
"""
L3 — 6모델 앙상블의 간단판 (1/N + Inverse-Vol + Min-Var) + L2 카테고리 점수 tilt.

이 단계의 입력:
  - macro_signals.collect_all() → 10 카테고리별 DataFrame
  - scoring_layer.score_all() → 카테고리 normalized score

출력:
  - 카테고리 raw 비중 (10개, 합=1)
  - L4에서 GAPS QP 제약식으로 projection 됨
"""
from __future__ import annotations
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd

from macro_signals import collect_all
from scoring_layer import score_all

# ============================================================
# 카테고리 대표 시계열 (가격/level 기반)
# ============================================================
#   각 카테고리에서 "변동성·상관" 추정의 기준이 되는 시리즈를 1개 지정.
#   채권은 yield level이 음의 가격 movement (yield ↑ = 가격 ↓) → 역수 또는 부호 반전.
# ============================================================
CATEGORY_PRICE_REF = {
    "국내주식_지수":         ("KOSPI_200",    +1),
    "국내주식_섹터":         ("091160",       +1),  # KODEX 반도체 대표
    "해외주식_지수":         ("SPX",          +1),
    "해외주식_섹터":         ("XLK",          +1),
    "FX 및 원자재":          ("GOLD",         +1),
    "국내채권_종합":         ("KTB_10Y",      -1),  # yield→가격 부호 반전
    "국내채권_회사채":       ("CORP_AA",      -1),
    "해외채권_종합":         ("DGS10",        -1),
    "해외채권_회사채":       ("IG_yield",     -1),
    "금리연계형/초단기채권": ("SOFR",         -1),
}


def build_category_price_panel(signals: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """카테고리별 대표 시계열을 모은 가격 패널. yield 카테고리는 부호 반전된 'price proxy'."""
    series = {}
    for cat, (col, sign) in CATEGORY_PRICE_REF.items():
        df = signals.get(cat)
        if df is None or df.empty or col not in df.columns:
            continue
        s = df[col].dropna()
        if sign < 0:
            # yield → 가격 proxy: 100 - yield 형태로 변환 후 정규화
            s = -s
        series[cat] = s
    panel = pd.DataFrame(series).sort_index().ffill().dropna(how="all")
    return panel


# ============================================================
# 3개 모델: Equal Weight / Inverse-Vol / Min-Var
# ============================================================
def equal_weight(panel: pd.DataFrame) -> pd.Series:
    n = panel.shape[1]
    return pd.Series(1.0/n, index=panel.columns, name="EW")


def inverse_vol(panel: pd.DataFrame, lookback: int = 60) -> pd.Series:
    """역변동성 가중. 마지막 lookback 일 수익률 표준편차."""
    ret = panel.pct_change().dropna(how="all").tail(lookback)
    vol = ret.std()
    inv = 1.0 / vol.replace(0, np.nan)
    w = inv / inv.sum()
    return w.fillna(0).rename("InvVol")


def min_variance(panel: pd.DataFrame, lookback: int = 120,
                 long_only: bool = True) -> pd.Series:
    """공분산 기반 Min-Variance. long-only면 음수 가중 0으로 clip 후 재정규화."""
    ret = panel.pct_change().dropna(how="all").tail(lookback)
    if ret.shape[0] < 20:
        return equal_weight(panel).rename("MinVar")
    cov = ret.cov().values
    n = cov.shape[0]
    try:
        inv = np.linalg.pinv(cov)
        ones = np.ones(n)
        w = inv @ ones
        w = w / w.sum()
    except Exception:
        return equal_weight(panel).rename("MinVar")
    if long_only:
        w = np.clip(w, 0, None)
        if w.sum() > 0:
            w = w / w.sum()
        else:
            w = np.ones(n) / n
    return pd.Series(w, index=panel.columns, name="MinVar")


# ============================================================
# 추가 모델: HRP (Hierarchical Risk Parity, López de Prado 2016)
# ============================================================
def hrp(panel: pd.DataFrame, lookback: int = 252) -> pd.Series:
    """Hierarchical Risk Parity. 공분산 역행렬 불사용 → ill-conditioned에 강함."""
    try:
        from scipy.cluster.hierarchy import linkage
        from scipy.spatial.distance import squareform
    except ImportError:
        return equal_weight(panel).rename("HRP")

    ret = panel.pct_change().dropna(how="all").tail(lookback)
    if ret.shape[0] < 30:
        return equal_weight(panel).rename("HRP")

    corr = ret.corr().fillna(0).values
    n = corr.shape[0]
    # 거리행렬: d = sqrt(0.5 * (1 - corr))
    dist = np.sqrt(np.clip(0.5 * (1 - corr), 0, 1))
    np.fill_diagonal(dist, 0)
    try:
        link = linkage(squareform(dist, checks=False), method="single")
    except Exception:
        return equal_weight(panel).rename("HRP")

    # quasi-diagonalization
    def get_quasi_diag(link):
        link = link.astype(int)
        sort_ix = [link[-1, 0], link[-1, 1]]
        num_items = link[-1, 3]
        while max(sort_ix) >= num_items:
            new = []
            for i in sort_ix:
                if i < num_items:
                    new.append(i)
                else:
                    new.extend([link[i - num_items, 0], link[i - num_items, 1]])
            sort_ix = new
        return sort_ix

    order = get_quasi_diag(link)
    cov = ret.cov().values

    # recursive bisection
    def cluster_var(items):
        sub_cov = cov[np.ix_(items, items)]
        ivp = 1.0 / np.diag(sub_cov)
        ivp = ivp / ivp.sum()
        return float(ivp @ sub_cov @ ivp)

    w = np.ones(n)
    clusters = [order]
    while clusters:
        new_clusters = []
        for c in clusters:
            if len(c) <= 1:
                continue
            mid = len(c) // 2
            left, right = c[:mid], c[mid:]
            vl = cluster_var(left)
            vr = cluster_var(right)
            alpha = 1 - vl / (vl + vr) if (vl + vr) > 0 else 0.5
            for i in left:
                w[i] *= alpha
            for i in right:
                w[i] *= (1 - alpha)
            new_clusters.extend([left, right])
        clusters = new_clusters

    w = w / w.sum() if w.sum() > 0 else np.ones(n) / n
    return pd.Series(w, index=panel.columns, name="HRP")


# ============================================================
# 추가 모델: MDP (Maximum Diversification, Choueifaty 2008)
# ============================================================
def max_diversification(panel: pd.DataFrame, lookback: int = 120) -> pd.Series:
    """Maximum Diversification Portfolio.
    max DR = (w^T σ) / sqrt(w^T Σ w) — Sharpe-like with σ instead of mean.
    Analytical solution: w ∝ Σ^{-1} σ.
    """
    ret = panel.pct_change().dropna(how="all").tail(lookback)
    if ret.shape[0] < 20:
        return equal_weight(panel).rename("MDP")
    sigma = ret.std().values
    cov = ret.cov().values
    try:
        inv = np.linalg.pinv(cov)
        w = inv @ sigma
        w = np.clip(w, 0, None)
        w = w / w.sum() if w.sum() > 0 else np.ones(len(sigma)) / len(sigma)
    except Exception:
        return equal_weight(panel).rename("MDP")
    return pd.Series(w, index=panel.columns, name="MDP")


# ============================================================
# 추가 모델: Black-Litterman
# ============================================================
def black_litterman(panel: pd.DataFrame,
                    P: np.ndarray, Q: np.ndarray, Omega: np.ndarray,
                    w_market: Optional[pd.Series] = None,
                    risk_aversion: float = 2.5,
                    tau: float = 0.05,
                    lookback: int = 252) -> pd.Series:
    """Black-Litterman posterior mean → max-sharpe weights.

    P (V, K), Q (V,), Omega (V, V) — user views
    w_market: prior weights (None이면 1/N)
    """
    ret = panel.pct_change().dropna(how="all").tail(lookback)
    if ret.shape[0] < 30:
        return equal_weight(panel).rename("BL")
    cov = ret.cov().values * 252  # annualize
    n = cov.shape[0]

    if w_market is None:
        w_market_arr = np.ones(n) / n
    else:
        w_market_arr = w_market.reindex(panel.columns).fillna(1/n).values

    # prior π = δ Σ w_mkt
    pi = risk_aversion * cov @ w_market_arr

    # posterior covariance + mean
    try:
        tau_cov_inv = np.linalg.pinv(tau * cov)
        omega_inv = np.linalg.pinv(Omega)
        post_cov_inv = tau_cov_inv + P.T @ omega_inv @ P
        post_cov = np.linalg.pinv(post_cov_inv)
        post_mean = post_cov @ (tau_cov_inv @ pi + P.T @ omega_inv @ Q)
    except Exception:
        return equal_weight(panel).rename("BL")

    # max-sharpe under no shorting: w ∝ Σ_post^{-1} (mu - rf)
    # simplification: w ∝ Σ^{-1} mu
    try:
        w = np.linalg.pinv(cov) @ post_mean
        w = np.clip(w, 0, None)
        w = w / w.sum() if w.sum() > 0 else np.ones(n) / n
    except Exception:
        return equal_weight(panel).rename("BL")
    return pd.Series(w, index=panel.columns, name="BL")


# ============================================================
# 앙상블 + 시그널 tilt
# ============================================================
def ensemble_weights(panel: pd.DataFrame,
                     score_df: Optional[pd.DataFrame] = None,
                     model_weights: dict = None,
                     tilt_strength: float = 0.30,
                     bl_views: Optional[tuple] = None) -> tuple[pd.Series, pd.DataFrame]:
    """6 모델 평균 + score-driven tilt.

    score_df: scoring_layer.score_all() 결과 (column: category, normalized_score)
    tilt_strength: 0~1, baseline에 시그널 점수 얼마나 반영할지
    bl_views: (P, Q, Omega) tuple. None이면 BL은 EW로 fallback.
    """
    if model_weights is None:
        # 6 모델 균등 (1/6씩)
        model_weights = {
            "EW": 1/6, "InvVol": 1/6, "MinVar": 1/6,
            "HRP": 1/6, "MDP": 1/6, "BL": 1/6,
        }

    w_ew = equal_weight(panel)
    w_iv = inverse_vol(panel)
    w_mv = min_variance(panel)
    w_hrp = hrp(panel)
    w_mdp = max_diversification(panel)

    if bl_views is not None:
        P, Q, Omega = bl_views
        w_bl = black_litterman(panel, P, Q, Omega)
    else:
        w_bl = equal_weight(panel).rename("BL")

    weights_df = pd.DataFrame({
        "EW": w_ew, "InvVol": w_iv, "MinVar": w_mv,
        "HRP": w_hrp, "MDP": w_mdp, "BL": w_bl,
    })
    baseline = sum(weights_df[m] * model_weights[m] for m in model_weights)

    # 시그널 tilt: w_tilted ∝ baseline * exp(tilt_strength * score)
    if score_df is not None:
        score_map = dict(zip(score_df["category"], score_df["normalized_score"].fillna(0)))
        tilts = pd.Series(
            {cat: np.exp(tilt_strength * score_map.get(cat, 0)) for cat in baseline.index}
        )
        tilted = baseline * tilts
        tilted = tilted / tilted.sum()
    else:
        tilted = baseline

    weights_df["baseline"] = baseline
    weights_df["final"] = tilted
    return tilted, weights_df


# ============================================================
# 메인
# ============================================================
if __name__ == "__main__":
    import sys
    print("=" * 75)
    print("L3 — 카테고리 앙상블 가중치")
    print("=" * 75)

    signals = collect_all()
    score_df, _ = score_all(signals)
    panel = build_category_price_panel(signals)

    print(f"\n[가격 패널] 카테고리 {panel.shape[1]}개 × {panel.shape[0]}일")
    print(f"  기간: {panel.index[0].date()} ~ {panel.index[-1].date()}")

    weights, breakdown = ensemble_weights(panel, score_df, tilt_strength=0.30)

    print()
    print("=" * 75)
    print("모델별 가중치 + 최종 (tilt 적용)")
    print("=" * 75)
    out = breakdown.copy()
    out["score"] = out.index.map(dict(zip(score_df["category"], score_df["normalized_score"])))
    print(out[["EW", "InvVol", "MinVar", "baseline", "score", "final"]]
          .applymap(lambda x: f"{x:.4f}" if pd.notna(x) and not isinstance(x, str) else x)
          .to_string())

    print()
    print(f"최종 합: {weights.sum():.4f}  (=1.0 이어야 함)")

    out_csv = Path(__file__).parent / "category_weights_W21.csv"
    breakdown.to_csv(out_csv, encoding="utf-8-sig")
    print(f"\n[저장] {out_csv}")
