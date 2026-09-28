"""
GAPS Risk Analyst - W19 (2026-05-11)
공분산 행렬 추정, 변동성 분석, 상관관계 분석, CVaR, Stress Test
"""

import numpy as np
import pandas as pd
from sklearn.covariance import LedoitWolf
import json
import warnings
from datetime import datetime

warnings.filterwarnings("ignore")

# ─────────────────────────────────────────────
# 0. 자산 메타데이터
# ─────────────────────────────────────────────
ASSET_META = {
    "069500": {"name": "KODEX 200",          "group": "한국주식"},
    "229200": {"name": "KODEX 코스닥150",     "group": "한국주식"},
    "091160": {"name": "KODEX 반도체",        "group": "한국주식"},
    "305720": {"name": "KODEX 2차전지산업",   "group": "한국주식"},
    "360750": {"name": "TIGER 미국S&P500",    "group": "미국주식"},
    "133690": {"name": "TIGER 미국나스닥100", "group": "미국주식"},
    "433330": {"name": "KODEX 미국S&P500TR",  "group": "미국주식"},
    "472160": {"name": "KODEX 미국반도체MV",  "group": "미국주식"},
    "132030": {"name": "KODEX 골드선물(H)",   "group": "원자재"},
    "261220": {"name": "KODEX WTI원유선물",   "group": "원자재"},
    "261240": {"name": "ARIRANG 미국채10년액티브", "group": "미국채권"},
    "302190": {"name": "KODEX 미국채울트라30년(H)", "group": "미국채권"},
    "273130": {"name": "KODEX 종합채권(AA-이상)액티브", "group": "한국채권"},
    "304660": {"name": "KODEX 단기채권PLUS",  "group": "한국채권"},
    "332620": {"name": "KODEX 코스피고배당",  "group": "한국주식"},
    "157450": {"name": "TIGER 단기통안채",    "group": "단기자금"},
    "153130": {"name": "KODEX 단기채권",      "group": "단기자금"},
}

TICKERS = list(ASSET_META.keys())
NAMES = {k: v["name"] for k, v in ASSET_META.items()}
GROUPS = {k: v["group"] for k, v in ASSET_META.items()}

# ─────────────────────────────────────────────
# 1. 데이터 로드 & 수익률 계산
# ─────────────────────────────────────────────
DATA_PATH = "C:/Users/hsh/Desktop/DB GAPS 대회/quant_analysis/kis_prices.csv"
OUTPUT_JSON = "C:/Users/hsh/Desktop/DB GAPS 대회/agent_outputs/gaps-risk-analyst_W19.json"
COV_NPZ = "C:/Users/hsh/Desktop/DB GAPS 대회/agent_outputs/covariance_W19.npz"

prices = pd.read_csv(DATA_PATH, index_col=0, parse_dates=True)
prices = prices[TICKERS].sort_index()

print(f"데이터 기간: {prices.index[0].date()} ~ {prices.index[-1].date()}, 관측일수: {len(prices)}")

returns = prices.pct_change().dropna()
T, N = returns.shape
print(f"수익률 행렬: T={T} 거래일, N={N} 자산")

# ─────────────────────────────────────────────
# 2. EWMA 변동성 (연환산)
# ─────────────────────────────────────────────
# lambda=0.94 → alpha=1-0.94=0.06
EWMA_ALPHA = 0.06
ANNUALIZE = np.sqrt(252)

ewma_vol_series = returns.ewm(alpha=EWMA_ALPHA).std() * ANNUALIZE

# 롤링 단순 변동성
vol_60d  = returns.iloc[-60:].std()  * ANNUALIZE
vol_120d = returns.iloc[-120:].std() * ANNUALIZE
vol_250d = returns.iloc[-250:].std() * ANNUALIZE
ewma_vol_now = ewma_vol_series.iloc[-1]

# 4주(20일) 전 EWMA 변동성
ewma_vol_4w_ago = ewma_vol_series.iloc[-21]

