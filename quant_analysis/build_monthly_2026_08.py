# -*- coding: utf-8 -*-
"""2026년 8월 월간보고서 수치 산출 드라이버.

8월 거래내역 원본(거래수량·거래단가·예수금·유가금잔 포함)이 준비되면
    python build_monthly_2026_08.py "<xlsx 경로>"
한 번으로 아래를 모두 산출한다.
  · 일별 NAV (8/3~8/28) + 코스피/코스닥 대비
  · 월간 수익률 / 고점·저점 / MDD / 연율변동성 / 벤치마크 초과
  · 카테고리 비중 (7/31 → 8/28) 및 손익 기여
  · 8/28 보유종목 명세
결과는 report_data_2026_08.json 으로 떨어지며 보고서 빌더가 이를 읽는다.

기초 상태는 7월 보고서 확정치(HTS 주식실시간잔고 대조 완료)를 그대로 쓴다.
"""
import sys
import os
import json
import time

import numpy as np
import pandas as pd

ROOT = r"C:\Users\hsh\Desktop\DB GAPS 대회"
sys.path.insert(0, os.path.join(ROOT, "quant_analysis"))
sys.stdout.reconfigure(encoding="utf-8")

from monthly_recon import load_trades, missing_qty_check, reconstruct, attribution
from gaps_kis import get_ohlcv

D0, D1 = "2026-07-31", "2026-08-28"          # 기초일(7월 확정) ~ 보고 기준일

# ── 7/31 확정 상태 (HTS 잔고 대조 완료) ──
START_POS = {"226490": 1800, "229200": 7000, "395160": 1529, "497570": 2196,
             "381180": 995, "0061Z0": 1544, "0016X0": 1275, "458260": 1048,
             "332610": 300, "329750": 2100, "305080": 1470, "114260": 169,
             "456610": 153}
START_CASH = 235_710_843
START_NAV = 890_756_958

KOSPI = {"2026-07-31": 6595.45, "2026-08-28": 6788.88}
KOSDAQ = {"2026-07-31": 719.76, "2026-08-28": 838.41}
CACHE = os.path.join(os.path.dirname(__file__), "signal_cache", "monthly_px_2026_08.json")


def fetch_prices(codes):
    px = json.load(open(CACHE)) if os.path.exists(CACHE) else {}
    todo = [c for c in codes if c not in px]
    for attempt in range(4):
        if not todo:
            break
        nxt = []
        for c in todo:
            time.sleep(0.9)
            try:
                df = get_ohlcv(c, "20260730", "20260828")
            except Exception:
                df = None
            if df is None or len(df) == 0:
                nxt.append(c)
                continue
            px[c] = {str(k.date()): float(v) for k, v in df["Close"].astype(float).items()}
        todo = nxt
        time.sleep(2)
    if todo:
        print("!! 종가 조회 실패:", todo)
    os.makedirs(os.path.dirname(CACHE), exist_ok=True)
    json.dump(px, open(CACHE, "w"), indent=0)
    return px


def categories():
    uni = json.load(open(os.path.join(ROOT, "agent_outputs", "universe_v260509.json"),
                         encoding="utf-8"))
    return {e["code"].strip(): cat for cat, d in uni["categories"].items() for e in d["etfs"]}


