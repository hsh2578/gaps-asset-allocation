# -*- coding: utf-8 -*-
"""
balanced 비중 → defensive/aggressive *상대 변환*.

설계 원칙:
  - balanced는 부서장 결정 그대로 (변형 없음)
  - defensive/aggressive는 *상대 multiplier*로 조정
  - 고정 임계값 사용 X (예: "위험자산 30~40%")
  - GAPS 룰 (카테고리 한도, 개별 ≤20%, 위험자산 ≤70%) 절대 준수
  - 30년채는 모든 모드 공통 회피
  - 신생 ETF는 defensive에서만 제외

변환 흐름:
  1. AI cluster ETF 비중 × ai_multiplier
  2. 단기/MMF ETF 비중 × short_safe_multiplier
  3. 차이만큼 *다른 ETF에 비례 분배* (또는 차감)
  4. 카테고리 한도·개별 cap·위험자산 한도 cvxpy projection
"""
from __future__ import annotations
from pathlib import Path

import numpy as np
import pandas as pd
import cvxpy as cp

from mode_config import (
    MODE_CONFIGS, AI_CLUSTER_CODES, SHORT_SAFE_CODES,
    NEW_ETF_CODES, LONG_DURATION_CODES, get_mode_config,
)

# GAPS 카테고리 한도 (절대 위반 X)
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


def transform_mode(balanced_w: pd.DataFrame, mode: str) -> pd.DataFrame:
    """balanced 비중 → 새 모드 비중.

    balanced_w: columns ["code", "name", "category", "weight_pct"]
                weight_pct ∈ [0, 100]
    """
    config = get_mode_config(mode)
    df = balanced_w.copy().reset_index(drop=True)
    df["weight_pct"] = df["weight_pct"].astype(float)

    # balanced는 부서장 결과 *100% 그대로* (재정규화 X, 강제 처리 X)
    if mode == "balanced":
        df["transformed_weight_pct"] = df["weight_pct"]
        return df

    # ------------------------------------------------------------
    # Step 1: 제외 ETF 결정
    # ------------------------------------------------------------
    excluded = set()
    if config.get("long_duration_exclude"):
        excluded |= LONG_DURATION_CODES
    if config.get("new_etf_exclude"):
        excluded |= NEW_ETF_CODES

    df["excluded"] = df["code"].isin(excluded)

    # ------------------------------------------------------------
    # Step 2: AI cluster · 단기 안전자산 상대 조정
    # ------------------------------------------------------------
    ai_mult = config.get("ai_cluster_multiplier", 1.0)
    ss_mult = config.get("short_safe_multiplier", 1.0)

    target = df["weight_pct"].copy() / 100.0  # 0~1
    target[df["excluded"]] = 0  # 제외 ETF 0

    is_ai = df["code"].isin(AI_CLUSTER_CODES) & ~df["excluded"]
    is_ss = df["code"].isin(SHORT_SAFE_CODES) & ~df["excluded"]

    target[is_ai] = target[is_ai] * ai_mult
    target[is_ss] = target[is_ss] * ss_mult

    # 합이 1이 안 됨 → 활성 ETF (AI·SS 외)에 비례 분배 or 비례 축소
    target = target.values
    n = len(target)

    # ------------------------------------------------------------
    # Step 3: cvxpy QP — *target에 최소 거리* + GAPS 룰 준수
    # ------------------------------------------------------------
    w = cp.Variable(n, nonneg=True)
    constraints = [cp.sum(w) == 1]

    # 제외 ETF는 0
    for i in range(n):
        if df.loc[i, "excluded"]:
            constraints.append(w[i] == 0)
        else:
            constraints.append(w[i] <= INDIVIDUAL_CAP)

    # 카테고리 한도
    for cat, limit in CATEGORY_LIMITS.items():
        idx_in_cat = df.index[df["category"] == cat].tolist()
        if idx_in_cat:
            constraints.append(cp.sum(w[idx_in_cat]) <= limit)

    # 위험자산 ≤70% (GAPS 절대 한도)
    risky_idx = df.index[df["category"].isin(RISKY)].tolist()
    if risky_idx:
        constraints.append(cp.sum(w[risky_idx]) <= RISKY_LIMIT)

    # balanced 대비 *상대적* 위험자산 제약 (defensive/aggressive)
    balanced_risky = df.loc[df["category"].isin(RISKY), "weight_pct"].sum() / 100.0
    rel_max = config.get("risky_relative_max")
    rel_min = config.get("risky_relative_min")
    if rel_max is not None and risky_idx:
        constraints.append(cp.sum(w[risky_idx]) <= balanced_risky * rel_max)
    if rel_min is not None and risky_idx:
        target = min(balanced_risky * rel_min, RISKY_LIMIT)
        constraints.append(cp.sum(w[risky_idx]) >= target)

    # balanced 대비 *상대적* 단기/MMF 제약
    balanced_ss = df.loc[df["code"].isin(SHORT_SAFE_CODES), "weight_pct"].sum() / 100.0
    ss_idx_all = df.index[df["code"].isin(SHORT_SAFE_CODES)].tolist()
    ss_rel_max = config.get("short_safe_relative_max")
    ss_rel_min = config.get("short_safe_relative_min")
    if ss_rel_max is not None and ss_idx_all and balanced_ss > 0:
        constraints.append(cp.sum(w[ss_idx_all]) <= balanced_ss * ss_rel_max)
    if ss_rel_min is not None and ss_idx_all and balanced_ss > 0:
        target_ss = min(balanced_ss * ss_rel_min, 0.50)  # GAPS 금리연계 한도 50%
        constraints.append(cp.sum(w[ss_idx_all]) >= target_ss)

    # 목표: target 비중에 최소 거리 + 강한 가중 (AI/SS multiplier 보존)
    weight_priority = np.ones(n)
    weight_priority[is_ai.values] = 3.0   # AI cluster 변환 우선 보존
    weight_priority[is_ss.values] = 2.0   # 단기/MMF 우선 보존
    P = np.diag(weight_priority)

    obj = cp.Minimize(cp.quad_form(w - target, P))
    prob = cp.Problem(obj, constraints)

    try:
        prob.solve()
    except Exception:
        try:
            prob.solve(solver=cp.SCS)
        except Exception:
            df["transformed_weight_pct"] = df["weight_pct"]
            df = df.drop(columns=["excluded"])
            return df

    if w.value is None:
        df["transformed_weight_pct"] = df["weight_pct"]
    else:
        df["transformed_weight_pct"] = w.value * 100  # %

    df = df.drop(columns=["excluded"])
    return df


