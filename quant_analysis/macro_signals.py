# -*- coding: utf-8 -*-
"""
GAPS Macro Signals — B단계 풀 빌드.

새 아키텍처:
  거시 시그널 수집 (이 모듈) → Z-score 점수 → 6모델 앙상블 → 카테고리 비중 → ETF 선택

데이터 소스 통합:
  - FRED (미국 금리·스프레드·VIX 등)
  - ECOS (한국 금리·환율·통화량)
  - KRX Open API (코스피·코스닥 지수, ETF 일별매매 — 권한 활성화 시)
  - yfinance (미국 ETF·지수·원자재 spot)

캐시:
  - signal_cache/{source}_{id}.parquet
  - 동일 영업일 동일 ID 호출은 캐시 사용
"""
import os
import pickle
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

import pandas as pd
import requests
from dotenv import load_dotenv

# ============================================================
# 환경 + 캐시 디렉토리
# ============================================================
ENV_PATH = Path(r"C:\Users\hsh\Desktop\DB GAPS 대회\.env")
load_dotenv(ENV_PATH)

FRED_KEY = os.getenv("FRED_API_KEY", "")
ECOS_KEY = os.getenv("BOK_ECOS_API_KEY", "")
KRX_KEY = os.getenv("KRX_API_KEY", "")

CACHE_DIR = Path(__file__).parent / "signal_cache"
CACHE_DIR.mkdir(exist_ok=True)
BUNDLE_CACHE = CACHE_DIR / "collect_all_bundle.pkl"

DEFAULT_START = "2022-01-01"   # 36M Z-score 위해 충분히 과거
TODAY = datetime.now().strftime("%Y-%m-%d")


def _latest_business_day() -> pd.Timestamp:
    """최근 영업일 (월~금, 한국시간 기준)."""
    d = pd.Timestamp.now().normalize()
    while d.weekday() >= 5:   # 토(5), 일(6)
        d -= pd.Timedelta(days=1)
    return d


def _cache_path(source: str, identifier: str) -> Path:
    safe_id = identifier.replace("/", "_").replace(":", "_")
    return CACHE_DIR / f"{source}__{safe_id}.parquet"


def _read_cache(source: str, identifier: str, max_age_hours: int = 24,
                check_freshness: bool = True) -> Optional[pd.Series]:
    """캐시 읽기. 영업일 기반 freshness 체크 포함.

    - max_age_hours: 파일 mtime 기준 (기본 24h)
    - check_freshness: True면 시리즈 last_idx가 최근 영업일 이상인지 확인
    """
    p = _cache_path(source, identifier)
    if not p.exists():
        return None
    age = datetime.now() - datetime.fromtimestamp(p.stat().st_mtime)
    if age > timedelta(hours=max_age_hours):
        return None
    try:
        df = pd.read_parquet(p)
        if df.shape[1] < 1:
            return None
        s = df.iloc[:, 0]
        # freshness: 시리즈 마지막이 최근 영업일 - 2일 이상이면 stale (월별 데이터 예외 처리)
        if check_freshness and len(s) > 0:
            last_idx = pd.Timestamp(s.index[-1])
            lbd = _latest_business_day()
            # 일별 데이터는 lbd - 2일 이상, 월별/분기 데이터는 30일 이상 grace
            grace = pd.Timedelta(days=2 if age < timedelta(hours=4) else 7)
            if last_idx < lbd - pd.Timedelta(days=35):
                # 35일 이상 오래된 데이터는 월별일 가능성 → 통과
                pass
            elif last_idx < lbd - grace:
                return None
        return s
    except Exception:
        return None


def _write_cache(source: str, identifier: str, series: pd.Series) -> None:
    p = _cache_path(source, identifier)
    try:
        series.to_frame(name=series.name or identifier).to_parquet(p)
    except Exception:
        pass


# ============================================================
# 1. FRED
# ============================================================
FRED_BASE = "https://api.stlouisfed.org/fred/series/observations"


