# -*- coding: utf-8 -*-
"""
pykrx로 한국 ETF 진짜 가격 검증 — yfinance 데이터와 비교
"""
import warnings
warnings.filterwarnings('ignore')

import sys
sys.stdout.reconfigure(encoding='utf-8')

import pandas as pd
from pykrx import stock
import yfinance as yf
from datetime import datetime, timedelta

ASSETS = [
    ('069500', 'KODEX 200'),
    ('229200', 'KODEX 코스닥150'),
    ('091160', 'KODEX 반도체'),
    ('305720', 'KODEX 2차전지산업'),
    ('360750', 'TIGER 미국S&P500'),
    ('133690', 'TIGER 미국나스닥100'),
    ('433330', 'SOL 미국헬스케어'),
    ('472160', 'KODEX 미국에너지'),
    ('132030', 'KODEX 골드선물(H)'),
    ('261220', 'KODEX WTI원유선물(H)'),
    ('261240', 'KODEX 미국달러선물'),
    ('302190', 'TIGER 국고채10년'),
    ('273130', 'KODEX 종합채권액티브'),
    ('304660', 'KODEX 미국채10년선물'),
    ('332620', 'KBSTAR 미국S&P회사채(H)'),
    ('157450', 'KODEX 단기채권'),
    ('153130', 'KODEX 단기채권PLUS'),
]

end = '20260508'
start_1y = '20250508'
start_2y = '20240508'

print("pykrx vs yfinance 비교 — 1년 수익률 검증")
print("=" * 90)
print(f"{'티커':8} {'이름':25} {'pykrx_시작':12} {'pykrx_종료':12} {'pykrx_1Y%':9} {'yf_1Y%':9} {'차이':6}")
print("-" * 90)

for code, name in ASSETS:
    try:
        # pykrx
        df_p = stock.get_etf_ohlcv_by_date(start_1y, end, code)
        if df_p.empty:
            df_p = stock.get_market_ohlcv_by_date(start_1y, end, code)
        if df_p.empty:
            print(f"{code:8} {name[:23]:25} pykrx에 데이터 없음")
            continue
        p_start = df_p['종가'].iloc[0]
        p_end = df_p['종가'].iloc[-1]
        p_ret = (p_end / p_start - 1) * 100

        # yfinance (비교용)
        yf_ticker = code + '.KS'
        df_y = yf.download(yf_ticker, start=start_1y, end=end,
                           progress=False, auto_adjust=True)
        if df_y.empty:
            yf_ret = float('nan')
        else:
            close = df_y['Close']
            if hasattr(close, 'columns'):
                close = close.iloc[:, 0]
            y_start = float(close.iloc[0])
            y_end = float(close.iloc[-1])
            yf_ret = (y_end / y_start - 1) * 100

        diff = abs(p_ret - yf_ret) if not pd.isna(yf_ret) else float('nan')
        flag = ' ⚠' if diff > 5 else ''

        print(f"{code:8} {name[:23]:25} {p_start:>10,.0f}   {p_end:>10,.0f}   {p_ret:+7.2f}%  {yf_ret:+7.2f}%  {diff:5.1f}%{flag}")

    except Exception as e:
        print(f"{code:8} {name[:23]:25} ERROR: {str(e)[:60]}")
