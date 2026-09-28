# -*- coding: utf-8 -*-
"""
GAPS v2 파이프라인 — 부서장 + 7 직원 + 정량팀 결과 통합 메모.

호출 순서 (Claude Code 세션 /gaps-weekly-v2 슬래시 명령 안에서):
  Phase 1: 정량팀 (이 스크립트의 first part)
  Phase 2: 직원 7명 (Task tool 병렬)
  Phase 3: 부서장 (Task tool)
  Phase 4: 이 스크립트의 build_memo() → PDF

CLI:
  python run_new_pipeline_v2.py <week> <year>  → Phase 1 + Phase 4
  python run_new_pipeline_v2.py memo <week> <year>  → Phase 4만 (메모/PDF만)
"""
from __future__ import annotations
import json
import re
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd

# LLM 산출 JSON에 가끔 +0.5 같은 비표준 표기가 섞임 → JSON spec 위반
# etf_quant_evaluator._fix_json_pluses() 와 동일 regex
_JSON_PLUS_RE = re.compile(r'(:\s*)\+(\d)')

ROOT       = Path(r"C:\Users\hsh\Desktop\DB GAPS 대회")
QUANT      = ROOT / "quant_analysis"
AGENT_OUT  = ROOT / "agent_outputs"
MEMO_DIR   = ROOT / "주간메모"

AGENT_NAMES = [
    "gaps-domestic-equity-analyst",
    "gaps-international-equity-analyst",
    "gaps-bond-analyst",
    "gaps-fx-commodity-analyst",
    "gaps-macro-strategist",
    "gaps-risk-sentiment-analyst",
    "gaps-event-calendar-analyst",
]

# ============================================================
# Phase 1: 정량팀
# ============================================================
def run_quant_team(week: int, year: int):
    """L1 + L2 + L3 + L4 정량팀 실행."""
    sys.path.insert(0, str(QUANT))
    from macro_signals import collect_all
    from scoring_layer import score_all
    from ensemble_weights import build_category_price_panel, ensemble_weights
    from qp_constraints import project_to_gaps_constraints

    print("=" * 70)
    print(f"Phase 1: 정량팀 — W{week} ({year})")
    print("=" * 70)

    # macro_inputs 동적 로드 (BL views)
    bl_views = None
    sys.path.insert(0, str(QUANT / "macro_inputs"))
    try:
        mod_name = f"W{week}_{year}"
        mod = __import__(mod_name)
        if hasattr(mod, "get_bl_views"):
            bl_views = mod.get_bl_views()
            print(f"✓ BL views 로드: {mod_name}")
    except Exception as e:
        print(f"⚠ BL views 미로드: {e}")

    signals = collect_all()
    score_df, _ = score_all(signals)
    panel = build_category_price_panel(signals)

    # 5모델 (EW 제외, 1/5씩)
    baseline, breakdown = ensemble_weights(
        panel, score_df, tilt_strength=0.30,
        bl_views=bl_views,
        model_weights={"EW": 0.0, "InvVol": 0.20, "MinVar": 0.20,
                        "HRP": 0.20, "MDP": 0.20, "BL": 0.20},
    )

    projected = project_to_gaps_constraints(baseline, is_first_trade=True)

    # 저장
    score_df.to_csv(QUANT / f"category_scores_W{week}.csv",
                    index=False, encoding="utf-8-sig")
    projected.to_frame("weight").to_csv(
        QUANT / f"qp_weights_W{week}.csv", encoding="utf-8-sig")
    breakdown.to_csv(QUANT / f"ensemble_breakdown_W{week}.csv",
                      encoding="utf-8-sig")

    print(f"✓ category_scores_W{week}.csv")
    print(f"✓ qp_weights_W{week}.csv")
    print(f"✓ ensemble_breakdown_W{week}.csv")
    print()


# ============================================================
# Phase 4: 메모 통합 + PDF
# ============================================================
def load_agent_jsons(week: int) -> dict:
    """직원 7 + 부서장 1 JSON 로드. +0.5 같은 LLM JSON 비표준 표기 자동 보정."""
    out = {}
    for name in AGENT_NAMES + ["gaps-decision-maker"]:
        p = AGENT_OUT / f"{name}_W{week}.json"
        if p.exists():
            try:
                raw = p.read_text(encoding="utf-8")
                fixed = _JSON_PLUS_RE.sub(r'\1\2', raw)
                if fixed != raw:
                    p.write_text(fixed, encoding="utf-8")
                    print(f"  · {p.name} +N 표기 자동 보정")
                out[name] = json.loads(fixed)
            except Exception as e:
                print(f"⚠ {p.name} 파싱 실패: {e}")
                out[name] = None
        else:
            out[name] = None
            print(f"⚠ {p.name} 없음")
    return out


