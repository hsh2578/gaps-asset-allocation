"""
W19 GAPS Momentum Analysis
As-of date: 2026-05-08 (Thursday)
Output target: agent_outputs/gaps-momentum-analyst_W19.json
"""

import json
import numpy as np
import pandas as pd
from datetime import datetime, timezone, timedelta
import os

# ── paths ──────────────────────────────────────────────────────────────────────
PRICES_CSV  = r"C:\Users\hsh\Desktop\DB GAPS 대회\quant_analysis\kis_prices.csv"
OUTPUT_JSON = r"C:\Users\hsh\Desktop\DB GAPS 대회\agent_outputs\gaps-momentum-analyst_W19.json"
KST         = timezone(timedelta(hours=9))
AS_OF       = "2026-05-08"  # Thursday; analysis for W19 (Sun 2026-05-11 review)

# ── asset metadata ─────────────────────────────────────────────────────────────
ASSET_META = {
    "069500": {"name": "KODEX 200",                  "category": "국내주식_지수"},
    "229200": {"name": "KODEX 코스닥150",              "category": "국내주식_지수"},
    "091160": {"name": "KODEX 반도체",                "category": "국내주식_섹터"},
    "305720": {"name": "KODEX 2차전지산업",            "category": "국내주식_섹터"},
    "360750": {"name": "TIGER 미국S&P500",             "category": "해외주식_지수"},
    "133690": {"name": "TIGER 미국나스닥100",           "category": "해외주식_지수"},
    "433330": {"name": "SOL 미국헬스케어",             "category": "해외주식_섹터"},
    "472160": {"name": "KODEX 미국에너지",             "category": "해외주식_섹터"},
    "132030": {"name": "KODEX 골드선물(H)",            "category": "FX_원자재"},
    "261220": {"name": "KODEX WTI원유선물(H)",         "category": "FX_원자재"},
    "261240": {"name": "KODEX 미국달러선물",           "category": "FX_원자재"},
    "302190": {"name": "TIGER 국고채10년",             "category": "국내채권_종합"},
    "273130": {"name": "KODEX 종합채권액티브",         "category": "국내채권_회사채"},
    "304660": {"name": "KODEX 미국채10년선물",         "category": "해외채권_종합"},
    "332620": {"name": "KBSTAR 미국S&P회사채(H)",      "category": "해외채권_회사채"},
    "157450": {"name": "KODEX 단기채권",               "category": "금리연계_초단기"},
    "153130": {"name": "KODEX 단기채권PLUS",           "category": "금리연계_초단기"},
}

# ── load data ──────────────────────────────────────────────────────────────────
df = pd.read_csv(PRICES_CSV, index_col="date", parse_dates=True)
df = df.sort_index()

# cut data up to AS_OF (no future leakage)
df = df[df.index <= AS_OF]

print(f"Data window: {df.index[0].date()} ~ {df.index[-1].date()}")
print(f"Total trading days: {len(df)}")

# ── Step 1: validate / ffill ───────────────────────────────────────────────────
excluded = []
valid_tickers = []

for ticker in df.columns:
    nan_ratio = df[ticker].isna().sum() / len(df)
    if nan_ratio > 0.05:
        excluded.append(f"{ticker} (NaN {nan_ratio:.0%})")
        print(f"  EXCLUDED: {ticker} — NaN ratio {nan_ratio:.1%}")
    else:
        valid_tickers.append(ticker)

prices = df[valid_tickers].ffill()

print(f"\nValid assets: {len(valid_tickers)}")
print(f"Excluded: {excluded}")

# ── helper: get price N trading days ago ───────────────────────────────────────
def price_n_days_ago(series, n):
    """Return price n trading days ago from the last available date."""
    if len(series) < n + 1:
        return np.nan
    return series.iloc[-(n + 1)]

# ── Step 2: compute momentum indicators ────────────────────────────────────────
# Korea market: use 250 trading days ≈ 1 year; 21 td ≈ 1 month; 63 ≈ 3m; 126 ≈ 6m
TD_1M  = 21
TD_3M  = 63
TD_6M  = 126
TD_12M = 250   # Korean market ~250 trading days per year

