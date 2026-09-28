# -*- coding: utf-8 -*-
"""
GAPS 정량 분석 — 실제 데이터로 비중 산출
Layer 1: 신호 계산 (13612W, SMA, 변동성)
Layer 2: Ledoit-Wolf 공분산
Layer 3: Risk Parity 베이스라인
Layer 4: Signal Tilt
Layer 5: GAPS 제약 QP 최적화 (cvxpy)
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
# 1. GAPS 자산 풀 정의 (17개 ETF + 카테고리)
# ============================================================
ASSETS = [
    # ticker, name, category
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
    ('273130.KS', 'KODEX 종합채권(AA-)액티브',  '국내채권_회사채'),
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
ASSET_CAP = 0.20  # 개별 ETF 박스 제약
RISK_TOTAL_CAP = 0.70

# ============================================================
# 2. 가격 데이터 다운로드
# ============================================================
print("=" * 64)
print("1단계: 가격 데이터 다운로드 (yfinance)")
print("=" * 64)

tickers = [a[0] for a in ASSETS]
data = yf.download(tickers, period='2y', progress=False, auto_adjust=True)

# 'Close' 컬럼 추출 (auto_adjust 시 Close가 수정 종가)
if 'Close' in data.columns.get_level_values(0):
    prices = data['Close']
else:
    prices = data

prices = prices.ffill().dropna(axis=1, thresh=int(len(prices)*0.8))
returns = prices.pct_change().dropna()

print(f"  자산 수: {len(prices.columns)}")
print(f"  데이터 기간: {prices.index[0].date()} ~ {prices.index[-1].date()}")
print(f"  거래일 수: {len(prices)}")

# 데이터 부족 자산 출력
ok_tickers = list(prices.columns)
dropped = [t for t in tickers if t not in ok_tickers]
if dropped:
    print(f"  데이터 부족 제외: {dropped}")

# 매핑 재구성
ASSETS_OK = [a for a in ASSETS if a[0] in ok_tickers]
N = len(ASSETS_OK)
prices = prices[[a[0] for a in ASSETS_OK]]
returns = returns[[a[0] for a in ASSETS_OK]]

# ============================================================
# 3. 정량 신호 계산
# ============================================================
print()
print("=" * 64)
print("2단계: 정량 신호 계산")
print("=" * 64)

def calc_13612W(p):
    """Keller 13612W 가중 모멘텀 (월 단위 r1, r3, r6, r12)"""
    # 거래일 기준: 21일 = 1개월
    last = p.iloc[-1]
    r1 = last / p.iloc[-21] - 1
    r3 = last / p.iloc[-63] - 1
    r6 = last / p.iloc[-126] - 1
    r12 = last / p.iloc[-252] - 1
    return 12 * r1 + 4 * r3 + 2 * r6 + r12

def calc_sma_distance(p, window=200):
    """SMA200 거리 (가격 - SMA) / SMA"""
    sma = p.iloc[-window:].mean()
    return (p.iloc[-1] - sma) / sma

def calc_ewma_vol(r, alpha=0.06):
    """EWMA 변동성 (연환산)"""
    return r.ewm(alpha=alpha).std().iloc[-1] * np.sqrt(252)

# 신호 계산
mom_13612w = calc_13612W(prices)
sma_dist = calc_sma_distance(prices)
ewma_vol = calc_ewma_vol(returns)

# 그룹 내 Z-score 정규화 함수
def group_zscore(series, groups):
    out = pd.Series(index=series.index, dtype=float)
    for g in pd.unique(groups):
        mask = groups == g
        sub = series[mask]
        if len(sub) > 1 and sub.std() > 1e-9:
            out[mask] = (sub - sub.mean()) / sub.std()
        else:
            out[mask] = 0.0
    return out

categories = pd.Series([a[2] for a in ASSETS_OK], index=[a[0] for a in ASSETS_OK])

z_mom = group_zscore(mom_13612w, categories)
z_trend = group_zscore(sma_dist, categories)
z_invvol = group_zscore(-ewma_vol, categories)  # 변동성 역수 (낮을수록 좋음)

# 정량 종합 점수 (가중합)
score = 0.45 * z_mom + 0.30 * z_trend + 0.25 * z_invvol

# 출력
df_signals = pd.DataFrame({
    'name': [a[1] for a in ASSETS_OK],
    'category': [a[2] for a in ASSETS_OK],
    '13612W': mom_13612w.values,
    'SMA200_dist': sma_dist.values,
    'ewma_vol': ewma_vol.values,
    'z_mom': z_mom.values,
    'z_trend': z_trend.values,
    'z_invvol': z_invvol.values,
    'score': score.values,
}, index=[a[0] for a in ASSETS_OK])

print(df_signals[['name', 'category', '13612W', 'SMA200_dist', 'ewma_vol', 'score']].round(3).to_string())

# ============================================================
# 4. Ledoit-Wolf 공분산
# ============================================================
print()
print("=" * 64)
print("3단계: Ledoit-Wolf 공분산 행렬 추정")
print("=" * 64)

lw = LedoitWolf().fit(returns.values)
Sigma = lw.covariance_ * 252  # 연환산
print(f"  shrinkage 강도: {lw.shrinkage_:.3f}")
print(f"  condition number: {np.linalg.cond(Sigma):.0f}")
print(f"  PSD 검증: {np.all(np.linalg.eigvals(Sigma) >= -1e-9)}")

# ============================================================
# 5. Risk Parity 베이스라인 (ERC)
# ============================================================
print()
print("=" * 64)
print("4단계: Risk Parity 베이스라인 (ERC)")
print("=" * 64)

def erc_objective(w, Sigma):
    """ERC: 모든 자산이 포트폴리오 위험에 동등 기여"""
    sigma_p = np.sqrt(w @ Sigma @ w)
    mrc = Sigma @ w / sigma_p
    rc = w * mrc  # Risk Contribution (각 자산)
    target = sigma_p / len(w)
    return np.sum((rc - target) ** 2)

# 초기값 = 동일가중
w0 = np.ones(N) / N
constraints = [
    {'type': 'eq', 'fun': lambda w: np.sum(w) - 1},
]
bounds = [(0.001, 1.0) for _ in range(N)]
res = minimize(erc_objective, w0, args=(Sigma,),
               method='SLSQP', bounds=bounds, constraints=constraints,
               options={'maxiter': 1000, 'ftol': 1e-10})
w_erc = res.x

# ERC 검증
sigma_p_erc = np.sqrt(w_erc @ Sigma @ w_erc)
rc_erc = w_erc * (Sigma @ w_erc) / sigma_p_erc
print(f"  ERC 포트폴리오 변동성 (연): {sigma_p_erc:.3%}")
print(f"  Risk Contribution 분포: max {rc_erc.max()/sigma_p_erc:.1%}, min {rc_erc.min()/sigma_p_erc:.1%}")

# ============================================================
# 6. Signal Tilt — Risk Parity에 모멘텀 신호 가중
# ============================================================
print()
print("=" * 64)
print("5단계: Signal Tilt (Risk Parity + 정량 신호)")
print("=" * 64)

# tilt 강도 alpha (보수적: 0.3)
alpha = 0.30
score_norm = score.values / np.std(score.values)  # score를 표준화
w_tilted = w_erc * (1 + alpha * score_norm)
w_tilted = np.maximum(w_tilted, 0)  # 음수 방지
w_tilted = w_tilted / w_tilted.sum()  # 정규화

print(f"  tilt 강도 alpha = {alpha}")
print(f"  ERC 대비 변경 max: {np.abs(w_tilted - w_erc).max():.3%}")

# ============================================================
# 7. GAPS 제약 하 QP 최적화 (cvxpy)
# ============================================================
print()
print("=" * 64)
print("6단계: GAPS 제약 QP 최적화 (cvxpy)")
print("=" * 64)

w = cp.Variable(N)

# 목적: tilted weight와 거리 최소화 (분산 정보 일부 + tilt 따라가기)
# Min: ||w - w_tilted||² + lambda · w^T Sigma w
lambda_risk = 0.5
objective = cp.Minimize(
    cp.sum_squares(w - w_tilted) + lambda_risk * cp.quad_form(w, cp.psd_wrap(Sigma))
)

# 제약 조건
constraints = [
    cp.sum(w) == 1,
    w >= 0,
    w <= ASSET_CAP,
]

# 카테고리별 한도
cats = [a[2] for a in ASSETS_OK]
for cat, cap in CATEGORY_LIMITS.items():
    idx = [i for i, c in enumerate(cats) if c == cat]
    if idx:
        constraints.append(cp.sum(w[idx]) <= cap)

# 위험자산 합 한도
risk_idx = [i for i, c in enumerate(cats) if c in RISK_CATEGORIES]
constraints.append(cp.sum(w[risk_idx]) <= RISK_TOTAL_CAP)

prob = cp.Problem(objective, constraints)
prob.solve()

w_opt = np.array(w.value)
w_opt = np.maximum(w_opt, 0)
w_opt = w_opt / w_opt.sum()

print(f"  최적화 상태: {prob.status}")
print(f"  목적식 값: {prob.value:.6f}")

# ============================================================
# 8. 결과 정리
# ============================================================
print()
print("=" * 64)
print("최종 결과 — 비중 비교")
print("=" * 64)

result = pd.DataFrame({
    'name': [a[1] for a in ASSETS_OK],
    'category': [a[2] for a in ASSETS_OK],
    'score': score.values.round(3),
    'w_ERC (%)':     (w_erc * 100).round(2),
    'w_tilted (%)':  (w_tilted * 100).round(2),
    'w_optimal (%)': (w_opt * 100).round(2),
}, index=[a[0] for a in ASSETS_OK])

print(result.to_string())

# 카테고리별 합
print()
print("카테고리별 합 (Optimal):")
cat_sum = result.groupby('category')['w_optimal (%)'].sum().round(2)
for cat, total in cat_sum.items():
    limit = CATEGORY_LIMITS.get(cat, 100) * 100
    used = total / limit * 100
    print(f"  {cat:25s} {total:6.2f}% (한도 {limit:.0f}%, {used:.0f}% 사용)")

risk_total = sum(result.loc[result['category'].isin(RISK_CATEGORIES), 'w_optimal (%)'])
print(f"  {'위험자산 합':25s} {risk_total:6.2f}% (한도 70%)")

# 포트폴리오 통계
exp_vol = np.sqrt(w_opt @ Sigma @ w_opt)
print()
print(f"포트폴리오 예상 연 변동성: {exp_vol:.2%}")

# 위험 기여도
rc_opt = w_opt * (Sigma @ w_opt) / exp_vol
print()
print("위험 기여도 (Risk Contribution) 상위 5:")
rc_pct = pd.Series(rc_opt / exp_vol, index=result.index).sort_values(ascending=False)
for ticker, pct in rc_pct.head(5).items():
    name = result.loc[ticker, 'name']
    print(f"  {name:30s} {pct:6.1%}")

# JSON 저장
out_dict = {
    'as_of': str(prices.index[-1].date()),
    'n_assets': N,
    'data_period': f'{prices.index[0].date()} ~ {prices.index[-1].date()}',
    'covariance_shrinkage': float(lw.shrinkage_),
    'expected_volatility': float(exp_vol),
    'weights': {a[0]: {'name': a[1], 'category': a[2],
                       'weight_optimal': float(w_opt[i]),
                       'weight_erc_baseline': float(w_erc[i]),
                       'score': float(score.values[i]),
                       'momentum_13612w': float(mom_13612w.values[i]),
                       'sma_distance': float(sma_dist.values[i]),
                       'ewma_volatility': float(ewma_vol.values[i])}
                for i, a in enumerate(ASSETS_OK)},
    'category_totals': {cat: float(cat_sum.get(cat, 0)) for cat in CATEGORY_LIMITS},
    'risk_total': float(risk_total),
}

with open(OUT / 'analysis_result.json', 'w', encoding='utf-8') as f:
    json.dump(out_dict, f, ensure_ascii=False, indent=2)

print()
print(f"[OK] 결과 저장: {OUT / 'analysis_result.json'}")
