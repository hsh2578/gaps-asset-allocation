# -*- coding: utf-8 -*-
"""
GAPS 주간 의사결정 메모 PDF 빌더
- 인자로 주간 메모 .md 파일을 받아 같은 이름의 .pdf 생성
- 공부자료의 build_pdf.py와 동일한 스타일 시스템 재사용
"""
import sys
from pathlib import Path

# 공부자료 폴더의 build_pdf 모듈 임포트 (같은 폰트·스타일·파서 재사용)
STUDY_DIR = Path(r"C:\Users\hsh\Desktop\DB GAPS 대회\공부자료")
sys.path.insert(0, str(STUDY_DIR))

from build_pdf import (
    ST, _md_to_flowables, StudyDoc,
    Paragraph, Spacer, PageBreak, HRFlowable,
    C_ACCENT, C_TITLE, cm,
)


def build_memo(md_path: Path):
    """주간 메모 .md → .pdf"""
    out_path = md_path.with_suffix('.pdf')
    text = md_path.read_text(encoding='utf-8')

    # 표지 헤더
    title = md_path.stem.replace('_', ' · ')
    cover = [
        Spacer(1, 1*cm),
        Paragraph('DB GAPS 주간 의사결정 메모', ST['CoverSub']),
        Spacer(1, 0.4*cm),
        Paragraph(title, ST['H1']),
        HRFlowable(color=C_ACCENT, thickness=2, width='100%'),
        Spacer(1, 0.6*cm),
    ]

    # 본문
    body = _md_to_flowables(text)

    story = cover + body

    doc = StudyDoc(str(out_path))
    doc.multiBuild(story)
    print(f'[OK] PDF 생성: {out_path}')
    print(f'     크기: {out_path.stat().st_size/1024:.1f} KB')


if __name__ == '__main__':
    if len(sys.argv) > 1:
        path = Path(sys.argv[1])
    else:
        # 기본: 디렉터리 내 가장 최근 .md
        memos_dir = Path(r"C:\Users\hsh\Desktop\DB GAPS 대회\주간메모")
        mds = sorted(memos_dir.glob('W*.md'))
        if not mds:
            print("ERROR: 주간메모/ 디렉터리에 W*.md 파일이 없습니다")
            sys.exit(1)
        path = mds[-1]
    build_memo(path)
