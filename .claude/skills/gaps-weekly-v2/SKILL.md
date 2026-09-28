---
name: gaps-weekly-v2
description: GAPS 투자대회 주간 리밸런싱 v2 — *부서장-직원 위계*의 4계층 의사결정. 정량 5모델 + 자산군 애널리스트 7명 + 부서장 1명 → 부서장 결정(Balanced) + 자동 변환 2종(Defensive/Aggressive). v260509 universe (188 ETF). 매주 일요일 또는 "이번 주 GAPS 분석", "주간 리밸런싱 v2", "/gaps-weekly-v2" 요청 시 사용.
when_to_use: "이번 주 GAPS 분석 v2", "GAPS 주간 v2", "주간 리밸런싱 v2", "부서장 보고서", "/gaps-weekly-v2"
argument-hint: [week_number] [year]
allowed-tools: Read, Write, Bash, Task, WebSearch, WebFetch, Grep, Glob
---

# GAPS 주간 v2 — 4계층 의사결정 + 3 모드 자동 산출

## 조직 구조

```
🧑 사장: 사용자 (3 모드 중 1개 선택해서 HTS 입력)
👨‍💼 부서장: gaps-decision-maker (Balanced 결정)
👥 직원 7명:
  ① gaps-domestic-equity-analyst       (국내주식 2 카테고리)
  ② gaps-international-equity-analyst  (해외주식 2 카테고리)
  ③ gaps-bond-analyst                  (채권 5 카테고리)
  ④ gaps-fx-commodity-analyst          (FX·원자재 1 카테고리)
  ⑤ gaps-macro-strategist              (4사분면 regime)
  ⑥ gaps-risk-sentiment-analyst        (단기 risk·sentiment)
  ⑦ gaps-event-calendar-analyst        (이번 주 이벤트)
🤖 정량팀: InvVol·MinVar·HRP·MDP·BL (5모델)
🔧 모드 변환기: cvxpy QP (Balanced → Defensive/Aggressive)
```

## 인자

- `$0` (선택): 주차 (예: `22`). 없으면 ISO 주차 자동.
- `$1` (선택): 연도. 기본 `2026`.

---

# 실행 절차 (메인 에이전트가 자동 수행)

## Step 0: 환경 점검 (자동)

```bash
cd "C:/Users/hsh/Desktop/DB GAPS 대회"
ls agent_outputs/universe_v260509.json 2>&1 || python quant_analysis/build_universe_json.py
ls quant_analysis/macro_inputs/W${WEEK}_${YEAR}.py 2>&1
```

`macro_inputs/W{n}_{year}.py` 없으면 사용자에게 *직전 주차 복사* 권고.

## Step 0.5: 주간 복습 — 메모리 생성 (메인 에이전트 수행)

지난 한 주를 복습해 *기억*을 만들고 부서장에 주입한다 (알고픽 memory 개념 경량판). **이 단계가 "스킬 시작 시 일주일 복습"의 실체.**

1. **지난 결정 회상**: `agent_outputs/gaps-decision-maker_W{n-1}.json` + `_report.md` Read (지난주 무엇을·왜 결정했나, `do_not_forget_updates` 회수).
2. **실제 근황 입력 (사용자 — 필수)**: `agent_outputs/actual_holdings_W{n}.json` 확인. 없으면 사용자에게 **포트폴리오 근황**(최근 NAV 추이 + 카테고리별/종목별 실제 보유% + 현금%)을 요청해 작성. *시스템은 HTS를 자동 조회 못 하므로 수동 입력 필수.*
3. **시장 대비 성과 (자동)**: NAV vs KOSPI(^KS11)/KOSDAQ(^KQ11) 동기간 비교(yfinance/KIS) → "시장 상회/하회" self-check 한 줄.
4. **기억 작성** → `agent_outputs/portfolio_memory_W{n}.json`:
   - `headline` (최근 흐름 1문장) / `benchmark_check` (NAV vs 지수 + self-check)
   - `do_not_forget` (직전 주 교훈 이월 + 이번 주 새 교훈 1~3개; "1년 후에도 돌아볼 판단인가" 기준 큐레이션)
   - `holdings_scenarios` (현재 보유 종목별 대응) / `substrate` (기회비용 프레이밍)

→ 산출: `agent_outputs/portfolio_memory_W{n}.json` (Step 4 부서장이 Read).

## Step 1: 정량팀 실행 (자동)

```bash
cd "C:/Users/hsh/Desktop/DB GAPS 대회/quant_analysis"
python run_new_pipeline_v2.py ${WEEK} ${YEAR}
```

→ 생성:
- `quant_analysis/category_scores_W{n}.csv`
- `quant_analysis/qp_weights_W{n}.csv`
- `quant_analysis/ensemble_breakdown_W{n}.csv`