def fred_series(series_id: str, start: str = DEFAULT_START) -> pd.Series:
    cached = _read_cache("fred", series_id)
    if cached is not None:
        return cached

    params = {
        "series_id": series_id,
        "api_key": FRED_KEY,
        "file_type": "json",
        "observation_start": start,
    }
    r = requests.get(FRED_BASE, params=params, timeout=20)
    r.raise_for_status()
    obs = r.json().get("observations", [])
    rows = []
    for o in obs:
        v = o["value"]
        if v in (".", ""):
            continue
        rows.append((pd.Timestamp(o["date"]), float(v)))
    s = pd.Series(dict(rows), name=series_id).sort_index()
    _write_cache("fred", series_id, s)
    return s


# ============================================================
# 2. ECOS (한국은행)
# ============================================================
ECOS_BASE = "http://ecos.bok.or.kr/api/StatisticSearch"


def ecos_series(stat_code: str, item_code: str, cycle: str = "D",
                start: str = DEFAULT_START, end: str = TODAY,
                page_size: int = 10000) -> pd.Series:
    """ECOS 시계열 조회.

    cycle: D(일별)/M(월별)/Q(분기)/A(연간)
    """
    cache_id = f"{stat_code}__{item_code}__{cycle}"
    cached = _read_cache("ecos", cache_id)
    if cached is not None:
        return cached

    s_str = start.replace("-", "")
    e_str = end.replace("-", "")
    if cycle == "M":
        s_str = s_str[:6]
        e_str = e_str[:6]
    elif cycle == "Q":
        # ECOS Q: YYYYQ{1-4}
        sm = int(s_str[4:6])
        em = int(e_str[4:6])
        s_str = f"{s_str[:4]}Q{(sm-1)//3 + 1}"
        e_str = f"{e_str[:4]}Q{(em-1)//3 + 1}"
    elif cycle == "A":
        s_str = s_str[:4]
        e_str = e_str[:4]

    url = f"{ECOS_BASE}/{ECOS_KEY}/json/kr/1/{page_size}/{stat_code}/{cycle}/{s_str}/{e_str}/{item_code}"
    r = requests.get(url, timeout=20)
    r.raise_for_status()
    j = r.json()
    if "StatisticSearch" not in j:
        # 에러 응답
        err = j.get("RESULT", {}).get("MESSAGE", "unknown ECOS error")
        raise RuntimeError(f"ECOS error: {err}")
    rows = j["StatisticSearch"].get("row", [])
    out = {}
    for row in rows:
        t = row["TIME"]
        if cycle == "D":
            dt = pd.Timestamp(f"{t[:4]}-{t[4:6]}-{t[6:8]}")
        elif cycle == "M":
            dt = pd.Timestamp(f"{t[:4]}-{t[4:6]}-01") + pd.offsets.MonthEnd(0)
        elif cycle == "Q":
            year, q = t.split("Q")
            month = int(q) * 3
            dt = pd.Timestamp(f"{year}-{month:02d}-01") + pd.offsets.MonthEnd(0)
        elif cycle == "A":
            dt = pd.Timestamp(f"{t}-12-31")
        else:
            continue
        try:
            out[dt] = float(row["DATA_VALUE"])
        except (ValueError, TypeError):
            continue
    s = pd.Series(out, name=f"ECOS:{stat_code}:{item_code}").sort_index()
    _write_cache("ecos", cache_id, s)
    return s


# ============================================================
# 3. KRX Open API (지수 + ETF 일별매매정보)
# ============================================================
KRX_BASE = "http://data-dbg.krx.co.kr/svc/apis"


