# -*- coding: utf-8 -*-
"""
L5 — 엑셀 v260509 universe에서 카테고리별 ETF 자동 선택.

규칙:
  1. 카테고리 비중을 ETF로 분배
  2. 카테고리 안에서 AUM 상위 → 1차 후보
  3. 카테고리 비중이 5% 미만이면 1종, 5% 이상이면 2종 (AUM 비례 분배)
  4. 개별 ETF ≤ 20% 제약 (위험자산 카테고리 한도가 그보다 작으면 자동 만족)
  5. 동일 운용사·동일 기초지수 중복 회피
"""
from __future__ import annotations
from pathlib import Path
import numpy as np
import pandas as pd

XLSX_PATH = Path(r"C:\Users\hsh\Desktop\DB GAPS 대회\제12회 GAPS ETF 리스트 (v260509).xlsx")

INDIVIDUAL_ETF_CAP = 0.20


# ============================================================
# 1. 엑셀 로드
# ============================================================
def load_universe() -> pd.DataFrame:
    import openpyxl
    wb = openpyxl.load_workbook(XLSX_PATH, data_only=True)
    ws = wb["ETF"]
    rows = list(ws.iter_rows(min_row=6, values_only=True))
    data = []
    for r in rows:
        if r[1] is None or not str(r[1]).startswith("A"):
            continue
        code = str(r[1])[1:]  # A069500 → 069500
        data.append({
            "code":     code,
            "name":     r[2],
            "aum_억":   r[3] or 0,
            "기초지수": r[4] or "",
            "구분1":    r[5] or "",
            "category": r[6] or "",
        })
    df = pd.DataFrame(data)
    # 운용사 추출 (KODEX/TIGER/ACE/RISE/KBSTAR/PLUS/SOL/HANARO/KIWOOM 등)
    def manager(name: str) -> str:
        for m in ["KODEX", "TIGER", "ACE", "KBSTAR", "RISE", "PLUS",
                  "SOL", "HANARO", "KIWOOM", "TIMEFOLIO", "TIME", "KOSEF"]:
            if str(name).startswith(m):
                return m
        return "기타"
    df["운용사"] = df["name"].apply(manager)
    return df


# ============================================================
# 2. 카테고리별 ETF 선택
# ============================================================
# ============================================================
# 듀레이션·테마 페널티 (Bear Steepening, AI 우선 등 thesis aware)
# ============================================================
LONG_DURATION_KEYWORDS = ["30년", "장기", "스트립"]  # 회피
SHORT_DURATION_KEYWORDS = ["단기", "3년", "MMF", "머니마켓", "CD금리", "KOFR"]  # 선호
AI_KEYWORDS = ["AI", "반도체", "테크", "Semi", "SOXX"]  # 선호 (위험 섹터)


def thesis_score(row: dict, regime: str) -> float:
    """ETF의 thesis 부합도 점수 (0 ~ 1.5). 1.0이 중립."""
    name = str(row.get("name", ""))
    cat = row.get("category", "")
    s = 1.0

    if regime == "bear_steepening":
        # 채권 카테고리에서만 듀레이션 페널티 / 보너스
        if "채권" in cat or "금리연계" in cat:
            for kw in LONG_DURATION_KEYWORDS:
                if kw in name:
                    s *= 0.40   # 장기채 -60% 페널티
                    break
            for kw in SHORT_DURATION_KEYWORDS:
                if kw in name:
                    s *= 1.30   # 단기·MMF +30% 보너스
                    break
    # AI 슈퍼사이클 보너스
    if "섹터" in cat:
        for kw in AI_KEYWORDS:
            if kw in name:
                s *= 1.20
                break
    return s


def _detect_country(name: str) -> str:
    n = str(name)
    for kws, c in [
        (["미국","S&P","나스닥","Nasdaq","필라델피아","Russell","다우"], "미국"),
        (["차이나","중국","항셍","CSI","STAR","HSCEI","MSCI China"], "중국"),
        (["일본","Nikkei","니케이","TOPIX"], "일본"),
        (["인도","Nifty","니프티"], "인도"),
        (["유로","DAX","독일","유럽"], "유럽"),
        (["베트남"], "베트남"),
    ]:
        for kw in kws:
            if kw in n:
                return c
    return "기타"


def _detect_theme_simple(name: str) -> str:
    n = str(name)
    if any(k in n for k in ["AI","반도체","Semi","테크TOP","빅테크"]):
        return "AI"
    if any(k in n for k in ["배당","Dividend","고배당"]):
        return "배당"
    if any(k in n for k in ["헬스","Health","바이오"]):
        return "헬스"
    if any(k in n for k in ["금융","Financial","은행"]):
        return "금융"
    if any(k in n for k in ["에너지","Energy"]):
        return "에너지"
    return "기타"