## Step 2: 직원 7명 *동시 병렬* 호출 (Task tool)

**한 메시지에서 7개 Task tool을 *동시* 호출** (병렬 실행, ~5분):

```
Task(subagent_type="gaps-domestic-equity-analyst", prompt="W{n}_{year} 분석. universe + L1/L2 + 시장 데이터 종합. JSON + Markdown 리포트 작성.")
Task(subagent_type="gaps-international-equity-analyst", prompt="W{n}_{year} 분석. 국가별 sub-view (미·중·인·일·유럽). 편향 해소.")
Task(subagent_type="gaps-bond-analyst", prompt="W{n}_{year} 분석. Curve regime 판정 + duration aware ETF.")
Task(subagent_type="gaps-fx-commodity-analyst", prompt="W{n}_{year} 분석. 금/은/원유/달러/엔 asset breakdown.")
Task(subagent_type="gaps-macro-strategist", prompt="W{n}_{year} 4사분면 regime 확률 + 정책 cycle.")
Task(subagent_type="gaps-risk-sentiment-analyst", prompt="W{n}_{year} 변동성 regime + 자금 흐름 + tail risk + 지정학.")
Task(subagent_type="gaps-event-calendar-analyst", prompt="W{n}_{year} + 다음 주 이벤트 캘린더 + 시나리오.")
```

각 직원이:
1. `agent_outputs/universe_v260509.json` Read
2. 시그널·시장 데이터·WebSearch
3. 추천 ETF + 비중 권고
4. JSON + Markdown 리포트 출력

> ⚠ **전 분석가 공통 (속도·정합성 — 필수)**
> - **저장 경로 절대경로**: `C:/Users/hsh/Desktop/DB GAPS 대회/agent_outputs/` 에 저장 (cwd가 quant_analysis여도 *quant_analysis/agent_outputs 금지*). 어긴 2명 때문에 부서장이 W23 폴백한 사고 재발 방지.
> - **속도 상한**: ETF picker는 **상위 8~10종만 추려** 평가(전 종목 전수 평가·무한 WebSearch 금지). 각 분석가 WebSearch는 핵심 위주로 — 1개 분석가가 30분+ 걸리면 과도.
> - Task 프롬프트에도 위 절대경로를 명시해 호출할 것.

산출물:
- `agent_outputs/gaps-{name}_W{n}.json` × 7
- `agent_outputs/gaps-{name}_W{n}_report.md` × 7

## Step 3: ETF 정량 평가 (자동)

```bash
python etf_quant_evaluator.py ${WEEK}
```

에이전트 7명이 선정한 ETF를 모아 *5 모델(InvVol·MinVar·HRP·MDP·BL)* ETF 단위 적용 + GAPS QP.

→ `agent_outputs/etf_quant_baseline_W{n}.csv`

## Step 4: 부서장 호출 (Task tool, 직원 7명 완료 후)

```
Task(subagent_type="gaps-decision-maker", prompt="W{n}_{year} 최종 의사결정. *먼저* agent_outputs/portfolio_memory_W{n}.json(주간 복습 기억)·actual_holdings_W{n}.json(실제 보유)를 Read → 7명 직원 리포트 + 정량 ETF baseline + L2 + 사용자 thesis 종합. 현재 실제보유에서 전환 delta 산출. ±5%p 이내 조정. literal 현금 0(MMF/CD로)·개별 ≥2%. GAPS 룰 준수.")
```

부서장이:
1. Read `agent_outputs/etf_quant_baseline_W{n}.csv` (ETF 단위 정량)
2. Read `quant_analysis/category_scores_W{n}.csv` (L2)
3. Bash로 시장 데이터 직접 검증
4. Read `agent_outputs/gaps-*_W{n}_report.md` (7개)
5. Read `quant_analysis/macro_inputs/W{n}_{year}.py`
6. 충돌 해소 + ±5%p 조정 → 최종 Balanced 비중

산출물:
- `agent_outputs/gaps-decision-maker_W{n}.json`
- `agent_outputs/gaps-decision-maker_W{n}_report.md`

## Step 5: 3 모드 변환 + 메모 + PDF (자동)

```bash
python run_new_pipeline_v2.py memo ${WEEK} ${YEAR}
```

자동 수행:
1. **부서장 Balanced 결과 로드** (그대로 보존, 변형 X)
2. **cvxpy QP 변환** → 🛡 Defensive + ⚔ Aggressive (balanced 기준 상대 변환)
3. **3 모드 ETF CSV 생성** (HTS 입력용, 모드별 별도 파일)
4. **메모 markdown** 생성 (3 모드 비교 표 포함)
5. **PDF 빌드** (한국어 폰트, 부록 7명 리포트)

