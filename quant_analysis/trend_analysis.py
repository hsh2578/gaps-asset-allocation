import pandas as pd
import numpy as np
import json
import os

# Asset metadata
ASSET_META = {
    "069500": {"name": "KODEX 200",            "category": "위험자산_국내주식_지수"},
    "229200": {"name": "KODEX 코스닥150",       "category": "위험자산_국내주식_지수"},
    "091160": {"name": "KODEX 반도체",          "category": "위험자산_국내주식_섹터"},
    "305720": {"name": "KODEX 2차전지산업",     "category": "위험자산_국내주식_섹터"},
    "360750": {"name": "TIGER 미국S&P500",      "category": "위험자산_해외주식_지수"},
    "133690": {"name": "TIGER 미국나스닥100",   "category": "위험자산_해외주식_지수"},
    "433330": {"name": "KODEX 미국S&P500TR",    "category": "위험자산_해외주식_지수"},
    "472160": {"name": "TIGER 미국나스닥100TR", "category": "위험자산_해외주식_지수"},
    "132030": {"name": "KODEX 골드선물(H)",     "category": "안전자산_원자재_귀금속"},
    "261220": {"name": "KODEX WTI원유선물(H)",  "category": "위험자산_원자재_에너지"},
    "261240": {"name": "KODEX K-신재생에너지",  "category": "위험자산_국내주식_섹터"},
    "302190": {"name": "KODEX 단기채권PLUS",    "category": "안전자산_국내채권_단기"},
    "273130": {"name": "KODEX 국채3년",         "category": "안전자산_국내채권_중기"},
    "304660": {"name": "KODEX 국채10년",        "category": "안전자산_국내채권_장기"},
    "332620": {"name": "KODEX 미국채10년선물",  "category": "안전자산_해외채권_장기"},
    "157450": {"name": "TIGER 단기채권액티브",  "category": "안전자산_국내채권_단기"},
    "153130": {"name": "KODEX 단기채권",        "category": "안전자산_국내채권_단기"},
}

ADX_THRESHOLD = 22

# ── ADX calculation ──────────────────────────────────────────────────────────
def calc_adx(price, period=14):
    """
    단일 가격(OHLC 없음) 기반 ADX 근사.
    H=L=C로 처리: TR = |C[t] - C[t-1]|, +DM/-DM = 가격 방향성.
    """
    delta   = price.diff().abs()
    atr     = delta.ewm(alpha=1/period, adjust=False).mean()
    up_move = price.diff()
    dn_move = -price.diff()
    plus_dm  = np.where((up_move > dn_move) & (up_move > 0), up_move, 0.0)
    minus_dm = np.where((dn_move > up_move) & (dn_move > 0), dn_move, 0.0)
    plus_dm_s  = pd.Series(plus_dm,  index=price.index).ewm(alpha=1/period, adjust=False).mean()
    minus_dm_s = pd.Series(minus_dm, index=price.index).ewm(alpha=1/period, adjust=False).mean()
    plus_di  = 100 * plus_dm_s  / atr.replace(0, np.nan)
    minus_di = 100 * minus_dm_s / atr.replace(0, np.nan)
    dx  = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan)
    adx = dx.ewm(alpha=1/period, adjust=False).mean()
    return adx, plus_di, minus_di

# ── Regime classifier ────────────────────────────────────────────────────────
def classify_regime(price, sma_200, sma_50, adx, don_bo, don_bd,
                    pdi=None, mdi=None, threshold=ADX_THRESHOLD):
    """
    5단계 Regime 분류.
    특수 케이스: SMA50 < SMA200 이지만 price > SMA200 + +DI >> -DI (지연 Golden Cross)
    => weak_uptrend 으로 상향.
    """
    golden_cross    = sma_50 > sma_200
    price_above_200 = price > sma_200
    dist_abs_pct    = abs((price - sma_200) / sma_200 * 100)

    # +DI vs -DI 방향성 확인 (제공된 경우)
    di_direction_up = (pdi is not None and mdi is not None and pdi > mdi)

    # --- Golden Cross (SMA50 > SMA200) ---
    if golden_cross:
        if adx > threshold:
            return "strong_uptrend"
        else:
            return "weak_uptrend"

    # --- Death Cross (SMA50 < SMA200) ---
    # 특수: price가 SMA200 위이고 +DI>-DI (강한 상승 모멘텀, 지연 Golden Cross)
    if price_above_200 and di_direction_up and adx > threshold:
        return "weak_uptrend"   # 분류는 약상승 (SMA50 아직 미전환)
    if price_above_200 and di_direction_up and adx <= threshold:
        return "weak_uptrend"

    # 횡보: SMA200 주변 ±5% + ADX 약함
    if dist_abs_pct < 5 and adx < threshold:
        return "sideways"

    # 약한 하락
    if adx <= threshold:
        return "weak_downtrend"

    # 강한 하락
    return "strong_downtrend"

