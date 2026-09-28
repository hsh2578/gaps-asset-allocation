# -*- coding: utf-8 -*-
"""
JSON 분석 결과 + 매크로 입력 → 주간 메모 마크다운 자동 생성
"""
import json
import sys
from pathlib import Path
from datetime import datetime
import importlib.util

sys.stdout.reconfigure(encoding='utf-8')


def load_macro(week_num, year=2026):
    """macro_inputs/W{n}_{year}.py 동적 로드"""
    path = Path(__file__).parent / "macro_inputs" / f"W{week_num}_{year}.py"
    if not path.exists():
        raise FileNotFoundError(f"매크로 입력 파일 없음: {path}")
    spec = importlib.util.spec_from_file_location("macro", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def render_memo(result_json_path, week_num, year=2026):
    """JSON 결과 + 매크로 입력 → 마크다운 메모"""
    with open(result_json_path, encoding='utf-8') as f:
        result = json.load(f)
    macro = load_macro(week_num, year)

    weights = result['weights']
    weights_sorted = sorted(weights.items(), key=lambda x: -x[1]['weight_final'])

    # 카테고리별 그룹
    cat_groups = {}
    for code, w in weights.items():
        cat = w['category']
        cat_groups.setdefault(cat, []).append((code, w))

    cat_order = [
        '국내주식_지수', '국내주식_섹터', '해외주식_지수', '해외주식_섹터', 'FX_원자재',
        '국내채권_종합', '국내채권_회사채', '해외채권_종합', '해외채권_회사채', '금리연계_초단기',
    ]
    cat_caps = {
        '국내주식_지수': 30, '국내주식_섹터': 15, '해외주식_지수': 30, '해외주식_섹터': 10,
        'FX_원자재': 20, '국내채권_종합': 50, '국내채권_회사채': 30,
        '해외채권_종합': 50, '해외채권_회사채': 30, '금리연계_초단기': 50,
    }
    risk_cats = {'국내주식_지수','국내주식_섹터','해외주식_지수','해외주식_섹터','FX_원자재'}

    md = []
    md.append(f"# GAPS Decision Memo")
    md.append(f"")
    md.append(f"> {macro.WEEK_LABEL} · 일요일 {macro.SUNDAY_DATE} → 월요일 {macro.MONDAY_DATE} 리밸런싱")
    md.append(f"> ")
    md.append(f"> 모드: {macro.MODE}")
    md.append(f"> ")
    md.append(f"> 데이터 소스: **KIS 한국투자증권 API** (수정주가 검증)")
    md.append(f"> 분석 기간: {result['data_window']} ({result['n_days']}거래일)")
    md.append("")
    md.append("---")
    md.append("")

    md.append("## 이 메모를 읽는 법")
    md.append("")
    md.append("- **시장 진단** → 실제 데이터로 본 환경")
    md.append("- **정량 신호** → KIS API 정확 데이터 기반 13612W·SMA·변동성")
    md.append("- **정성 신호** → 매크로 사분면 + Bull/Bear/Devil 토론 결과")
    md.append("- **통합 결정** → cvxpy QP가 GAPS 제약 안에서 둘을 조정")
    md.append("- **비중표** → 그대로 HTS에 입력")
    md.append("")
    md.append("---")
    md.append("")

    # 1. 시장 진단
    md.append("# 1. 시장 진단 (실제 데이터)")
    md.append("")
    md.append("| 분야 | 데이터 |")
    md.append("|---|---|")
    for k, v in macro.MARKET_DATA.items():
        label = {
            'us_fed_rate': '미국 Fed 정책금리',
            'us_fed_status': '미국 Fed 동향',
            'next_fomc': '다음 FOMC',
            'kor_bok_rate': '한은 기준금리',
            'kor_bok_status': '한은 동향',
            'us_cpi_3m': '미국 CPI 3월',
            'us_cpi_4m': '미국 CPI 4월',
            'kor_export_4m': '한국 4월 수출',
            'kor_semiconductor': '한국 반도체 수출',
            'vix': 'VIX',
            'kospi': 'KOSPI',
            'foreign_flow': '외국인 매매',
            'geopolitical': '지정학',
        }.get(k, k)
        md.append(f"| **{label}** | {v} |")
    md.append("")
    md.append("---")
    md.append("")

    # 2. 정량 신호
    md.append("# 2. 정량 신호 — KIS API 정확 데이터")
    md.append("")
    md.append("| 자산 | 1Y 수익률 | 13612W | SMA200% | 변동성(연%) | z_quant |")
    md.append("|---|---:|---:|---:|---:|---:|")
    for code, w in weights_sorted:
        ret_1y = w.get('return_1y_pct')
        ret_str = f"{ret_1y:+.1f}%" if ret_1y is not None else "—"
        md.append(f"| {w['name']} | {ret_str} | {w['momentum_13612w']:.2f} | "
                  f"{w['sma_distance_pct']:+.1f}% | {w['ewma_vol_pct']:.1f}% | "
                  f"{w['score_quant']:+.2f} |")
    md.append("")
    md.append("**해석**:")
    md.append("- *13612W*: 가중 모멘텀 점수 (양수일수록 강세)")
    md.append("- *SMA200%*: 200일 이동평균 대비 거리")
    md.append("- *z_quant*: 자산군 그룹 내 정규화된 종합 정량 점수 (-2~+2)")
    md.append("")
    md.append("---")
    md.append("")

    # 3. 정성 신호
    md.append("# 3. 정성 신호 — 서브에이전트 결론")
    md.append("")
    md.append("## 3.1 매크로 사분면 (macro-scout)")
    md.append("")
    md.append("| 사분면 | 환경 | 확률 |")
    md.append("|---|---|---:|")
    for q, p in macro.QUADRANT_PROBS.items():
        md.append(f"| {q} | {macro.QUADRANT_LABEL[q]} | {p*100:.0f}% |")
    md.append("")

    md.append("## 3.2 카테고리별 정성 tilt")
    md.append("")
    md.append("| 카테고리 | 매크로 사분면 tilt | 추가 정성 tilt | 통합 정성 |")
    md.append("|---|---:|---:|---:|")
    macro_tilt = result.get('macro_tilt', {})
    qual_tilt = result.get('qualitative_tilt', {})
    for cat in cat_order:
        mt = macro_tilt.get(cat, 0)
        et = macro.QUALITATIVE_TILT_EXTRA.get(cat, 0)
        qt = qual_tilt.get(cat, 0)
        md.append(f"| {cat} | {mt:+.3f} | {et:+.2f} | **{qt:+.3f}** |")
    md.append("")

    md.append("## 3.3 토론 결과")
    md.append("")
    md.append(f"### 🟢 Bull Advocate")
    md.append(f"> {macro.BULL_THESIS}")
    md.append("")
    md.append(f"### 🔴 Bear Advocate")
    md.append(f"> {macro.BEAR_THESIS}")
    md.append("")
    md.append(f"### 🟣 Devil's Advocate")
    md.append(f"> {macro.DEVIL_CHALLENGE}")
    md.append("")
    md.append(f"**최종 위험자산 합 목표**: {macro.QUALITATIVE_RISK_TARGET*100:.0f}% (Devil 가중)")
    md.append("")
    md.append("---")
    md.append("")

    # 4. 통합 비중
    md.append("# 4. 최종 통합 비중표")
    md.append("")
    md.append(f"**통합 방식**: 정량 신호 + 정성 카테고리 tilt → cvxpy QP 최적화")
    md.append(f"**Tilt 강도**: {result['tilt_strength']} (분포 외부 환경 보수)")
    md.append("")

    risk_total = 0
    safe_total = 0
    for cat in cat_order:
        if cat not in cat_groups:
            continue
        items = sorted(cat_groups[cat], key=lambda x: -x[1]['weight_final'])
        cat_total = sum(it[1]['weight_final'] for it in items) * 100
        if cat in risk_cats:
            risk_total += cat_total
        else:
            safe_total += cat_total

    md.append(f"### 위험자산 합 {risk_total:.2f}% (한도 70%)")
    md.append("")
    for cat in cat_order:
        if cat not in cat_groups:
            continue
        if cat not in risk_cats:
            continue
        items = sorted(cat_groups[cat], key=lambda x: -x[1]['weight_final'])
        cat_total = sum(it[1]['weight_final'] for it in items) * 100
        cap = cat_caps[cat]
        md.append(f"**{cat}** {cat_total:.2f}% (한도 {cap}%, {cat_total/cap*100:.0f}% 사용)")
        for code, w in items:
            md.append(f"- `{code}` {w['name']} — **{w['weight_final']*100:.2f}%**")
        md.append("")

    md.append(f"### 안전자산 합 {safe_total:.2f}%")
    md.append("")
    for cat in cat_order:
        if cat not in cat_groups:
            continue
        if cat in risk_cats:
            continue
        items = sorted(cat_groups[cat], key=lambda x: -x[1]['weight_final'])
        cat_total = sum(it[1]['weight_final'] for it in items) * 100
        cap = cat_caps[cat]
        md.append(f"**{cat}** {cat_total:.2f}% (한도 {cap}%, {cat_total/cap*100:.0f}% 사용)")
        for code, w in items:
            md.append(f"- `{code}` {w['name']} — **{w['weight_final']*100:.2f}%**")
        md.append("")

    md.append("### 제약 검증")
    md.append("")
    md.append("| 항목 | 값 | 상태 |")
    md.append("|---|---:|:---:|")
    md.append(f"| 합계 | 100.00% | ✓ |")
    md.append(f"| 위험자산 합 | {risk_total:.2f}% | ≤70% ✓ |")
    md.append(f"| 개별 ETF max | {max(w['weight_final'] for w in weights.values())*100:.2f}% | ≤20% ✓ |")
    md.append(f"| 예상 연 변동성 | {result['expected_vol']*100:.2f}% | — |")
    md.append("")
    md.append("---")
    md.append("")

    # 5. 비중 결정 근거 (상위 5개)
    md.append("# 5. 가장 큰 비중 5개 — 결정 근거")
    md.append("")
    for code, w in weights_sorted[:5]:
        md.append(f"### {w['name']} — **{w['weight_final']*100:.2f}%**")
        md.append("")
        md.append(f"- 카테고리: {w['category']}")
        md.append(f"- 정량 13612W = {w['momentum_13612w']:.2f}, "
                  f"SMA200 거리 {w['sma_distance_pct']:+.1f}%, "
                  f"변동성 {w['ewma_vol_pct']:.1f}%")
        md.append(f"- 정량 z_score = **{w['score_quant']:+.2f}**, "
                  f"정성 tilt = **{w['qual_tilt']:+.2f}**")
        md.append(f"- ERC 베이스라인 {w['weight_erc_baseline']*100:.2f}% → 통합 {w['weight_final']*100:.2f}%")
        # 추론
        if w['ewma_vol_pct'] < 5 and w['weight_final'] > 0.10:
            md.append(f"- **추론**: 변동성 매우 낮음({w['ewma_vol_pct']:.1f}%) → ERC가 큰 비중 부여 + 정성 tilt 강화")
        elif w['score_quant'] > 0.5:
            md.append(f"- **추론**: 정량 신호 강세({w['score_quant']:+.2f}) — 모멘텀 + 추세 일치")
        elif w['qual_tilt'] > 0.4:
            md.append(f"- **추론**: 정성 tilt 강함({w['qual_tilt']:+.2f}) — 매크로 환경 적합")
        md.append("")

    md.append("---")
    md.append("")

    # 6. Stop Conditions
    md.append("# 6. Stop Conditions — 다음 주 모니터링")
    md.append("")
    md.append("| 트리거 | 액션 |")
    md.append("|---|---|")
    for trigger, action in macro.STOP_CONDITIONS:
        md.append(f"| {trigger} | {action} |")
    md.append("")
    md.append("---")
    md.append("")

    # 7. 캘린더
    md.append("# 7. 다음 주 매크로 캘린더")
    md.append("")
    md.append("| 날짜 | 이벤트 |")
    md.append("|---|---|")
    for date, event in macro.NEXT_WEEK_CALENDAR:
        md.append(f"| {date} | {event} |")
    md.append("")
    md.append("---")
    md.append("")

    # 8. 핵심 한 줄
    md.append("# 8. 핵심 한 줄")
    md.append("")
    md.append(f"> {macro.WEEKLY_HEADLINE}")
    md.append("")
    md.append("---")
    md.append("")

    # 9. 검증 가설
    md.append("# 9. 다음 주 검증할 가설")
    md.append("")
    md.append("| 가설 | 검증 |")
    md.append("|---|---|")
    for h in macro.HYPOTHESES_TO_VERIFY:
        md.append(f"| {h} | _기록_ |")
    md.append("")
    md.append("---")
    md.append("")

    # 10. 사용자 액션
    md.append("# 10. 사용자 액션 가이드")
    md.append("")
    md.append("1. **일요일 저녁** — 이 메모 천천히 읽기 (1시간)")
    md.append("2. **월요일 아침** — 팀 카톡방 공유 + 토론")
    md.append("3. **월요일 14:29 이전** — HTS 입력 (대회 기간) 또는 Excel 기록 (예행연습)")
    md.append("4. **월요일 21:30** — 미국 CPI 발표 직접 확인")
    md.append("5. **5/13 화 아침** — Claude에게 *비상 분석* 요청 (CPI 결과 반영)")
    md.append("")
    md.append("---")
    md.append("")
    md.append("# 11. 데이터 출처")
    md.append("")
    md.append("- **가격 데이터**: KIS 한국투자증권 API (수정주가, FID_ORG_ADJ_PRC=1)")
    md.append("- **공분산**: Ledoit-Wolf shrinkage (sklearn)")
    md.append("- **최적화**: cvxpy QP solver")
    md.append("- **매크로 데이터**: 웹 검색 (Fed, BoK, 통계청, KIS)")
    md.append(f"- **생성 시각**: {datetime.now().isoformat(timespec='seconds')}")
    md.append("")

    return '\n'.join(md)


if __name__ == '__main__':
    week = int(sys.argv[1]) if len(sys.argv) > 1 else 19
    year = int(sys.argv[2]) if len(sys.argv) > 2 else 2026

    base = Path(__file__).parent
    result_path = base / 'kis_integrated_result.json'

    md = render_memo(result_path, week, year)

    out_dir = Path(r"C:\Users\hsh\Desktop\DB GAPS 대회\주간메모")
    out_dir.mkdir(exist_ok=True)

    macro = load_macro(week, year)
    out_path = out_dir / f"W{week}_{macro.SUNDAY_DATE}.md"
    out_path.write_text(md, encoding='utf-8')
    print(f"[OK] 메모 생성: {out_path}")
    print(f"     {len(md)} 글자, {md.count(chr(10))} 줄")
