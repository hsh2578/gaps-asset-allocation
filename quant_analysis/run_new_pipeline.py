# -*- coding: utf-8 -*-
"""
L6 — 새 파이프라인 end-to-end + 메모 + PDF.

흐름:
  macro_inputs/W{n}_{year}.py → BL views, qualitative tilt, thesis text
  L1 macro_signals    →
  L2 scoring_layer    →
  L3 ensemble_weights (6 모델 + BL views) →
  L4 qp_constraints  (회전율 ≥80% 첫매매) →
  L5 etf_selector    (regime-aware duration penalty) →
  L6 (이 파일): 100% 정규화 + markdown + PDF
"""
from __future__ import annotations
import importlib
import sys
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

# macro_inputs 동적 import
sys.path.insert(0, str(Path(__file__).parent / "macro_inputs"))

from macro_signals import collect_all
from scoring_layer import score_all
from ensemble_weights import build_category_price_panel, ensemble_weights
from qp_constraints import (
    project_to_gaps_constraints, CATEGORY_LIMITS, RISKY, SAFE, RISKY_LIMIT,
)
from etf_selector import select_final_portfolio

DEFAULT_WEEK = 21
DEFAULT_YEAR = 2026
OUTPUT_DIR = Path(r"C:\Users\hsh\Desktop\DB GAPS 대회\주간메모")
OUTPUT_DIR.mkdir(exist_ok=True)


def load_macro_inputs(week: int, year: int):
    """macro_inputs/W{n}_{year}.py 동적 로드."""
    mod_name = f"W{week}_{year}"
    try:
        mod = importlib.import_module(mod_name)
        return mod
    except ImportError as e:
        print(f"⚠ {mod_name} 로드 실패: {e}")
        return None


def normalize_to_100(portfolio: pd.DataFrame) -> pd.DataFrame:
    df = portfolio.copy()
    total = df["weight"].sum()
    if abs(total - 1.0) < 1e-4:
        return df
    cap = 0.20
    diff = 1.0 - total
    free_mask = df["weight"] < cap - 1e-4
    free_sum = df.loc[free_mask, "weight"].sum()
    if free_sum > 0:
        df.loc[free_mask, "weight"] += diff * (df.loc[free_mask, "weight"] / free_sum)
    return df


def thesis_warnings(portfolio: pd.DataFrame) -> list[str]:
    warnings = []
    long_duration_codes = {"453850", "458250", "484790", "472870", "439870"}
    long_dur_w = portfolio[portfolio["code"].isin(long_duration_codes)]["weight"].sum()
    if long_dur_w > 0.05:
        warnings.append(
            f"⚠ 미국·한국 30년 장기채 비중 {long_dur_w*100:.1f}% — Bear Steepening 진행 중 thesis와 잠재 충돌"
        )
    elif long_dur_w > 0:
        warnings.append(
            f"✓ 미국·한국 30년 장기채 비중 {long_dur_w*100:.1f}% — 통제 범위 (5% 이하)"
        )

    ai_codes = {"091160", "395160", "381170", "381180", "487230", "458730", "381180"}
    ai_w = portfolio[portfolio["code"].isin(ai_codes)]["weight"].sum()
    if ai_w >= 0.10:
        warnings.append(
            f"✓ AI/반도체 cluster 비중 {ai_w*100:.1f}% — thesis 부합 (091160 + 381170 + 487230 등)"
        )

    short_safe_codes = {"459580", "488770", "423160", "455890", "157450"}
    short_safe_w = portfolio[portfolio["code"].isin(short_safe_codes)]["weight"].sum()
    if short_safe_w >= 0.05:
        warnings.append(
            f"✓ 단기/MMF cluster 비중 {short_safe_w*100:.1f}% — 베어스티프닝 안전판 확보"
        )

    return warnings