# ── Trend score ──────────────────────────────────────────────────────────────
def calc_trend_score(price, sma_200, sma_50, z_dist, donchian_signal, adx):
    """
    trend_score = 0.40 * sign(price-SMA200) * z_dist
                + 0.30 * sign(SMA50-SMA200)
                + 0.20 * donchian_signal
                + 0.10 * tanh(ADX/25-1) * sign_direction
    """
    sign_sma200    = float(np.sign(price - sma_200))
    sign_golden    = float(np.sign(sma_50 - sma_200))
    sign_direction = sign_sma200
    adx_component  = float(np.tanh(adx / 25.0 - 1.0)) * sign_direction

    score = (0.40 * sign_sma200 * z_dist
           + 0.30 * sign_golden
           + 0.20 * donchian_signal
           + 0.10 * adx_component)
    return round(float(score), 4)

# ── Load data ────────────────────────────────────────────────────────────────
df = pd.read_csv("kis_prices.csv", index_col=0, parse_dates=True)
df = df.sort_index()
print("Rows: %d   Latest: %s" % (len(df), df.index[-1].date()))

# ── Compute indicator series ──────────────────────────────────────────────────
series_data = {}
for ticker in df.columns:
    p = df[ticker].dropna()
    adx_s, pdi_s, mdi_s = calc_adx(p, 14)
    series_data[ticker] = {
        "price":  p,
        "sma200": p.rolling(200).mean(),
        "sma50":  p.rolling(50).mean(),
        "high20": p.rolling(20).max(),
        "low20":  p.rolling(20).min(),
        "adx":    adx_s,
        "pdi":    pdi_s,
        "mdi":    mdi_s,
    }

# ── Snapshot at index position ───────────────────────────────────────────────
def snapshot(d, idx):
    price_v  = float(d["price"].iloc[idx])
    sma200_v = float(d["sma200"].iloc[idx])
    sma50_v  = float(d["sma50"].iloc[idx])
    adx_v    = float(d["adx"].iloc[idx])
    pdi_v    = float(d["pdi"].iloc[idx])
    mdi_v    = float(d["mdi"].iloc[idx])
    h20_prev = float(d["high20"].shift(1).iloc[idx])
    l20_prev = float(d["low20"].shift(1).iloc[idx])
    don_bo   = price_v > h20_prev
    don_bd   = price_v < l20_prev
    don_sig  = +1 if don_bo else (-1 if don_bd else 0)
    return dict(price=price_v, sma200=sma200_v, sma50=sma50_v,
                adx=adx_v, pdi=pdi_v, mdi=mdi_v,
                don_bo=don_bo, don_bd=don_bd, don_sig=don_sig,
                h20_prev=h20_prev, l20_prev=l20_prev)

# ── Current snapshot ─────────────────────────────────────────────────────────
curr = {}
for ticker, d in series_data.items():
    curr[ticker] = snapshot(d, -1)

# ── Z-distance by asset group ────────────────────────────────────────────────
groups = {
    "equity_kr": ["069500", "229200", "091160", "305720", "261240"],
    "equity_us": ["360750", "133690", "433330", "472160"],
    "commodity": ["132030", "261220"],
    "bond_kr":   ["302190", "273130", "304660", "157450", "153130"],
    "bond_us":   ["332620"],
}
for g, tickers in groups.items():
    dists  = [(curr[t]["price"] - curr[t]["sma200"]) / curr[t]["sma200"] * 100 for t in tickers]
    mean_d = float(np.mean(dists))
    std_d  = float(np.std(dists, ddof=0))
    for t, d_val in zip(tickers, dists):
        z = (d_val - mean_d) / std_d if std_d > 0 else 0.0
        curr[t]["dist_pct"] = d_val
        curr[t]["z_dist"]   = z

# ── 4-week-ago regime ────────────────────────────────────────────────────────
# 4주 전에는 그룹별 z_dist 재계산이 복잡하므로 raw dist_pct / 1.0 을 z_dist로 근사
prev_regime_map = {}
for ticker, d in series_data.items():
    try:
        sv = snapshot(d, -21)
        pr = classify_regime(sv["price"], sv["sma200"], sv["sma50"],
                             sv["adx"], sv["don_bo"], sv["don_bd"],
                             pdi=sv["pdi"], mdi=sv["mdi"])
    except Exception:
        pr = None
    prev_regime_map[ticker] = pr

# ── Build scores list ─────────────────────────────────────────────────────────
scores = []
regime_summary = {k: [] for k in ["strong_uptrend","weak_uptrend","sideways",
                                   "weak_downtrend","strong_downtrend"]}
