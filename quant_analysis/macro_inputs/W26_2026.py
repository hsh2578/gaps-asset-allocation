# -*- coding: utf-8 -*-
"""
2026-W26 (6/28 작성) 매크로 정성 입력 — *post-event 갱신* (6/17 FOMC·6/19 BOJ·6/25 PCE 통과 後).

핵심 W26 환경:
  - 6/17 Warsh 첫 FOMC + dot plot, 6/19 BOJ, 6/25 PCE 모두 *통과*. (정확한 결과·시장 반응은
    분석가 라이브 검증 — 본 파일은 연속선 base case로 작성, event-calendar/macro 분석가가 실제 결과로 보정.)
  - W24~W25 캐리: 헤드라인 CPI 4.2%(에너지發)·Core 2.9%(완만). 이벤트 통과로 단기 불확실성 일부 해소
    → 디레버리징으로 확보한 dry powder(~20%) 선별 재배치 국면. 단 무리한 risk-up 금지(분산 우선).
  - 다음 이벤트: 7월 FOMC(7/28~29 추정)·7/10 CPI·2분기 어닝 시즌 개막(7월 중순) — 새 이벤트 전 점진 재배치.
  - 정성 tilt: 이벤트 통과로 moderate risk-on 유지하되 섹터중립·AI 쏠림 회피. 위험비중은 프로그램 산출.

⚠ 작성 caveat: post-event 정확한 결과(FOMC dot/BOJ 인상폭/PCE 수치)는 메인 에이전트가
   라이브로 확인하지 못해 연속선 가정으로 둠. event-calendar·macro-strategist·cb 관련 분석가가
   실제 발표값으로 QUADRANT_PROBS·MARKET_DATA를 보정할 것.
"""
from __future__ import annotations
import numpy as np

WEEK_NUM = 26
WEEK_LABEL = "2026-W26"
SUNDAY_DATE = "2026-06-28"
MONDAY_DATE = "2026-06-22"
MODE = "대회 실전 5주차 (6/22, W26) — 6/17 FOMC·6/19 BOJ·6/25 PCE 이벤트 *통과 後* 스냅샷, dry powder 선별 재배치 국면"

# ==========================================
# 시장 데이터 — 6/28 기준 (이벤트 통과 後, 정밀 레벨·결과는 분석가 라이브 확인)
# ==========================================
MARKET_DATA = {
    "us_fed_rate":        "분석가 라이브 확인 (W24 3.5~3.75%, 6/17 Warsh FOMC 결과 반영 필요)",
    "us_fed_status":      "6/17 Warsh 첫 FOMC + dot plot 통과 — 결과·dot 경로 라이브 확인. 헤드라인 4.2%로 매파 리스크 vs Core 2.9% 둔화 완충",
    "next_fomc":          "2026-07-28~29 (추정) — 다음 FOMC 전 점진 재배치",
    "kor_bok_rate":       "2.5% (라이브 확인)",
    "kor_bok_status":     "동결 기조, 6/19 BOJ 결과(인상 여부)에 따른 엔/원 영향 점검",
    "us_cpi":             "5월(6/10 발표) 헤드라인 4.2% YoY / Core 2.9%. 6월 CPI는 7/10 예정. 에너지發 헤드라인 압력 지속 여부 점검.",
    "us_pce":             "6/25 5월 PCE 통과 — 수치·시장 반응 라이브 확인 (Fed 선호 지표, dot plot과 정합성 점검)",
    "us_10y_yield":       "분석가 라이브 확인 (W23 4.47%, FOMC 결과로 재평가)",
    "us_30y_yield":       "분석가 라이브 확인 (W23 4.97%, Bear Steepening 지속 여부)",
    "kor_10y_yield":      "분석가 라이브 확인 (W23 4.25%)",
    "kospi":              "분석가 라이브 확인",
    "usdkrw":             "분석가 라이브 확인 (W23 1504, BOJ 결과로 엔/원 변동)",
    "vix":                "분석가 라이브 확인 (이벤트 통과로 변동성 안정 여부 점검)",
    "geopolitical":       "이란 에너지 충격 잔존(헤드라인 CPI 에너지 압력), 휴전 안정 여부 점검",
    "ai_thesis":          "메모리·AI 인프라 실적 견조 유지. 7월 중순 2분기 어닝 시즌이 다음 촉매. AI 단일 쏠림은 회피(반도체·방산·조선·바이오 분산)",
    "events_passed":      "6/17 FOMC(Warsh dot) · 6/19 BOJ · 6/25 PCE — 모두 통과, 결과 라이브 반영",
    "events_ahead":       "7/10 6월 CPI · 7월 중순 2분기 어닝 개막 · 7/28~29 FOMC",
}

