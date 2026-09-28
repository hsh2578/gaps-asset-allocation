# -*- coding: utf-8 -*-
"""
GAPS용 KIS 한국투자증권 API 클라이언트
- 다른 프로젝트 (vibecoding/주식 ai 에이전트 종목 추천/kis_client.py) 참조
- .env에서 API 키 로드 (KIS_APP_KEY, KIS_APP_SECRET, KIS_BASE_URL)
- 토큰 23시간 캐시
- Rate limiter (초당 18건)
- 수정주가 ETF OHLCV 조회 (FID_ORG_ADJ_PRC=1)
"""
import os
import sys
import time
import threading
import pickle
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd
import requests
from dotenv import load_dotenv

# .env 로드
ENV_PATH = Path(r"C:\Users\hsh\Desktop\DB GAPS 대회\.env")
load_dotenv(ENV_PATH)

KIS_APP_KEY = os.getenv("KIS_APP_KEY", "")
KIS_APP_SECRET = os.getenv("KIS_APP_SECRET", "")
# .env의 BASE_URL은 모의투자(VTS). 그러나 시세 조회는 실투자 URL이 더 안정적
# 사용자 키가 모의용이면 실투자 시세 호출은 실패할 수 있음 — 우선 .env URL 사용
KIS_BASE_URL = os.getenv("KIS_BASE_URL", "https://openapivts.koreainvestment.com:29443")

# 실투자 시세 URL (대안)
KIS_PROD_URL = "https://openapi.koreainvestment.com:9443"

# 실투자 전용 키 (시세 조회용) — .env에 KIS_REAL_* 가 있으면 사용
KIS_REAL_APP_KEY = os.getenv("KIS_REAL_APP_KEY", "")
KIS_REAL_APP_SECRET = os.getenv("KIS_REAL_APP_SECRET", "")
KIS_REAL_BASE_URL = os.getenv("KIS_REAL_BASE_URL", KIS_PROD_URL)

CACHE_DIR = Path(__file__).parent / "kis_cache"
CACHE_DIR.mkdir(exist_ok=True)
TOKEN_CACHE = CACHE_DIR / "token.pkl"

session = requests.Session()


# ============================================================
# Rate Limiter
# ============================================================
class RateLimiter:
    def __init__(self, max_per_sec=15):
        self.min_interval = 1.0 / max_per_sec
        self.lock = threading.Lock()
        self.last = 0.0

    def wait(self):
        with self.lock:
            now = time.monotonic()
            gap = self.last + self.min_interval - now
            if gap > 0:
                time.sleep(gap)
            self.last = time.monotonic()


limiter = RateLimiter(max_per_sec=15)


# ============================================================
# 토큰 발급 + 캐시 (디스크에 저장 - 23시간 재사용)
# ============================================================
_token_lock = threading.Lock()


def _load_cached_token():
    if not TOKEN_CACHE.exists():
        return None, None
    try:
        with open(TOKEN_CACHE, "rb") as f:
            data = pickle.load(f)
        if datetime.now() < data["expires_at"] - timedelta(minutes=10):
            # 하위 호환: 옛 캐시는 base_url만 저장, 새 캐시는 cache_tag 저장
            tag = data.get("cache_tag") or data.get("base_url")
            return data["token"], tag
    except Exception:
        pass
    return None, None


def _save_token(token, cache_tag):
    with open(TOKEN_CACHE, "wb") as f:
        pickle.dump({
            "token": token,
            "cache_tag": cache_tag,
            "expires_at": datetime.now() + timedelta(hours=23),
        }, f)


def _pick_credentials(base_url):
    """base_url에 따라 실투자/모의투자 키 자동 선택"""
    if base_url and "openapi.koreainvestment.com" in base_url and "9443" in base_url:
        # 실투자 URL → REAL 키 사용 (있으면)
        if KIS_REAL_APP_KEY and KIS_REAL_APP_SECRET:
            return KIS_REAL_APP_KEY, KIS_REAL_APP_SECRET
    return KIS_APP_KEY, KIS_APP_SECRET


