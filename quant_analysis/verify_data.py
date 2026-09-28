# -*- coding: utf-8 -*-
"""
데이터 품질 검증 — 솔직히 어떤 데이터가 있고 어떤 게 없는지
"""
import warnings
warnings.filterwarnings('ignore')

import pandas as pd
import numpy as np
import yfinance as yf
import sys
sys.stdout.reconfigure(encoding='utf-8')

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

print("yfinance 데이터 품질 검증")
print("=" * 90)
print(f"{'티커':12} {'이름':25} {'시작일':12} {'종료일':12} {'일수':6} {'결측':6} {'시작가':10} {'종료가':10} {'1년수익':8}")
print("-" * 90)

ok, partial, missing = [], [], []

for ticker, name, cat in ASSETS:
    try:
        df = yf.download(ticker, period='2y', progress=False, auto_adjust=True)
        if df.empty:
            print(f"{ticker:12} {name[:23]:25} {'데이터 없음':>40}")
            missing.append((ticker, name, 'empty'))
            continue

        close = df['Close']
        if hasattr(close, 'columns'):
            close = close.iloc[:, 0]

        n = len(close)
        n_valid = close.dropna().shape[0]
        n_missing = n - n_valid
        miss_pct = n_missing / n * 100 if n > 0 else 100

        start_date = close.index[0].date()
        end_date = close.index[-1].date()
        start_price = float(close.iloc[0])
        end_price = float(close.iloc[-1])

        # 1년 전 가격 확인
        try:
            one_year_ago = close.iloc[-252] if len(close) >= 252 else close.iloc[0]
            ret_1y = (end_price / float(one_year_ago) - 1) * 100
        except:
            ret_1y = float('nan')

        status = 'OK' if (n >= 250 and miss_pct < 5) else 'PARTIAL'
        if status == 'OK':
            ok.append(ticker)
        else:
            partial.append((ticker, name, n, miss_pct))

        print(f"{ticker:12} {name[:23]:25} {str(start_date):12} {str(end_date):12} {n:6d} {n_missing:4d}({miss_pct:.1f}%) {start_price:10.2f} {end_price:10.2f} {ret_1y:+7.2f}%")

    except Exception as e:
        print(f"{ticker:12} {name[:23]:25} ERROR: {str(e)[:50]}")
        missing.append((ticker, name, str(e)))

print("-" * 90)
print()
print(f"OK (250일+, 결측 <5%): {len(ok)}개")
print(f"PARTIAL (데이터 부족): {len(partial)}개")
print(f"MISSING (데이터 없음): {len(missing)}개")

if partial:
    print()
    print("PARTIAL 자산 상세:")
    for t, n, days, miss in partial:
        print(f"  {t} {n} - 거래일 {days}일, 결측 {miss:.1f}%")

if missing:
    print()
    print("MISSING 자산 상세:")
    for t, n, err in missing:
        print(f"  {t} {n} - {err[:60]}")
