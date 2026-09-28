# -*- coding: utf-8 -*-
"""
L4 — GAPS QP 제약식 projection.

목적함수: baseline 가중치와의 L2 거리 최소화
제약식 (v260509 룰북, CLAUDE.md 기재):
  - 위험자산 합 ≤ 70%
  - 국내주식_지수  ≤ 30%
  - 국내주식_섹터  ≤ 15%
  - 해외주식_지수  ≤ 30%
  - 해외주식_섹터  ≤ 10%
  - FX 및 원자재   ≤ 20%
  - 국내채권_종합  ≤ 50%
  - 국내채권_회사채 ≤ 30%
  - 해외채권_종합  ≤ 50%
  - 해외채권_회사채 ≤ 30%
  - 금리연계/초단기 ≤ 50%
  - 합 = 100%
  - 개별 ≥ 0
"""
from pathlib import Path
import numpy as np
import pandas as pd

try:
    import cvxpy as cp
    HAS_CVXPY = True
except ImportError:
    HAS_CVXPY = False
    print("⚠ cvxpy 미설치 — pip install cvxpy 필요")

# GAPS 카테고리별 한도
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

RISKY = ["국내주식_지수", "국내주식_섹터", "해외주식_지수",
         "해외주식_섹터", "FX 및 원자재"]
SAFE  = ["국내채권_종합", "국내채권_회사채", "해외채권_종합",
         "해외채권_회사채", "금리연계형/초단기채권"]
RISKY_LIMIT = 0.70


def project_to_gaps_constraints(baseline_w: pd.Series,
                                 prev_weights: pd.Series = None,
                                 min_turnover: float = None,
                                 max_turnover: float = None,
                                 is_first_trade: bool = False) -> pd.Series:
    """baseline 비중을 GAPS 제약식에 projection (L2 최소 거리).

    prev_weights: 직전 주차 weight (회전율 계산용). None이면 회전율 무시.
    min_turnover: ∑|w - w_prev| ≥ min_turnover. 첫 매매면 0.8 권장.
    max_turnover: ∑|w - w_prev| ≤ max_turnover. 잦은 매매 방지 (예: 0.5)
    is_first_trade: True면 첫 매매 회전율 ≥80% 자동 적용 (GAPS 룰).
    """
    if not HAS_CVXPY:
        return baseline_w
    cats = list(baseline_w.index)
    n = len(cats)
    b = baseline_w.values

    w = cp.Variable(n, nonneg=True)
    constraints = [cp.sum(w) == 1]

    for i, cat in enumerate(cats):
        if cat in CATEGORY_LIMITS:
            constraints.append(w[i] <= CATEGORY_LIMITS[cat])

    risky_idx = [i for i, c in enumerate(cats) if c in RISKY]
    if risky_idx:
        constraints.append(cp.sum(w[risky_idx]) <= RISKY_LIMIT)

    # 회전율 제약
    if prev_weights is not None:
        prev_arr = prev_weights.reindex(cats).fillna(0).values
        turnover = cp.sum(cp.abs(w - prev_arr))
        if is_first_trade and (min_turnover is None):
            min_turnover = 0.80  # GAPS 룰
        if min_turnover is not None:
            constraints.append(turnover >= min_turnover)
        if max_turnover is not None:
            constraints.append(turnover <= max_turnover)

    obj = cp.Minimize(cp.sum_squares(w - b))
    prob = cp.Problem(obj, constraints)
    try:
        prob.solve()
    except Exception:
        prob.solve(solver=cp.SCS)

    if w.value is None:
        return baseline_w
    return pd.Series(w.value, index=cats, name="QP_weights")


# ============================================================
# 월 1회 이상 비중 변경 의무 (GAPS 룰)
# ============================================================
def check_monthly_change_obligation(weight_history: pd.DataFrame,
                                     min_change_threshold: float = 0.01) -> dict:
    """월별 그룹화하여 변경 발생 여부 확인.
    weight_history: index=week date, columns=categories
    """
    if weight_history.empty or len(weight_history) < 2:
        return {"ok": True, "warning": "데이터 부족"}
    weight_history.index = pd.to_datetime(weight_history.index)
    monthly = weight_history.groupby(pd.Grouper(freq="M")).agg(
        lambda x: (x.diff().abs() > min_change_threshold).any().any()
    )
    months_without_change = monthly[~monthly.iloc[:, 0]].index.tolist()
    if months_without_change:
        return {"ok": False,
                "warning": f"변경 없는 달: {[m.strftime('%Y-%m') for m in months_without_change]}"}
    return {"ok": True}


def report(orig: pd.Series, projected: pd.Series) -> pd.DataFrame:
    df = pd.DataFrame({
        "baseline": orig,
        "projected": projected,
        "delta":     projected - orig,
        "limit":     [CATEGORY_LIMITS.get(c, 1.0) for c in orig.index],
        "binding":   [(abs(projected[c] - CATEGORY_LIMITS.get(c, 1.0)) < 1e-3) for c in orig.index],
    })
    df.loc["__SUM__"] = [df["baseline"].sum(), df["projected"].sum(), df["delta"].sum(),
                         np.nan, ""]
    return df


if __name__ == "__main__":
    from ensemble_weights import (
        build_category_price_panel, ensemble_weights,
    )
    from macro_signals import collect_all
    from scoring_layer import score_all

    print("=" * 75)
    print("L4 — GAPS QP projection")
    print("=" * 75)

    signals = collect_all()
    score_df, _ = score_all(signals)
    panel = build_category_price_panel(signals)
    baseline, _ = ensemble_weights(panel, score_df, tilt_strength=0.30)

    print("\n[baseline (L3 출력)]")
    for cat, w in baseline.items():
        print(f"  {cat:<24} {w*100:>6.2f}%")
    print(f"  {'위험자산 합':<24} {sum(baseline[c] for c in RISKY if c in baseline)*100:>6.2f}%")
    print(f"  {'안전자산 합':<24} {sum(baseline[c] for c in SAFE if c in baseline)*100:>6.2f}%")

    projected = project_to_gaps_constraints(baseline)

    print("\n[projection 후 (L4 출력)]")
    rpt = report(baseline, projected)
    print(rpt.to_string(float_format=lambda x: f"{x*100:>6.2f}%" if isinstance(x, float) and abs(x) < 2 else f"{x}"))

    risky_sum = sum(projected[c] for c in RISKY if c in projected)
    safe_sum  = sum(projected[c] for c in SAFE if c in projected)
    print(f"\n위험자산 합: {risky_sum*100:.2f}%  ({'OK' if risky_sum <= 0.70 + 1e-4 else 'VIOLATE'})")
    print(f"안전자산 합: {safe_sum*100:.2f}%")

    out_csv = Path(__file__).parent / "qp_weights_W21.csv"
    rpt.to_csv(out_csv, encoding="utf-8-sig")
    print(f"\n[저장] {out_csv}")
