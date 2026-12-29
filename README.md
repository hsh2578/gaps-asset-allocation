# GAPS 주간 자산배분 시스템

제12회 **DB GAPS 투자대회**(DB금융투자 주관, 대학생 글로벌 자산배분)에서 쓴
**주 1회 리밸런싱 의사결정 시스템**입니다. KRX 상장 ETF **188종 · 10개 카테고리**를
대상으로, 매크로 신호 수집부터 최종 비중표까지를 한 사이클로 묶었습니다.

> 정량 엔진(매크로 신호 → 6모델 앙상블 → cvxpy QP → 3모드 변환)과 에이전트 정의를 직접 설계·구현했습니다.
> 운용은 **대회가 제공한 모의계좌**에서 했고, 종목별 보유수량이 담긴 운용보고서는 포함하지 않았습니다.

---

## 이 시스템이 푸는 문제

대회 규칙은 매주 비중을 다시 내라고 요구하는데, 판단 근거가 매주 사람 머릿속에서만
재구성되면 **지난주와 무엇이 달라졌는지 설명할 수 없습니다.**
그래서 "무엇을 보고 무엇을 바꿨는지"가 파일로 남는 구조를 만들었습니다.

산출물은 코드가 아니라 **주간 리밸런싱 메모 PDF** 한 장입니다.

## 4계층 구조

```
L1  매크로 신호 수집    FRED 22 시리즈 · ECOS · KRX · pykrx · yfinance · KIS OpenAPI  (3단 캐시)
L2  스코어링           252일 롤링 z-score → 10개 카테고리 점수
L3  6모델 앙상블        EW · InvVol · MinVar · HRP · MDP · Black-Litterman  (각 1/6)
L4  제약 투영          cvxpy QP — 대회 카테고리·개별 비중 상한
```

그 위에 **정성 판단 계층**을 얹었습니다. Claude Code 서브에이전트로 구현한
애널리스트 7명이 각자 JSON + 리포트를 쓰고, 부서장 에이전트 1명이 그것을 종합해
Balanced 모드 하나를 확정합니다.

| 에이전트 | 담당 |
|---|---|
| `domestic-equity` | 국내주식 지수·섹터 |
| `international-equity` | 해외주식 (국가 47 + 섹터 31). `regional_breakdown`으로 미국 편중 분해 |
| `bond` | 채권·금리 5개 카테고리. `duration_recommendation` 산출 |
| `fx-commodity` | FX·원자재 7개 자산 |
| `macro-strategist` | 4분면 국면 확률. **비중 권고 없음 — 맥락만 제공** |
| `risk-sentiment` | 2주 이내 단기 리스크. ±2%p 조정만 |
| `event-calendar` | 금주·차주 이벤트(FOMC·CPI·실적)와 상·하 시나리오 |
| `decision-maker` | 전부 종합 → Balanced 확정 |

### 3개 모드는 사람이 만들지 않습니다

부서장은 **Balanced 하나만** 냅니다. Defensive와 Aggressive는 `mode_transformer.py`의
cvxpy QP가 결정론적으로 변환합니다.

```
Defensive   AI ×0.5 · 단기안전 ×1.8 · risky ≤ Balanced×0.85 · 신규 ETF 제외
Balanced    부서장 결정 그대로 (변환·재정규화 없음)
Aggressive  AI ×1.5 · 단기안전 ×0.5 · risky ≥ Balanced×1.20 (대회 상한 70%에서 절단)
```

설계 원칙 두 개를 코드로 강제했습니다.

1. **Balanced 보존** — 변환기 출력의 `balanced_pct - weight_pct`가 0이어야 통과합니다.
2. **고정 임계값 금지** — "risky 30~40%" 같은 절대 범위를 넣지 않습니다. 모드 차이는
   전부 Balanced에 대한 **상대 배수**입니다. Balanced가 risky 70%면 Aggressive는
   더 올라가지 못하고 대회 상한에서 멈춥니다.

## 주간 사이클

| 단계 | 내용 | 소요 |
|---|---|---|
| Step 0.5 | 지난주 결정·보유 스냅샷 복기, NAV vs 코스피/코스닥 자체 점검 | — |
| Phase 1 | Python — 매크로 신호 + z-score + 6모델 카테고리 baseline | ~30초 |
| Phase 2 | 애널리스트 7명 병렬 실행 | ~5분 |
| Phase 3 | Python — 추천 ETF 합집합에 대한 ETF 단위 정량 평가 | ~10초 |
| Phase 4 | 부서장 종합 → Balanced | ~3분 |
| Phase 5 | Python — 3모드 변환 + 메모 + PDF | ~5초 |

## 성과 (모의계좌 · 13주)

대회가 제공한 **모의계좌**(가상 원금 10억원) 기준입니다. 실제 자금이 아닙니다.

| | 포트폴리오 | 코스피 |
|---|---|---|
| 13주 누적 | **−7.31%** | **−22.75%** |
| | | **+15.44%p** |

평가액은 보유수량 × KIS OpenAPI 일별 종가로 직접 산출하고, 대회 모의계좌 잔고와 대조해
원 단위까지 일치하는지 확인했습니다.

## 한계 — 스스로 적어 둡니다

- **주간 자동 파이프라인은 W26(2026-06-28)까지 가동했습니다.** 7~8월 운용은 재량
  판단이었으므로, 위 13주 누적 성과를 **시스템의 성과로 읽으면 안 됩니다.**
- **백테스트를 구현하지 않았습니다.** 6모델 앙상블의 가중(각 1/6)은 사전 검증으로
  고른 값이 아니라 균등 배분입니다.
- 계좌 잔고를 자동 조회할 수 없어 보유 스냅샷은 **수동 입력**입니다.
- 6모델은 라이브러리가 아니라 numpy/scipy/cvxpy로 **직접 구현**했습니다. 최적화가
  실패하면 EW로 fallback하도록만 방어했습니다.

## 구성

```
quant_analysis/
  macro_signals.py          L1 — 신호 수집, 3단 캐시
  scoring_layer.py          L2 — 252일 롤링 z-score
  ensemble_weights.py       L3 — 6모델 (EW·InvVol·MinVar·HRP·MDP·BL)
  qp_constraints.py         L4 — 대회 제약 QP 투영
  etf_quant_evaluator.py    ETF 단위 정량 평가
  mode_config.py            3모드 파라미터 (배수만)
  mode_transformer.py       Balanced → Defensive/Aggressive QP 변환
  run_new_pipeline_v2.py    Phase 1·5 진입점
  macro_inputs/W*.py        주차별 매크로 입력 스냅샷
주간메모/build_memo.py       Markdown → PDF
.claude/agents/             애널리스트 7 + 부서장 1
.claude/skills/             /gaps-weekly-v2 등 슬래시 커맨드
```

## 실행

```bash
cp .env.example .env        # FRED·ECOS·KRX·KIS 키 입력
pip install -r requirements.txt

cd quant_analysis
python run_new_pipeline_v2.py 22 2026        # Phase 1
python etf_quant_evaluator.py 22             # Phase 3
python run_new_pipeline_v2.py memo 22 2026   # Phase 5
```

Windows에서는 한글 출력이 cp949로 깨지므로 `PYTHONIOENCODING=utf-8`을 먼저 설정합니다.

---

<sub>학생 대회 기록이며 투자 권유가 아닙니다. 대회 ETF 유니버스 원본(xlsx)과 운용보고서는 포함하지 않았습니다.</sub>