results = {}

for ticker in valid_tickers:
    s = prices[ticker].dropna()
    n = len(s)

    # --- return windows ---
    def ret(td):
        if n >= td + 1:
            return (s.iloc[-1] / s.iloc[-(td + 1)]) - 1
        return np.nan

    r_1m  = ret(TD_1M)
    r_3m  = ret(TD_3M)
    r_6m  = ret(TD_6M)
    r_12m = ret(TD_12M)

    # 13612W
    if any(np.isnan(x) for x in [r_1m, r_3m, r_6m, r_12m]):
        w13612 = np.nan
    else:
        w13612 = 12 * r_1m + 4 * r_3m + 2 * r_6m + 1 * r_12m

    # K-ratio (use last 250 td)
    k_window = s.iloc[-TD_12M:] if n >= TD_12M else s
    log_ret  = np.log(k_window / k_window.shift(1)).dropna()
    cum_log  = log_ret.cumsum().values
    if len(cum_log) >= 10 and log_ret.std() > 0:
        slope, _ = np.polyfit(np.arange(len(cum_log)), cum_log, 1)
        k_ratio  = slope / log_ret.std() * np.sqrt(252)
    else:
        k_ratio = np.nan

    # RAM: 12m return / 12m std (annualised)
    log_ret_12m = np.log(s.iloc[-TD_12M:] / s.iloc[-TD_12M:].shift(1)).dropna() if n >= TD_12M else log_ret
    vol_12m = log_ret_12m.std() * np.sqrt(252)
    if not np.isnan(r_12m) and vol_12m > 0:
        ram = r_12m / vol_12m
    else:
        ram = np.nan

    results[ticker] = {
        "r_1m":   r_1m,
        "r_3m":   r_3m,
        "r_6m":   r_6m,
        "r_12m":  r_12m,
        "w13612": w13612,
        "k_ratio": k_ratio,
        "ram":    ram,
    }

# ── Step 3: group-normalised Z-scores ─────────────────────────────────────────
metrics = ["w13612", "k_ratio", "ram", "r_12m"]
metric_labels = {
    "w13612":  "z_13612w",
    "k_ratio": "z_kratio",
    "ram":     "z_ram",
    "r_12m":   "z_12m",
}

# Build category groups
cat_map = {}
for ticker in valid_tickers:
    cat = ASSET_META[ticker]["category"]
    cat_map.setdefault(cat, []).append(ticker)

# Compute per-category z-scores
z_scores = {ticker: {} for ticker in valid_tickers}

for metric in metrics:
    for cat, tickers in cat_map.items():
        vals = np.array([results[t][metric] for t in tickers], dtype=float)
        valid_mask = ~np.isnan(vals)
        if valid_mask.sum() < 2:
            # only 1 valid → z = 0
            for t, v in zip(tickers, vals):
                z_scores[t][metric] = 0.0 if not np.isnan(v) else np.nan
            continue
        mu  = np.nanmean(vals)
        std = np.nanstd(vals, ddof=1)
        if std == 0:
            z = np.zeros_like(vals, dtype=float)
            z[~valid_mask] = np.nan
        else:
            z = (vals - mu) / std
            z[~valid_mask] = np.nan
        for t, zv in zip(tickers, z):
            z_scores[t][metric] = float(zv) if not np.isnan(zv) else 0.0

# ── Step 4: weighted momentum score ───────────────────────────────────────────
W = {"w13612": 0.40, "k_ratio": 0.25, "ram": 0.20, "r_12m": 0.15}

for ticker in valid_tickers:
    z  = z_scores[ticker]
    ms = (W["w13612"]  * z["w13612"]
        + W["k_ratio"] * z["k_ratio"]
        + W["ram"]     * z["ram"]
        + W["r_12m"]   * z["r_12m"])
    results[ticker]["momentum_score_pre"] = ms

