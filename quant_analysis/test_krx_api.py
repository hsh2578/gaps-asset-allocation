# -*- coding: utf-8 -*-
"""
KRX Open API (data-dbg.krx.co.kr) ETF 일별매매정보 테스트.
- .env의 KRX_API_KEY 사용
- 단일 영업일 호출 → 응답 구조 확인
- 23종 중 몇 개가 포함되는지 카운트
"""
import os
import time
import requests
from pathlib import Path
from dotenv import load_dotenv

load_dotenv(Path(r"C:\Users\hsh\Desktop\DB GAPS 대회\.env"))

KRX_KEY = os.getenv("KRX_API_KEY", "")
print(f"KRX_API_KEY: {KRX_KEY[:10]}...{KRX_KEY[-4:]}  (len={len(KRX_KEY)})")
print()

BASE = "http://data-dbg.krx.co.kr/svc/apis"
ENDPOINT = f"{BASE}/sto/etf_bydd_trd"

# 최근 영업일 (2026-05-21 목요일)
test_date = "20260521"

headers = {"AUTH_KEY": KRX_KEY}
params = {"basDd": test_date}

print(f"GET {ENDPOINT}?basDd={test_date}")
print("-" * 70)

t0 = time.time()
try:
    r = requests.get(ENDPOINT, headers=headers, params=params, timeout=30)
    elapsed = time.time() - t0
    print(f"Status: {r.status_code}   ({elapsed:.2f}s)")
    print(f"Content-Type: {r.headers.get('Content-Type', '?')}")
    print()

    if r.status_code == 200:
        data = r.json()
        # KRX API 응답 구조: {"OutBlock_1": [{...}, {...}, ...]}
        block_keys = [k for k in data.keys() if k.startswith("OutBlock")]
        if block_keys:
            rows = data[block_keys[0]]
            print(f"행 개수: {len(rows)}")
            if rows:
                print(f"필드 목록: {list(rows[0].keys())}")
                print()
                print("첫 행 (KODEX 200 추정):")
                kodex200 = [r for r in rows if r.get("ISU_SRT_CD") == "069500"]
                if kodex200:
                    for k, v in kodex200[0].items():
                        print(f"  {k}: {v}")
                else:
                    for k, v in rows[0].items():
                        print(f"  {k}: {v}")

                # 23종 커버리지
                target = ["069500","229200","091160","161510","102780","360750","379800",
                          "133690","381170","458730","487230","411060","144600","157450",
                          "114260","273130","385540","453850","458250","458260","468380",
                          "459580","488770"]
                found = set()
                for row in rows:
                    code = row.get("ISU_SRT_CD")
                    if code in target:
                        found.add(code)
                print()
                print(f"23종 universe 커버: {len(found)}/23")
                missing = [c for c in target if c not in found]
                if missing:
                    print(f"누락: {missing}")
        else:
            print("응답 구조:")
            print(list(data.keys())[:10])
            print(str(data)[:500])
    else:
        print(f"본문: {r.text[:500]}")
except Exception as e:
    print(f"오류: {e}")
