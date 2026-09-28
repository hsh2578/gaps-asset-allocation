# -*- coding: utf-8 -*-
"""
v260509 엑셀 → agent_outputs/universe_v260509.json 변환.

모든 에이전트가 *첫 단계*에 이 파일을 Read해서:
  1. 자기 담당 카테고리만 필터링
  2. 그 안의 ETF 목록·AUM·기초지수·운용사·국가·테마 모두 보고
  3. 추천 ETF 결정 (universe 안에서만)
"""
from __future__ import annotations
import json
import re
from datetime import datetime
from pathlib import Path

import openpyxl

XLSX_PATH = Path(r"C:\Users\hsh\Desktop\DB GAPS 대회\제12회 GAPS ETF 리스트 (v260509).xlsx")
OUT_PATH  = Path(r"C:\Users\hsh\Desktop\DB GAPS 대회\agent_outputs\universe_v260509.json")


# ============================================================
# 운용사 추출
# ============================================================
def detect_manager(name: str) -> str:
    for m in ["KODEX", "TIGER", "ACE", "KBSTAR", "RISE", "PLUS",
              "SOL", "HANARO", "KIWOOM", "TIMEFOLIO", "TIME", "KOSEF"]:
        if str(name).startswith(m):
            return m
    return "기타"


# ============================================================
# 국가/지역 분류 (해외주식·해외채권용)
# ============================================================
COUNTRY_KEYWORDS = [
    # 미국
    (["미국", "S&P", "나스닥", "Nasdaq", "필라델피아", "Russell", "다우", "미국빅테크", "iShares 미국", "US "], "미국"),
    # 중국
    (["차이나", "중국", "항셍", "홍콩", "CSI", "STAR", "MSCI China", "HSCEI"], "중국"),
    # 일본
    (["일본", "Nikkei", "니케이", "TOPIX"], "일본"),
    # 인도
    (["인도", "Nifty", "니프티"], "인도"),
    # 유럽
    (["유럽", "유로스탁스", "DAX", "독일", "EURO STOXX"], "유럽"),
    # 신흥국·기타
    (["베트남"], "베트남"),
    (["인도네시아"], "인도네시아"),
    (["필리핀"], "필리핀"),
    (["멕시코"], "멕시코"),
    (["라틴"], "중남미"),
    (["선진국", "MSCI World", "EAFE"], "선진국"),
    (["MSCI ACWI", "글로벌"], "글로벌"),
    (["신흥국", "MSCI EM"], "신흥국"),
]


def detect_country(name: str, base_idx: str = "") -> str:
    text = f"{name} {base_idx}"
    for kws, country in COUNTRY_KEYWORDS:
        for kw in kws:
            if kw in text:
                return country
    return "기타"


# ============================================================
# 테마 분류 (섹터용)
# ============================================================
def detect_theme(name: str, base_idx: str = "") -> str:
    text = f"{name} {base_idx}"
    rules = [
        (["AI", "반도체", "Semi", "필라델피아", "테크TOP", "빅테크"], "AI/반도체/테크"),
        (["2차전지", "배터리"], "2차전지"),
        (["전기차", "EV", "Tesla", "테슬라"], "전기차"),
        (["배당", "Dividend", "고배당"], "배당"),
        (["바이오", "Health", "헬스"], "헬스케어"),
        (["방산"], "방산"),
        (["조선"], "조선"),
        (["자동차"], "자동차"),
        (["삼성그룹"], "삼성그룹"),
        (["금융", "Financial", "은행"], "금융"),
        (["리츠", "REIT", "부동산"], "REIT/부동산"),
        (["에너지", "Energy", "원유"], "에너지"),
        (["산업재", "Industrial"], "산업재"),
        (["게임", "엔터"], "게임/엔터"),
        (["MSCI Korea TR", "200TR", "Top5", "Top10"], "대형주"),
    ]
    for kws, theme in rules:
        for kw in kws:
            if kw in text:
                return theme
    return "기타"


# ============================================================
# 듀레이션 추출 (채권용)
# ============================================================
def detect_duration(name: str, base_idx: str = "") -> str:
    text = f"{name} {base_idx}"
    if re.search(r"30년|장기|스트립", text):
        return "장기 (≥20Y)"
    if re.search(r"10년|국고채\s*10|미국채\s*10", text):
        return "중기 (10Y)"
    if re.search(r"3년|국고채\s*3|중단기|중기", text):
        return "단중기 (3-7Y)"
    if re.search(r"단기|초단기|CD금리|KOFR|머니마켓|MMF|통안채|특수은행채", text):
        return "단기 (≤3Y)"
    return "혼합/미분류"


# ============================================================
# 메인 빌더
# ============================================================
def build():
    wb = openpyxl.load_workbook(XLSX_PATH, data_only=True)
    ws = wb["ETF"]
    rows = list(ws.iter_rows(min_row=6, values_only=True))

    by_category = {}
    total_count = 0
    for r in rows:
        if r[1] is None or not str(r[1]).startswith("A"):
            continue
        code = str(r[1])[1:]
        name = r[2] or ""
        aum  = r[3] or 0
        base_idx = r[4] or ""
        category = r[6] or ""

        entry = {
            "code":       code,
            "name":       name,
            "aum_억":     round(float(aum), 2),
            "기초지수":   base_idx,
            "운용사":     detect_manager(name),
        }

        # 카테고리별 추가 메타데이터
        if "해외주식" in category:
            entry["country"] = detect_country(name, base_idx)
            if "섹터" in category:
                entry["theme"] = detect_theme(name, base_idx)
        elif "국내주식_섹터" in category:
            entry["theme"] = detect_theme(name, base_idx)
        elif "채권" in category or "금리연계" in category:
            entry["duration"] = detect_duration(name, base_idx)
        elif "FX" in category:
            # 금/은/유/환율 등 자산 그룹
            if "골드" in name or "금" in name:
                entry["asset_type"] = "금"
            elif "은선물" in name:
                entry["asset_type"] = "은"
            elif "원유" in name or "WTI" in name:
                entry["asset_type"] = "원유"
            elif "달러" in name:
                entry["asset_type"] = "달러"
            elif "엔" in name:
                entry["asset_type"] = "엔"
            elif "농산물" in name:
                entry["asset_type"] = "농산물"
            else:
                entry["asset_type"] = "기타"

        by_category.setdefault(category, []).append(entry)
        total_count += 1

    # AUM 내림차순 정렬
    for cat in by_category:
        by_category[cat].sort(key=lambda x: -x["aum_억"])

    # JSON 구조
    out = {
        "version": "v260509",
        "source_xlsx": str(XLSX_PATH.name),
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "total_etfs": total_count,
        "categories": {
            cat: {
                "count": len(items),
                "total_aum_억": round(sum(x["aum_억"] for x in items), 2),
                "etfs": items,
            }
            for cat, items in by_category.items()
        },
        "_usage_note": (
            "모든 에이전트는 자기 담당 카테고리만 필터링해서 봐야 합니다. "
            "추천 ETF는 반드시 이 universe 안의 'code' 필드 (6자리)만 사용. "
            "universe에 없는 종목 추천 절대 금지."
        ),
    }

    OUT_PATH.parent.mkdir(exist_ok=True)
    with open(OUT_PATH, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)

    print(f"✅ {OUT_PATH}")
    print(f"   총 {total_count}종 / {len(by_category)} 카테고리")
    print()
    for cat, items in by_category.items():
        print(f"   {cat:<24} {len(items):>3}종  AUM합={sum(x['aum_억'] for x in items)/10000:.1f}조원")


if __name__ == "__main__":
    build()