def transform_all_modes(balanced_w: pd.DataFrame) -> pd.DataFrame:
    """balanced 비중 → 3 모드 모두 산출."""
    result = balanced_w.copy().reset_index(drop=True)
    for mode in ["defensive", "balanced", "aggressive"]:
        m = transform_mode(balanced_w, mode)
        result[f"{mode}_pct"] = m["transformed_weight_pct"]
    return result


# ============================================================
# 모드 비교 요약 통계
# ============================================================
def mode_summary(weights_df: pd.DataFrame, mode_col: str) -> dict:
    w = weights_df[mode_col]
    total = w.sum()
    risky_w = w[weights_df["category"].isin(RISKY)].sum()
    ai_w    = w[weights_df["code"].isin(AI_CLUSTER_CODES)].sum()
    ss_w    = w[weights_df["code"].isin(SHORT_SAFE_CODES)].sum()
    new_w   = w[weights_df["code"].isin(NEW_ETF_CODES)].sum()
    long_w  = w[weights_df["code"].isin(LONG_DURATION_CODES)].sum()
    max_w   = w.max()
    n_etfs  = (w > 0.01).sum()
    return {
        "total":   total,
        "risky":   risky_w,
        "safe":    total - risky_w,
        "ai":      ai_w,
        "short_safe": ss_w,
        "new_etf":  new_w,
        "long":    long_w,
        "max_etf": max_w,
        "n_etfs":  int(n_etfs),
    }


def comparison_table(weights_df: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for mode in ["defensive", "balanced", "aggressive"]:
        s = mode_summary(weights_df, f"{mode}_pct")
        s["mode"] = MODE_CONFIGS[mode]["label"]
        rows.append(s)
    return pd.DataFrame(rows)[["mode","risky","safe","ai","short_safe","new_etf","long","max_etf","n_etfs"]]


# ============================================================
# 테스트
# ============================================================
if __name__ == "__main__":
    import json
    dm_path = Path(r"C:\Users\hsh\Desktop\DB GAPS 대회\agent_outputs\gaps-decision-maker_W21.json")
    dm = json.loads(dm_path.read_text(encoding="utf-8"))

    portfolio = dm.get("final_etf_portfolio", [])
    df = pd.DataFrame(portfolio)[["code","name","category","weight_pct"]]
    print(f"[부서장 balanced 결과] {len(df)}종 ETF, 합 {df['weight_pct'].sum():.2f}%")
    print()

    result = transform_all_modes(df)

    print("=" * 100)
    print("3 모드 비중표")
    print("=" * 100)
    disp = result.copy()
    for col in ["weight_pct","defensive_pct","balanced_pct","aggressive_pct"]:
        disp[col] = disp[col].apply(lambda x: f"{x:>5.2f}%")
    disp["name"] = disp["name"].str[:24]
    print(disp.to_string(index=False))

    print()
    print("=" * 100)
    print("3 모드 요약")
    print("=" * 100)
    summary = comparison_table(result)
    for col in summary.columns:
        if col not in ["mode","n_etfs"]:
            summary[col] = summary[col].apply(lambda x: f"{x:>6.2f}%")
    print(summary.to_string(index=False))
