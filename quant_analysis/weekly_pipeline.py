# -*- coding: utf-8 -*-
"""
GAPS 주간 파이프라인 — 한 명령어로 데이터→분석→메모→PDF
사용: python weekly_pipeline.py [week_num] [year]
"""
import sys
import subprocess
from pathlib import Path

sys.stdout.reconfigure(encoding='utf-8')

BASE = Path(__file__).parent
ROOT = BASE.parent
MEMO_DIR = ROOT / "주간메모"


def step(name, cmd, cwd=None):
    print()
    print("=" * 70)
    print(f"  {name}")
    print("=" * 70)
    result = subprocess.run(cmd, cwd=cwd or BASE, shell=False,
                            env={**__import__('os').environ, 'PYTHONIOENCODING': 'utf-8'})
    if result.returncode != 0:
        print(f"\n  [실패] {name} (exit {result.returncode})")
        sys.exit(1)


def main():
    week = int(sys.argv[1]) if len(sys.argv) > 1 else 19
    year = int(sys.argv[2]) if len(sys.argv) > 2 else 2026

    macro_file = BASE / "macro_inputs" / f"W{week}_{year}.py"
    if not macro_file.exists():
        print(f"[ERROR] 매크로 입력 파일 없음: {macro_file}")
        print(f"        macro_inputs/W{week-1}_{year}.py 복사해서 만드세요")
        sys.exit(1)

    print(f"\nGAPS 주간 파이프라인 — W{week} {year}")
    print(f"  매크로 입력: {macro_file.name}")

    # 1. KIS 통합 분석 (정량 + 정성 결합)
    step("1단계: KIS API 데이터 + 정량/정성 통합 분석",
         [sys.executable, "run_kis_integrated.py"])

    # 2. 메모 마크다운 생성
    step("2단계: 메모 마크다운 자동 생성",
         [sys.executable, "generate_memo.py", str(week), str(year)])

    # 3. PDF 빌드
    step("3단계: PDF 빌드",
         [sys.executable, "build_memo.py"], cwd=MEMO_DIR)

    print()
    print("=" * 70)
    print(f"  ✓ 완료 — W{week} 메모 PDF 생성 완료")
    print("=" * 70)
    print(f"  결과 위치: {MEMO_DIR}")


if __name__ == "__main__":
    main()
