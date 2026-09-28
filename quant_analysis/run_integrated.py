# -*- coding: utf-8 -*-
"""
GAPS 통합 분석 — 정량 (코드) + 정성 (서브에이전트 결론) 결합
- Layer A (정량): Risk Parity + 13612W·SMA·vol Z-score
- Layer B (정성): 매크로 사분면 + Bull/Bear/Devil tilt
- Layer C (통합): cvxpy QP — GAPS 제약 안에서 둘을 조정
"""
import warnings
warnings.filterwarnings('ignore')

import json
from pathlib import Path

import numpy as np
import pandas as pd
import yfinance as yf
from sklearn.covariance import LedoitWolf
from scipy.optimize import minimize
import cvxpy as cp

OUT = Path(r"C:\Users\hsh\Desktop\DB GAPS 대회\quant_analysis")
OUT.mkdir(exist_ok=True)

# ============================================================
# GAPS 자산 풀
# ============================================================
ASSETS = [
    ('069500.KS', 'KODEX 200',                 '국내주식_지수'),
    ('229200.KS', 'KODEX 코스닥150',           '국내주식_지수'),
    ('091160.KS', 'KODEX 반도체',              '국내주식_섹터'),
    ('305720.KS', 'KODEX 2차전지산업',         '국내주식_섹터'),
    ('360750.KS', 'TIGER 미국S&P500',          '해외주식_지수'),
    ('133690.KS', 'TIGER 미국나스닥100',       '해외주식_지수'),
    ('433330.KS', 'SOL 미국헬스케어',          '해외주식_섹터'),
    ('472160.KS', 'KODEX 미국에너지',          '해외주식_섹터'),
    ('132030.KS', 'KODEX 골드선물(H)',         'FX_원자재'),
    ('261220.KS', 'KODEX WTI원유선물(H)',      'FX_원자재'),
    ('261240.KS', 'KODEX 미국달러선물',        'FX_원자재'),
    ('302190.KS', 'TIGER 국고채10년',          '국내채권_종합'),
    ('273130.KS', 'KODEX 종합채권액티브',       '국내채권_회사채'),
    ('304660.KS', 'KODEX 미국채10년선물',      '해외채권_종합'),
    ('332620.KS', 'KBSTAR 미국S&P회사채(H)',   '해외채권_회사채'),
    ('157450.KS', 'KODEX 단기채권',            '금리연계_초단기'),
    ('153130.KS', 'KODEX 단기채권PLUS',        '금리연계_초단기'),
]

CATEGORY_LIMITS = {
    '국내주식_지수':       0.30,
    '국내주식_섹터':       0.15,
    '해외주식_지수':       0.30,
    '해외주식_섹터':       0.10,
    'FX_원자재':           0.20,
    '국내채권_종합':       0.50,
    '국내채권_회사채':     0.30,
    '해외채권_종합':       0.50,
    '해외채권_회사채':     0.30,
    '금리연계_초단기':     0.50,
}
RISK_CATEGORIES = {'국내주식_지수','국내주식_섹터','해외주식_지수','해외주식_섹터','FX_원자재'}
ASSET_CAP = 0.20
RISK_TOTAL_CAP = 0.70


# ============================================================
# Layer B 정의 — 정성 신호 (서브에이전트 결론을 수치화)
# 이번 주 (2026-W19) 메모의 정성 결론을 *카테고리 단위 tilt*로 변환
# ============================================================

# 매크로 사분면 확률 (macro-scout)
QUADRANT_PROBS = {'Q1': 0.50, 'Q2': 0.30, 'Q3': 0.10, 'Q4': 0.10}

# 사분면 × 카테고리 적합도 (-1 ~ +1)
QUADRANT_CATEGORY = {
    'Q1': {'국내주식_지수': +0.3, '국내주식_섹터': +0.5, '해외주식_지수': +0.0,
           '해외주식_섹터': +0.3, 'FX_원자재': +1.0,
           '국내채권_종합': -0.5, '국내채권_회사채': -0.5, '해외채권_종합': -0.5,
           '해외채권_회사채': -0.5, '금리연계_초단기': +0.0},
    'Q2': {'국내주식_지수': +0.5, '국내주식_섹터': +0.5, '해외주식_지수': +0.7,
           '해외주식_섹터': +0.3, 'FX_원자재': +0.0,
           '국내채권_종합': +0.0, '국내채권_회사채': +0.3, '해외채권_종합': +0.0,
           '해외채권_회사채': +0.3, '금리연계_초단기': +0.0},
    'Q3': {'국내주식_지수': -0.7, '국내주식_섹터': -0.5, '해외주식_지수': -0.5,
           '해외주식_섹터': -0.3, 'FX_원자재': +1.0,
           '국내채권_종합': -0.3, '국내채권_회사채': -0.5, '해외채권_종합': -0.3,
           '해외채권_회사채': -0.5, '금리연계_초단기': +0.5},
    'Q4': {'국내주식_지수': -0.7, '국내주식_섹터': -0.7, '해외주식_지수': -0.5,
           '해외주식_섹터': -0.3, 'FX_원자재': +0.0,
           '국내채권_종합': +1.0, '국내채권_회사채': +0.5, '해외채권_종합': +1.0,
           '해외채권_회사채': +0.5, '금리연계_초단기': +0.7},
}

