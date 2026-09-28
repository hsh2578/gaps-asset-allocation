# -*- coding: utf-8 -*-
"""
ETF 단위 정량 평가 (Phase 2).

흐름:
  1. 에이전트 7명 JSON에서 recommended_etfs 모두 수집
  2. KIS API로 각 ETF 가격 시계열 (캐시 사용)
  3. 5 모델 ETF 단위 적용 (InvVol·MinVar·HRP·MDP·BL)
  4. GAPS 카테고리 한도 cvxpy QP
  5. ETF 비중 산출 → agent_outputs/etf_quant_baseline_W{n}.csv

부서장이 이 결과 + 에이전트 리포트를 모두 받아 최종 결정.
"""
from __future__ import annotations
import json
import re
import sys
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
from macro_signals import _kis_close_cached

import cvxpy as cp

ROOT = Path(r"C:\Users\hsh\Desktop\DB GAPS 대회")
AGENT_OUT = ROOT / "agent_outputs"

ANALYST_AGENTS = [
    "gaps-domestic-equity-analyst",
    "gaps-international-equity-analyst",
    "gaps-bond-analyst",
    "gaps-fx-commodity-analyst",
]

CATEGORY_LIMITS = {
    "국내주식_지수":         0.30,
    "국내주식_섹터":         0.15,
    "해외주식_지수":         0.30,
    "해외주식_섹터":         0.10,
    "FX 및 원자재":          0.20,
    "국내채권_종합":         0.50,
    "국내채권_회사채":       0.30,
    "해외채권_종합":         0.50,
    "해외채권_회사채":       0.30,
    "금리연계형/초단기채권": 0.50,
}
RISKY = {"국내주식_지수","국내주식_섹터","해외주식_지수","해외주식_섹터","FX 및 원자재"}
INDIVIDUAL_CAP = 0.20
RISKY_LIMIT = 0.70


# ============================================================
# Step 1: 에이전트 JSON에서 ETF 추출
# ============================================================
def _fix_json_pluses(text: str) -> str:
    """+0.5 같은 비표준 양수 부호 제거 (JSON spec 위반 fix)."""
    return re.sub(r'(:\s*)\+(\d)', r'\1\2', text)


def collect_agent_recommended_etfs(week: int) -> pd.DataFrame:
    """에이전트 4명의 JSON에서 추천 ETF 종합."""
    rows = []
    for agent in ANALYST_AGENTS:
        p = AGENT_OUT / f"{agent}_W{week}.json"
        if not p.exists():
            print(f"  ⚠ {p.name} 없음, skip")
            continue
        text = _fix_json_pluses(p.read_text(encoding="utf-8"))
        try:
            data = json.loads(text)
        except json.JSONDecodeError as e:
            print(f"  ❌ {p.name} 파싱 실패: {e}")
            continue
        cats = data.get("categories", {})
        for cat, info in cats.items():
            for etf in info.get("recommended_etfs", []):
                code = etf.get("code", "")
                if not code:
                    continue
                rows.append({
                    "code":               code,
                    "name":               etf.get("name", ""),
                    "category":           cat,
                    "agent":              agent,
                    "weight_suggested":   etf.get("weight_overall_pct_suggested", 0) / 100.0,
                    "category_view":      info.get("view", "neutral"),
                    "agent_confidence":   info.get("confidence", 0.5),
                    "weight_within_cat":  etf.get("weight_within_category", 0),
                })
    df = pd.DataFrame(rows)
    # 중복 제거 (동일 code 여러 에이전트 추천 시 — 우선 1행만)
    df = df.drop_duplicates(subset=["code"]).reset_index(drop=True)
    return df


# ============================================================
# Step 2: KIS 가격 시계열
# ============================================================
def fetch_etf_prices(codes: list[str], start: str = "2025-01-01") -> pd.DataFrame:
    """ETF 코드 list → 가격 DataFrame (캐시 사용)."""
    prices = {}
    for code in codes:
        # 6자리 숫자만 (0061Z0, 0016X0 같은 비표준 코드는 KIS에서 안 받을 수 있음)
        if not code.isdigit():
            print(f"  ⚠ {code} 비표준 코드 — KIS skip")
            continue
        try:
            s = _kis_close_cached(code, start=start)
            if s.empty:
                print(f"  ⚠ {code} 데이터 없음")
                continue
            prices[code] = s
        except Exception as e:
            print(f"  ⚠ {code} 실패: {e}")
    if not prices:
        return pd.DataFrame()
    df = pd.DataFrame(prices).sort_index().ffill()
    return df


# ============================================================
# Step 3: 5 모델 ETF 단위
# ============================================================
def equal_weight(codes: list[str]) -> pd.Series:
    n = len(codes)
    return pd.Series(1.0/n, index=codes, name="EW")


def inverse_vol(prices: pd.DataFrame, lookback: int = 60) -> pd.Series:
    ret = prices.pct_change().dropna(how="all").tail(lookback)
    vol = ret.std()
    inv = 1.0 / vol.replace(0, np.nan)
    w = inv / inv.sum()
    return w.fillna(0).rename("InvVol")