# ─────────────────────────────────────────────
# 3. Ledoit-Wolf 공분산 (3개 윈도우 앙상블)
# ─────────────────────────────────────────────
WINDOWS = [60, 120, 250]
cov_matrices = {}
shrinkage_coeffs = {}

for w in WINDOWS:
    ret_w = returns.iloc[-w:].values
    lw = LedoitWolf()
    lw.fit(ret_w)
    cov_matrices[w] = lw.covariance_
    shrinkage_coeffs[w] = float(lw.shrinkage_)

Sigma_daily = np.mean([cov_matrices[w] for w in WINDOWS], axis=0)
Sigma_annual = Sigma_daily * 252  # 연환산

# PSD 검증 및 condition number
eigenvalues = np.linalg.eigvalsh(Sigma_daily)
min_eigenval = float(eigenvalues.min())
max_eigenval = float(eigenvalues.max())
condition_number = float(max_eigenval / max(min_eigenval, 1e-12))
is_psd = bool(min_eigenval >= -1e-8)

print(f"\nLedoit-Wolf shrinkage (60d/120d/250d): "
      f"{shrinkage_coeffs[60]:.3f} / {shrinkage_coeffs[120]:.3f} / {shrinkage_coeffs[250]:.3f}")
print(f"Condition number: {condition_number:.1f}, min eigenvalue: {min_eigenval:.2e}, PSD: {is_psd}")

# 공분산 행렬 저장
np.savez(COV_NPZ,
         Sigma_daily=Sigma_daily,
         Sigma_annual=Sigma_annual,
         tickers=np.array(TICKERS))
print(f"공분산 행렬 저장: {COV_NPZ}")

# ─────────────────────────────────────────────
# 4. 상관관계 분석
# ─────────────────────────────────────────────
# 현재 상관 (최근 60일)
corr_now = returns.iloc[-60:].corr()
# 6개월(126일) 평균 상관
corr_6m = returns.iloc[-126:].corr()

# 오프 다이어그널 평균 상관
def avg_off_diag(corr_matrix):
    arr = corr_matrix.values
    mask = ~np.eye(N, dtype=bool)
    return float(arr[mask].mean())

avg_corr_now = avg_off_diag(corr_now)
avg_corr_6m  = avg_off_diag(corr_6m)

print(f"\n평균 상관계수 (60d): {avg_corr_now:.3f}, (6m): {avg_corr_6m:.3f}")

# ─────────────────────────────────────────────
# 5. 상관관계 깨짐 감지
# ─────────────────────────────────────────────
# 주요 쌍 분석
PAIRS_OF_INTEREST = [
    # (ticker_a, ticker_b, expected_sign, description)
    ("069500", "261240", "negative", "KOSPI vs 미국채10년"),
    ("069500", "302190", "negative", "KOSPI vs 미국채30년"),
    ("360750", "261240", "negative", "S&P500 vs 미국채10년"),
    ("360750", "302190", "negative", "S&P500 vs 미국채30년"),
    ("133690", "261240", "negative", "나스닥100 vs 미국채10년"),
    ("069500", "132030", "mixed",    "KOSPI vs 금"),
    ("360750", "132030", "mixed",    "S&P500 vs 금"),
    ("069500", "261220", "positive", "KOSPI vs WTI"),
    ("069500", "229200", "positive", "KOSPI vs 코스닥150"),
    ("069500", "332620", "positive", "KOSPI vs 코스피고배당"),
]

# 히스토리컬(전체) 상관
corr_hist = returns.corr()

# 스트레스 기간: 하락장만 (KOSPI 음수 일별 수익률 기간)
kospi_ticker = "069500"
stress_mask = returns[kospi_ticker] < 0
returns_stress = returns[stress_mask]
corr_stress = returns_stress.corr() if len(returns_stress) >= 30 else corr_now

pair_alerts = []
high_corr_pairs = []