산출물:
- `주간메모/W{n}_{date}.md`
- `주간메모/W{n}_{date}.pdf` ⭐ 사장님 검토용
- `주간메모/final_etf_weights_W{n}_defensive.csv`
- `주간메모/final_etf_weights_W{n}_balanced.csv` (부서장 결과 그대로)
- `주간메모/final_etf_weights_W{n}_aggressive.csv`

## Step 6: 사용자에게 결과 보고

3 모드 요약 표 + PDF 경로 + 사용자 가이드 보고:

```
GAPS W{n} 분석 완료 ✅

3 모드 요약:
| 모드 | 위험자산 | AI | 단기/MMF | Max ETF |
| 🛡 안전형 | XX% | XX% | XX% | XX% |
| ⚖ 보통 (부서장) | XX% | XX% | XX% | XX% |
| ⚔ 공격적 | XX% | XX% | XX% | XX% |

📄 PDF: 주간메모/W{n}_{date}.pdf
💾 모드별 CSV: 주간메모/final_etf_weights_W{n}_{mode}.csv

부서장 한 줄: "..."

📌 사장님 선택: 시장 환경 + risk appetite + 이번 주 이벤트 종합 검토 후
   3가지 중 1개 모드의 CSV → HTS 입력.
```

---

# 핵심 원칙

## 권한 위계

| 역할 | 권한 |
|------|------|
| 직원 7명 | 분석 + 리포트 + ETF 추천 + 비중 권고 |
| 정량팀 (5모델) | 객관 통계 (ETF 단위) |
| 부서장 | 종합 → **Balanced 모드만 산출** (단독 의사결정) |
| 모드 변환기 (cvxpy QP) | Balanced → Defensive/Aggressive (수학적 변환) |
| 사장 (사용자) | 3 모드 중 1개 선택 → HTS 입력 |

## Balanced 보존 원칙 (절대)

- Balanced 비중표 = **부서장 결정 100% 그대로**
- 변환·재정규화 X
- Defensive/Aggressive 산출 과정에서 Balanced 영향 X

## 3 모드 변환 원칙

- **고정 임계값 사용 X** (예: "위험자산 30~40%" 같은 절대 범위 미사용)
- **Balanced 기준 *상대 변환*** (예: `위험자산 ≤ balanced × 0.85`)
- Balanced가 70%면 Aggressive는 자동으로 70% 한도 클립
- 30년채는 모든 모드 공통 회피 (Bear Steepening)
- 신생 ETF는 Defensive에서만 제외

## GAPS 룰 (절대 위반 X, 모든 모드)

- 위험자산 ≤ 70%, 합 = 100%
- 국내주식_지수 ≤ 30%, 섹터 ≤ 15%
- 해외주식_지수 ≤ 30%, 섹터 ≤ 10%
- FX·원자재 ≤ 20%
- 국내채권_종합 ≤ 50%, 회사채 ≤ 30%
- 해외채권_종합 ≤ 50%, 회사채 ≤ 30%
- 금리연계/초단기 ≤ 50%
- 개별 ETF ≤ 20%
- 첫 매매 회전율 ≥ 80%
- 월 1회 이상 비중 변경

---

# 메인 에이전트 실행 흐름 (이 스킬 호출 시)

1. **인자 파싱** (week, year)
2. **Step 0** 환경 점검 (Bash)
3. **Step 0.5** 주간 복습 → portfolio_memory 생성 (지난 결정 회상 + 사용자 근황 입력 + 벤치마크). *실제 보유 없으면 사용자에게 근황 요청 후 진행*
4. **Step 1** 정량팀 (Bash, ~30초)
4. **Step 2** 직원 7명 *단일 메시지에서 7개 Task 동시 호출* ⚡ (~5분)
5. **Step 3** ETF 정량 평가 (Bash, ~10초)
6. **Step 4** 부서장 호출 (Task, ~3분)
7. **Step 5** 3 모드 변환 + 메모/PDF (Bash, ~5초)
8. **Step 6** 사용자에게 3 모드 요약 보고

**총 소요**: ~10분.

---

# 주의사항

- 직원 7명은 *반드시 병렬* 호출 (순차 시 35분+)
- 부서장은 *직원 7명 모두 완료 후* 호출 (순서 중요)
- Phase 5(3 모드 변환)는 *부서장 완료 후* 자동 실행
- 에러 발생 시 어느 단계에서 실패했는지 *명확히* 보고
- macro_inputs/W{n}.py 없으면 *진행 전* 사용자에게 알리고 직전 주차 복사 권고
- 30년채는 *모든 모드*에서 회피 (Bear Steepening thesis 반영 — 시장 환경 바뀌면 mode_config.py 갱신)
