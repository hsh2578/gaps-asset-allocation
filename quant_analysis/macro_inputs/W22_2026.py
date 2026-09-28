# -*- coding: utf-8 -*-
"""
2026-W21 (5/18~5/24) 매크로 정성 입력 — 새 아키텍처 (v260509 universe).

이 파일이 정의하는 것:
  1. 사용자의 정성 thesis (BULL/BEAR/DEVIL/MODERATOR)
  2. Black-Litterman의 view matrix (P, Q, Ω)
  3. 카테고리 카테고리별 *정성 tilt* (시그널 점수에 가산)

매주 복사해서 새 주차 만들기.
"""
from __future__ import annotations
import numpy as np

WEEK_NUM = 21
WEEK_LABEL = "2026-W21"
SUNDAY_DATE = "2026-05-17"
MONDAY_DATE = "2026-05-18"
MODE = "예행연습 3주차 (대회 시작 D-9)"

# ==========================================
# 시장 데이터 (수동 입력)
# ==========================================
MARKET_DATA = {
    "us_fed_rate":        "3.5~3.75%",
    "us_fed_status":      "동결 유지, dot plot 변동 가능성",
    "next_fomc":          "2026-06-16/17",
    "kor_bok_rate":       "2.5%",
    "kor_bok_status":     "동결",
    "us_cpi":             "3.3% YoY (베어스티프닝 핵심)",
    "us_10y_yield":       "4.67%  ← policy put 4.5% 돌파",
    "us_30y_yield":       "5.18%  ← policy put 5.0% 돌파",
    "kor_10y_yield":      "3.95%",
    "kospi":              "ATH 이후 7000대 등락",
    "vix":                "16~18",
    "geopolitical":       "이란-이스라엘 (휴전 지연), Trump 관세 발언 변동성",
    "ai_thesis":          "메모리 가격 9.7배, 데이터센터 capex 사상 최대",
}

# ==========================================
# 매크로 4사분면 확률
# ==========================================
QUADRANT_PROBS = {'Q1': 0.55, 'Q2': 0.25, 'Q3': 0.15, 'Q4': 0.05}
QUADRANT_LABEL = {
    'Q1': '성장↑·인플레↑ (과열) — AI capex + 관세 인플레',
    'Q2': '성장↑·인플레↓ (Goldilocks)',
    'Q3': '성장↓·인플레↑ (스태그플레이션)',
    'Q4': '성장↓·인플레↓ (침체)',
}

# ==========================================
# 카테고리 정성 tilt (점수에 가산. -1.0~+1.0)
# 시그널 점수와 동일 scale → scoring_layer 결과에 직접 합산 가능
# ==========================================
QUALITATIVE_TILT = {
    "국내주식_지수":         -0.10,  # ATH 후 외국인 매도 우려
    "국내주식_섹터":         +0.40,  # AI/반도체 슈퍼사이클 (반도체+AI반도체)
    "해외주식_지수":         +0.20,
    "해외주식_섹터":         +0.40,  # 미국 테크TOP10, AI 인프라
    "FX 및 원자재":          +0.20,  # 인플레 헷지 + 지정학
    "국내채권_종합":         +0.00,
    "국내채권_회사채":       +0.10,
    "해외채권_종합":         -0.30,  # 베어스티프닝 — 듀레이션 위험
    "해외채권_회사채":       -0.10,
    "금리연계형/초단기채권":  +0.20,  # 단기금리 매력 (yield 절대 수준)
}

# ==========================================
# Black-Litterman view (P, Q, Ω)
#   - K = 카테고리 수 (10)
#   - V = view 개수 (relative + absolute)
#   - P shape (V, K), Q shape (V,), Ω shape (V, V) — diag
# ==========================================
# 카테고리 순서 (KATEGORIES와 동일)
CATEGORIES = [
    "국내주식_지수", "국내주식_섹터", "해외주식_지수", "해외주식_섹터",
    "FX 및 원자재", "국내채권_종합", "국내채권_회사채",
    "해외채권_종합", "해외채권_회사채", "금리연계형/초단기채권",
]


def _make_relative_view(plus_cat: str, minus_cat: str,
                        expected_diff: float, confidence: float) -> dict:
    """relative view: plus_cat의 기대수익이 minus_cat보다 expected_diff (annualized) 높다."""
    p = np.zeros(len(CATEGORIES))
    p[CATEGORIES.index(plus_cat)] = +1.0
    p[CATEGORIES.index(minus_cat)] = -1.0
    return {"P": p, "Q": expected_diff, "omega_diag": (1 - confidence) * 0.04}


# 사용자 thesis를 view로 변환
VIEW_LIST = [
    # 1) 국내 AI/반도체가 국내 지수보다 연 +15% 우월 (high confidence)
    _make_relative_view("국내주식_섹터", "국내주식_지수", +0.15, 0.80),
    # 2) 해외 테크 섹터가 해외 지수보다 연 +8% 우월
    _make_relative_view("해외주식_섹터", "해외주식_지수", +0.08, 0.65),
    # 3) 단기금리연계가 해외채권_종합(미국 30년)보다 연 +5% 우월 (베어스티프닝)
    _make_relative_view("금리연계형/초단기채권", "해외채권_종합", +0.05, 0.70),
    # 4) FX·원자재가 해외주식_지수보다 연 +3% 우월 (지정학 + 인플레 헷지)
    _make_relative_view("FX 및 원자재", "해외주식_지수", +0.03, 0.40),
]


def get_bl_views() -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """P, Q, Ω 반환."""
    P = np.vstack([v["P"] for v in VIEW_LIST])
    Q = np.array([v["Q"] for v in VIEW_LIST])
    Omega = np.diag([v["omega_diag"] for v in VIEW_LIST])
    return P, Q, Omega


# ==========================================
# 정성 텍스트 (메모 첨부용)
# ==========================================
BULL_THESIS = (
    "AI 슈퍼사이클은 지속된다. 메모리 가격 9.7배, 데이터센터 capex 사상 최대. "
    "TIGER 미국테크TOP10, KODEX 반도체, KODEX AI반도체 cluster가 핵심 동력. "
    "전쟁/관세 변동성은 일시적이며 '가는 놈만 가는 시장'에서 모멘텀 우위 종목을 추종한다."
)
BEAR_THESIS = (
    "미국 10년·30년 금리가 policy put을 돌파했다 (4.67%·5.18%). 베어 스티프닝 진행 중. "
    "장기채 보유는 듀레이션 위험에 직접 노출되며, ETF로 short할 수 없으므로 회피한다. "
    "또한 KOSPI ATH·외국인 매도 누적 + Trump 관세 발언 trigger로 단기 변동성 확대 가능성. "
    "단기금리연계·MMF·금현물 비중을 유지해 회복 탄력성을 확보한다."
)
DEVIL_THESIS = (
    "Z-score 시그널이 모두 ±2~3 극단치에 머무는 out-of-distribution 환경. "
    "단순 momentum 추격은 평균회귀 시 큰 손실 가능. 카테고리 비중 *극단치 클립* 유지하고, "
    "월간 회전율을 30% 이내로 제한해 거래비용·세금 leakage 방지."
)

# ==========================================
# 결정 메모: 사용자 직접 입력 (선택)
# ==========================================
MODERATOR_NOTES = (
    "W21은 대회 시작 (6/1) 직전 마지막 예행연습. AI 섹터에 OW를 유지하되 "
    "장기채 비중은 듀레이션 위험 reflecting 5% 이하로 축소. "
    "회사채 카테고리는 yield 절대수준 매력 vs 신용 cycle 검증 후 보유."
)