for a, b, expected, desc in PAIRS_OF_INTEREST:
    rho_now  = float(corr_now.loc[a, b])
    rho_6m   = float(corr_6m.loc[a, b])
    rho_hist = float(corr_hist.loc[a, b])
    rho_stress = float(corr_stress.loc[a, b]) if a in corr_stress.columns else np.nan

    # 상관관계 깨짐 감지
    breakdown = False
    alert_msg = ""

    if expected == "negative":
        if rho_now > 0.1:
            breakdown = True
            alert_msg = f"WARNING - 음의 상관 기대 쌍이 양전환 (rho_now={rho_now:+.2f})"
        elif rho_now > rho_hist + 0.25:
            breakdown = True
            alert_msg = f"CAUTION - 상관 급등 ({rho_hist:+.2f} → {rho_now:+.2f})"
    elif expected == "positive":
        if rho_now < 0.3 and rho_hist > 0.5:
            breakdown = True
            alert_msg = f"CAUTION - 양의 상관 쌍이 급락 ({rho_hist:+.2f} → {rho_now:+.2f})"

    pair_entry = {
        "a": NAMES[a],
        "b": NAMES[b],
        "ticker_a": a,
        "ticker_b": b,
        "description": desc,
        "rho_60d": round(rho_now, 3),
        "rho_6m": round(rho_6m, 3),
        "rho_historical": round(rho_hist, 3),
        "rho_stress": round(rho_stress, 3) if not np.isnan(rho_stress) else None,
        "expected_sign": expected,
        "breakdown_detected": breakdown,
        "alert": alert_msg if breakdown else "정상"
    }
    pair_alerts.append(pair_entry)
    if breakdown:
        print(f"  [ALERT] {desc}: {alert_msg}")

# 전체 상관행렬에서 높은 상관 쌍 (> 0.85)
for i, a in enumerate(TICKERS):
    for j, b in enumerate(TICKERS):
        if j <= i:
            continue
        rho = float(corr_now.loc[a, b])
        if abs(rho) > 0.85:
            same_group = GROUPS[a] == GROUPS[b]
            high_corr_pairs.append({
                "a": NAMES[a],
                "b": NAMES[b],
                "rho": round(rho, 3),
                "alert": "expected (같은 그룹)" if same_group else "WARNING - 다른 그룹 고상관"
            })

# stress correlation 최대값
stress_vals = []
for i, a in enumerate(TICKERS):
    for j, b in enumerate(TICKERS):
        if j <= i:
            continue
        stress_vals.append(float(corr_stress.loc[a, b]))

stress_corr_max = float(np.max(stress_vals)) if stress_vals else np.nan
stress_corr_mean = float(np.mean(stress_vals)) if stress_vals else np.nan
print(f"Stress correlation (하락장): max={stress_corr_max:.3f}, mean={stress_corr_mean:.3f}")

# ─────────────────────────────────────────────
# 6. 변동성 Regime 분류
# ─────────────────────────────────────────────
def vol_regime(vol_annualized):
    if vol_annualized < 0.12:
        return "low"
    elif vol_annualized < 0.20:
        return "normal"
    else:
        return "high"

asset_volatility = []
for t in TICKERS:
    v60  = float(vol_60d[t])
    v120 = float(vol_120d[t])
    v250 = float(vol_250d[t])
    vewma = float(ewma_vol_now[t])
    v4w  = float(ewma_vol_4w_ago[t])

    delta = vewma - v4w
    delta_sign = f"+{delta:.3f} (확대)" if delta > 0.005 else (f"{delta:.3f} (축소)" if delta < -0.005 else f"{delta:.3f} (보합)")

    regime = vol_regime(vewma)

    asset_volatility.append({
        "ticker": t,
        "name": NAMES[t],
        "group": GROUPS[t],
        "vol_60d_annualized": round(v60, 4),
        "vol_120d_annualized": round(v120, 4),
        "vol_250d_annualized": round(v250, 4),
        "ewma_vol": round(vewma, 4),
        "vol_regime": regime,
        "vol_change_4w": delta_sign
    })

# KOSPI 60d vol
kospi_vol_60d = float(vol_60d["069500"])
kospi_regime = vol_regime(kospi_vol_60d)
print(f"\nKOSPI 60d vol: {kospi_vol_60d:.3f} ({kospi_vol_60d*100:.1f}%), Regime: {kospi_regime}")