# ==========================================
# 4사분면 확률 — ⚠ FOMC/PCE 실제 결과로 갱신 (W25 캐리 base case)
# ==========================================
QUADRANT_PROBS = {'Q1': 0.46, 'Q2': 0.18, 'Q3': 0.26, 'Q4': 0.10}  # 이벤트 통과로 Q2(Goldilocks) 소폭↑, Q3(에너지發 스태그) 잔존, Q1 우위 유지
QUADRANT_LABEL = {
    'Q1': '성장↑·인플레↑ (과열/리플레이션)',
    'Q2': '성장↑·인플레↓ (Goldilocks)',
    'Q3': '성장↓·인플레↑ (스태그플레이션)',
    'Q4': '성장↓·인플레↓ (침체)',
}

# ==========================================
# 카테고리 정성 tilt — ⚠ 이벤트 결과 반영해 갱신 (이벤트 통과 後 dry powder 선별 재배치)
#   매파(hawkish FOMC/hot PCE)면 위험 tilt 축소, 비둘기면 확대.
# ==========================================
QUALITATIVE_TILT = {
    "국내주식_지수":          +0.05,  # 이벤트 통과로 0%서 소폭 재진입 여지
    "국내주식_섹터":         +0.30,
    "해외주식_지수":         +0.15,  # 미국 단일집중 해소 전제(일본·인도 분산), 과열 경계
    "해외주식_섹터":         +0.30,
    "FX 및 원자재":          +0.20,  # 에너지·금 인플레 헷지 유지
    "국내채권_종합":         +0.05,
    "국내채권_회사채":       +0.15,  # 캐리 우선
    "해외채권_종합":         -0.30,  # Bear Steepening, 30년 0% 유지
    "해외채권_회사채":        0.00,
    "금리연계형/초단기채권":  +0.10,  # dry powder 일부 재배치로 W25(+0.20) 대비 축소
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


# 이벤트 통과 後 — 섹터 우위·단기 캐리·미국外 분산 view
VIEW_LIST = [
    _make_relative_view("국내주식_섹터", "국내주식_지수", +0.10, 0.65),
    _make_relative_view("해외주식_섹터", "해외주식_지수", +0.06, 0.55),
    _make_relative_view("국내채권_회사채", "해외채권_종합", +0.06, 0.70),  # 단기 캐리 > 장기 듀레이션
]


def get_bl_views() -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    P = np.vstack([v["P"] for v in VIEW_LIST])
    Q = np.array([v["Q"] for v in VIEW_LIST])
    Omega = np.diag([v["omega_diag"] for v in VIEW_LIST])
    return P, Q, Omega


# ==========================================
# 정성 텍스트 — W26 (6/28)
# ==========================================
BULL_THESIS = (
    "6/17 FOMC·6/19 BOJ·6/25 PCE 3대 이벤트 통과로 단기 불확실성 일부 해소. Core CPI 2.9% 둔화 추세 + 메모리·AI 인프라 실적 견조 유지. "
    "디레버리징으로 확보한 dry powder(~20%)를 한 테마 아닌 분산(반도체·방산·조선·미국外 지수)으로 선별 재배치할 국면. 7월 중순 2분기 어닝이 다음 상방 촉매. 목표 +10~15%."
)
BEAR_THESIS = (
    "헤드라인 CPI 4.2%(에너지發) 잔존 — 6/17 dot plot이 매파였다면 테크 밸류 re-pricing 압력 지속. 6/19 BOJ 인상 시 엔 캐리 언와인드 여진. "
    "이벤트 통과 안도감에 dry powder를 한꺼번에 소진하면 7/10 CPI·어닝 실망 시 재하락에 취약. 분할 재배치·헷지 유지 필수."
)
DEVIL_THESIS = (
    "블로우업 회피 최우선. 이벤트 통과 안도랠리에 도취돼 dry powder 몰빵 금지 — 7/10 CPI·어닝이라는 새 이벤트가 곧 옴. AI 단일 올인 회피(반도체·방산·조선·바이오 분산). "
    "해외지수 미국 단일집중(6/8 25%) 재발 방지 — 재배치는 미국外로 분산. 위험비중은 미리 못박지 않고 프로그램(정량·부서장·모드변환) 산출값을 따른다."
)
MODERATOR_NOTES = (
    "W26 목표 +10~15%, 블로우업 회피 우선. 3대 이벤트 통과로 위험선호 소폭 유지하되 dry powder는 분할·분산 재배치(한꺼번에 소진 금지, 7/10 CPI·어닝 대비). "
    "섹터중립(AI 쏠림 금지), 해외지수 미국 단일집중 재발 방지, 30년채 0%, literal 현금 0(MMF/CD로), 개별 ≥2%. 위험비중 프로그램 산출."
)