def krx_index_close(market: str, idx_short: str,
                    start: str = DEFAULT_START, end: str = TODAY) -> pd.Series:
    """KRX 지수 일별 종가. market: 'kospi' or 'kosdaq'.
    idx_short: 'KOSPI 200', 'KOSDAQ 150', 'KOSPI' 등 ISU_ABBRV 검색용
    """
    cache_id = f"{market}__{idx_short}"
    cached = _read_cache("krx_idx", cache_id)
    if cached is not None:
        return cached

    headers = {"AUTH_KEY": KRX_KEY}
    endpoint = f"{KRX_BASE}/idx/{market}_dd_trd"

    out = {}
    cur = pd.Timestamp(start)
    end_dt = pd.Timestamp(end)
    while cur <= end_dt:
        date_str = cur.strftime("%Y%m%d")
        try:
            r = requests.get(endpoint, headers=headers, params={"basDd": date_str}, timeout=15)
            if r.status_code == 200:
                blocks = [k for k in r.json().keys() if k.startswith("OutBlock")]
                if blocks:
                    for row in r.json()[blocks[0]]:
                        if row.get("IDX_NM") == idx_short or row.get("INDEX_NM") == idx_short:
                            try:
                                out[cur] = float(row.get("CLSPRC_IDX", row.get("TDD_CLSPRC", 0)))
                            except (ValueError, TypeError):
                                pass
                            break
        except Exception:
            pass
        cur += pd.Timedelta(days=1)
        time.sleep(0.05)  # KRX rate-limit 보호

    s = pd.Series(out, name=f"KRX_IDX:{market}:{idx_short}").sort_index()
    _write_cache("krx_idx", cache_id, s)
    return s


def krx_etf_close(short_code: str, start: str = DEFAULT_START,
                  end: str = TODAY) -> pd.Series:
    """KRX ETF 일별 종가. (권한 활성화 필요)"""
    cache_id = f"etf__{short_code}"
    cached = _read_cache("krx_etf", cache_id)
    if cached is not None:
        return cached

    headers = {"AUTH_KEY": KRX_KEY}
    endpoint = f"{KRX_BASE}/sto/etf_bydd_trd"

    out = {}
    cur = pd.Timestamp(start)
    end_dt = pd.Timestamp(end)
    while cur <= end_dt:
        date_str = cur.strftime("%Y%m%d")
        try:
            r = requests.get(endpoint, headers=headers, params={"basDd": date_str}, timeout=15)
            if r.status_code == 200:
                blocks = [k for k in r.json().keys() if k.startswith("OutBlock")]
                if blocks:
                    for row in r.json()[blocks[0]]:
                        code = row.get("ISU_CD", "")
                        if len(code) >= 9 and code[3:9] == short_code:
                            try:
                                out[cur] = float(row.get("TDD_CLSPRC", 0))
                            except (ValueError, TypeError):
                                pass
                            break
            elif r.status_code == 404:
                # 권한 미활성
                return pd.Series(name=f"KRX_ETF:{short_code}", dtype=float)
        except Exception:
            pass
        cur += pd.Timedelta(days=1)
        time.sleep(0.05)

    s = pd.Series(out, name=f"KRX_ETF:{short_code}").sort_index()
    _write_cache("krx_etf", cache_id, s)
    return s


# ============================================================
# 4. yfinance (미국 ETF·지수·원자재)
# ============================================================
def yf_close(ticker: str, start: str = DEFAULT_START) -> pd.Series:
    """yfinance Close 시계열."""
    cached = _read_cache("yfinance", ticker)
    if cached is not None:
        return cached

    try:
        import yfinance as yf
    except ImportError:
        print("yfinance 미설치 → pip install yfinance")
        return pd.Series(name=f"YF:{ticker}", dtype=float)

    df = yf.download(ticker, start=start, progress=False, auto_adjust=True)
    if df.empty or "Close" not in df.columns:
        return pd.Series(name=f"YF:{ticker}", dtype=float)
    close_col = df["Close"]
    if hasattr(close_col, "iloc") and close_col.ndim == 2:
        close_col = close_col.iloc[:, 0]
    s = pd.Series(close_col.values, index=close_col.index, name=f"YF:{ticker}")
    _write_cache("yfinance", ticker, s)
    return s


# ============================================================
# 5. 카테고리별 시그널 수집 (매핑 매트릭스 구현)
# ============================================================
def collect_overseas_bonds() -> pd.DataFrame:
    """⑧ 해외채권_종합 — FRED 단일 소스."""
    sigs = {
        "DGS2":   fred_series("DGS2"),
        "DGS10":  fred_series("DGS10"),
        "DGS30":  fred_series("DGS30"),
        "DGS3MO": fred_series("DGS3MO"),
        "T10Y2Y": fred_series("T10Y2Y"),
        "T10Y3M": fred_series("T10Y3M"),
        "DFF":    fred_series("DFF"),
        "T10YIE": fred_series("T10YIE"),
        "DFII10": fred_series("DFII10"),
    }
    df = pd.DataFrame(sigs).sort_index().ffill()
    df["curve_30y_10y"] = df["DGS30"] - df["DGS10"]
    df["curve_10y_2y"]  = df["DGS10"] - df["DGS2"]
    return df