def build_memo(portfolio, cat_weights, score_df, macro, week, year) -> str:
    today = datetime.now().strftime("%Y-%m-%d")
    risky_sum = sum(cat_weights[c] for c in RISKY if c in cat_weights)
    safe_sum  = sum(cat_weights[c] for c in SAFE if c in cat_weights)

    lines = [
        f"# 주간 리밸런싱 메모 — W{week} ({year})",
        f"",
        f"**생성일**: {today}  ",
        f"**Universe**: 제12회 GAPS ETF 리스트 (v260509) — 188종  ",
        f"**시스템**: 거시 시그널 → 6모델 앙상블(EW·InvVol·MinVar·HRP·MDP·BL) → GAPS QP → 듀레이션 aware ETF 선택  ",
        f"",
    ]
    if macro is not None:
        lines += [
            f"**모드**: {getattr(macro, 'MODE', '예행연습')}  ",
            f"",
            f"::: info 매크로 thesis (W{week})",
            f"**BULL**: {getattr(macro, 'BULL_THESIS', '-')}",
            f"",
            f"**BEAR**: {getattr(macro, 'BEAR_THESIS', '-')}",
            f"",
            f"**DEVIL**: {getattr(macro, 'DEVIL_THESIS', '-')}",
            f"",
            f"**MODERATOR**: {getattr(macro, 'MODERATOR_NOTES', '-')}",
            f":::",
            f"",
        ]

    lines += [
        f"## 1. 카테고리 점수 (L2)",
        f"",
        f"| 카테고리 | normalized Z | tilt |",
        f"|---|---:|---|",
    ]
    for _, row in score_df.iterrows():
        z = row.get("normalized_score", float("nan"))
        z_str = f"{z:+.2f}" if pd.notna(z) else "-"
        lines.append(f"| {row['category']} | {z_str} | {row['tilt']} |")

    lines += [
        f"",
        f"## 2. 카테고리 비중 (L3+L4: 6모델 앙상블 + QP)",
        f"",
        f"| 카테고리 | 비중 | 한도 |",
        f"|---|---:|---:|",
    ]
    for cat, w in cat_weights.items():
        lim = CATEGORY_LIMITS.get(cat, 1.0)
        binding = " 🔒" if abs(w - lim) < 1e-3 else ""
        lines.append(f"| {cat} | {w*100:.2f}% | {lim*100:.0f}%{binding} |")
    lines += [
        f"| **위험자산 합** | **{risky_sum*100:.2f}%** | 70% |",
        f"| **안전자산 합** | **{safe_sum*100:.2f}%** | - |",
        f"",
        f"## 3. 최종 ETF 비중표 (L5)",
        f"",
        f"| 코드 | 종목 | 운용사 | AUM(억) | 카테고리 | thesis | 비중 |",
        f"|---|---|---|---:|---|---:|---:|",
    ]
    for _, row in portfolio.iterrows():
        ts = row.get("thesis_score", 1.0)
        lines.append(
            f"| {row['code']} | {row['name']} | {row['운용사']} | "
            f"{row['aum_억']:,.0f} | {row['category']} | "
            f"{ts:.2f} | {row['weight']*100:.2f}% |"
        )
    lines += [
        f"| **합계** | | | | | | **{portfolio['weight'].sum()*100:.2f}%** |",
        f"",
        f"## 4. Thesis 정합성 체크",
        f"",
    ]
    warnings = thesis_warnings(portfolio)
    if warnings:
        for w in warnings:
            lines.append(f"- {w}")
    else:
        lines.append("- (현 thesis와 큰 충돌 없음)")

    lines += [
        f"",
        f"## 5. 데이터 소스 + 캐시",
        f"",
        f"- FRED · ECOS · yfinance · KRX Open API · KIS 실투자",
        f"- 캐시 3중: 시리즈 parquet + KIS OHLCV + collect_all 통합 pickle",
        f"- 영업일 기반 freshness 체크 (같은 영업일 캐시 100% hit)",
        f"",
        f"_자동 생성된 메모. 사용자 정성 입력은 `macro_inputs/W{week}_{year}.py`에 코드화됨._",
    ]
    return "\n".join(lines)