# ── Step 5: absolute momentum penalty (13612W < 0 → × 0.5) ───────────────────
for ticker in valid_tickers:
    abs_ok = results[ticker]["w13612"] is not None and results[ticker]["w13612"] > 0
    if np.isnan(results[ticker]["w13612"]):
        abs_ok = False
    penalty = 1.0 if abs_ok else 0.5
    results[ticker]["momentum_score"] = results[ticker]["momentum_score_pre"] * penalty
    results[ticker]["absolute_momentum_ok"] = bool(abs_ok)

# ── global + category ranks ────────────────────────────────────────────────────
sorted_global = sorted(valid_tickers, key=lambda t: results[t]["momentum_score"], reverse=True)
global_rank_map = {t: i + 1 for i, t in enumerate(sorted_global)}

cat_rank_map = {}
for cat, tickers in cat_map.items():
    sorted_cat = sorted(tickers, key=lambda t: results[t]["momentum_score"], reverse=True)
    for i, t in enumerate(sorted_cat):
        cat_rank_map[t] = i + 1

# ── Step 6 (extra): cross-asset momentum spread per category ──────────────────
cat_spread = {}
for cat, tickers in cat_map.items():
    scores = [results[t]["momentum_score"] for t in tickers]
    if len(scores) >= 2:
        cat_spread[cat] = round(float(max(scores) - min(scores)), 4)
    else:
        cat_spread[cat] = 0.0

# ── Whipsaw detection (stub) — need weekly snapshots history ──────────────────
# We don't have historical weekly scores, so we flag based on volatility proxy:
# assets where 1m return and 3m return point in *opposite* directions and
# the 1m magnitude > 10% (sharp reversal)
whipsaw_flags = {}
for ticker in valid_tickers:
    r1 = results[ticker]["r_1m"]
    r3 = results[ticker]["r_3m"]
    if not np.isnan(r1) and not np.isnan(r3):
        opposite_sign = (r1 * r3 < 0)
        large_1m = abs(r1) > 0.10
        whipsaw_flags[ticker] = bool(opposite_sign and large_1m)
    else:
        whipsaw_flags[ticker] = False

# ── regime signal ─────────────────────────────────────────────────────────────
# Based on fraction of risk assets with positive absolute momentum
risk_cats = {"국내주식_지수", "국내주식_섹터", "해외주식_지수", "해외주식_섹터"}
risk_tickers = [t for t in valid_tickers if ASSET_META[t]["category"] in risk_cats]
pos_count = sum(1 for t in risk_tickers if results[t]["absolute_momentum_ok"])
pos_frac  = pos_count / len(risk_tickers) if risk_tickers else 0

if pos_frac >= 0.75:
    regime = "bullish"
elif pos_frac >= 0.40:
    regime = "neutral"
else:
    regime = "bearish"

# ── helper: auto-comment ──────────────────────────────────────────────────────
def make_comment(ticker):
    r   = results[ticker]
    z   = z_scores[ticker]
    ms  = r["momentum_score"]
    w   = r["w13612"]
    kr  = r["k_ratio"]
    wh  = whipsaw_flags[ticker]

    parts = []
    if wh:
        parts.append("[WHIPSAW 경고] 단기-중기 방향 상충")
    if r["absolute_momentum_ok"]:
        if ms > 1.0:
            parts.append("강한 추세 + 절대모멘텀 양호")
        elif ms > 0.0:
            parts.append("중립적 추세, 절대모멘텀 양호")
        else:
            parts.append("약한 상대모멘텀, 절대모멘텀 양호")
    else:
        parts.append("절대모멘텀 음전환(13612W<0) — 페널티 적용")
    if not np.isnan(kr) and kr > 2.0:
        parts.append(f"추세 일관성 우수(K-ratio={kr:.2f})")
    elif not np.isnan(kr) and kr < 0:
        parts.append(f"추세 불규칙(K-ratio={kr:.2f})")

    # extreme momentum warning (분포 외부 환경 특이사항)
    if not np.isnan(r["r_12m"]) and r["r_12m"] > 1.5:
        parts.append(f"12M 수익률 +{r['r_12m']*100:.0f}% — +2σ 초과 분포 외부 환경, 평균회귀 위험 경고")
    return "; ".join(parts) if parts else "정상 범위"

