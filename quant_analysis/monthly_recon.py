# -*- coding: utf-8 -*-
"""월간 운용보고서용 포지션·NAV 재구성 엔진.

HTS 거래내역 엑셀(원본 export)과 기초 포지션을 받아
  · 일자별 보유수량 세그먼트
  · 예수금 롤포워드
  · KIS 일별 종가 기반 일별 NAV
  · 종목별 손익 귀속
을 산출한다. 손익 귀속은
      PnL_i = 기말평가 + 매도대금 + 배당 - 매수대금 - 기초평가 - 수수료
로 계산되며 합계는 NAV 변동과 원 단위로 일치해야 한다(자기검증).

HTS 엑셀 주의사항 (2026-07 / 2026-08 실측)
  · 종목코드가 수치 변환되며 앞자리가 유실된다 → CODE_FIX 로 복원
  · 행이 2줄 1건으로 쪼개진 레이아웃과 1줄 1건 레이아웃이 모두 존재
  · 정산금액 부호 규약이 export 마다 다르다 → 거래구분으로 직접 부호를 정한다
  · 가공본은 거래수량·거래단가·예수금·유가금잔이 빠져 있을 수 있다
    (missing_qty_check 로 감지 → 원본 재추출 요청)
"""
import re
import json
import unicodedata
from collections import defaultdict

import pandas as pd
import openpyxl

# 앞자리가 유실된 코드 복원 (v260509 유니버스 기준)
CODE_FIX = {
    "081180": "381180", "029750": "329750", "097570": "497570", "029200": "229200",
    "011060": "411060", "005080": "305080", "095160": "395160", "058260": "458260",
    "080930": "280930", "056600": "456600", "033690": "133690", "032610": "332610",
    "014260": "114260", "056610": "456610", "058730": "458730", "053870": "453870",
    "081170": "381170", "060750": "360750", "041180": "241180", "088770": "488770",
    "049450": "449450", "018420": "218420", "026490": "226490", "055850": "455850",
}
_NUM = re.compile(r"[^0-9.\-]")

ALIAS = {
    "종목코드": "code", "일자": "date", "거래일": "date", "거래구분": "side",
    "포지션": "side", "최종포지션": "side", "종목명": "name",
    "거래수량": "qty", "수량": "qty", "거래단가": "price", "단가": "price",
    "수수료": "fee", "거래금액": "amount", "정산금액": "settle",
    "순정산금액": "settle", "예수금": "cash", "유가금잔": "shares",
}


def _code(v):
    c = str(v).strip()
    if not c or c.lower() == "none":
        return None
    if not re.fullmatch(r"[0-9A-Z]{6}", c):
        c = c.zfill(6)
    return CODE_FIX.get(c, c)


def _num(v):
    if v is None or v == "":
        return 0
    if isinstance(v, (int, float)):
        return v
    s = _NUM.sub("", str(v))
    return float(s) if s not in ("", "-", ".") else 0


def _norm(s):
    return unicodedata.normalize("NFKC", str(s or "")).replace(" ", "")


def load_trades(path, sheet=None):
    """HTS 거래내역 엑셀 → DataFrame[date, code, name, side, qty, price, fee, amount, settle, cash, shares]"""
    wb = openpyxl.load_workbook(path, data_only=True)
    ws = wb[sheet] if sheet else max(wb.worksheets, key=lambda w: w.max_row)
    rows = [list(r) for r in ws.iter_rows(values_only=True)]

    hdr_i = next(i for i, r in enumerate(rows) if any(_norm(c) == "종목코드" for c in r))
    h1 = [ALIAS.get(_norm(c)) for c in rows[hdr_i]]
    two_line, h2map = False, None
    if hdr_i + 1 < len(rows):
        h2 = [ALIAS.get(_norm(c)) for c in rows[hdr_i + 1]]
        if sum(x is not None for x in h2) >= 2 and "code" not in [x for x in h2 if x]:
            two_line, h2map = True, h2

    recs, i = [], hdr_i + (2 if two_line else 1)
    while i < len(rows):
        a = rows[i]
        if not any(a):
            i += 1
            continue
        rec = {k: v for k, v in zip(h1, a) if k}
        if two_line and i + 1 < len(rows):
            for k, v in zip(h2map, rows[i + 1]):
                if k and rec.get(k) in (None, ""):
                    rec[k] = v
            i += 2
        else:
            i += 1
        c = _code(rec.get("code"))
        if not c or not rec.get("date"):
            continue
        sr = _norm(rec.get("side"))
        side = ("매수" if "매수" in sr else "매도" if "매도" in sr
                else "배당" if ("입금" in sr or "배당" in sr) else None)
        if side is None:
            continue
        d = rec["date"]
        recs.append(dict(
            date=(d.date() if hasattr(d, "date") else pd.Timestamp(d).date()),
            code=c, name=str(rec.get("name") or "").strip(), side=side,
            qty=_num(rec.get("qty")), price=_num(rec.get("price")),
            fee=_num(rec.get("fee")), amount=_num(rec.get("amount")),
            settle=_num(rec.get("settle")), cash=_num(rec.get("cash")),
            shares=_num(rec.get("shares")),
        ))
    df = pd.DataFrame(recs)
    df.attrs["two_line"] = two_line
    df.attrs["side_flipped"] = False
    # 일부 export 는 포지션 라벨이 전 행에서 뒤집혀 있다(2026-08 실측).
    # 정산금액 부호가 실제 현금흐름이므로 그것을 기준으로 라벨을 교정한다.
    tr = df[(df.side != "배당") & (df.settle != 0)]
    if len(tr):
        agree = ((tr.settle > 0) == (tr.side == "매도")).mean()
        if agree < 0.05:
            df["side"] = df["side"].map({"매수": "매도", "매도": "매수"}).fillna(df["side"])
            df.attrs["side_flipped"] = True
        elif agree < 0.95:
            df.attrs["side_flipped"] = "부분불일치 %.0f%%" % (agree * 100)
    return df


