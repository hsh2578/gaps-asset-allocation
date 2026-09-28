"""추가 수치 검증 - 상관행렬 전체 출력, KOSPI vs 미국채30년 상세"""
import numpy as np
import pandas as pd
import warnings
warnings.filterwarnings("ignore")

DATA_PATH = "C:/Users/hsh/Desktop/DB GAPS 대회/quant_analysis/kis_prices.csv"

ASSET_META = {
    "069500": "KODEX 200",
    "229200": "KODEX 코스닥150",
    "091160": "KODEX 반도체",
    "305720": "KODEX 2차전지산업",
    "360750": "TIGER 미국S&P500",
    "133690": "TIGER 미국나스닥100",
    "433330": "KODEX 미국S&P500TR",
    "472160": "KODEX 미국반도체MV",
    "132030": "KODEX 골드선물(H)",
    "261220": "KODEX WTI원유선물",
    "261240": "ARIRANG 미국채10년액티브",
    "302190": "KODEX 미국채울트라30년(H)",
    "273130": "KODEX 종합채권",
    "304660": "KODEX 단기채권PLUS",
    "332620": "KODEX 코스피고배당",
    "157450": "TIGER 단기통안채",
    "153130": "KODEX 단기채권",
}
TICKERS = list(ASSET_META.keys())

prices = pd.read_csv(DATA_PATH, index_col=0, parse_dates=True)[TICKERS].sort_index()
returns = prices.pct_change().dropna()

# KOSPI vs 미국채30년 시계열 상관 (rolling 60d)
rolling_corr = returns["069500"].rolling(60).corr(returns["302190"])
print("=== KOSPI(069500) vs 미국채30년(302190) rolling 60d 상관 ===")
print(rolling_corr.dropna().tail(20).to_string())

# 최근 데이터
print("\n=== 최근 10거래일 수익률 ===")
print(returns[["069500", "302190", "261240", "261220"]].tail(10).to_string())

# 수익률 요약 통계 (전체 기간)
print("\n=== 전체 기간 수익률 요약 통계 ===")
print(returns.describe().T[["mean","std","min","25%","75%","max"]].to_string())

# 62.5% vol의 원인 탐색: 최근 60d 중 큰 움직임
print("\n=== KOSPI 최근 60거래일 일별 수익률 (>3% 이동일) ===")
kospi_60d = returns["069500"].iloc[-60:]
large_moves = kospi_60d[kospi_60d.abs() > 0.03]
print(large_moves.to_string())
print(f"\n최근 60일 중 ±3% 초과 일수: {len(large_moves)}")
print(f"최근 60일 실현 변동성(annualized): {kospi_60d.std()*np.sqrt(252):.3f}")

# WTI 최근 60d 검증
wti_60d = returns["261220"].iloc[-60:]
print(f"\nWTI 최근 60일 실현 변동성(annualized): {wti_60d.std()*np.sqrt(252):.3f}")
large_wti = wti_60d[wti_60d.abs() > 0.05]
print(f"WTI ±5% 초과 일수(60d): {len(large_wti)}")
