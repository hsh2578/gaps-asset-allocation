# -*- coding: utf-8 -*-
"""
GAPS 운용 모드 파라미터 정의.

balanced = 부서장이 산출한 결과 그대로 (변형 없음).
defensive / aggressive = balanced 기준 *상대 변환*.

고정 임계값 (위험자산 30~40%, 50~60% 등) 사용 X.
부서장 결정 존중 (balanced가 70%면 70%, 30%면 30%).

상대 변환 룰:
  - AI cluster 비중 × ai_multiplier
  - 단기 안전자산 비중 × short_safe_multiplier
  - 신생 ETF / 30년채 제외 여부
  - GAPS 룰 (70% 한도, 카테고리 한도, 개별 ≤20%) 절대 준수
"""

MODE_CONFIGS = {
    "defensive": {
        "label":                       "🛡 안전형 (Defensive)",
        "ai_cluster_multiplier":       0.5,    # AI 비중 절반
        "short_safe_multiplier":       1.8,    # 단기/MMF 1.8배
        "risky_relative_max":          0.85,   # 위험자산 ≤ balanced × 0.85
        "short_safe_relative_min":     1.4,    # 단기/MMF ≥ balanced × 1.4
        "new_etf_exclude":             True,
        "long_duration_exclude":       True,
        "description":                 "balanced 대비 AI ×0.5, 단기/MMF ×1.8, 위험 -15%, 신생 ETF 제외.",
    },
    "balanced": {
        "label":                       "⚖ 보통 (Balanced)",
        "ai_cluster_multiplier":       1.0,
        "short_safe_multiplier":       1.0,
        "new_etf_exclude":             False,
        "long_duration_exclude":       True,
        "description":                 "부서장 산출 결과 그대로.",
    },
    "aggressive": {
        "label":                       "⚔ 공격적 (Aggressive)",
        "ai_cluster_multiplier":       1.5,
        "short_safe_multiplier":       0.5,
        "risky_relative_min":          1.20,   # 위험자산 ≥ balanced × 1.20 (단 ≤ 70%)
        "short_safe_relative_max":     0.6,    # 단기/MMF ≤ balanced × 0.6
        "new_etf_exclude":             False,
        "long_duration_exclude":       True,
        "description":                 "balanced 대비 AI ×1.5, 단기/MMF ×0.5, 위험 +20% (GAPS 70% 한도 내).",
    },
}

# ETF 분류
AI_CLUSTER_CODES = {
    "091160", "395160",                              # 국내 AI/반도체
    "381170", "381180", "487230", "497570",         # 미국 AI/테크
    "390390", "446770", "465580", "456600",
}

SHORT_SAFE_CODES = {
    # 금리연계/초단기
    "459580", "488770", "423160", "455890",
    "456610", "469830",
    # 단기 채권 (≤3Y)
    "157450", "272560", "329750", "114260",
}

# 신생 ETF (historical < 1년)
NEW_ETF_CODES = {
    "0061Z0", "0016X0", "332610",
}

# 30년 장기채 (모든 모드 공통 회피)
LONG_DURATION_CODES = {
    "453850", "458250", "484790", "472870", "439870",
}


def get_mode_config(mode: str) -> dict:
    if mode not in MODE_CONFIGS:
        raise ValueError(f"Unknown mode: {mode}. Choose from {list(MODE_CONFIGS.keys())}")
    return MODE_CONFIGS[mode]