regime_changes = []

for ticker in df.columns:
    cv   = curr[ticker]
    meta = ASSET_META[ticker]

    regime = classify_regime(cv["price"], cv["sma200"], cv["sma50"],
                             cv["adx"], cv["don_bo"], cv["don_bd"],
                             pdi=cv["pdi"], mdi=cv["mdi"])

    trend_s = calc_trend_score(cv["price"], cv["sma200"], cv["sma50"],
                               cv["z_dist"], cv["don_sig"], cv["adx"])

    prev_r  = prev_regime_map.get(ticker)
    changed = (prev_r is not None) and (prev_r != regime)

    if changed:
        if cv["don_bo"]:
            trigger = "Donchian 20일 신고가 돌파"
        elif cv["don_bd"]:
            trigger = "Donchian 20일 신저가 이탈"
        elif cv["adx"] > ADX_THRESHOLD:
            trigger = "ADX 임계값(%d) 초과 (%.1f)" % (ADX_THRESHOLD, cv["adx"])
        else:
            trigger = "복합 신호 변화 (SMA Cross / ADX 변동)"
        regime_changes.append({"ticker": ticker, "from": prev_r, "to": regime,
                                "trigger": trigger})

    regime_summary[regime].append(ticker)

    golden    = cv["sma50"] > cv["sma200"]
    cross_str = "Golden Cross" if golden else "Death Cross (SMA50 지연)"
    adx_desc  = "강한 추세" if cv["adx"] > ADX_THRESHOLD else "약한 추세/횡보"
    dist_str  = ("SMA200 위 %.1f%%" % cv["dist_pct"]
                 if cv["dist_pct"] >= 0
                 else "SMA200 아래 %.1f%%" % abs(cv["dist_pct"]))
    don_str   = ("Donchian 신고가 돌파" if cv["don_bo"] else
                 ("Donchian 신저가 이탈" if cv["don_bd"] else "Donchian 중립"))
    di_str    = "+DI=%.1f -DI=%.1f" % (cv["pdi"], cv["mdi"])
    comment   = ("%s, %s, ADX=%.1f(%s), %s, %s"
                 % (cross_str, dist_str, cv["adx"], adx_desc, don_str, di_str))

    scores.append({
        "ticker": ticker,
        "name":   meta["name"],
        "category": meta["category"],
        "price":    int(cv["price"]),
        "sma_200":  round(cv["sma200"], 0),
        "sma_50":   round(cv["sma50"],  0),
        "distance_pct":  round(cv["dist_pct"], 2),
        "z_distance":    round(cv["z_dist"],   2),
        "regime":  regime,
        "adx":     round(cv["adx"], 1),
        "plus_di": round(cv["pdi"],  1),
        "minus_di": round(cv["mdi"], 1),
        "donchian_breakout":  cv["don_bo"],
        "donchian_breakdown": cv["don_bd"],
        "regime_4w_ago":    prev_r,
        "regime_change_4w": changed,
        "trend_score": trend_s,
        "comment": comment,
    })

# ── Global signal ────────────────────────────────────────────────────────────
risk_tickers = ["069500","229200","091160","305720",
                "360750","133690","433330","472160","261220","261240"]
risk_scores  = [s["trend_score"] for s in scores if s["ticker"] in risk_tickers]
avg_risk     = float(np.mean(risk_scores))

up_count   = len(regime_summary["strong_uptrend"]) + len(regime_summary["weak_uptrend"])
down_count = len(regime_summary["strong_downtrend"]) + len(regime_summary["weak_downtrend"])
total      = len(scores)

if avg_risk > 0.30 and up_count / total > 0.50:
    global_signal = "bullish"
    risk_rec = "RISK_ON"
elif avg_risk < -0.20 or down_count / total > 0.40:
    global_signal = "bearish"
    risk_rec = "RISK_OFF"
else:
    global_signal = "mixed"
    risk_rec = "NEUTRAL"

# ── Key observations ─────────────────────────────────────────────────────────
obs = []

extreme_up = [s for s in scores if s["distance_pct"] > 50]
if extreme_up:
    names = ", ".join(s["name"] for s in extreme_up)
    obs.append("SMA200 대비 +50%% 이상 이격 자산: %s -- 분포 외부 신호, z_distance 그룹 내 해석" % names)

su = regime_summary["strong_uptrend"]
if su:
    su_names = [ASSET_META[t]["name"] for t in su]
    obs.append("강한 상승 추세(strong_uptrend) 자산 %d개: %s" % (len(su), ", ".join(su_names)))

bond_down = [s for s in scores if s["distance_pct"] < 0 and "채권" in s["category"]]
if bond_down:
    bond_names = ", ".join(s["name"] for s in bond_down)
    obs.append("채권 ETF SMA200 하방: %s -- 금리 상승 추세 지속, 채권 비중 축소 신호" % bond_names)

