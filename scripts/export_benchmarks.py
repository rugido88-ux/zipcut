#!/usr/bin/env python3
"""집컷(ZipCut) — 실거래 시세 배지 파일 분리 내보내기.

`scripts/fetch_gwanak.py`는 GitHub Actions에서 매일 돌면서 판정 결과를
`data/gwanak-sample.json`의 `market_benchmarks`에 싣는다(워크플로우가 커밋하는 파일이 그것뿐이라).
이 스크립트는 그 사본을 프론트엔드가 직접 읽는 `data/market-benchmarks.json`으로 떼어 낸다.

사용: python3 scripts/export_benchmarks.py
"""

from __future__ import annotations

import json
import os
import sys

SRC = os.path.join("data", "gwanak-sample.json")
OUT = os.path.join("data", "market-benchmarks.json")


def main() -> int:
    try:
        with open(SRC, encoding="utf-8") as fp:
            payload = json.load(fp)
    except (OSError, json.JSONDecodeError) as exc:
        print(f"오류: {SRC} 를 읽지 못했습니다 ({exc})")
        return 1

    bench = payload.get("market_benchmarks") if isinstance(payload, dict) else None
    if not isinstance(bench, dict) or "entries" not in bench:
        print(f"오류: {SRC} 에 market_benchmarks 가 없습니다. fetch_gwanak.py 를 먼저 실행하세요.")
        return 1

    with open(OUT, "w", encoding="utf-8") as fp:
        json.dump(bench, fp, ensure_ascii=False, indent=2)
        fp.write("\n")

    stats = bench.get("stats", {})
    print(
        f"저장 완료 → {OUT} | 배지 {stats.get('badged', 0)}건 "
        f"/ 판정 {stats.get('listingsChecked', 0)}건 (생성 {bench.get('generated_at', '-')})"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