# 매크로 tilt = sum(P(Q) * 적합도)
MACRO_TILT = {}
for cat in CATEGORY_LIMITS:
    MACRO_TILT[cat] = sum(QUADRANT_PROBS[q] * QUADRANT_CATEGORY[q][cat]
                          for q in QUADRANT_PROBS)

print("정성 신호 — 매크로 사분면 기반 카테고리 Tilt:")
for cat, t in MACRO_TILT.items():
    print(f"  {cat:25s} {t:+.3f}")

# Bull / Bear / Devil 결론 — 위험자산 비중 권고 (정성)
# Bull 65% / Bear 42.5% / Devil 50%
# Devil's Advocate 가중 → 50%
QUALITATIVE_RISK_TARGET = 0.50  # 위험자산 합 목표

# 추가 정성 tilt:
# - 외국인 매도 우려 → 한국 주식 tilt -0.2
# - 중동 전쟁 진행 → FX_원자재 (특히 원유, 금) tilt +0.3
# - CPI 발표 임박 → 전체적으로 보수
QUALITATIVE_TILT_EXTRA = {
    '국내주식_지수': -0.20,
    '국내주식_섹터': -0.10,
    '해외주식_지수': +0.00,
    '해외주식_섹터': +0.10,
    'FX_원자재':     +0.30,
    '국내채권_종합': +0.10,
    '국내채권_회사채': +0.10,
    '해외채권_종합': +0.10,
    '해외채권_회사채': +0.10,
    '금리연계_초단기': +0.20,
}

# 통합 정성 카테고리 tilt
QUALITATIVE_TILT = {cat: 0.6 * MACRO_TILT[cat] + 0.4 * QUALITATIVE_TILT_EXTRA[cat]
                    for cat in CATEGORY_LIMITS}

print()
print("정성 통합 카테고리 Tilt (매크로 60% + 추가 40%):")
for cat, t in QUALITATIVE_TILT.items():
    print(f"  {cat:25s} {t:+.3f}")


# ============================================================
# Layer A — 정량 신호 계산
# ============================================================
print()
print("=" * 70)
print("LAYER A — 정량 신호 (실제 데이터 기반)")
print("=" * 70)

tickers = [a[0] for a in ASSETS]
data = yf.download(tickers, period='2y', progress=False, auto_adjust=True)
prices = data['Close'] if 'Close' in data.columns.get_level_values(0) else data
prices = prices.ffill().dropna(axis=1, thresh=int(len(prices)*0.8))
returns = prices.pct_change().dropna()

ok_tickers = list(prices.columns)
ASSETS_OK = [a for a in ASSETS if a[0] in ok_tickers]
N = len(ASSETS_OK)
prices = prices[[a[0] for a in ASSETS_OK]]
returns = returns[[a[0] for a in ASSETS_OK]]

print(f"  자산 {N}개 / 거래일 {len(prices)}일 / {prices.index[0].date()} ~ {prices.index[-1].date()}")

# 13612W
def calc_13612W(p):
    last = p.iloc[-1]
    r1 = last / p.iloc[-21] - 1
    r3 = last / p.iloc[-63] - 1
    r6 = last / p.iloc[-126] - 1
    r12 = last / p.iloc[-252] - 1
    return 12 * r1 + 4 * r3 + 2 * r6 + r12

mom_13612w = calc_13612W(prices)
sma_dist = (prices.iloc[-1] - prices.iloc[-200:].mean()) / prices.iloc[-200:].mean()
ewma_vol = returns.ewm(alpha=0.06).std().iloc[-1] * np.sqrt(252)

# 그룹 내 Z-score
categories = pd.Series([a[2] for a in ASSETS_OK], index=[a[0] for a in ASSETS_OK])

def group_z(s, g):
    out = pd.Series(index=s.index, dtype=float)
    for k in pd.unique(g):
        mask = g == k
        sub = s[mask]
        if len(sub) > 1 and sub.std() > 1e-9:
            out[mask] = (sub - sub.mean()) / sub.std()
        else:
            out[mask] = 0.0
    return out