def main(path):
    df = load_trades(path)
    print(f"거래 {len(df)}건  기간 {df.date.min()} ~ {df.date.max()}  "
          f"2줄레이아웃={df.attrs['two_line']}")
    if missing_qty_check(df):
        raise SystemExit(
            "\n[중단] 거래수량 컬럼이 비어 있습니다.\n"
            "  HTS '주식 거래내역'에서 8/1~8/28 전체를 원본(가공 전)으로 다시 내려받아 주세요.\n"
            "  필요 컬럼: 거래수량 · 거래단가 · 예수금 · 유가금잔")
    if df.date.min() > pd.Timestamp("2026-08-07").date():
        print(f"!! 경고: 첫 거래일이 {df.date.min()} 입니다. 8월 초 매매가 누락됐을 수 있습니다.")

    codes = sorted(set(list(START_POS) + df.code.unique().tolist()))
    px = fetch_prices(codes)
    res = reconstruct(df, START_POS, START_CASH, D0, D1, px)
    nav = res["nav"]

    if res["negative"]:
        print("!! 음수 포지션 — 매매 기록 누락 신호:", res["negative"])

    n0, n1 = nav["nav"].iloc[0], nav["nav"].iloc[-1]
    gap = n0 - START_NAV
    print(f"기초 NAV {n0:,.0f} (7월 확정 {START_NAV:,.0f}, 차이 {gap:+,.0f})")
    if abs(gap) > 1000:
        print("!! 기초 NAV 불일치 — 시작 포지션/현금을 확인하세요.")

    r = nav["nav"].pct_change().dropna()
    mdd = (nav["nav"] / nav["nav"].cummax() - 1).min()
    ks = KOSPI["2026-08-28"] / KOSPI["2026-07-31"] - 1
    kq = KOSDAQ["2026-08-28"] / KOSDAQ["2026-07-31"] - 1
    c2c = categories()

    P = pd.DataFrame(px)
    P.index = pd.to_datetime(P.index)
    P = P.sort_index().ffill()

    def weights(pos, cash, day):
        tot = sum(q * P.at[pd.Timestamp(day), c] for c, q in pos.items()) + cash
        agg = {}
        for c, q in pos.items():
            agg.setdefault(c2c.get(c, "미분류"), 0)
            agg[c2c.get(c, "미분류")] += q * P.at[pd.Timestamp(day), c]
        agg["현금성(예수금)"] = cash
        return {k: v / tot * 100 for k, v in agg.items()}

    at = attribution(df, START_POS, px, D0, D1, n0)
    at["cat"] = at["code"].map(lambda c: c2c.get(c, "미분류"))
    resid = at["pnl"].sum() - (n1 - n0)
    print(f"손익 귀속 잔차 {resid:+,.0f} (0이어야 정상)")

    holdings = [dict(code=c, qty=int(q), cat=c2c.get(c, "미분류"),
                     price=float(P.at[pd.Timestamp(D1), c]),
                     value=float(q * P.at[pd.Timestamp(D1), c]),
                     weight=float(q * P.at[pd.Timestamp(D1), c] / n1 * 100))
                for c, q in sorted(res["end_pos"].items(),
                                   key=lambda x: -x[1] * P.at[pd.Timestamp(D1), x[0]])]

    out = dict(
        d0=D0, d1=D1,
        nav_dates=[d.strftime("%-m/%-d").replace("-", "") if os.name != "nt"
                   else f"{d.month}/{d.day}" for d in nav.index],
        nav=[float(v) for v in nav["nav"]],
        n0=float(n0), n1=float(n1), ret=float(n1 / n0 - 1),
        ret_vs_principal=float(n1 / 1e9 - 1),
        peak=float(nav["nav"].max()), peak_d=str(nav["nav"].idxmax().date()),
        trough=float(nav["nav"].min()), trough_d=str(nav["nav"].idxmin().date()),
        mdd=float(mdd), vol=float(r.std() * np.sqrt(252)),
        kospi=float(ks), kosdaq=float(kq),
        excess_kospi=float(n1 / n0 - 1 - ks), excess_kosdaq=float(n1 / n0 - 1 - kq),
        w0=weights(START_POS, START_CASH, D0),
        w1=weights(res["end_pos"], res["end_cash"], D1),
        end_cash=float(res["end_cash"]),
        fees=float(df["fee"].sum()), divs=float(df[df.side == "배당"]["amount"].sum()),
        buy=float(df[df.side == "매수"]["amount"].sum()),
        sell=float(df[df.side == "매도"]["amount"].sum()),
        trade_days=sorted({str(d) for d in df.date.unique()}),
        attribution=at.to_dict("records"), holdings=holdings, residual=float(resid),
    )
    dst = os.path.join(ROOT, "report_data_2026_08.json")
    json.dump(out, open(dst, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    print(f"\n월간 수익률 {out['ret']:+.2%}  (원금 대비 {out['ret_vs_principal']:+.2%})")
    print(f"고점 {out['peak']:,.0f} ({out['peak_d']})  저점 {out['trough']:,.0f} ({out['trough_d']})")
    print(f"MDD {mdd:+.2%}  연율변동성 {out['vol']:.2%}")
    print(f"코스피 {ks:+.2%} / 코스닥 {kq:+.2%} → 초과 {out['excess_kospi']:+.2%}p / {out['excess_kosdaq']:+.2%}p")
    print(f"\n저장: {dst}")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit("사용법: python build_monthly_2026_08.py \"<8월 거래내역 xlsx 경로>\"")
    main(sys.argv[1])