def load_agent_reports(week: int) -> dict:
    """직원 7 + 부서장 1 markdown 리포트 로드."""
    out = {}
    for name in AGENT_NAMES + ["gaps-decision-maker"]:
        p = AGENT_OUT / f"{name}_W{week}_report.md"
        if p.exists():
            out[name] = p.read_text(encoding="utf-8")
        else:
            out[name] = None
    return out


def _floor_weights(df, col, floor: float = 2.0):
    """개별 비중 floor% 미만(dust) 제거 후 같은 카테고리 내 비례 재분배 + 합계 100 보정.
    사용자 요청: floor% 미만 자산은 투자하지 않고 비중 높은 종목으로 합친다."""
    w = df[col].astype(float).copy()
    for cat in df["category"].unique():
        idx = df.index[df["category"] == cat]
        cw = w.loc[idx]
        active = cw[cw >= floor]
        drop = cw[(cw > 0) & (cw < floor)]
        if len(drop) == 0:
            continue
        if active.sum() > 0:
            # 같은 카테고리 내 floor 이상 종목에 비례 재분배
            w.loc[active.index] = active + drop.sum() * (active / active.sum())
            w.loc[drop.index] = 0.0
        else:
            # 카테고리에 floor 이상이 하나도 없음 → 최대 종목 1개로 통합 (그 합도 floor 미만이면 카테고리 제거)
            keep = cw.idxmax()
            w.loc[idx] = 0.0
            if cw.sum() >= floor:
                w.loc[keep] = cw.sum()
    tot = w.sum()  # 제거분만큼 합<100 → 아래 보정이 *상향* 스케일 → floor 재위반 없음
    if tot > 0:
        w = w * (100.0 / tot)
    return w


_RISKY_CATS = {"국내주식_지수", "국내주식_섹터", "해외주식_지수", "해외주식_섹터", "FX 및 원자재"}


def _enforce_risky_cap(df, col, cap: float = 70.0):
    """GAPS 룰: 위험자산 합 ≤ cap%. 후처리(재분배/재정규화)가 캡을 넘기면 위험군을 비례 축소,
    초과분을 안전자산에 비례 재분배. cap 이하면 무변경(=Balanced 보존)."""
    w = df[col].astype(float).copy()
    rmask = df["category"].isin(_RISKY_CATS)
    rsum = w[rmask].sum()
    if rsum <= cap + 1e-9 or rsum <= 0:
        return w
    excess = rsum - cap
    w.loc[w.index[rmask]] = w[rmask] * (cap / rsum)
    safe_idx = w.index[~rmask]
    ssum = w[safe_idx].sum()
    if ssum > 0:
        w.loc[safe_idx] = w[safe_idx] + excess * (w[safe_idx] / ssum)
    return w


_GAPS_CAPS = {"국내주식_지수": 30, "국내주식_섹터": 15, "해외주식_지수": 30, "해외주식_섹터": 10,
              "FX 및 원자재": 20, "국내채권_종합": 50, "국내채권_회사채": 30,
              "해외채권_종합": 50, "해외채권_회사채": 30, "금리연계형/초단기채권": 50}


def _enforce_gaps_caps(df, col, sink_cat: str = "금리연계형/초단기채권"):
    """카테고리별 GAPS 한도 초과분을 잘라 dry powder(금리연계)로 이전. 재정규화가 캡을 미세 초과시킨 것 보정."""
    w = df[col].astype(float).copy()
    overflow = 0.0
    for cat, cap in _GAPS_CAPS.items():
        idx = df.index[df["category"] == cat]
        csum = w[idx].sum()
        if csum > cap + 1e-9 and csum > 0:
            w.loc[idx] = w[idx] * (cap / csum)
            overflow += (csum - cap)
    if overflow > 1e-9:
        sink = df.index[df["category"] == sink_cat]
        base = w[sink]
        if base.sum() > 0:
            w.loc[sink] = base + overflow * (base / base.sum())
        elif len(sink) > 0:
            w.loc[sink] = base + overflow / len(sink)
    return w


