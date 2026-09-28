---
name: gaps-status
description: GAPS 현재 상태 빠른 요약. 현재 비중, 누적 성과, 비중 변경 횟수, 다음 매크로 이벤트, 컷오프 위험 체크. 1분 안에 전체 상황 파악할 때 사용.
when_to_use: "GAPS 상태", "현재 비중", "지금 어떤 상황", "GAPS 요약", "컷오프 체크"
allowed-tools: Read, Bash, Glob
---

# GAPS 현재 상태 — 1분 요약

지금 GAPS 운용 상태를 빠르게 파악한다.

## 실행 순서

### 1단계: 현재 비중 (가장 최근 메모)

```!
ls -t "C:/Users/hsh/Desktop/DB GAPS 대회/주간메모/" | grep "^W" | head -1
```

가장 최근 주간 메모를 읽어 현재 비중 추출.

### 2단계: 비중 변경 이력

```!
ls "C:/Users/hsh/Desktop/DB GAPS 대회/주간메모/" | grep -E "^W[0-9]+_" | wc -l
```

변경 횟수 카운터:
- 사용된 횟수: N
- 한도: ? (사전설명회 후 확정)
- 남은 횟수: ?

### 3단계: 누적 성과

```bash
cd "C:/Users/hsh/Desktop/DB GAPS 대회/quant_analysis"
python -c "
import json
from pathlib import Path
results = list(Path('.').glob('kis_integrated_result*.json'))
if results:
    latest = max(results, key=lambda p: p.stat().st_mtime)
    with open(latest, encoding='utf-8') as f:
        data = json.load(f)
    print('최근 분석:', data.get('as_of'))
    print('위험자산:', f\"{data.get('risk_total', 0):.2f}%\")
    print('변동성:', f\"{data.get('expected_vol', 0)*100:.2f}%\")
"
```

### 4단계: 다음 매크로 이벤트

WebSearch로 다음 1~2주 캘린더 빠르게 확인:
- FOMC, CPI, 한은 금통위, 잭슨홀
- 한국 통계청 발표
- 어닝 시즌

### 5단계: 컷오프 위험 체크

| 항목 | 상태 |
|---|---|
| 이번 달 비중 변경 (월 1회 의무) | ✓ / ✗ |
| 이번 달 운용보고서 제출 | ✓ / ✗ |
| 첫 매매 회전율 80% (대회 시작 후) | ✓ / N/A |
| 비중 한도 위반 | ✓ / ✗ |

## 출력 (간결한 표)

```
═══ GAPS Status — {YYYY-MM-DD} ═══

📊 현재 비중
   위험자산 합:  XX.X% (한도 70%)
   안전자산 합:  XX.X%
   가장 큰 비중: KODEX 단기채권 18%

📈 누적 성과 (대회 시작 ~ 현재)
   누적 수익률:  +X.XX%
   변동성:       X.XX%
   MDD:          -X.XX%

🔄 변경 횟수
   사용:   N회
   남은:   M회 (한도 ?회)
   주차:   대회 W{n} / 13주

📅 다음 이벤트 (1주 내)
   {date}: FOMC
   {date}: 미국 CPI
   ...

✅ 컷오프 위험 체크
   비중 변경 (월 1회):  OK
   운용보고서:          OK
   비중 제약:           OK

🎯 추천 행동
   - {다음 행동 권고}
```

## 사용 예

```
/gaps-status
```

→ 위 형식으로 현재 상태 즉시 출력. 그 외 분석 X. 빠른 점검용.

## 다른 스킬과의 관계

- 정기 주간 분석은 `/gaps-weekly` 사용
- 비상 분석은 `/gaps-emergency` 사용
- 월간 보고서는 `/gaps-monthly-report` 사용
- *현재 상태만* 빠르게 보려면 `/gaps-status`
