# -*- coding: utf-8 -*-
"""
2026-W24 (6/14 작성) 매크로 정성 입력 — *갱신 완료* (6/10 CPI·6/12 SpaceX 반영).

핵심 W24 환경:
  - 6/10 미국 5월 CPI: 헤드라인 4.2% YoY(2023.4 이후 최고, +0.5%m, 에너지 +23.5% 이란發) / Core 2.9%(완만)
    → "헤드라인 hot·코어 안정" — 에너지發. 6/17 FOMC 매파 리스크↑이나 코어 둔화가 완충.
  - 6/12 SpaceX(SPCX) 상장: +19% 데뷔($160.95, $75B 조달, $1.77조) — 우려한 유동성 흡수 대신 risk-on, 시장 동반↑
  - 6/17 FOMC(Warsh dot plot)·6/19 BOJ 아직 앞 → dry powder 유지
  - 정성 tilt는 moderate risk-on·섹터중립 유지(코어 안정+SpaceX 흥행 vs FOMC 매파 리스크 상쇄). 위험비중은 프로그램 산출.
"""
from __future__ import annotations
import numpy as np

WEEK_NUM = 25
WEEK_LABEL = "2026-W25"
SUNDAY_DATE = "2026-06-21"
MONDAY_DATE = "2026-06-15"
MODE = "대회 실전 4주차 (6/15, W25) — 6/17 FOMC·6/19 BOJ 이벤트 *전* 스냅샷, calibrated 공격 기조 유지(W24 캐리)"

# ==========================================
# 시장 데이터 — 6/14 기준 (6/10 CPI·6/12 SpaceX 반영, 정밀 레벨은 분석가 라이브 확인)
# ==========================================
MARKET_DATA = {
    "us_fed_rate":        "3.5~3.75% (6/17 FOMC 결과 대기)",
    "us_fed_status":      "6/17 Warsh 첫 FOMC + dot plot — 헤드라인 4.2%로 매파 리스크, 단 Core 2.9% 둔화가 완충",
    "next_fomc":          "2026-06-17 (Warsh 첫 회의)",
    "kor_bok_rate":       "2.5%",
    "kor_bok_status":     "동결, 6/19 BOJ 인상 가능성 주시",
    "us_cpi":             "5월(6/10 발표): 헤드라인 4.2% YoY (2023.4 이후 최고, +0.5%m) / Core 2.9% (완만). 에너지 +23.5% 이란發.",
    "us_10y_yield":       "분석가 라이브 확인 (W23 4.47%, CPI 4.2%로 상방 압력)",
    "us_30y_yield":       "분석가 라이브 확인 (W23 4.97%)",
    "kor_10y_yield":      "분석가 라이브 확인 (W23 4.25%)",
    "kospi":              "분석가 라이브 확인 (W23 서킷브레이커 후)",
    "usdkrw":             "분석가 라이브 확인 (W23 1504)",
    "vix":                "분석가 라이브 확인 (SpaceX 흥행·CPI 통과로 W23 21.5서 안정 여부 점검)",
    "geopolitical":       "이란 에너지 충격 지속(CPI 에너지 +23.5%), 휴전 불안",
    "ai_thesis":          "메모리·AI 인프라 실적 견조 유지, SpaceX 흥행으로 성장주 risk-on. 단 6/17 FOMC 매파 리스크",
    "spacex_ipo":         "6/12 상장 +19%($160.95), $75B 조달 $1.77조 — 유동성 흡수 우려와 달리 risk-on, 시장 동반 상승",
    "events_ahead":       "6/17 FOMC(Warsh dot plot) · 6/19 BOJ · 6/25 PCE",
}

# ==========================================
# 4사분면 확률 — ⚠ CPI/FOMC 결과로 갱신 (W23 placeholder)
# ==========================================
QUADRANT_PROBS = {'Q1': 0.48, 'Q2': 0.15, 'Q3': 0.27, 'Q4': 0.10}  # 헤드라인 4.2%로 Q3(에너지發 스태그) 소폭↑, 단 Core 2.9%로 Q1 우위 유지
QUADRANT_LABEL = {
    'Q1': '성장↑·인플레↑ (과열/리플레이션)',
    'Q2': '성장↑·인플레↓ (Goldilocks)',
    'Q3': '성장↓·인플레↑ (스태그플레이션)',
    'Q4': '성장↓·인플레↓ (침체)',
}