z_mom = group_z(mom_13612w, categories)
z_trend = group_z(sma_dist, categories)
z_invvol = group_z(-ewma_vol, categories)

# 정량 종합 점수
score_quant = 0.45 * z_mom + 0.30 * z_trend + 0.25 * z_invvol

# Ledoit-Wolf 공분산
lw = LedoitWolf().fit(returns.values)
Sigma = lw.covariance_ * 252

print(f"  공분산 shrinkage: {lw.shrinkage_:.3f}")

# Risk Parity (ERC) 베이스라인
def erc_obj(w, Sigma):
    sigma_p = np.sqrt(w @ Sigma @ w)
    rc = w * (Sigma @ w) / sigma_p
    target = sigma_p / len(w)
    return np.sum((rc - target) ** 2)

w0 = np.ones(N) / N
res = minimize(erc_obj, w0, args=(Sigma,), method='SLSQP',
               bounds=[(0.001, 1.0)] * N,
               constraints=[{'type': 'eq', 'fun': lambda w: np.sum(w) - 1}],
               options={'maxiter': 1000, 'ftol': 1e-10})
w_erc = res.x

print(f"  ERC 변동성 (연환산): {np.sqrt(w_erc @ Sigma @ w_erc):.2%}")


# ============================================================
# Layer C — 통합 최적화
# ============================================================
print()
print("=" * 70)
print("LAYER C — 정량 + 정성 통합 (cvxpy QP)")
print("=" * 70)

# 자산별 정성 tilt (카테고리 tilt를 자산에 매핑)
qual_tilt_per_asset = np.array([QUALITATIVE_TILT[a[2]] for a in ASSETS_OK])

# 통합 score
# 정량은 자산 단위 정밀, 정성은 카테고리 단위 broad
# 결합 비율: 정량 0.55, 정성 0.45 (균형)
ALPHA_QUANT = 0.55
ALPHA_QUAL = 0.45

score_quant_norm = score_quant.values / (np.std(score_quant.values) + 1e-9)
score_qual_norm = qual_tilt_per_asset / (np.std(qual_tilt_per_asset) + 1e-9)

score_combined = ALPHA_QUANT * score_quant_norm + ALPHA_QUAL * score_qual_norm

# Tilt 강도
TILT_STRENGTH = 0.35

# Tilted weight (Risk Parity 베이스라인 × signal tilt)
w_tilted = w_erc * (1 + TILT_STRENGTH * score_combined)
w_tilted = np.maximum(w_tilted, 0)
w_tilted = w_tilted / w_tilted.sum()

print(f"  결합 비율: 정량 {ALPHA_QUANT*100:.0f}% + 정성 {ALPHA_QUAL*100:.0f}%")
print(f"  tilt 강도: {TILT_STRENGTH}")

# cvxpy 최적화
w = cp.Variable(N)

# 목적: tilted weight 추종 + 분산 최소화 + 정성 위험자산 목표 부드럽게
risk_idx = [i for i, a in enumerate(ASSETS_OK) if a[2] in RISK_CATEGORIES]
risk_target = QUALITATIVE_RISK_TARGET

objective = cp.Minimize(
    cp.sum_squares(w - w_tilted) +
    0.3 * cp.quad_form(w, cp.psd_wrap(Sigma)) +
    2.0 * cp.square(cp.sum(w[risk_idx]) - risk_target)  # 위험자산 목표 50%
)

constraints = [
    cp.sum(w) == 1,
    w >= 0,
    w <= ASSET_CAP,
]

cats = [a[2] for a in ASSETS_OK]
for cat, cap in CATEGORY_LIMITS.items():
    idx = [i for i, c in enumerate(cats) if c == cat]
    if idx:
        constraints.append(cp.sum(w[idx]) <= cap)

constraints.append(cp.sum(w[risk_idx]) <= RISK_TOTAL_CAP)

prob = cp.Problem(objective, constraints)
prob.solve()
w_final = np.array(w.value)
w_final = np.maximum(w_final, 0)
w_final = w_final / w_final.sum()

print(f"  최적화 상태: {prob.status}")


# ============================================================
# 결과 비교: 정성만 vs 정량만 vs 통합
# ============================================================

# (참고용) 순수 정량 비중 — 정성 tilt 없이
score_quant_only = score_quant_norm
w_pure_quant = w_erc * (1 + TILT_STRENGTH * score_quant_only)
w_pure_quant = np.maximum(w_pure_quant, 0)
w_pure_quant = w_pure_quant / w_pure_quant.sum()
# 제약 적용 (간이)
w_pure_quant = np.minimum(w_pure_quant, ASSET_CAP)
w_pure_quant = w_pure_quant / w_pure_quant.sum()