def min_variance(prices: pd.DataFrame, lookback: int = 120) -> pd.Series:
    ret = prices.pct_change().dropna(how="all").tail(lookback)
    if ret.shape[0] < 20:
        return equal_weight(list(prices.columns)).rename("MinVar")
    cov = ret.cov().values
    n = cov.shape[0]
    try:
        inv = np.linalg.pinv(cov)
        w = inv @ np.ones(n)
        w = w / w.sum()
        w = np.clip(w, 0, None)
        w = w / w.sum() if w.sum() > 0 else np.ones(n) / n
    except Exception:
        return equal_weight(list(prices.columns)).rename("MinVar")
    return pd.Series(w, index=prices.columns, name="MinVar")


def hrp(prices: pd.DataFrame, lookback: int = 252) -> pd.Series:
    try:
        from scipy.cluster.hierarchy import linkage
        from scipy.spatial.distance import squareform
    except ImportError:
        return equal_weight(list(prices.columns)).rename("HRP")

    ret = prices.pct_change().dropna(how="all").tail(lookback)
    if ret.shape[0] < 30:
        return equal_weight(list(prices.columns)).rename("HRP")

    corr = ret.corr().fillna(0).values
    n = corr.shape[0]
    dist = np.sqrt(np.clip(0.5 * (1 - corr), 0, 1))
    np.fill_diagonal(dist, 0)
    try:
        link = linkage(squareform(dist, checks=False), method="single")
    except Exception:
        return equal_weight(list(prices.columns)).rename("HRP")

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
            vl, vr = cluster_var(left), cluster_var(right)
            alpha = 1 - vl / (vl + vr) if (vl + vr) > 0 else 0.5
            for i in left:
                w[i] *= alpha
            for i in right:
                w[i] *= (1 - alpha)
            new_clusters.extend([left, right])
        clusters = new_clusters

    w = w / w.sum() if w.sum() > 0 else np.ones(n) / n
    return pd.Series(w, index=prices.columns, name="HRP")


def max_diversification(prices: pd.DataFrame, lookback: int = 120) -> pd.Series:
    ret = prices.pct_change().dropna(how="all").tail(lookback)
    if ret.shape[0] < 20:
        return equal_weight(list(prices.columns)).rename("MDP")
    sigma = ret.std().values
    cov = ret.cov().values
    try:
        inv = np.linalg.pinv(cov)
        w = inv @ sigma
        w = np.clip(w, 0, None)
        w = w / w.sum() if w.sum() > 0 else np.ones(len(sigma)) / len(sigma)
    except Exception:
        return equal_weight(list(prices.columns)).rename("MDP")
    return pd.Series(w, index=prices.columns, name="MDP")


def black_litterman_etf(prices: pd.DataFrame,
                         agent_views: pd.Series,
                         risk_aversion: float = 2.5,
                         tau: float = 0.05,
                         lookback: int = 252) -> pd.Series:
    """ETF level BL. agent_views = 에이전트 권고 비중 (BL의 prior)."""
    ret = prices.pct_change().dropna(how="all").tail(lookback)
    if ret.shape[0] < 30:
        return equal_weight(list(prices.columns)).rename("BL")
    cov = ret.cov().values * 252
    n = cov.shape[0]

    # prior = 에이전트 권고 정규화
    w_market = agent_views.reindex(prices.columns).fillna(1/n).values
    w_market = w_market / max(w_market.sum(), 1e-6)

    pi = risk_aversion * cov @ w_market

    # absolute view: 각 ETF에 대한 에이전트 권고
    P = np.eye(n)
    Q = pi.copy()  # 에이전트 권고가 곧 prior → simplification
    Omega = np.diag(np.diag(cov) * (1 - 0.7) * 0.04)  # confidence 0.7

    try:
        tau_cov_inv = np.linalg.pinv(tau * cov)
        omega_inv = np.linalg.pinv(Omega)
        post_cov_inv = tau_cov_inv + P.T @ omega_inv @ P
        post_cov = np.linalg.pinv(post_cov_inv)
        post_mean = post_cov @ (tau_cov_inv @ pi + P.T @ omega_inv @ Q)
        w = np.linalg.pinv(cov) @ post_mean
        w = np.clip(w, 0, None)
        w = w / w.sum() if w.sum() > 0 else np.ones(n) / n
    except Exception:
        return equal_weight(list(prices.columns)).rename("BL")
    return pd.Series(w, index=prices.columns, name="BL")