def pick_etfs_for_category(universe: pd.DataFrame, category: str,
                           weight: float, max_etfs: int = 2,
                           regime: str = "bear_steepening") -> list[dict]:
    """카테고리 비중을 ETF로 분배. regime-aware thesis score + 다양화 강제."""
    cat_etfs = universe[universe["category"] == category].copy()
    if cat_etfs.empty or weight <= 1e-4:
        return []

    # thesis score
    cat_etfs["thesis_score"] = cat_etfs.apply(
        lambda r: thesis_score(r.to_dict(), regime), axis=1)
    cat_etfs["score"] = np.log1p(cat_etfs["aum_억"]) * cat_etfs["thesis_score"]

    # 다양화 메타데이터
    if category == "해외주식_지수":
        cat_etfs["country"] = cat_etfs["name"].apply(_detect_country)
    elif category == "해외주식_섹터":
        cat_etfs["theme_simple"] = cat_etfs["name"].apply(_detect_theme_simple)

    cat_etfs = cat_etfs.sort_values("score", ascending=False).reset_index(drop=True)

    n_pick = 1 if weight < 0.05 else min(max_etfs, len(cat_etfs))

    # 중복 회피: 동일 기초지수 1개만
    picks = []
    used_indices = set()
    used_countries = set()
    used_themes = set()

    for _, row in cat_etfs.iterrows():
        idx_name = row["기초지수"]
        if idx_name in used_indices:
            continue
        row_dict = row.to_dict()

        # 다양화 강제 룰
        if category == "해외주식_지수" and n_pick >= 2:
            # 2종 선택 시: 미국 1 + 비미국 1 강제
            country = row_dict.get("country", "기타")
            if len(picks) == 0:
                # 첫 종목은 score 최고 (보통 미국)
                pass
            elif len(picks) == 1:
                # 두 번째는 첫 종목과 *다른 국가*
                first_country = picks[0].get("country", "기타")
                if country == first_country:
                    continue  # skip, 다른 국가 찾기
        elif category == "해외주식_섹터" and n_pick >= 2:
            # AI 1 + 비AI 1 강제
            theme = row_dict.get("theme_simple", "기타")
            if len(picks) == 1:
                first_theme = picks[0].get("theme_simple", "기타")
                if theme == first_theme:
                    continue

        picks.append(row_dict)
        used_indices.add(idx_name)
        if category == "해외주식_지수":
            used_countries.add(row_dict.get("country", "기타"))
        elif category == "해외주식_섹터":
            used_themes.add(row_dict.get("theme_simple", "기타"))

        if len(picks) >= n_pick:
            break

    # 다양화 강제 실패 시 (e.g. 카테고리에 1국가만 있을 때) fallback
    if len(picks) == 0:
        # 최소 1종은 선택
        first_row = cat_etfs.iloc[0].to_dict()
        picks.append(first_row)

    # 비중 분배: score 비례
    total_score = sum(p["score"] for p in picks)
    for p in picks:
        share = (p["score"] / total_score) if total_score > 0 else (1.0 / len(picks))
        p["weight"] = weight * share
        if p["weight"] > INDIVIDUAL_ETF_CAP:
            p["weight"] = INDIVIDUAL_ETF_CAP

    used = sum(p["weight"] for p in picks)
    leftover = weight - used
    if leftover > 1e-4 and picks:
        for p in picks:
            if p["weight"] < INDIVIDUAL_ETF_CAP:
                add = min(leftover / len(picks), INDIVIDUAL_ETF_CAP - p["weight"])
                p["weight"] += add

    return picks


def select_final_portfolio(category_weights: pd.Series,
                           regime: str = "bear_steepening") -> pd.DataFrame:
    """전체 카테고리 가중치 → 최종 ETF + 비중표.
    regime: 'bear_steepening' | 'neutral' (페널티·보너스 다르게)
    """
    universe = load_universe()
    rows = []
    for cat, w in category_weights.items():
        picks = pick_etfs_for_category(universe, cat, float(w), regime=regime)
        for p in picks:
            rows.append({
                "category":     cat,
                "cat_weight":   w,
                "code":         p["code"],
                "name":         p["name"],
                "운용사":       p["운용사"],
                "기초지수":     p["기초지수"],
                "aum_억":       p["aum_억"],
                "thesis_score": p.get("thesis_score", 1.0),
                "weight":       p["weight"],
            })
    return pd.DataFrame(rows)


# ============================================================
# 메인
# ============================================================
if __name__ == "__main__":
    from macro_signals import collect_all
    from scoring_layer import score_all
    from ensemble_weights import build_category_price_panel, ensemble_weights
    from qp_constraints import project_to_gaps_constraints

    print("=" * 75)
    print("L5 — ETF 자동 선택 (v260509 universe)")
    print("=" * 75)

    signals = collect_all()
    score_df, _ = score_all(signals)
    panel = build_category_price_panel(signals)
    baseline, _ = ensemble_weights(panel, score_df, tilt_strength=0.30)
    projected = project_to_gaps_constraints(baseline)

    print("\n[QP-projected 카테고리 비중]")
    for cat, w in projected.items():
        print(f"  {cat:<24} {w*100:>6.2f}%")

    portfolio = select_final_portfolio(projected)

    print()
    print("=" * 75)
    print("최종 ETF 비중표")
    print("=" * 75)
    for cat in projected.index:
        sub = portfolio[portfolio["category"] == cat]
        if sub.empty:
            continue
        print(f"\n[{cat}]  카테고리 비중 {projected[cat]*100:.2f}%")
        for _, row in sub.iterrows():
            print(f"  {row['code']}  {row['name']:<30} {row['운용사']:<8} "
                  f"AUM={row['aum_억']:>10.0f}억  → 비중 {row['weight']*100:>6.2f}%")

    total_w = portfolio["weight"].sum()
    print(f"\n총 비중: {total_w*100:.2f}%  (=100%이어야 함)")
    print(f"총 ETF 수: {len(portfolio)}종")

    out_csv = Path(__file__).parent / "final_etf_weights_W21.csv"
    portfolio.to_csv(out_csv, index=False, encoding="utf-8-sig")
    print(f"\n[저장] {out_csv}")