def collect_overseas_credit() -> pd.DataFrame:
    """⑨ 해외채권_회사채 — FRED."""
    sigs = {
        "IG_OAS":  fred_series("BAMLC0A0CM"),
        "HY_OAS":  fred_series("BAMLH0A0HYM2"),
        "IG_yield": fred_series("BAMLC0A0CMEY"),
        "HY_yield": fred_series("BAMLH0A0HYM2EY"),
        "BAA10Y":  fred_series("BAA10Y"),
        "UNRATE":  fred_series("UNRATE"),
    }
    df = pd.DataFrame(sigs).sort_index().ffill()
    df["HY_minus_IG"] = df["HY_OAS"] - df["IG_OAS"]
    return df


def collect_overseas_equity_index() -> pd.DataFrame:
    """③ 해외주식_지수 — yfinance + FRED. 비미국 4개 지수 추가 (편향 해소)."""
    sigs = {
        # 미국
        "SPX":      yf_close("^GSPC"),
        "NDX":      yf_close("^NDX"),
        # 비미국 (편향 해소)
        "Nikkei":   yf_close("^N225"),       # 일본
        "HSI":      yf_close("^HSI"),        # 중국 (홍콩 종합) — HSTECH는 yf 미지원
        "Nifty":    yf_close("^NSEI"),       # 인도
        "STOXX50":  yf_close("^STOXX50E"),   # 유럽
        "DAX":      yf_close("^GDAXI"),      # 독일
        # risk
        "VIX":      fred_series("VIXCLS"),
        "VXN":      fred_series("VXNCLS"),
        "UNRATE":   fred_series("UNRATE"),
    }
    return pd.DataFrame(sigs).sort_index().ffill()


def collect_overseas_equity_sector() -> pd.DataFrame:
    """④ 해외주식_섹터 — yfinance (미국 섹터 ETF)."""
    sigs = {
        "XLK":  yf_close("XLK"),
        "SOXX": yf_close("SOXX"),
        "XLV":  yf_close("XLV"),
        "XLE":  yf_close("XLE"),
        "XLF":  yf_close("XLF"),
        "SPY":  yf_close("SPY"),  # baseline for relative strength
    }
    return pd.DataFrame(sigs).sort_index().ffill()


def collect_fx_commodity() -> pd.DataFrame:
    """⑤ FX 및 원자재 — FRED + yfinance."""
    sigs = {
        "WTI":   fred_series("DCOILWTICO"),
        "DXY":   fred_series("DTWEXBGS"),
        "USDKRW": fred_series("DEXKOUS"),
        "USDJPY": fred_series("DEXJPUS"),
        "T10YIE": fred_series("T10YIE"),
        "DFII10": fred_series("DFII10"),
    }
    # FRED 금 시리즈는 단종 → yfinance로 대체
    try:
        sigs["GOLD"] = yf_close("GC=F")
        sigs["SILVER"] = yf_close("SI=F")
    except Exception as e:
        print(f"  ⚠ yfinance gold/silver skip: {e}")
    return pd.DataFrame(sigs).sort_index().ffill()


def collect_korea_bonds() -> pd.DataFrame:
    """⑥ 국내채권_종합 — ECOS."""
    # ECOS stat: 817Y002 = 시장금리(일별)
    sigs = {
        "KTB_3Y":  ecos_series("817Y002", "010200000", "D"),
        "KTB_10Y": ecos_series("817Y002", "010210000", "D"),
        "KTB_30Y": ecos_series("817Y002", "010220000", "D"),
    }
    df = pd.DataFrame(sigs).sort_index().ffill()
    df["curve_30y_10y_kr"] = df["KTB_30Y"] - df["KTB_10Y"]
    df["curve_10y_3y_kr"]  = df["KTB_10Y"] - df["KTB_3Y"]
    return df