# (참고용) 지난 메모의 순수 정성 비중
PURE_QUAL_WEIGHTS = {
    '069500.KS': 0.07, '229200.KS': 0.05, '091160.KS': 0.05, '305720.KS': 0.03,
    '360750.KS': 0.06, '133690.KS': 0.04, '433330.KS': 0.03, '472160.KS': 0.02,
    '132030.KS': 0.07, '261220.KS': 0.04, '261240.KS': 0.04,
    '302190.KS': 0.12, '273130.KS': 0.08, '304660.KS': 0.10, '332620.KS': 0.05,
    '157450.KS': 0.10, '153130.KS': 0.05,
}
w_pure_qual = np.array([PURE_QUAL_WEIGHTS.get(a[0], 0) for a in ASSETS_OK])

print()
print("=" * 70)
print("결과 비교 — 3가지 방식")
print("=" * 70)

result = pd.DataFrame({
    'name': [a[1] for a in ASSETS_OK],
    'category': [a[2] for a in ASSETS_OK],
    'score_quant': score_quant.values.round(2),
    'qual_tilt': qual_tilt_per_asset.round(2),
    'w_pure_qual (%)':  (w_pure_qual * 100).round(2),
    'w_pure_quant (%)': (w_pure_quant * 100).round(2),
    'w_INTEGRATED (%)': (w_final * 100).round(2),
}, index=[a[0] for a in ASSETS_OK])

print(result.to_string())

# 카테고리 합 비교
print()
print("카테고리별 합 비교:")
print(f"{'카테고리':25s}  순수정성    순수정량   통합     한도")
for cat in list(CATEGORY_LIMITS.keys()):
    idx = [i for i, a in enumerate(ASSETS_OK) if a[2] == cat]
    if not idx:
        continue
    pq = sum(w_pure_qual[i] for i in idx) * 100
    pn = sum(w_pure_quant[i] for i in idx) * 100
    integ = sum(w_final[i] for i in idx) * 100
    cap = CATEGORY_LIMITS[cat] * 100
    print(f"  {cat:25s} {pq:6.2f}%   {pn:6.2f}%   {integ:6.2f}%   ≤{cap:.0f}%")

risk_pq = sum(w_pure_qual[i] for i, a in enumerate(ASSETS_OK) if a[2] in RISK_CATEGORIES) * 100
risk_pn = sum(w_pure_quant[i] for i, a in enumerate(ASSETS_OK) if a[2] in RISK_CATEGORIES) * 100
risk_int = sum(w_final[i] for i, a in enumerate(ASSETS_OK) if a[2] in RISK_CATEGORIES) * 100
print(f"  {'위험자산 합':25s} {risk_pq:6.2f}%   {risk_pn:6.2f}%   {risk_int:6.2f}%   ≤70%")

# 변동성·기여도
exp_vol_int = np.sqrt(w_final @ Sigma @ w_final)
exp_vol_pq = np.sqrt(w_pure_qual @ Sigma @ w_pure_qual)
exp_vol_pn = np.sqrt(w_pure_quant @ Sigma @ w_pure_quant)
print()
print("포트폴리오 예상 연 변동성:")
print(f"  순수 정성: {exp_vol_pq:.2%}")
print(f"  순수 정량: {exp_vol_pn:.2%}")
print(f"  통합:      {exp_vol_int:.2%}")

# JSON 저장
out = {
    'as_of': str(prices.index[-1].date()),
    'method': '3-Layer 통합 (정량 55% + 정성 45%)',
    'risk_target': QUALITATIVE_RISK_TARGET,
    'tilt_strength': TILT_STRENGTH,
    'expected_vol_integrated': float(exp_vol_int),
    'expected_vol_pure_qual': float(exp_vol_pq),
    'expected_vol_pure_quant': float(exp_vol_pn),
    'macro_tilt': MACRO_TILT,
    'qualitative_tilt': QUALITATIVE_TILT,
    'weights': {
        a[0]: {
            'name': a[1], 'category': a[2],
            'pure_qualitative': float(w_pure_qual[i]),
            'pure_quantitative': float(w_pure_quant[i]),
            'integrated': float(w_final[i]),
            'score_quant': float(score_quant.values[i]),
            'qual_tilt': float(qual_tilt_per_asset[i]),
            'momentum_13612w': float(mom_13612w.values[i]),
            'sma_distance': float(sma_dist.values[i]),
            'ewma_vol': float(ewma_vol.values[i]),
        }
        for i, a in enumerate(ASSETS_OK)
    },
}

with open(OUT / 'integrated_result.json', 'w', encoding='utf-8') as f:
    json.dump(out, f, ensure_ascii=False, indent=2)

print()
print(f"[OK] {OUT / 'integrated_result.json'}")