# ============================================================
# Step 4: GAPS QP
# ============================================================
def apply_gaps_qp(baseline: pd.Series, etf_meta: pd.DataFrame,
                   risky_limit: float = RISKY_LIMIT) -> pd.Series:
    """ETF baseline 비중 → GAPS 카테고리 한도·개별 한도·위험합 만족하는 비중."""
    codes = list(baseline.index)
    n = len(codes)
    b = baseline.values

    w = cp.Variable(n, nonneg=True)
    constraints = [cp.sum(w) == 1]

    for i, code in enumerate(codes):
        # 개별 ETF cap 20%
        constraints.append(w[i] <= INDIVIDUAL_CAP)

    # 카테고리 합산 한도
    cat_map = dict(zip(etf_meta["code"], etf_meta["category"]))
    for cat, limit in CATEGORY_LIMITS.items():
        idx_in_cat = [i for i, c in enumerate(codes) if cat_map.get(c) == cat]
        if idx_in_cat:
            constraints.append(cp.sum(w[idx_in_cat]) <= limit)

    # 위험자산 합 ≤70%
    risky_idx = [i for i, c in enumerate(codes) if cat_map.get(c) in RISKY]
    if risky_idx:
        constraints.append(cp.sum(w[risky_idx]) <= risky_limit)

    prob = cp.Problem(cp.Minimize(cp.sum_squares(w - b)), constraints)
    prob.solve()
    if w.value is None:
        return baseline
    return pd.Series(w.value, index=codes, name="QP")


# ============================================================
# 메인
# ============================================================
def main(week: int):
    print("=" * 75)
    print(f"ETF 단위 정량 평가 — W{week}")
    print("=" * 75)

    # Step 1: 에이전트 추천 ETF
    print("\n[1] 에이전트 추천 ETF 수집")
    etf_meta = collect_agent_recommended_etfs(week)
    print(f"  → {len(etf_meta)}종 ETF (직원 4명 분석가)")

    # Step 2: 가격 시계열
    print("\n[2] KIS 가격 시계열 수집")
    codes = etf_meta["code"].tolist()
    prices = fetch_etf_prices(codes)
    print(f"  → {prices.shape[1]}종 가격 데이터, {prices.shape[0]}일")
    if prices.shape[1] < 3:
        print("  ❌ ETF 가격 데이터 부족 — 중단")
        return

    # 가격 받은 ETF만 evaluation 대상
    available_codes = list(prices.columns)
    etf_meta_avail = etf_meta[etf_meta["code"].isin(available_codes)].set_index("code").loc[available_codes].reset_index()

    # Step 3: 5 모델
    print("\n[3] 5 모델 ETF 단위 평가")
    agent_views = etf_meta.set_index("code")["weight_suggested"]
    w_ew  = equal_weight(available_codes)
    w_iv  = inverse_vol(prices)
    w_mv  = min_variance(prices)
    w_hrp = hrp(prices)
    w_mdp = max_diversification(prices)
    w_bl  = black_litterman_etf(prices, agent_views)

    breakdown = pd.DataFrame({
        "EW": w_ew, "InvVol": w_iv, "MinVar": w_mv,
        "HRP": w_hrp, "MDP": w_mdp, "BL": w_bl,
    })
    # EW 제외 5 모델 평균
    breakdown["baseline_5mdl"] = breakdown[["InvVol","MinVar","HRP","MDP","BL"]].mean(axis=1)

    # Step 4: GAPS QP
    print("\n[4] GAPS QP 제약 적용")
    qp_weights = apply_gaps_qp(breakdown["baseline_5mdl"], etf_meta_avail)
    breakdown["QP_final"] = qp_weights

    # 메타 정보 결합
    result = etf_meta_avail.merge(
        breakdown[["EW","InvVol","MinVar","HRP","MDP","BL","baseline_5mdl","QP_final"]],
        left_on="code", right_index=True
    )

    # 정렬: 카테고리 → QP 비중
    result = result.sort_values(["category", "QP_final"], ascending=[True, False])

    # 출력
    print()
    print("=" * 75)
    print(f"ETF 단위 정량 평가 결과 — {len(result)}종")
    print("=" * 75)
    cols = ["code","name","category","weight_suggested","baseline_5mdl","QP_final"]
    disp = result[cols].copy()
    disp["weight_suggested"] = disp["weight_suggested"].apply(lambda x: f"{x*100:.2f}%")
    disp["baseline_5mdl"]    = disp["baseline_5mdl"].apply(lambda x: f"{x*100:.2f}%")
    disp["QP_final"]         = disp["QP_final"].apply(lambda x: f"{x*100:.2f}%")
    disp["name"] = disp["name"].str[:28]
    print(disp.to_string(index=False))

    print(f"\nQP 최종 합: {result['QP_final'].sum()*100:.2f}%")
    risky_sum = result[result["category"].isin(RISKY)]["QP_final"].sum()
    print(f"위험자산 합: {risky_sum*100:.2f}% (한도 70%)")

    # 저장
    out_csv = AGENT_OUT / f"etf_quant_baseline_W{week}.csv"
    result.to_csv(out_csv, index=False, encoding="utf-8-sig")
    print(f"\n[저장] {out_csv}")


if __name__ == "__main__":
    week = int(sys.argv[1]) if len(sys.argv) > 1 else 21
    main(week)