def main(week: int = DEFAULT_WEEK, year: int = DEFAULT_YEAR,
         prev_weights_path: Path = None, is_first_trade: bool = True):
    week_label = f"W{week}_{datetime.now().strftime('%Y-%m-%d')}"
    print("=" * 75)
    print(f"GAPS 새 파이프라인 — {week_label}")
    print("=" * 75)

    # 매크로 inputs
    macro = load_macro_inputs(week, year)
    bl_views = None
    qualitative_tilt = {}
    if macro is not None:
        if hasattr(macro, "get_bl_views"):
            bl_views = macro.get_bl_views()
        if hasattr(macro, "QUALITATIVE_TILT"):
            qualitative_tilt = macro.QUALITATIVE_TILT
        print(f"✓ macro_inputs/W{week}_{year} 로드: {macro.MODE}")

    # L1 + L2
    signals = collect_all()
    score_df, _ = score_all(signals)

    # 정성 tilt 가산 (score_df의 normalized_score에 직접 더함)
    if qualitative_tilt:
        score_df = score_df.copy()
        score_df["normalized_score"] = score_df.apply(
            lambda r: (r["normalized_score"] or 0) + qualitative_tilt.get(r["category"], 0),
            axis=1
        )
        print(f"✓ 정성 tilt 적용 ({len(qualitative_tilt)}개 카테고리)")

    panel = build_category_price_panel(signals)
    if macro is not None and hasattr(macro, "CATEGORIES"):
        panel = panel[[c for c in macro.CATEGORIES if c in panel.columns]]

    # L3
    baseline, brk = ensemble_weights(panel, score_df, tilt_strength=0.30,
                                       bl_views=bl_views)
    print(f"✓ 6모델 앙상블 완료 (BL views={'적용' if bl_views else '미적용'})")

    # L4 — 회전율 제약
    prev_w = None
    if prev_weights_path and prev_weights_path.exists():
        prev_w = pd.read_csv(prev_weights_path).set_index("category")["weight"]
        print(f"✓ 직전 주차 weight 로드: {prev_weights_path.name}")

    projected = project_to_gaps_constraints(
        baseline, prev_weights=prev_w,
        is_first_trade=is_first_trade
    )
    print(f"✓ QP projection 완료 (첫매매={is_first_trade})")

    # L5 — Bear Steepening duration-aware
    portfolio = select_final_portfolio(projected, regime="bear_steepening")
    portfolio = normalize_to_100(portfolio)
    portfolio = portfolio.sort_values(["category", "weight"], ascending=[True, False]).reset_index(drop=True)
    print(f"✓ ETF 선택 완료: {len(portfolio)}종")

    print()
    print("=" * 75)
    print(f"최종 ETF 비중표 — {week_label}")
    print("=" * 75)
    print(portfolio[["category", "code", "name", "운용사", "aum_억", "thesis_score", "weight"]]
          .to_string(index=False,
                     formatters={
                         "aum_억": lambda x: f"{x:>9,.0f}",
                         "thesis_score": lambda x: f"{x:.2f}",
                         "weight": lambda x: f"{x*100:>6.2f}%",
                     }))
    print(f"\n총합: {portfolio['weight'].sum()*100:.4f}%")

    # 산출물
    csv_path = OUTPUT_DIR / f"final_etf_weights_{week_label}.csv"
    md_path  = OUTPUT_DIR / f"{week_label}.md"
    cat_w_path = OUTPUT_DIR / f"category_weights_{week_label}.csv"

    portfolio.to_csv(csv_path, index=False, encoding="utf-8-sig")
    projected.to_frame("weight").to_csv(cat_w_path, encoding="utf-8-sig")
    memo = build_memo(portfolio, projected, score_df, macro, week, year)
    md_path.write_text(memo, encoding="utf-8")

    print()
    print("=" * 75)
    print("산출물")
    print("=" * 75)
    print(f"  📊 ETF 비중 CSV     : {csv_path}")
    print(f"  📊 카테고리 비중    : {cat_w_path}")
    print(f"  📝 주간 메모 (MD)   : {md_path}")

    # PDF 변환
    try:
        sys.path.insert(0, str(OUTPUT_DIR))
        from build_memo import build_memo as md_to_pdf
        md_to_pdf(md_path)
        pdf_path = md_path.with_suffix(".pdf")
        print(f"  📄 주간 메모 (PDF)  : {pdf_path}")
    except Exception as e:
        print(f"  ⚠ PDF 변환 실패: {e}")


if __name__ == "__main__":
    main()
