---
name: gaps-monthly-report
description: GAPS 월간 운용보고서 자동 생성. DB GAPS 대회 제출 양식. 그 달의 모든 비중 변경 + 매크로 이벤트 + 성과를 종합. 매월 마지막 주 또는 월초에 사용. 컷오프(미제출) 회피 필수.
when_to_use: "월간 운용보고서", "월간 리포트", "운용보고서 작성", "DB GAPS 제출 보고서"
argument-hint: [month] [year]
allowed-tools: Read, Write, Bash, Glob, Grep
---

# GAPS 월간 운용보고서 — 자동 생성

DB GAPS 대회의 월간 운용보고서를 자동 작성한다. 미제출 시 *컷오프(탈락)* 위험 — 매월 의무.

## 입력

- `$0`: 월 (예: `6`, `7`)
- `$1`: 연도 (기본 `2026`)

## 실행 순서

### 1단계: 그 달의 모든 자료 수집

```!
ls "C:/Users/hsh/Desktop/DB GAPS 대회/주간메모/" | grep -E "W[0-9]+" | head -10
```

해당 월의:
- 모든 주간 메모 (4~5개)
- 비상 메모 (있다면)
- 비중 변경 이력
- 매크로 이벤트 발생 기록

### 2단계: 성과 계산

KIS API로 그 달의 ETF 가격 조회:
```bash
cd "C:/Users/hsh/Desktop/DB GAPS 대회/quant_analysis"
python -c "
from gaps_kis import download_universe
import sys; sys.stdout.reconfigure(encoding='utf-8')
# 월 시작일 ~ 월 마지막일 데이터로 성과 산출
"
```

계산 항목:
- 월간 수익률 (포트폴리오)
- 자산군별 기여도
- 벤치마크 (KOSPI 또는 60/40) 대비 상대 성과
- 변동성 (실현 vs 예상)
- MDD (월중 최대 낙폭)
- 샤프 비율 (월간)

### 3단계: 매크로 이벤트 매핑

그 달의 주요 이벤트와 *우리 결정의 연결*:
- FOMC 결정 → 비중 변경 했나? 결과는?
- CPI 발표 → 영향 받은 자산?
- 한은 금통위 → 채권 비중 조정?
- 지정학 사건 → 헷지 자산 작동?

### 4단계: 보고서 작성 (DB GAPS 제출 양식)

`reports/monthly_{year}_{month:02d}.md` 작성:

```markdown
# {Year}년 {Month}월 GAPS 운용보고서

## 1. 운용 개요
- 운용 기간: YYYY-MM-01 ~ YYYY-MM-DD
- 시작 비중: ...
- 종료 비중: ...
- 비중 변경 횟수: N회 (한도 X회 중)

## 2. 운용 철학 (대회 시작 시 정의)
[투자계획서의 철학 인용]

## 3. 월간 성과
- 누적 수익률: +X.XX%
- 벤치마크 대비: +/-X.XX%p
- 변동성: X.XX% (예상 X.XX% 대비)
- MDD: -X.XX%
- 샤프 비율: X.XX

## 4. 자산군별 기여도
| 카테고리 | 평균 비중 | 기여도 | 코멘트 |
|---|---|---|---|
| ... | ... | ... | ... |

## 5. 주요 비중 변경 이력
| 날짜 | 변경 자산 | 변경량 | 사유 |
|---|---|---|---|
| ... | ... | ... | ... |

## 6. 매크로 이벤트 대응
[그 달의 주요 이벤트와 우리 대응 매핑]

## 7. 다음 월 전망
[다음 달 핵심 이벤트 + 비중 가이드]

## 8. 자체 평가
- 잘한 점: ...
- 개선점: ...
- 학습한 것: ...
```

### 5단계: PDF 빌드

```bash
cd "C:/Users/hsh/Desktop/DB GAPS 대회/주간메모"
python build_memo.py ../reports/monthly_{year}_{month:02d}.md
```

### 6단계: DB GAPS 제출

PDF 파일을 DB GAPS 운용보고서 제출 페이지에 업로드.

## 컷오프 회피 체크리스트

- [ ] 월간 보고서 *기한 내 제출* (보통 익월 1주 이내)
- [ ] 비중 변경 *최소 1회* (월 1회 미만 시 컷오프)
- [ ] 모든 변경에 *사유 기록*
- [ ] 자체 평가 포함

## 출력

- `reports/monthly_{year}_{month:02d}.md` — 월간 보고서 마크다운
- `reports/monthly_{year}_{month:02d}.pdf` — PDF (제출용)
- 사용자에게: 제출 가이드