def _redeploy_cash(df):
    """literal 현금(CASH) 제거 → 금리연계형/초단기채권(MMF·CD·SOFR = *수익 나는* 현금등가물)에 재배분.
    사용자 요청: 0% 수익 현금 대신 동일 유동성·이자 발생 자산으로 dry powder 유지."""
    code = df["code"].astype(str).str.upper()
    is_cash = (code == "CASH") | (df["category"].astype(str) == "현금")
    if not is_cash.any():
        return df
    sink = df.index[(df["category"].astype(str) == "금리연계형/초단기채권") & (~is_cash)]
    for col in ["defensive_pct", "balanced_pct", "aggressive_pct"]:
        if col not in df.columns:
            continue
        amt = df.loc[is_cash, col].sum()
        df.loc[is_cash, col] = 0.0
        if amt <= 0 or len(sink) == 0:
            continue
        base = df.loc[sink, col]
        if base.sum() > 0:
            df.loc[sink, col] = base + amt * (base / base.sum())
        else:
            df.loc[sink, col] = base + amt / len(sink)
    return df.loc[~is_cash].reset_index(drop=True)


def _analyst_brief(report_md, json_obj, max_chars: int = 700) -> str:
    """분석가 리포트에서 *핵심 요약*만 추출 (전문 대신 — 가독성). 전문은 agent_outputs/*_report.md 보존."""
    import re

    def _cap(t: str) -> str:
        t = t.strip()
        return (t[:max_chars].rstrip() + " …") if len(t) > max_chars else t

    # 1) JSON: 우선순위 키 중 *문자열* 값
    if isinstance(json_obj, dict):
        for k in ("summary", "key_message", "핵심메시지", "headline", "conclusion",
                  "tactical_recommendation", "calendar_summary"):
            v = json_obj.get(k)
            if isinstance(v, str) and len(v.strip()) > 15:
                return _cap(v)
    # 2) markdown: 핵심/요약/결론/부서장/판정 헤더 섹션
    if report_md:
        lines = report_md.splitlines()
        kw = ("부서장에게", "핵심 메시지", "핵심 메세지", "핵심 판정", "핵심 결론",
              "핵심 구도", "요약", "결론", "종합 진단")
        start = None
        for i, ln in enumerate(lines):
            if re.match(r"^#{2,4}\s", ln) and any(k in ln for k in kw):
                start = i
                break
        if start is not None:
            buf = []
            for ln in lines[start + 1:]:
                if re.match(r"^#{1,4}\s", ln):  # 다음 헤더서 중단
                    break
                buf.append(ln)
            txt = "\n".join(buf).strip()
            if txt:
                return _cap(txt)
        # 3) 최후: 제목 다음 첫 비어있지 않은 문단
        for ln in lines:
            if ln.strip() and not ln.startswith("#") and not ln.startswith(">"):
                return _cap(ln)
    return "(핵심 요약 추출 불가 — 전문은 agent_outputs 참조)"


