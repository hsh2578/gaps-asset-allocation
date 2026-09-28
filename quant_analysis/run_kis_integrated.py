# -*- coding: utf-8 -*-
"""
GAPS 통합 분석 — KIS API (한국투자증권) 데이터 사용
- Layer A (정량): KIS 정확 데이터 + 13612W·SMA·vol Z-score + Risk Parity
- Layer B (정성): 매크로 사분면 + Bull/Bear/Devil tilt
- Layer C (통합): cvxpy QP — GAPS 제약 안에서 둘을 조정
"""
import warnings
warnings.filterwarnings('ignore')

import sys, json
sys.stdout.reconfigure(encoding='utf-8')

from pathlib import Path
import numpy as np
import pandas as pd
from sklearn.covariance import LedoitWolf
from scipy.optimize import minimize
import cvxpy as cp

from gaps_kis import download_universe

OUT = Path(r"C:\Users\hsh\Desktop\DB GAPS 대회\quant_analysis")
OUT.mkdir(exist_ok=True)

# ============================================================
# GAPS ETF Universe
# ============================================================
ASSETS = [
    ('069500', 'KODEX 200',                 '국내주식_지수'),
    ('229200', 'KODEX 코스닥150',           '국내주식_지수'),
    ('091160', 'KODEX 반도체',              '국내주식_섹터'),
    ('305720', 'KODEX 2차전지산업',         '국내주식_섹터'),
    ('360750', 'TIGER 미국S&P500',          '해외주식_지수'),
    ('133690', 'TIGER 미국나스닥100',       '해외주식_지수'),
    ('433330', 'SOL 미국헬스케어',          '해외주식_섹터'),
    ('472160', 'KODEX 미국에너지',          '해외주식_섹터'),
    ('132030', 'KODEX 골드선물(H)',         'FX_원자재'),
    ('261220', 'KODEX WTI원유선물(H)',      'FX_원자재'),
    ('261240', 'KODEX 미국달러선물',        'FX_원자재'),
    ('302190', 'TIGER 국고채10년',          '국내채권_종합'),
    ('273130', 'KODEX 종합채권액티브',       '국내채권_회사채'),
    ('304660', 'KODEX 미국채10년선물',      '해외채권_종합'),
    ('332620', 'KBSTAR 미국S&P회사채(H)',   '해외채권_회사채'),
    ('157450', 'KODEX 단기채권',            '금리연계_초단기'),
    ('153130', 'KODEX 단기채권PLUS',        '금리연계_초단기'),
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
# Layer B 정성 신호 (서브에이전트 결론 수치화)
# ============================================================
QUADRANT_PROBS = {'Q1': 0.50, 'Q2': 0.30, 'Q3': 0.10, 'Q4': 0.10}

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

MACRO_TILT = {cat: sum(QUADRANT_PROBS[q] * QUADRANT_CATEGORY[q][cat]
                       for q in QUADRANT_PROBS)
              for cat in CATEGORY_LIMITS}

# 추가 정성 tilt (외국인 매도, 중동, CPI 임박)
QUALITATIVE_TILT_EXTRA = {
    '국내주식_지수': -0.20, '국내주식_섹터': -0.10, '해외주식_지수': +0.00,
    '해외주식_섹터': +0.10, 'FX_원자재': +0.30,
    '국내채권_종합': +0.10, '국내채권_회사채': +0.10, '해외채권_종합': +0.10,
    '해외채권_회사채': +0.10, '금리연계_초단기': +0.20,
}

QUALITATIVE_TILT = {cat: 0.6 * MACRO_TILT[cat] + 0.4 * QUALITATIVE_TILT_EXTRA[cat]
                    for cat in CATEGORY_LIMITS}

QUALITATIVE_RISK_TARGET = 0.50


# ============================================================
# Layer A - KIS 데이터 수집 + 정량 신호
# ============================================================
print("=" * 72)
print("LAYER A — KIS 한국투자증권 정확 데이터")
print("=" * 72)

codes = [a[0] for a in ASSETS]
ohlcv = download_universe(codes, days=600)  # 약 1.7년

# DataFrame 통합 (Close만)
prices = pd.DataFrame({code: df['Close'] for code, df in ohlcv.items()})
prices = prices.ffill().dropna(axis=1, thresh=int(len(prices)*0.8))
returns = prices.pct_change().dropna()

ok_codes = list(prices.columns)
ASSETS_OK = [a for a in ASSETS if a[0] in ok_codes]
N = len(ASSETS_OK)
prices = prices[[a[0] for a in ASSETS_OK]]
returns = returns[[a[0] for a in ASSETS_OK]]

print(f"\n  KIS 데이터: {N}개 자산 / {len(prices)}거래일 / "
      f"{prices.index[0].date()} ~ {prices.index[-1].date()}")

# 데이터 검증
print("\n  자산별 1년 수익률 검증 (KIS 수정주가):")
for code, name, cat in ASSETS_OK:
    p = prices[code]
    if len(p) >= 252:
        r = (p.iloc[-1] / p.iloc[-252] - 1) * 100
        print(f"    {code} {name[:25]:25s} {r:+8.2f}%   ({p.iloc[-252]:>10,.0f} → {p.iloc[-1]:>10,.0f})")


# ============================================================
# 정량 신호 계산
# ============================================================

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

score_quant = 0.45 * z_mom + 0.30 * z_trend + 0.25 * z_invvol


# ============================================================
# Ledoit-Wolf 공분산
# ============================================================
print("\n" + "=" * 72)
print("LAYER A — Ledoit-Wolf 공분산 + Risk Parity")
print("=" * 72)
lw = LedoitWolf().fit(returns.values)
Sigma = lw.covariance_ * 252
print(f"  shrinkage: {lw.shrinkage_:.3f}, condition: {np.linalg.cond(Sigma):.0f}")


# ============================================================
# Risk Parity (ERC) 베이스라인
# ============================================================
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
# Layer C - 통합 최적화
# ============================================================
print("\n" + "=" * 72)
print("LAYER C — 정량 + 정성 통합 (cvxpy QP)")
print("=" * 72)

qual_tilt_per_asset = np.array([QUALITATIVE_TILT[a[2]] for a in ASSETS_OK])

ALPHA_QUANT = 0.55
ALPHA_QUAL = 0.45
score_quant_norm = score_quant.values / (np.std(score_quant.values) + 1e-9)
score_qual_norm = qual_tilt_per_asset / (np.std(qual_tilt_per_asset) + 1e-9)
score_combined = ALPHA_QUANT * score_quant_norm + ALPHA_QUAL * score_qual_norm

# tilt 강도: 분포 외부 환경(KOSPI +178%) → 보수적으로 0.20
TILT_STRENGTH = 0.20
print(f"  결합 비율: 정량 {ALPHA_QUANT*100:.0f}% + 정성 {ALPHA_QUAL*100:.0f}%")
print(f"  tilt 강도: {TILT_STRENGTH} (분포 외부 환경 보수)")

w_tilted = w_erc * (1 + TILT_STRENGTH * score_combined)
w_tilted = np.maximum(w_tilted, 0)
w_tilted = w_tilted / w_tilted.sum()


# cvxpy 최적화
w = cp.Variable(N)
risk_idx = [i for i, a in enumerate(ASSETS_OK) if a[2] in RISK_CATEGORIES]

objective = cp.Minimize(
    cp.sum_squares(w - w_tilted) +
    0.3 * cp.quad_form(w, cp.psd_wrap(Sigma)) +
    2.0 * cp.square(cp.sum(w[risk_idx]) - QUALITATIVE_RISK_TARGET)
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
# 결과
# ============================================================
print("\n" + "=" * 72)
print("최종 통합 비중 (KIS 정확 데이터)")
print("=" * 72)

result = pd.DataFrame({
    'name': [a[1] for a in ASSETS_OK],
    'category': [a[2] for a in ASSETS_OK],
    '1Y_ret': [(prices[a[0]].iloc[-1] / prices[a[0]].iloc[-252] - 1) * 100 if len(prices[a[0]]) >= 252 else np.nan for a in ASSETS_OK],
    '13612W': mom_13612w.values.round(2),
    'SMA200%': (sma_dist.values * 100).round(1),
    'vol(연%)': (ewma_vol.values * 100).round(1),
    'z_quant': score_quant.values.round(2),
    'qual_tilt': qual_tilt_per_asset.round(2),
    'w_ERC%': (w_erc * 100).round(2),
    'w_tilted%': (w_tilted * 100).round(2),
    'w_FINAL%': (w_final * 100).round(2),
}, index=[a[0] for a in ASSETS_OK])

print(result.to_string())

# 카테고리별 합
print("\n카테고리별 합:")
print(f"{'카테고리':25s} {'비중':>8s}  {'한도':>6s}  {'사용%':>6s}")
for cat in CATEGORY_LIMITS:
    idx = [i for i, a in enumerate(ASSETS_OK) if a[2] == cat]
    total = sum(w_final[i] for i in idx) * 100
    cap = CATEGORY_LIMITS[cat] * 100
    used = total / cap * 100 if cap else 0
    print(f"  {cat:25s} {total:6.2f}%  ≤{cap:.0f}%   ({used:.0f}%)")

risk_total = sum(w_final[i] for i, a in enumerate(ASSETS_OK) if a[2] in RISK_CATEGORIES) * 100
print(f"  {'위험자산 합':25s} {risk_total:6.2f}%  ≤70%   ({risk_total/70*100:.0f}%)")

# 통계
exp_vol = np.sqrt(w_final @ Sigma @ w_final)
exp_ret = sum(w_final[i] * (prices.iloc[-1, i] / prices.iloc[-252, i] - 1) for i in range(N) if len(prices.iloc[:, i]) >= 252)
print(f"\n  예상 연 변동성: {exp_vol:.2%}")
print(f"  과거 1년 동일 비중 가정 시 수익률: {exp_ret*100:.2f}%")

# JSON 저장
out = {
    'data_source': 'KIS 한국투자증권 API (수정주가)',
    'as_of': str(prices.index[-1].date()),
    'data_window': f'{prices.index[0].date()} ~ {prices.index[-1].date()}',
    'n_days': int(len(prices)),
    'method': 'KIS Layer A (정량) + Layer B (정성) + Layer C (cvxpy 통합)',
    'tilt_strength': TILT_STRENGTH,
    'expected_vol': float(exp_vol),
    'risk_total': float(risk_total),
    'macro_tilt': MACRO_TILT,
    'qualitative_tilt': QUALITATIVE_TILT,
    'weights': {
        a[0]: {
            'name': a[1], 'category': a[2],
            'weight_final': float(w_final[i]),
            'weight_erc_baseline': float(w_erc[i]),
            'score_quant': float(score_quant.values[i]),
            'qual_tilt': float(qual_tilt_per_asset[i]),
            'momentum_13612w': float(mom_13612w.values[i]),
            'sma_distance_pct': float(sma_dist.values[i] * 100),
            'ewma_vol_pct': float(ewma_vol.values[i] * 100),
            'return_1y_pct': float((prices[a[0]].iloc[-1] / prices[a[0]].iloc[-252] - 1) * 100) if len(prices[a[0]]) >= 252 else None,
        }
        for i, a in enumerate(ASSETS_OK)
    },
}

with open(OUT / 'kis_integrated_result.json', 'w', encoding='utf-8') as f:
    json.dump(out, f, ensure_ascii=False, indent=2)

prices.to_csv(OUT / 'kis_prices.csv')
print(f"\n  [OK] {OUT / 'kis_integrated_result.json'}")
print(f"  [OK] {OUT / 'kis_prices.csv'}")