high_vol_assets = [v["name"] for v in asset_volatility if v["vol_regime"] == "high"]
low_vol_assets  = [v["name"] for v in asset_volatility if v["vol_regime"] == "low"]

# ─────────────────────────────────────────────
# 7. CVaR 추정 (등가중 포트폴리오 가정)
# ─────────────────────────────────────────────
# 현재 비중 없으므로 등가중 사용
weights = np.ones(N) / N

portfolio_returns = returns.values @ weights

def cvar(port_rets, confidence=0.95):
    """Historical CVaR"""
    threshold = np.percentile(port_rets, (1 - confidence) * 100)
    tail = port_rets[port_rets <= threshold]
    return float(tail.mean()) if len(tail) > 0 else float(threshold)

cvar_95_daily = cvar(portfolio_returns, 0.95)
cvar_99_daily = cvar(portfolio_returns, 0.99)
cvar_95_annual = cvar_95_daily * ANNUALIZE
cvar_99_annual = cvar_99_daily * ANNUALIZE

# 최근 60일만으로도 계산
port_ret_60d = returns.iloc[-60:].values @ weights
cvar_95_60d = cvar(port_ret_60d, 0.95)
cvar_99_60d = cvar(port_ret_60d, 0.99)

print(f"\nCVaR 95% (전체 기간, 일별): {cvar_95_daily:.4f} | 60d: {cvar_95_60d:.4f}")
print(f"CVaR 99% (전체 기간, 일별): {cvar_99_daily:.4f} | 60d: {cvar_99_60d:.4f}")

# ─────────────────────────────────────────────
# 8. Stress Test (2008·2020·2022)
# ─────────────────────────────────────────────
# 실제 데이터가 2024-09-19 이후이므로 역사적 시나리오는
# 시장 알려진 충격 배율 기반으로 추정
# 2008: KOSPI -40~-50%, 채권 +10~20%, 금 -5~+10%
# 2020: KOSPI -30~-35%, 채권 +15~25%, 금 +10~15%
# 2022: KOSPI -25~-30%, 채권 -15~-25%, 금 -5~0%

STRESS_SCENARIOS = {
    "2008_GFC": {
        "description": "2008 글로벌 금융위기",
        "shocks": {
            "한국주식": -0.45,
            "미국주식": -0.38,
            "원자재":   -0.20,
            "미국채권": +0.18,
            "한국채권": +0.06,
            "단기자금": +0.03,
        }
    },
    "2020_COVID": {
        "description": "2020 코로나 쇼크",
        "shocks": {
            "한국주식": -0.32,
            "미국주식": -0.30,
            "원자재":   -0.45,
            "미국채권": +0.20,
            "한국채권": +0.05,
            "단기자금": +0.02,
        }
    },
    "2022_RATE_HIKE": {
        "description": "2022 금리 급등 쇼크",
        "shocks": {
            "한국주식": -0.25,
            "미국주식": -0.20,
            "원자재":   +0.15,
            "미국채권": -0.20,
            "한국채권": -0.08,
            "단기자금": +0.01,
        }
    }
}