# ==========================================
# 카테고리 정성 tilt — ⚠ 이벤트 결과 반영해 갱신 (W23 placeholder: 적당한 risk-on·섹터중립)
#   매파(hot CPI/hawkish FOMC)면 위험 tilt 축소, 비둘기면 확대.
# ==========================================
QUALITATIVE_TILT = {
    "국내주식_지수":          0.00,
    "국내주식_섹터":         +0.35,
    "해외주식_지수":         +0.20,
    "해외주식_섹터":         +0.30,
    "FX 및 원자재":          +0.20,
    "국내채권_종합":         +0.05,
    "국내채권_회사채":       +0.15,
    "해외채권_종합":         -0.30,  # Bear Steepening, 30년 0% 유지
    "해외채권_회사채":        0.00,
    "금리연계형/초단기채권":  +0.20,  # 이벤트 dry powder
}

CATEGORIES = [
    "국내주식_지수", "국내주식_섹터", "해외주식_지수", "해외주식_섹터",
    "FX 및 원자재", "국내채권_종합", "국내채권_회사채",
    "해외채권_종합", "해외채권_회사채", "금리연계형/초단기채권",
]


def _make_relative_view(plus_cat: str, minus_cat: str,
                        expected_diff: float, confidence: float) -> dict:
    p = np.zeros(len(CATEGORIES))
    p[CATEGORIES.index(plus_cat)] = +1.0
    p[CATEGORIES.index(minus_cat)] = -1.0
    return {"P": p, "Q": expected_diff, "omega_diag": (1 - confidence) * 0.04}


# ⚠ W23 placeholder view — W24 환경으로 갱신
VIEW_LIST = [
    _make_relative_view("국내주식_섹터", "국내주식_지수", +0.12, 0.70),
    _make_relative_view("해외주식_섹터", "해외주식_지수", +0.07, 0.60),
    _make_relative_view("금리연계형/초단기채권", "해외채권_종합", +0.05, 0.70),
]


def get_bl_views() -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    P = np.vstack([v["P"] for v in VIEW_LIST])
    Q = np.array([v["Q"] for v in VIEW_LIST])
    Omega = np.diag([v["omega_diag"] for v in VIEW_LIST])
    return P, Q, Omega


# ==========================================
# 정성 텍스트 — W24 (6/14)
# ==========================================
BULL_THESIS = (
    "6/10 Core CPI 2.9%로 둔화 + 6/12 SpaceX +19% 흥행으로 risk-on 분위기. 메모리·AI 인프라 실적 견조 유지. "
    "에너지發 헤드라인(4.2%)은 공급 충격이지 수요 둔화가 아님 → 성장주 우호적. 모멘텀 강한 섹터(반도체·글로벌반도체·방산·조선 등) 분산 추종, 목표 +10~15%."
)
BEAR_THESIS = (
    "헤드라인 CPI 4.2%(2023.4 이후 최고)로 6/17 Warsh FOMC dot plot 매파 전환 리스크 — 0회 인하/인상 시사 시 테크 밸류 re-pricing. "
    "6/19 BOJ 인상 → 엔 캐리 언와인드. SpaceX 흥행 후 차익실현 가능. 이벤트 통과 전 헷지·dry powder 필수."
)
DEVIL_THESIS = (
    "블로우업 회피 최우선. SpaceX 흥행에 도취돼 6/17 FOMC 직전 위험 몰빵 금지. AI 단일 올인 회피(반도체·방산·조선 분산). "
    "이벤트마다 alert·손절. 위험비중은 미리 못박지 않고 프로그램(정량·부서장·모드변환) 산출값을 따른다."
)
MODERATOR_NOTES = (
    "W24 목표 +10~15%, 블로우업 회피 우선. Core 둔화+SpaceX risk-on으로 위험선호 소폭 유지하되 6/17 FOMC 대비 dry powder(MMF/CD) 유지. "
    "섹터중립(AI 쏠림 금지), 30년채 0%, literal 현금 0(MMF/CD로), 개별 ≥2%. 위험비중 프로그램 산출."
)