def missing_qty_check(df):
    """거래수량이 비어 있으면 원본 재추출이 필요하다는 신호."""
    return df.empty or "qty" not in df or df["qty"].abs().sum() == 0


def signed_cashflow(df):
    """거래구분으로 직접 부호를 정한다(파일의 settle 부호 규약을 믿지 않는다)."""
    return df.apply(
        lambda r: (r["amount"] - r["fee"]) if r["side"] == "매도"
        else (-(r["amount"] + r["fee"]) if r["side"] == "매수" else r["amount"]),
        axis=1)


def reconstruct(df, start_pos, start_cash, d0, d1, prices):
    """일자별 포지션·현금·NAV. prices 는 {code: {isodate: close}}."""
    px = pd.DataFrame(prices)
    px.index = pd.to_datetime(px.index)
    px = px.sort_index().ffill()
    df = df.copy()
    df["cf"] = signed_cashflow(df) if len(df) else []

    pos, cash, out = dict(start_pos), float(start_cash), []
    by_day = {d: g for d, g in df.groupby("date")} if len(df) else {}
    for d in px.loc[d0:d1].index:
        g = by_day.get(d.date())
        if g is not None:
            for _, r in g.iterrows():
                if r["side"] == "매수":
                    pos[r["code"]] = pos.get(r["code"], 0) + r["qty"]
                elif r["side"] == "매도":
                    pos[r["code"]] = pos.get(r["code"], 0) - r["qty"]
            cash += g["cf"].sum()
        sec = sum(q * px.at[d, c] for c, q in pos.items() if q and c in px.columns)
        out.append(dict(date=d, sec=sec, cash=cash, nav=sec + cash,
                        pos=json.dumps({k: v for k, v in pos.items() if v})))
    nav = pd.DataFrame(out).set_index("date")
    return dict(nav=nav, end_pos={k: v for k, v in pos.items() if v}, end_cash=cash,
                negative={c: q for c, q in pos.items() if q < 0}, prices=px)


def attribution(df, start_pos, prices, d0, d1, n0):
    """종목별 손익 귀속. 합계가 NAV 변동과 일치해야 한다."""
    px = pd.DataFrame(prices)
    px.index = pd.to_datetime(px.index)
    px = px.sort_index().ffill()
    D0, D1 = pd.Timestamp(d0), pd.Timestamp(d1)
    buys = df[df.side == "매수"].groupby("code")["amount"].sum()
    sells = df[df.side == "매도"].groupby("code")["amount"].sum()
    divs = df[df.side == "배당"].groupby("code")["amount"].sum()
    fees = df.groupby("code")["fee"].sum()
    end = defaultdict(int, start_pos)
    for _, r in df.iterrows():
        if r["side"] == "매수":
            end[r["code"]] += r["qty"]
        elif r["side"] == "매도":
            end[r["code"]] -= r["qty"]
    rows = []
    for c in sorted(set(list(start_pos) + list(end))):
        v0 = start_pos.get(c, 0) * (px.at[D0, c] if c in px.columns else 0)
        v1 = end.get(c, 0) * (px.at[D1, c] if c in px.columns else 0)
        pnl = (v1 + sells.get(c, 0) + divs.get(c, 0)
               - buys.get(c, 0) - v0 - fees.get(c, 0))
        rows.append(dict(code=c, qty0=start_pos.get(c, 0), qty1=end.get(c, 0),
                         v0=v0, v1=v1, buy=buys.get(c, 0), sell=sells.get(c, 0),
                         div=divs.get(c, 0), fee=fees.get(c, 0), pnl=pnl,
                         contrib=pnl / n0 * 100 if n0 else 0))
    return pd.DataFrame(rows).sort_values("pnl")