def _event_briefing(jsons, max_events: int = 9) -> list:
    """이벤트 캘린더 분석가 JSON → 1페이지 이벤트 브리핑 (고·최고 충격만). AI 가늠자 강조."""
    ev = jsons.get("gaps-event-calendar-analyst")
    if not isinstance(ev, dict):
        return []

    def _short(t, n: int = 60) -> str:
        if not isinstance(t, str):
            return ""
        t = t.strip()
        for sep in ("→", ".", "。"):
            if sep in t:
                t = t.split(sep)[0].strip()
                break
        return (t[:n].rstrip() + "…") if len(t) > n else t

    MARK = {"very_high": "🔴최고", "high": "🟠고", "medium": "🟡중"}
    rows, lows, hi = [], [], []
    for bucket, label in [("events_this_week", "이번주"), ("events_next_week", "다음주")]:
        for e in (ev.get(bucket) or []):
            if not isinstance(e, dict):
                continue
            imp = str(e.get("expected_impact", "")).lower()
            if imp in MARK:  # very_high/high/medium → 표
                rows.append(f"| {label} · {e.get('date','')} | {e.get('event','')} | {MARK[imp]} |")
                if "very" in imp:
                    hi.append(f"- **{e.get('event','')}**: ▲ {_short(e.get('scenario_up',''))} / ▼ {_short(e.get('scenario_down',''))}")
            else:  # low → 한 줄 요약
                nm = str(e.get("event", "")).split("(")[0].strip()
                lows.append(f"{label} {str(e.get('date','')).split()[0]} {nm}")

    out = [
        f"# 1.5 이벤트 브리핑 — 주간 리스크 {ev.get('weekly_risk_score_0_10','?')}/10",
        "",
        "> **신규 위험비중 결정 전 핵심 데이터(CPI·어닝·FOMC) 확인** — dry powder는 무기다. "
        "AI는 *CPI(금리→테크 밸류)*·*클라우드 어닝(ORCL/ADBE = AI capex 수요 가늠자)*에 민감.",
        "",
        "| 시점·날짜 | 이벤트 | 충격 |",
        "|---|---|:---:|",
    ] + rows[:max_events]
    if lows:
        out += ["", f"**기타(낮은 충격)**: {' · '.join(lows[:8])}"]
    radar = ev.get("background_events_on_radar")
    if isinstance(radar, list) and radar:
        out += ["", "**레이더 — 다가오는 주요 이벤트**", ""]
        for e in radar:
            if isinstance(e, dict):
                im = str(e.get("expected_impact", "")).lower()
                out.append(f"- {str(e.get('date','')).split()[0]} {e.get('event','')} [{MARK.get(im, im)}]")
    if hi:
        out += ["", "**최고충격 이벤트 시나리오**", ""] + hi[:5]
    tr = ev.get("tactical_recommendation")
    if isinstance(tr, str) and len(tr) > 10:
        out += ["", f"**전술 권고 (이벤트팀)**: {tr}"]
    out += ["", "---", ""]
    return out