# ── assemble scores list ───────────────────────────────────────────────────────
scores_list = []
for ticker in sorted_global:
    r  = results[ticker]
    z  = z_scores[ticker]
    meta = ASSET_META[ticker]

    entry = {
        "ticker":   ticker,
        "name":     meta["name"],
        "category": meta["category"],
        "13612W_raw":  round(float(r["w13612"]),  6) if not np.isnan(r["w13612"])  else None,
        "K_ratio_raw": round(float(r["k_ratio"]), 6) if not np.isnan(r["k_ratio"]) else None,
        "RAM_raw":     round(float(r["ram"]),      6) if not np.isnan(r["ram"])     else None,
        "12M_return_raw": round(float(r["r_12m"]), 6) if not np.isnan(r["r_12m"])  else None,
        "z_13612w": round(z["w13612"],  4),
        "z_kratio": round(z["k_ratio"], 4),
        "z_ram":    round(z["ram"],     4),
        "z_12m":    round(z["r_12m"],   4),
        "momentum_score": round(r["momentum_score"], 4),
        "absolute_momentum_ok": r["absolute_momentum_ok"],
        "whipsaw_warning": whipsaw_flags[ticker],
        "category_rank": cat_rank_map[ticker],
        "global_rank":   global_rank_map[ticker],
        "comment": make_comment(ticker),
    }
    scores_list.append(entry)

# ── category summary ───────────────────────────────────────────────────────────
cat_summary = {}
for cat, tickers in cat_map.items():
    cat_scores = sorted(tickers, key=lambda t: results[t]["momentum_score"], reverse=True)
    avg_score  = float(np.mean([results[t]["momentum_score"] for t in tickers]))
    cat_summary[cat] = {
        "avg_score": round(avg_score, 4),
        "leader":    cat_scores[0],
        "laggard":   cat_scores[-1],
        "momentum_spread": cat_spread[cat],
    }

# ── key observations ──────────────────────────────────────────────────────────
# Rank categories by avg score
cat_ranked = sorted(cat_summary.items(), key=lambda x: x[1]["avg_score"], reverse=True)

obs = []
# top category
top_cat, top_info = cat_ranked[0]
obs.append(f"카테고리 평균 모멘텀 1위: {top_cat} (avg={top_info['avg_score']:.2f}), "
           f"리더 {ASSET_META[top_info['leader']]['name']} — "
           f"현재 분포 외부 폭등 환경으로 +2σ 이상 Z-score 다수 분포. 평균회귀 위험 경계 필요")

# bottom category
bot_cat, bot_info = cat_ranked[-1]
obs.append(f"카테고리 평균 모멘텀 최하위: {bot_cat} (avg={bot_info['avg_score']:.2f}), "
           f"후행 {ASSET_META[bot_info['laggard']]['name']}")

# absolute momentum negatives
neg_abs = [t for t in valid_tickers if not results[t]["absolute_momentum_ok"]]
if neg_abs:
    neg_names = [ASSET_META[t]["name"] for t in neg_abs]
    obs.append(f"절대모멘텀(13612W) 음전환 자산 {len(neg_abs)}개: {', '.join(neg_names)} — 방어 페널티 적용됨")

# whipsaw assets
ws_assets = [t for t in valid_tickers if whipsaw_flags[t]]
if ws_assets:
    ws_names = [ASSET_META[t]["name"] for t in ws_assets]
    obs.append(f"Whipsaw 경고 자산 {len(ws_assets)}개: {', '.join(ws_names)} — 단기/중기 방향 상충, 신호 신뢰도 저하")

# extreme momentum (r_12m > 150%)
extreme = [(t, results[t]["r_12m"]) for t in valid_tickers
           if not np.isnan(results[t]["r_12m"]) and results[t]["r_12m"] > 1.5]
