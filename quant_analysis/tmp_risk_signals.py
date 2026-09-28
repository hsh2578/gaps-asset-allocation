import pickle, warnings, numpy as np, pandas as pd
warnings.filterwarnings('ignore')

data = pickle.load(open('signal_cache/collect_all_bundle.pkl','rb'))['signals']

# 1) VIX
df_int = data['해외주식_지수']
vix = df_int['VIX'].dropna()
print('=== VIX 최근 20일 ===')
print(vix.tail(20).to_string())

if len(vix) >= 90:
    pct90 = float((vix.tail(90) < vix.iloc[-1]).mean())
else:
    pct90 = float((vix < vix.iloc[-1]).mean())
print(f'\nVIX 현재: {vix.iloc[-1]:.2f}')
print(f'VIX 90d percentile: {pct90:.2f}')

# 2) SPX, NDX 최근 수익률
for col in ['SPX','NDX','Nikkei','HSI']:
    if col in df_int.columns:
        s = df_int[col].dropna()
        if len(s) >= 22:
            chg1m = (s.iloc[-1]/s.iloc[-22]-1)*100
            chg1w = (s.iloc[-1]/s.iloc[-6]-1)*100 if len(s)>=6 else float('nan')
            print(f'{col}: {s.iloc[-1]:.1f} (1w: {chg1w:.1f}%, 1m: {chg1m:.1f}%)')

# 3) FX & 원자재
df_fx = data['FX 및 원자재']
for col in ['DXY','GOLD','WTI','USDKRW','USDJPY','SILVER']:
    if col in df_fx.columns:
        s = df_fx[col].dropna()
        if len(s) >= 22:
            chg = (s.iloc[-1]/s.iloc[-22]-1)*100
            print(f'{col}: {s.iloc[-1]:.2f} (1m chg: {chg:.1f}%)')

# 4) 채권 curve
df_kr = data['국내채권_종합']
for col in ['KTB_3Y','KTB_10Y','KTB_30Y','curve_10y_3y_kr','curve_30y_10y_kr']:
    if col in df_kr.columns:
        s = df_kr[col].dropna()
        if len(s)>=1:
            print(f'{col}: {s.iloc[-1]:.3f}')

df_us = data['해외채권_종합']
for col in ['DGS2','DGS10','T10Y2Y']:
    if col in df_us.columns:
        s = df_us[col].dropna()
        if len(s)>=1:
            print(f'{col}: {s.iloc[-1]:.3f}')

# 5) 국내주식 지수
df_kr_eq = data['국내주식_지수']
for col in ['KOSPI_200','KOSDAQ_150']:
    if col in df_kr_eq.columns:
        s = df_kr_eq[col].dropna()
        if len(s)>=22:
            chg1m = (s.iloc[-1]/s.iloc[-22]-1)*100
            chg1w = (s.iloc[-1]/s.iloc[-6]-1)*100 if len(s)>=6 else float('nan')
            print(f'{col}: {s.iloc[-1]:.1f} (1w: {chg1w:.1f}%, 1m: {chg1m:.1f}%)')