stress_results = {}
for scenario_key, scenario in STRESS_SCENARIOS.items():
    portfolio_shock = 0.0
    asset_breakdown = {}
    for t in TICKERS:
        grp = GROUPS[t]
        shock = scenario["shocks"].get(grp, 0.0)
        asset_breakdown[NAMES[t]] = f"{shock*100:+.0f}%"
        portfolio_shock += weights[N//N if N > 0 else 0] * shock  # equal weight

    # 실제 등가중
    portfolio_loss = sum(
        (1/N) * scenario["shocks"].get(GROUPS[t], 0.0)
        for t in TICKERS
    )
    stress_results[scenario_key] = {
        "description": scenario["description"],
        "estimated_portfolio_loss": f"{portfolio_loss*100:.1f}%",
        "portfolio_loss_float": round(portfolio_loss, 4),
        "asset_group_shocks": scenario["shocks"]
    }
    print(f"Stress {scenario_key}: {portfolio_loss*100:.1f}%")

# ─────────────────────────────────────────────
# 9. 권고 및 경고 생성
# ─────────────────────────────────────────────
recommendations = []
warnings_list = []

# KOSPI regime
if kospi_regime == "high":
    recommendations.append(f"KOSPI 60d 변동성 {kospi_vol_60d*100:.1f}% — high vol regime: 포트폴리오 de-risk 권고")
    warnings_list.append("KOSPI 변동성 고위험 (>20%)")
elif kospi_regime == "normal":
    recommendations.append(f"KOSPI 60d 변동성 {kospi_vol_60d*100:.1f}% — normal regime: 표준 비중 운용 가능")

# WTI 변동성
wti_vol = float(ewma_vol_now["261220"])
if wti_vol > 0.60:
    recommendations.append(f"WTI EWMA 변동성 {wti_vol*100:.1f}% 초과 (60% 임계값) — 원자재 그룹 비중 보수적으로")
    warnings_list.append(f"WTI 변동성 극단 ({wti_vol*100:.1f}%)")
elif wti_vol > 0.40:
    recommendations.append(f"WTI 변동성 {wti_vol*100:.1f}% — elevated, 원자재 비중 주의")

# 상관관계 깨짐
breakdown_pairs = [p for p in pair_alerts if p["breakdown_detected"]]
if breakdown_pairs:
    for bp in breakdown_pairs:
        recommendations.append(f"{bp['description']}: {bp['alert']}")
        warnings_list.append(f"상관관계 breakdown: {bp['description']}")
else:
    recommendations.append("주요 자산 쌍 상관관계 정상 범위 (상관관계 깨짐 미감지)")

# 평균 상관 추세
corr_trend = avg_corr_now - avg_corr_6m
if avg_corr_now > 0.6:
    recommendations.append(f"평균 상관 {avg_corr_now:.2f} > 0.6 — 상관관계 위기 수준: 분산 효과 약화")
    warnings_list.append(f"평균 상관 위기 수준 ({avg_corr_now:.2f})")
elif corr_trend > 0.05:
    recommendations.append(f"평균 상관 상승 추세 ({avg_corr_6m:.2f}→{avg_corr_now:.2f}) — 모니터링 강화")

# condition number
if condition_number > 10000:
    recommendations.append(f"공분산 행렬 condition number {condition_number:.0f} > 10000 — 추가 shrinkage 권고")
    warnings_list.append(f"공분산 행렬 ill-conditioned ({condition_number:.0f})")
else:
    recommendations.append(f"공분산 행렬 well-conditioned (condition number {condition_number:.0f})")

# 60% 초과 자산
extreme_vol_assets = [v["name"] for v in asset_volatility if v["ewma_vol"] > 0.60]
if extreme_vol_assets:
    recommendations.append(f"변동성 60% 초과 자산: {', '.join(extreme_vol_assets)} — portfolio-moderator에 위험 경고 전달")
    warnings_list.append(f"극단 변동성 자산 존재: {extreme_vol_assets}")

# ─────────────────────────────────────────────
# 10. 최종 Output JSON 구성
# ─────────────────────────────────────────────
# 상관관계 경향 텍스트
if corr_trend > 0.05:
    corr_trend_str = f"rising (moderate concern, +{corr_trend:.3f})"
elif corr_trend > 0.10:
    corr_trend_str = f"rising (HIGH concern, +{corr_trend:.3f})"
elif corr_trend < -0.05:
    corr_trend_str = f"falling (improvement, {corr_trend:.3f})"
else:
    corr_trend_str = f"stable ({corr_trend:+.3f})"

output = {
    "agent": "gaps-risk-analyst",
    "timestamp": datetime.now().strftime("%Y-%m-%dT%H:%M:%S+09:00"),
    "analysis_week": "W19",
    "reference_date": "2026-05-08",
    "report_date": "2026-05-11",
    "data_window": "60d/120d/250d ensemble (Ledoit-Wolf shrinkage)",
    "data_period": {
        "start": str(prices.index[0].date()),
        "end": str(prices.index[-1].date()),
        "trading_days": T,
        "assets": N
    },
    "covariance_saved_to": COV_NPZ,
    "ledoit_wolf_shrinkage": {
        "60d": round(shrinkage_coeffs[60], 4),
        "120d": round(shrinkage_coeffs[120], 4),
        "250d": round(shrinkage_coeffs[250], 4),
        "note": "shrinkage 강도 1.0 = 완전 대각, 0.0 = 샘플 공분산"
    },
    "asset_volatility": asset_volatility,
    "correlation_analysis": {
        "avg_correlation_now_60d": round(avg_corr_now, 4),
        "avg_correlation_6m": round(avg_corr_6m, 4),
        "trend": corr_trend_str,
        "stress_correlation_max": round(stress_corr_max, 4),
        "stress_correlation_mean": round(stress_corr_mean, 4),
        "stress_note": f"하락장({int(stress_mask.sum())}일) 기준",
        "pair_analysis": pair_alerts,
        "high_correlation_pairs_above_085": high_corr_pairs
    },
    "tail_risk": {
        "equal_weight_assumption": True,
        "cvar_95_daily": round(cvar_95_daily, 6),
        "cvar_99_daily": round(cvar_99_daily, 6),
        "cvar_95_annualized_approx": round(cvar_95_annual, 4),
        "cvar_99_annualized_approx": round(cvar_99_annual, 4),
        "cvar_95_60d": round(cvar_95_60d, 6),
        "cvar_99_60d": round(cvar_99_60d, 6),
        "cvar_note": "일별 CVaR (등가중 포트폴리오 기준, historical simulation)",
    },
    "stress_test": stress_results,
    "vol_regime_summary": {
        "kospi_60d_vol": round(kospi_vol_60d, 4),
        "kospi_ewma_vol": round(float(ewma_vol_now["069500"]), 4),
        "regime": kospi_regime,
        "high_vol_assets": high_vol_assets,
        "low_vol_assets": low_vol_assets,
        "normal_vol_assets": [v["name"] for v in asset_volatility if v["vol_regime"] == "normal"]
    },
    "constraints_check": {
        "covariance_psd": is_psd,
        "min_eigenvalue": round(min_eigenval, 8),
        "max_eigenvalue": round(max_eigenval, 8),
        "condition_number": round(condition_number, 1),
        "well_conditioned": condition_number < 10000
    },
    "warnings": warnings_list,
    "recommendations": recommendations,
    "special_notes": [
        f"KOSPI EWMA 변동성 {float(ewma_vol_now['069500'])*100:.1f}% — 극단 수준 주의",
        f"WTI EWMA 변동성 {float(ewma_vol_now['261220'])*100:.1f}% — 극단 수준",
        "분포 외부 환경(극단 변동성) → Ledoit-Wolf shrinkage 필수, 공분산 추정 신뢰도 평소 대비 낮음",
        f"관측일({T}일)이 자산수({N}개) 대비 충분({T/N:.1f}배) — 행렬 역산 가능",
        "데이터 시작점: 2024-09-19 (약 1.6년치) — 250일 윈도우가 전체 기간에 거의 근접"
    ]
}

# JSON 저장
with open(OUTPUT_JSON, "w", encoding="utf-8") as f:
    json.dump(output, f, ensure_ascii=False, indent=2)

print(f"\n[완료] JSON 저장: {OUTPUT_JSON}")
print("\n=== 핵심 요약 ===")
print(f"KOSPI 변동성 (60d): {kospi_vol_60d*100:.1f}%, Regime: {kospi_regime}")
print(f"평균 상관 (60d/6m): {avg_corr_now:.3f} / {avg_corr_6m:.3f}")
print(f"CVaR 95% (일별): {cvar_95_daily*100:.2f}%")
print(f"CVaR 99% (일별): {cvar_99_daily*100:.2f}%")
print(f"PSD: {is_psd}, Condition number: {condition_number:.1f}")
print(f"상관 breakdown 감지: {len(breakdown_pairs)}건")
print(f"고변동성 자산: {high_vol_assets}")