def get_access_token(base_url=None):
    """KIS API 토큰 발급. 23시간 캐시. base_url별로 분리 캐시."""
    base_url = base_url or KIS_BASE_URL
    appkey, appsecret = _pick_credentials(base_url)
    cache_tag = f"{base_url}|{appkey[:8]}"

    with _token_lock:
        cached_token, cached_tag = _load_cached_token()
        if cached_token and cached_tag == cache_tag:
            return cached_token

        resp = session.post(
            f"{base_url}/oauth2/tokenP",
            headers={"Content-Type": "application/json"},
            json={
                "grant_type": "client_credentials",
                "appkey": appkey,
                "appsecret": appsecret,
            },
            timeout=10,
        )
        resp.raise_for_status()
        data = resp.json()
        token = data["access_token"]
        _save_token(token, cache_tag)
        return token


def _make_headers(tr_id, base_url=None):
    base_url = base_url or KIS_BASE_URL
    appkey, appsecret = _pick_credentials(base_url)
    return {
        "Content-Type": "application/json; charset=utf-8",
        "authorization": f"Bearer {get_access_token(base_url)}",
        "appkey": appkey,
        "appsecret": appsecret,
        "tr_id": tr_id,
        "custtype": "P",
    }


def api_get(api_url, tr_id, params, base_url=None):
    """KIS API GET 요청"""
    limiter.wait()
    base_url = base_url or KIS_BASE_URL
    full_url = f"{base_url}{api_url}" if api_url.startswith("/") else api_url
    resp = session.get(full_url, headers=_make_headers(tr_id, base_url),
                       params=params, timeout=15)
    resp.raise_for_status()
    return resp.json()


# ============================================================
# ETF/주식 일봉 OHLCV (수정주가)
# ============================================================
def get_ohlcv(code, start_date, end_date, base_url=None):
    """
    종목 코드의 수정 주가 일봉 데이터를 가져옵니다.

    Args:
        code: 6자리 코드 (예: '069500')
        start_date: 시작일 'YYYYMMDD' 또는 'YYYY-MM-DD'
        end_date: 종료일 'YYYYMMDD' 또는 'YYYY-MM-DD'
        base_url: KIS_BASE_URL 또는 KIS_PROD_URL

    Returns:
        DataFrame [Open, High, Low, Close, Volume, Change], index=date
    """
    base_url = base_url or KIS_BASE_URL
    api_url = "/uapi/domestic-stock/v1/quotations/inquire-daily-itemchartprice"
    tr_id = "FHKST03010100"
    code6 = str(code).zfill(6)
    start_clean = str(start_date).replace("-", "")
    end_clean = str(end_date).replace("-", "")

    all_rows = []
    seen_dates = set()
    cursor_end = end_clean

    for _ in range(20):
        if start_clean > cursor_end:
            break

        params = {
            "FID_COND_MRKT_DIV_CODE": "J",
            "FID_INPUT_ISCD": code6,
            "FID_INPUT_DATE_1": start_clean,
            "FID_INPUT_DATE_2": cursor_end,
            "FID_PERIOD_DIV_CODE": "D",
            "FID_ORG_ADJ_PRC": "1",  # 수정주가
        }
        try:
            data = api_get(api_url, tr_id, params, base_url=base_url)
        except Exception as e:
            print(f"  ! {code6} API 오류: {e}")
            break

        if data.get("rt_cd") != "0":
            print(f"  ! {code6} rt_cd={data.get('rt_cd')} msg={data.get('msg1','')}")
            break

        items = data.get("output2", [])
        if not items:
            break

        new_count = 0
        oldest_date = None
        for item in items:
            dt_str = item.get("stck_bsop_date", "")
            if not dt_str or dt_str in seen_dates:
                continue
            seen_dates.add(dt_str)
            try:
                close = int(item.get("stck_clpr", 0))
                volume = int(item.get("acml_vol", 0))
                if close <= 0:
                    continue
                all_rows.append({
                    "date": dt_str,
                    "Open": int(item.get("stck_oprc", 0)),
                    "High": int(item.get("stck_hgpr", 0)),
                    "Low": int(item.get("stck_lwpr", 0)),
                    "Close": close,
                    "Volume": volume,
                })
                new_count += 1
                if oldest_date is None or dt_str < oldest_date:
                    oldest_date = dt_str
            except Exception:
                continue

        if new_count == 0:
            break
        if oldest_date and oldest_date <= start_clean:
            break
        if oldest_date:
            prev = datetime.strptime(oldest_date, "%Y%m%d") - timedelta(days=1)
            cursor_end = prev.strftime("%Y%m%d")
        else:
            break

    if not all_rows:
        return pd.DataFrame(columns=["Open", "High", "Low", "Close", "Volume", "Change"])

    df = pd.DataFrame(all_rows)
    df["date"] = pd.to_datetime(df["date"], format="%Y%m%d")
    df = df.drop_duplicates(subset=["date"]).sort_values("date").set_index("date")
    df.index = df.index.normalize()
    df["Change"] = df["Close"].pct_change().fillna(0.0)
    return df