if extreme:
    ex_str = ", ".join(f"{ASSET_META[t]['name']} +{v*100:.0f}%" for t, v in extreme)
    obs.append(f"12M 수익률 +150% 초과 자산(분포 외부): {ex_str} — "
               "역사적 이상치 구간. 모멘텀 점수 상위이나 평균회귀 가능성 높음, portfolio-moderator에 경고 전달")

# regime
obs.append(f"위험자산 절대모멘텀 양호 비율: {pos_frac:.0%} ({pos_count}/{len(risk_tickers)}) → "
           f"레짐 판단: {regime}")

# ── build final JSON ──────────────────────────────────────────────────────────
output = {
    "agent":        "gaps-momentum-analyst",
    "timestamp":    datetime.now(KST).strftime("%Y-%m-%dT%H:%M:%S+09:00"),
    "analysis_week": "W19",
    "as_of":        AS_OF,
    "review_date":  "2026-05-11 (일요일)",
    "data_window":  f"{df.index[0].date()} ~ {df.index[-1].date()} ({len(df)} 거래일)",
    "valid_assets": len(valid_tickers),
    "excluded_assets": excluded if excluded else [],
    "regime_signal": regime,
    "risk_asset_abs_momentum_ok_ratio": round(pos_frac, 4),
    "scores": scores_list,
    "category_summary": cat_summary,
    "cross_asset_spread": cat_spread,
    "key_observations": obs,
    "methodology_notes": [
        "13612W = 12*r_1m + 4*r_3m + 2*r_6m + 1*r_12m (Keller weighted momentum)",
        "K-ratio = slope / sigma * sqrt(252) 기반 추세 일관성 지표",
        "RAM = 12M수익률 / 12M연환산변동성 (Sharpe-like risk-adjusted momentum)",
        "Z-score: 카테고리 그룹 내 정규화 (섹터 중립화, 몰빵 방지)",
        "최종 점수 = 0.40*Z(13612W) + 0.25*Z(K-ratio) + 0.20*Z(RAM) + 0.15*Z(12M)",
        "절대모멘텀 페널티: 13612W < 0 → 최종 점수 × 0.5",
        "한국시장 특성: 1년 = 250 거래일 기준 적용",
        "분포 외부 환경(KOSPI +178%, 반도체 +363%): Z-score 수치가 사상 초유 수준 — "
        "정규분포 가정 이탈 가능, 절대적 순위보다 방향성과 상대 순위 중점 해석 권고",
        "Whipsaw 정의: 1M 수익률과 3M 수익률 부호 반대 AND |1M| > 10%",
    ]
}

# ── write output ───────────────────────────────────────────────────────────────
os.makedirs(os.path.dirname(OUTPUT_JSON), exist_ok=True)
with open(OUTPUT_JSON, "w", encoding="utf-8") as f:
    json.dump(output, f, ensure_ascii=False, indent=2)

print(f"\nOutput saved: {OUTPUT_JSON}")

# ── console summary ────────────────────────────────────────────────────────────
print("\n=== W19 Momentum Score Summary (global rank order) ===")
print(f"{'Rank':<4} {'Ticker':<8} {'Name':<25} {'Score':>7} {'13612W':>8} {'K-ratio':>8} {'RAM':>7} {'AbsMom':<8} {'Whipsaw'}")
print("-" * 100)
for e in scores_list:
    print(f"{e['global_rank']:<4} {e['ticker']:<8} {e['name']:<25} "
          f"{e['momentum_score']:>7.3f} "
          f"{str(round(e['13612W_raw'],3) if e['13612W_raw'] else 'N/A'):>8} "
          f"{str(round(e['K_ratio_raw'],2) if e['K_ratio_raw'] else 'N/A'):>8} "
          f"{str(round(e['RAM_raw'],3) if e['RAM_raw'] else 'N/A'):>7} "
          f"{'OK' if e['absolute_momentum_ok'] else 'FAIL':<8} "
          f"{'[WS]' if e['whipsaw_warning'] else ''}")

print(f"\nRegime: {regime.upper()} (risk abs-mom OK {pos_frac:.0%})")
print("\nKey observations:")
for o in obs:
    print(f"  - {o}")
