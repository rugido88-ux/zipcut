#!/usr/bin/env python3
"""집컷(ZipCut) — 실거래 시세 배지 파일 분리 내보내기.

`scripts/fetch_gwanak.py`는 GitHub Actions에서 매일 돌면서 판정 결과를
`data/gwanak-sample.json`의 `market_benchmarks`에 싣는다(워크플로우가 커밋하는 파일이 그것뿐이라).
이 스크립트는 그 사본을 프론트엔드가 직접 읽는 `data/market-benchmarks.json`으로 떼어 낸다.

경로는 이 파일 위치 기준으로 푼다(피클 워크스페이스 절대경로 없음).
  ZIPCUT_REPO_DIR  배포 저장소 루트(기본: 이 파일의 부모의 부모)

사용: python3 scripts/export_benchmarks.py
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = Path(os.environ.get("ZIPCUT_REPO_DIR", SCRIPT_DIR.parent)).expanduser().resolve()
DATA_DIR = REPO_ROOT / "data"
SRC = DATA_DIR / "gwanak-sample.json"
OUT = DATA_DIR / "market-benchmarks.json"


def main() -> int:
    try:
        payload = json.loads(SRC.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"오류: {SRC} 를 읽지 못했습니다 ({exc})")
        return 1

    bench = payload.get("market_benchmarks") if isinstance(payload, dict) else None
    if not isinstance(bench, dict) or "entries" not in bench:
        print(f"오류: {SRC} 에 market_benchmarks 가 없습니다. fetch_gwanak.py 를 먼저 실행하세요.")
        return 1

    OUT.write_text(json.dumps(bench, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    stats = bench.get("stats", {})
    try:
        label = OUT.relative_to(REPO_ROOT)
    except ValueError:
        label = OUT
    print(
        f"저장 완료 → {label} | 배지 {stats.get('badged', 0)}건 "
        f"/ 판정 {stats.get('listingsChecked', 0)}건 (생성 {bench.get('generated_at', '-')})"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