# ============================================================
# 디스크 캐시 + 다중 종목 다운로드
# ============================================================
def download_universe(codes, days=500, base_url=None, force=False):
    """
    여러 종목의 OHLCV 데이터를 다운로드 + 디스크 캐시.

    Args:
        codes: 종목 코드 리스트 ['069500', '229200', ...]
        days: 거래일이 아닌 *달력 일수* (500이면 약 1.5년)
        base_url: 모의투자 또는 실투자 URL
        force: True면 캐시 무시하고 재다운로드

    Returns:
        dict {code: DataFrame}
    """
    end = datetime.today()
    start = end - timedelta(days=days)
    end_str = end.strftime("%Y%m%d")
    start_str = start.strftime("%Y%m%d")

    cache_file = CACHE_DIR / f"ohlcv_{start_str}_{end_str}.pkl"
    if cache_file.exists() and not force:
        print(f"  [cache] {cache_file.name}")
        with open(cache_file, "rb") as f:
            return pickle.load(f)

    print(f"  KIS API 다운로드: {len(codes)}개 종목, {start_str}~{end_str}")
    result = {}
    for i, code in enumerate(codes):
        try:
            df = get_ohlcv(code, start_str, end_str, base_url=base_url)
            if not df.empty:
                result[code] = df
                print(f"  [{i+1}/{len(codes)}] {code} OK ({len(df)} days, {df.index[0].date()} ~ {df.index[-1].date()})")
            else:
                print(f"  [{i+1}/{len(codes)}] {code} EMPTY")
        except Exception as e:
            print(f"  [{i+1}/{len(codes)}] {code} ERROR: {e}")

    with open(cache_file, "wb") as f:
        pickle.dump(result, f)
    return result


# ============================================================
# 테스트 실행
# ============================================================
if __name__ == "__main__":
    sys.stdout.reconfigure(encoding='utf-8')
    print(f"KIS BASE URL: {KIS_BASE_URL}")
    print(f"APP KEY: {KIS_APP_KEY[:10]}***")

    # 토큰 테스트
    try:
        token = get_access_token()
        print(f"토큰 발급 OK: {token[:20]}***")
    except Exception as e:
        print(f"토큰 발급 실패 (모의 URL): {e}")
        print("실투자 URL로 재시도...")
        try:
            token = get_access_token(KIS_PROD_URL)
            print(f"실투자 토큰 OK: {token[:20]}***")
        except Exception as e2:
            print(f"실투자 URL도 실패: {e2}")
            sys.exit(1)

    # KODEX 200 시세 조회 테스트
    print()
    print("=" * 60)
    print("KODEX 200 (069500) 1년 데이터 테스트")
    print("=" * 60)
    df = get_ohlcv("069500", "20250508", "20260508")
    if df.empty:
        print("! 시세 데이터 없음. 실투자 URL 시도...")
        df = get_ohlcv("069500", "20250508", "20260508", base_url=KIS_PROD_URL)

    print(f"행수: {len(df)}")
    if not df.empty:
        print(df.head(3))
        print("...")
        print(df.tail(3))
        ret = (df['Close'].iloc[-1] / df['Close'].iloc[0] - 1) * 100
        print(f"\n1년 수익률: {ret:+.2f}%")
        print(f"시작가: {df['Close'].iloc[0]:,}, 종료가: {df['Close'].iloc[-1]:,}")