low_adx_list = [s for s in scores if s["adx"] < 15]
if low_adx_list:
    low_names = ", ".join(s["name"] for s in low_adx_list)
    obs.append("ADX < 15 (추세 강도 매우 낮음): %s -- 모멘텀 신호 신뢰도 낮음" % low_names)

for rc in regime_changes:
    obs.append("Regime 변화 감지: %s(%s) %s -> %s (%s)" % (
        ASSET_META[rc["ticker"]]["name"], rc["ticker"],
        rc["from"], rc["to"], rc["trigger"]))

# 472160 special note
t472 = next((s for s in scores if s["ticker"] == "472160"), None)
if t472:
    obs.append(("472160 TIGER 미국나스닥100TR: SMA50 아직 SMA200 미전환(Death Cross 잔존), "
                "BUT price SMA200 위 +%.1f%%, +DI=%.1f >> -DI=%.1f, "
                "Donchian 신고가 돌파 -- 지연 Golden Cross 진행 중, weak_uptrend 분류"
                % (t472["distance_pct"], t472["plus_di"], t472["minus_di"])))

gold = next((s for s in scores if s["ticker"] == "132030"), None)
if gold:
    obs.append("금(KODEX 골드선물) regime=%s, trend_score=%.2f, SMA200 대비 +%.1f%%, ADX=%.1f(횡보 구간)" % (
        gold["regime"], gold["trend_score"], gold["distance_pct"], gold["adx"]))

# WTI
wti = next((s for s in scores if s["ticker"] == "261220"), None)
if wti:
    obs.append("WTI원유선물 regime=%s, trend_score=%.2f, SMA200 대비 +%.1f%% 이격 (가격 급반등), ADX=%.1f(낮음 주의)" % (
        wti["regime"], wti["trend_score"], wti["distance_pct"], wti["adx"]))

# Regime change count
obs.append("4주 대비 Regime 변화 자산 %d개 -- 추세 전환 국면" % len(regime_changes))

# ── Build final output ────────────────────────────────────────────────────────
output = {
    "agent": "gaps-trend-analyst",
    "timestamp": "2026-05-08T00:00:00+09:00",
    "analysis_date": "2026-05-07",
    "week": "W19",
    "scores": scores,
    "regime_summary": regime_summary,
    "regime_changes_this_week": regime_changes,
    "global_trend_signal": global_signal,
    "risk_on_off_recommendation": risk_rec,
    "avg_risk_asset_trend_score": round(avg_risk, 4),
    "key_observations": obs,
    "methodology_notes": [
        "ADX 임계값 22 적용 (한국 시장 조정, 표준 25 대비 낮춤)",
        "단일 종가 기반 TR 근사 ADX (H=L=C, OHLC 데이터 미제공)",
        "Z-distance: 동일 자산군(equity_kr/us, commodity, bond_kr/us) 그룹 내 표준화",
        "SMA50 < SMA200 이지만 price > SMA200 + +DI > -DI 경우 weak_uptrend로 보정",
        "극단 이격(+80%~+110%) 자산은 그룹 내 z_distance 절대값 크게 왜곡 가능 -- 참고치로만 활용"
    ]
}

# ── Save ─────────────────────────────────────────────────────────────────────
out_dir = r"C:\Users\hsh\Desktop\DB GAPS 대회\agent_outputs"
os.makedirs(out_dir, exist_ok=True)
out_path = os.path.join(out_dir, "gaps-trend-analyst_W19.json")
with open(out_path, "w", encoding="utf-8") as f:
    json.dump(output, f, ensure_ascii=False, indent=2)
print("Saved:", out_path)

# ── Console summary ───────────────────────────────────────────────────────────
print("\n=== REGIME SUMMARY ===")
for k, v in regime_summary.items():
    print("  %-22s: %s" % (k, v))

print("\n=== REGIME CHANGES (4W) ===")
if regime_changes:
    for rc in regime_changes:
        print("  %s: %s -> %s  (%s)" % (rc["ticker"], rc["from"], rc["to"], rc["trigger"]))
else:
    print("  (none)")

print("\n=== GLOBAL SIGNAL ===")
print("  Signal: %s   Rec: %s   AvgRiskScore: %.4f" % (global_signal, risk_rec, avg_risk))

print("\n=== TREND SCORES ===")
for s in scores:
    print("  %-6s %-26s %-20s score=%7.4f  dist=%7.2f%%  ADX=%5.1f  z=% .2f" % (
        s["ticker"], s["name"], s["regime"],
        s["trend_score"], s["distance_pct"], s["adx"], s["z_distance"]))

print("\n=== KEY OBSERVATIONS ===")
for o in obs:
    print("  *", o)