def collect_korea_credit() -> pd.DataFrame:
    """⑦ 국내채권_회사채 — ECOS.

    ECOS 817Y002 (시장금리) 회사채 항목코드 후보들 차례로 시도.
    """
    sigs = {}
    # KTB 3Y (베이스)
    sigs["KTB_3Y"] = ecos_series("817Y002", "010200000", "D")

    # 회사채 항목코드 후보 (ECOS UI에서 종종 변경됨)
    aa_candidates = ["010320000", "010320", "0102000", "010101000"]
    bbb_candidates = ["010330000", "010330", "0103000"]

    for code in aa_candidates:
        try:
            sigs["CORP_AA"] = ecos_series("817Y002", code, "D")
            break
        except Exception:
            continue
    for code in bbb_candidates:
        try:
            sigs["CORP_BBB"] = ecos_series("817Y002", code, "D")
            break
        except Exception:
            continue

    df = pd.DataFrame(sigs).sort_index().ffill()
    if "CORP_AA" in df.columns:
        df["credit_spread_AA"] = df["CORP_AA"] - df["KTB_3Y"]
    if "CORP_BBB" in df.columns:
        df["credit_spread_BBB"] = df["CORP_BBB"] - df["KTB_3Y"]
    return df


def collect_short_rates() -> pd.DataFrame:
    """⑩ 금리연계형/초단기채권 — FRED + ECOS."""
    sigs = {
        "SOFR":  fred_series("SOFR"),
        "DFF":   fred_series("DFF"),
    }
    df = pd.DataFrame(sigs).sort_index().ffill()
    # ECOS CD91일 (817Y002 / 010101000 검증 필요 — 실패 시 skip)
    try:
        df["CD91"] = ecos_series("817Y002", "010101000", "D")
    except Exception as e:
        print(f"  ⚠ ECOS CD91 skip: {e}")
    return df.sort_index().ffill()


def collect_korea_equity_index() -> pd.DataFrame:
    """① 국내주식_지수 — KRX 지수 (kospi_dd_trd / kosdaq_dd_trd)."""
    # KRX 지수 일별 — 빈도가 높아 캐시 적극 활용 (full backfill은 시간 걸림)
    sigs = {}
    try:
        sigs["KOSPI_200"]  = krx_index_close("kospi", "코스피 200", "2025-01-01")
        sigs["KOSDAQ_150"] = krx_index_close("kosdaq", "코스닥 150", "2025-01-01")
    except Exception as e:
        print(f"  ⚠ KRX index skip: {e}")
    # 한국 거시 보강
    try:
        sigs["KR_CPI_YoY"] = ecos_series("901Y009", "0", "M")  # 항목코드 0=총지수 (검증 필요)
    except Exception:
        pass
    return pd.DataFrame(sigs).sort_index().ffill()


def _kis_close_cached(code: str, start: str = "2025-01-01") -> pd.Series:
    """KIS OHLCV Close → parquet 캐시. KIS 호출 비용이 크니 영업일 단위 hit."""
    cached = _read_cache("kis_close", code)
    if cached is not None:
        return cached
    try:
        import sys
        sys.path.insert(0, str(Path(__file__).parent))
        from gaps_kis import get_ohlcv, KIS_REAL_BASE_URL, KIS_PROD_URL
        BASE = KIS_REAL_BASE_URL or KIS_PROD_URL
        s_str = start.replace("-", "")
        e_str = TODAY.replace("-", "")
        df = get_ohlcv(code, s_str, e_str, base_url=BASE)
        if df.empty:
            return pd.Series(name=f"KIS:{code}", dtype=float)
        s = df["Close"].rename(f"KIS:{code}")
        _write_cache("kis_close", code, s)
        return s
    except Exception as e:
        print(f"  ⚠ KIS {code} skip: {e}")
        return pd.Series(name=f"KIS:{code}", dtype=float)


