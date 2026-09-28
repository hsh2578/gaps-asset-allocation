---
name: gaps-emergency
description: GAPS 비상 분석. FOMC, CPI, 잭슨홀, 중동 escalation 같은 큰 매크로 이벤트 직후 사용. 관련 서브에이전트만 즉시 재호출해서 비중 긴급 조정안 산출. 정기 주간 사이클을 깨고 즉시 행동이 필요할 때.
when_to_use: "비상 분석", "FOMC 결과", "CPI 발표", "잭슨홀", "긴급 비중 조정", "큰 이벤트 발생", "지정학 충격"
argument-hint: [event_description]
allowed-tools: Read, Write, Bash, Task, WebSearch, WebFetch
---

# GAPS 비상 분석 — 매크로 이벤트 대응

매크로 이벤트(FOMC, CPI, 잭슨홀, 지정학 escalation 등) 직후 비중 긴급 조정안을 산출한다.

## 입력

- `$ARGUMENTS`: 이벤트 설명 (예: "5/12 미국 4월 CPI 3.5% 발표")

## 실행 순서

### 1단계: 이벤트 확인 + 시장 반응 수집

WebSearch로 *방금 발생한* 이벤트의:
- 실제 결과 (수치·발언)
- 시장 즉각 반응 (S&P500, KOSPI, 채권 yield, 달러)
- VIX 변화
- 외국인 매매 (한국)

### 2단계: 영향 받는 서브에이전트만 호출

이벤트 종류에 따라:

**FOMC / 한은 / ECB / BOJ 결정**
- `gaps-cb-watcher` (즉시 재분석)
- `gaps-macro-scout` (사분면 재평가)
- `gaps-sentiment-watcher` (시장 반응)

**CPI / GDP / 고용지표**
- `gaps-macro-scout`
- `gaps-cb-watcher` (Fed 인하 경로 재평가)
- `gaps-carry-analyst` (yield 영향)

**지정학 escalation**
- `gaps-geopolitical-watcher`
- `gaps-sentiment-watcher`

**큰 시장 변동**
- `gaps-sentiment-watcher`
- `gaps-risk-analyst` (변동성 재추정)

### 3단계: portfolio-moderator 비상 통합

`gaps-portfolio-moderator`에 다음 입력으로 호출:
- 직전 주간 메모의 비중 (현재 비중)
- 이번 비상 이벤트 결과
- 영향 받은 에이전트들의 새 view
- Stop Conditions 점검 (트리거 발동했는지)

출력:
- **현재 비중 → 조정안 비중** (변경 자산만)
- 변경 사유 (자연어)
- 즉시 실행 / 다음 정기 사이클 대기 결정

### 4단계: 의사결정 메모 (간단 버전)

`주간메모/W{n}_emergency_{event}_{date}.md` 작성:

1. 이벤트 요약 (한 줄)
2. 시장 즉각 반응
3. 영향 분석 (영향 받은 에이전트 view)
4. Stop Condition 체크
5. **비중 조정안** (변경 자산만, 표)
6. 즉시 실행 / 대기 권고
7. 다음 모니터링 포인트

PDF 빌드 (선택):
```bash
cd "C:/Users/hsh/Desktop/DB GAPS 대회/주간메모"
python build_memo.py W{n}_emergency_{event}_{date}.md
```

## Stop Condition 체크리스트

이벤트별 자동 체크:

| 이벤트 | 트리거 | 자동 액션 |
|---|---|---|
| 미국 CPI > 3.5% | 인플레 가속 | 위험자산 -10%p |
| 미국 CPI < 3.0% | 인플레 둔화 | 위험자산 +5%p |
| FOMC 매파 surprise | Hawkish | 채권 -5%p, 주식 -3%p |
| FOMC 비둘기 surprise | Dovish | 채권 +3%p, 주식 +5%p |
| KOSPI -3% 1일 | 한국 약세 | 한국 비중 검토 |
| VIX > 25 | 공포 spike | 비상 회의 |
| 외국인 5조 추가 매도 | 추가 이탈 | 한국 -10%p |
| 중동 직접 충돌 | Tier 1 | 금·WTI +5%p, 주식 -5%p |
| BOJ 0.25%p 인상 | Carry unwind | 일본·신흥국 -5%p |

## 비상 의사결정 원칙

1. **속도보다 정확성**: 패닉 매매 금지. 데이터 확인 후 행동.
2. **점진적 조정**: 한 번에 ±10%p 이상 X (제약 변경 횟수 한도 인지).
3. **방향이 명확할 때만**: 신호 모호하면 대기.
4. **횟수 카운터 인지**: 비상 변경도 횟수 차감.
5. **사후 기록**: 비상 메모도 정식 결정 기록.

## 모드별 차이

| 모드 | 정기 주간 | 비상 |
|---|---|---|
| 호출 에이전트 | 13개 모두 | 영향 받는 4~6개 |
| 분석 깊이 | 풀 사이클 | 빠른 평가 |
| 메모 분량 | 15~20p | 5~8p |
| 비중 변경 | 전 자산 검토 | 변경 자산만 |
| 시간 소요 | 30~60분 | 5~15분 |

## 출력

- `주간메모/W{n}_emergency_{event}_{date}.md` — 비상 메모
- (선택) PDF
- 사용자에게: 변경 자산 + 사유 + HTS 입력 가이드