def build_memo(week: int, year: int) -> Path:
    """부서장 메모 + 3 모드 비교 + 직원 핵심 요약 → markdown (전문 부록 제외, 가독성 우선)."""
    today = datetime.now().strftime("%Y-%m-%d")
    week_label = f"W{week}_{today}"

    print("=" * 70)
    print(f"Phase 4: 메모 + 3 모드 + PDF — {week_label}")
    print("=" * 70)

    jsons = load_agent_jsons(week)
    reports = load_agent_reports(week)
    dm_json = jsons.get("gaps-decision-maker")
    dm_report = reports.get("gaps-decision-maker")

    if dm_json is None:
        print("⚠ 부서장 JSON 없음 — Phase 3 먼저 실행")
        return None

    # 3 모드 변환 (balanced = 부서장 그대로)
    portfolio = dm_json.get("final_etf_portfolio", [])
    df = pd.DataFrame(portfolio)[["code","name","category","weight_pct"]]
    from mode_transformer import transform_all_modes, comparison_table, MODE_CONFIGS
    result_3m = transform_all_modes(df)
    # literal 현금(CASH) 제거 → MMF/CD/SOFR(수익 나는 현금등가물)로 재배분 (사용자 요청)
    result_3m = _redeploy_cash(result_3m)
    # 후처리: 2%정리 → 위험 ≤70% → 카테고리 GAPS 캡 → 잔여 dust 정리
    for _m in ["defensive", "balanced", "aggressive"]:
        col = f"{_m}_pct"
        result_3m[col] = _floor_weights(result_3m, col, floor=2.0)
        result_3m[col] = _enforce_risky_cap(result_3m, col, cap=70.0)
        result_3m[col] = _enforce_gaps_caps(result_3m, col)
        result_3m[col] = _floor_weights(result_3m, col, floor=2.0)
    summary_3m = comparison_table(result_3m)

    # 모드별 CSV 저장 (HTS 입력용)
    for mode in ["defensive", "balanced", "aggressive"]:
        out = result_3m[["code","name","category", f"{mode}_pct"]].copy()
        out.columns = ["code","name","category","weight_pct"]
        out = out[out["weight_pct"] > 0.01].sort_values("weight_pct", ascending=False)
        csv_path = MEMO_DIR / f"final_etf_weights_W{week}_{mode}.csv"
        out.to_csv(csv_path, index=False, encoding="utf-8-sig")
        print(f"  ✓ {csv_path.name}")

    # 메모 markdown 구성
    lines = [
        f"# GAPS 주간 의사결정 메모 — W{week} ({today})",
        f"",
        f"> **부서장 결정 (Balanced) + 변형 2종 (Defensive/Aggressive)** — 사장님이 *3가지 중 선택*하시면 됩니다.",
        f"",
        f"**Universe**: 제12회 GAPS ETF 리스트 (v260509) — 188종  ",
        f"**시스템**: 정량 5모델 + 직원 7명 + 부서장 1명 (4계층 의사결정)  ",
        f"**생성일**: {today}  ",
        f"",
        f"---",
        f"",
        f"# 1. 3 모드 요약 비교",
        f"",
    ]
    s = summary_3m
    lines += [
        f"| 모드 | 위험 | 안전 | AI | 단기/MMF | 신생ETF | Max | ETF수 |",
        f"|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    # summary_3m 값은 이미 백분율 단위 (mode_summary가 weight_pct 합산)
    for _, row in s.iterrows():
        lines.append(
            f"| {row['mode']} | {row['risky']:.1f}% | {row['safe']:.1f}% | "
            f"{row['ai']:.1f}% | {row['short_safe']:.1f}% | "
            f"{row['new_etf']:.1f}% | {row['max_etf']:.1f}% | {row['n_etfs']} |"
        )
    lines += [f"", f"각 모드 설명:"]
    for mode in ["defensive","balanced","aggressive"]:
        cfg = MODE_CONFIGS[mode]
        lines.append(f"- **{cfg['label']}**: {cfg['description']}")
    lines += [f"", f"---", f""]

    # 1.5 이벤트 브리핑 (1페이지) — 3모드 요약 직후 prominent 배치
    lines += _event_briefing(jsons)

    # 2. ETF 비중표 — 자산군별 그룹 (가독성)
    CAT_ORDER = ["국내주식_지수", "국내주식_섹터", "해외주식_지수", "해외주식_섹터", "FX 및 원자재",
                 "국내채권_종합", "국내채권_회사채", "해외채권_종합", "해외채권_회사채", "금리연계형/초단기채권"]
    present = [c for c in CAT_ORDER if c in set(result_3m["category"])]
    for c in result_3m["category"].unique():
        if c not in present:
            present.append(c)
    lines += [f"# 2. ETF 비중표 — 자산군별 (3 모드)", f"", f"> 자산군별로 묶음. 각 줄 = 🛡안전 / ⚖보통 / ⚔공격 비중(%). 개별 2% 미만은 같은 자산군 상위 종목에 재분배됨.", f""]
    for cat in present:
        sub = result_3m[result_3m["category"] == cat]
        sub = sub[(sub["defensive_pct"] > 0.01) | (sub["balanced_pct"] > 0.01) | (sub["aggressive_pct"] > 0.01)]
        if len(sub) == 0:
            continue
        sub = sub.sort_values("balanced_pct", ascending=False)
        d, b, a = sub["defensive_pct"].sum(), sub["balanced_pct"].sum(), sub["aggressive_pct"].sum()
        lines += [
            f"### {cat}  —  소계 🛡{d:.1f} / ⚖{b:.1f} / ⚔{a:.1f} %",
            f"",
            f"| 코드 | 종목 | 🛡 안전 | ⚖ 보통 | ⚔ 공격 |",
            f"|---|---|---:|---:|---:|",
        ]
        for _, row in sub.iterrows():
            lines.append(
                f"| {row['code']} | {row['name']} | "
                f"{row['defensive_pct']:.1f}% | {row['balanced_pct']:.1f}% | {row['aggressive_pct']:.1f}% |"
            )
        lines += [f""]
    risky_cats = {"국내주식_지수", "국내주식_섹터", "해외주식_지수", "해외주식_섹터", "FX 및 원자재"}
    rmask = result_3m["category"].isin(risky_cats)
    lines += [
        f"**위험자산 합**: 🛡{result_3m.loc[rmask,'defensive_pct'].sum():.1f} / ⚖{result_3m.loc[rmask,'balanced_pct'].sum():.1f} / ⚔{result_3m.loc[rmask,'aggressive_pct'].sum():.1f} %　|　"
        f"**총합**: 🛡{result_3m['defensive_pct'].sum():.1f} / ⚖{result_3m['balanced_pct'].sum():.1f} / ⚔{result_3m['aggressive_pct'].sum():.1f} %",
        f"",
        f"⚠ **HTS 입력용 CSV** (모드별 별도 파일):",
        f"- `주간메모/final_etf_weights_W{week}_defensive.csv`",
        f"- `주간메모/final_etf_weights_W{week}_balanced.csv`",
        f"- `주간메모/final_etf_weights_W{week}_aggressive.csv`",
        f"",
        f"---",
        f"",
    ]

    # 부서장 의사결정 사유 (balanced 기준)
    lines += [
        f"# 3. 부서장 의사결정 사유 (Balanced 기준)",
        f"",
        f"> 아래는 *부서장이 산출한 balanced 모드*의 reasoning. defensive/aggressive는 *수학적 변환*으로 도출.",
        f"> ",
        f"> ⚠ **수치 주의**: 아래 서술 중 일부(예: literal 현금 비중, 2% 미만 종목)는 *부서장 원안* 기준입니다. "
        f"§2 최종 비중표는 빌더 후처리(① literal 현금 → MMF/CD 재배분, ② 개별 2% 미만 → 같은 자산군 재분배)를 반영한 **최종본**입니다. "
        f"서술과 표가 다르면 **§2 표가 최종**. (다음 사이클부터는 부서장이 이 규칙대로 산출해 불일치 해소 예정)",
        f"",
    ]
    if dm_report:
        lines += [dm_report, ""]

    # 부록: 직원 7명 *핵심 요약만* (전문 X — 가독성. 전문은 agent_outputs/*_report.md)
    lines += [
        f"",
        f"---",
        f"",
        f"# 부록: 직원 7명 핵심 요약",
        f"",
        f"각 직원의 핵심 메시지만 수록 (전문 아님). 전문 리포트는 `agent_outputs/gaps-*_W{week}_report.md` 참조.",
        f"",
    ]
    for name in AGENT_NAMES:
        brief = _analyst_brief(reports.get(name), jsons.get(name))
        short = name.replace("gaps-", "").replace("-", " ")
        lines += [
            f"**{short}**",
            f"",
            brief,
            f"",
        ]

    # 저장
    MEMO_DIR.mkdir(exist_ok=True)
    md_path = MEMO_DIR / f"{week_label}.md"
    md_path.write_text("\n".join(lines), encoding="utf-8")
    print(f"✓ {md_path}")

    # PDF 빌드
    try:
        sys.path.insert(0, str(MEMO_DIR))
        from build_memo import build_memo as md_to_pdf
        md_to_pdf(md_path)
        pdf_path = md_path.with_suffix(".pdf")
        print(f"✓ {pdf_path}")
    except Exception as e:
        print(f"⚠ PDF 변환 실패: {e}")
        print(f"   markdown은 정상 생성됨: {md_path}")

    return md_path


# ============================================================
# CLI
# ============================================================
def main():
    args = sys.argv[1:]
    if not args:
        # default: 최근 주차
        week = int(datetime.now().strftime("%V"))  # ISO week
        year = datetime.now().year
        mode = "full"
    elif args[0] == "memo":
        week = int(args[1]) if len(args) > 1 else int(datetime.now().strftime("%V"))
        year = int(args[2]) if len(args) > 2 else datetime.now().year
        mode = "memo"
    else:
        week = int(args[0])
        year = int(args[1]) if len(args) > 1 else 2026
        mode = "full"

    if mode == "full":
        run_quant_team(week, year)
        print()
        print("=" * 70)
        print(f"Phase 2 안내: Claude Code 세션에서 다음 7개 Task 병렬 호출하세요:")
        print("=" * 70)
        for name in AGENT_NAMES:
            print(f'  Task(subagent_type="{name}", prompt="W{week} 분석")')
        print()
        print(f"Phase 3: 직원 7명 완료 후 부서장 호출:")
        print(f'  Task(subagent_type="gaps-decision-maker", prompt="W{week} 최종 의사결정")')
        print()
        print(f"Phase 4: 부서장 완료 후 다시 이 스크립트 호출:")
        print(f"  python run_new_pipeline_v2.py memo {week} {year}")
    elif mode == "memo":
        build_memo(week, year)


if __name__ == "__main__":
    main()