def collect_korea_equity_sector() -> pd.DataFrame:
    """② 국내주식_섹터 — KRX ETF 일별매매 (권한 활성 시) 또는 KIS 직접."""
    sigs = {}
    # KRX 권한 활성 시 우선 시도
    for code in ["091160", "305720", "395160", "458730", "466920", "449450"]:
        s = krx_etf_close(code, "2025-01-01")
        if not s.empty:
            sigs[code] = s
    # KRX 권한 미활성 → KIS fallback (캐시 포함)
    if not sigs:
        for code in ["091160", "305720", "395160"]:
            s = _kis_close_cached(code, "2025-01-01")
            if not s.empty:
                sigs[code] = s
    return pd.DataFrame(sigs).sort_index().ffill()


# ============================================================
# 6. 통합 수집기
# ============================================================
CATEGORY_FUNCS = {
    "국내주식_지수":           collect_korea_equity_index,
    "국내주식_섹터":           collect_korea_equity_sector,
    "해외주식_지수":           collect_overseas_equity_index,
    "해외주식_섹터":           collect_overseas_equity_sector,
    "FX 및 원자재":            collect_fx_commodity,
    "국내채권_종합":           collect_korea_bonds,
    "국내채권_회사채":         collect_korea_credit,
    "해외채권_종합":           collect_overseas_bonds,
    "해외채권_회사채":         collect_overseas_credit,
    "금리연계형/초단기채권":   collect_short_rates,
}


def _read_bundle_cache(max_age_hours: int = 24) -> Optional[dict]:
    """통합 dict 캐시 읽기 — 다음 주차 시작의 빠른 entry point."""
    if not BUNDLE_CACHE.exists():
        return None
    age = datetime.now() - datetime.fromtimestamp(BUNDLE_CACHE.stat().st_mtime)
    if age > timedelta(hours=max_age_hours):
        return None
    try:
        with open(BUNDLE_CACHE, "rb") as f:
            payload = pickle.load(f)
        # 최근 영업일까지 데이터 있는지 sanity check
        lbd = _latest_business_day()
        ok = 0
        for df in payload.get("signals", {}).values():
            if not df.empty and pd.Timestamp(df.index[-1]) >= lbd - pd.Timedelta(days=3):
                ok += 1
        if ok >= 7:  # 10개 중 7개 이상 최신이면 사용
            return payload["signals"]
    except Exception:
        pass
    return None


def _write_bundle_cache(signals: dict) -> None:
    try:
        with open(BUNDLE_CACHE, "wb") as f:
            pickle.dump({"signals": signals, "saved_at": datetime.now()}, f)
    except Exception:
        pass


def collect_all(use_bundle_cache: bool = True) -> dict:
    """10개 카테고리 시그널 일괄 수집. 카테고리명 → DataFrame.

    use_bundle_cache: True면 통합 pickle 캐시 우선 사용 (영업일 단위 hit).
    """
    if use_bundle_cache:
        cached = _read_bundle_cache()
        if cached is not None:
            print("[bundle cache] HIT — 즉시 반환 (재수집 skip)")
            for cat, df in cached.items():
                last = df.index[-1].strftime('%Y-%m-%d') if not df.empty else "-"
                print(f"  ✓ {cat:<24} {str(df.shape):<14} 최근={last}")
            return cached

    out = {}
    for cat, fn in CATEGORY_FUNCS.items():
        print(f"\n[{cat}] 수집 중...")
        t0 = time.time()
        try:
            df = fn()
            elapsed = time.time() - t0
            print(f"  ✅ {df.shape} 받음  ({elapsed:.1f}s, 최근 {df.index[-1].strftime('%Y-%m-%d') if len(df) else 'N/A'})")
            out[cat] = df
        except Exception as e:
            print(f"  ❌ 실패: {e}")
            out[cat] = pd.DataFrame()

    _write_bundle_cache(out)
    return out


if __name__ == "__main__":
    print("=" * 70)
    print("GAPS Macro Signals — 10개 카테고리 일괄 수집")
    print("=" * 70)
    signals = collect_all()
    print()
    print("=" * 70)
    print("최종 요약")
    print("=" * 70)
    for cat, df in signals.items():
        n = df.shape if not df.empty else "(empty)"
        last = df.index[-1].strftime("%Y-%m-%d") if not df.empty else "-"
        cols = list(df.columns)[:5]
        print(f"  {cat:<24} {str(n):<15} 최근={last}  cols={cols}")
