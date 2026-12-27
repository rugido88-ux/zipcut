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
import re
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = Path(os.environ.get("ZIPCUT_REPO_DIR", SCRIPT_DIR.parent)).expanduser().resolve()
DATA_DIR = REPO_ROOT / "data"
SRC = DATA_DIR / "gwanak-sample.json"
OUT = DATA_DIR / "market-benchmarks.json"
LISTINGS_JS = DATA_DIR / "listings.js"


def _load_rank_to_article() -> dict[str, str]:
    """listings.js 에서 rank → article_id 매핑을 추출한다."""
    if not LISTINGS_JS.exists():
        return {}
    try:
        js = LISTINGS_JS.read_text(encoding="utf-8")
        start = js.index("{")
        dec = json.JSONDecoder()
        obj, _ = dec.raw_decode(js[start:])
        mapping: dict[str, str] = {}
        for item in obj.get("listings", []):
            aid = str(item.get("article_id", "")).strip()
            rank = str(item.get("rank", "")).strip()
            if aid and rank:
                mapping[rank] = aid
        return mapping
    except Exception:
        return {}


def _build_all_by_article(bench: dict) -> dict:
    """entries·suspects·skipped 를 articleId 기준 통합 맵으로 합친다.

    fetch_gwanak.py 가 이미 all_by_article 을 만들었으면 그대로 쓰고,
    없으면(이전 버전 데이터) 후처리로 retroactive 빌드한다.
    """
    if "all_by_article" in bench and bench["all_by_article"]:
        return bench["all_by_article"]

    rank_to_aid = _load_rank_to_article()
    result: dict = {}

    # 1) entries → bucket "badge"
    for key, entry in bench.get("entries", {}).items():
        aid = entry.get("articleId") or rank_to_aid.get(str(entry.get("rank", "")), "")
        if not aid:
            continue
        result[aid] = {
            "articleId": aid,
            "rank": entry.get("rank"),
            "deposit": entry.get("deposit"),
            "medianDepositManwon": entry.get("medianDepositManwon"),
            "diffManwon": entry.get("diffManwon"),
            "diffPct": entry.get("diffPct"),
            "sampleCount": entry.get("sampleCount"),
            "buildingCount": entry.get("buildingCount"),
            "cohortLabel": entry.get("cohortLabel"),
            "bucket": "badge",
            "reason": entry.get("badgeText"),
        }

    # 2) suspects → bucket "suspect"
    for item in bench.get("suspects", []):
        aid = item.get("articleId") or rank_to_aid.get(str(item.get("rank", "")), "")
        if not aid:
            continue
        result[aid] = {
            "articleId": aid,
            "rank": item.get("rank"),
            "deposit": item.get("deposit"),
            "medianDepositManwon": item.get("medianDepositManwon"),
            "diffManwon": item.get("diffManwon"),
            "diffPct": item.get("diffPct"),
            "sampleCount": item.get("sampleCount"),
            "buildingCount": item.get("buildingCount"),
            "cohortLabel": item.get("cohortLabel"),
            "bucket": "suspect",
            "reason": item.get("reason"),
        }

    # 3) skipped 중 표본이 계산된 항목 → bucket "normal"
    diff_re = re.compile(r"할인 폭 미달\(([+\-\d,.]+)만 · ([+\-\d.]+)%\)")
    for item in bench.get("skipped", []):
        aid = item.get("articleId") or rank_to_aid.get(str(item.get("rank", "")), "")
        if not aid:
            continue
        reason = item.get("reason", "")
        diff_manwon = None
        diff_pct = None
        m = diff_re.search(reason)
        if m:
            try:
                diff_manwon = int(m.group(1).replace(",", ""))
                diff_pct = float(m.group(2))
            except ValueError:
                pass
        result[aid] = {
            "articleId": aid,
            "rank": item.get("rank"),
            "deposit": item.get("deposit"),
            "medianDepositManwon": item.get("medianDepositManwon"),
            "diffManwon": diff_manwon,
            "diffPct": diff_pct,
            "sampleCount": item.get("sampleCount"),
            "buildingCount": item.get("buildingCount"),
            "cohortLabel": item.get("cohortLabel"),
            "bucket": "normal",
            "reason": reason,
        }

    return result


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

    bench["all_by_article"] = _build_all_by_article(bench)

    OUT.write_text(json.dumps(bench, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    stats = bench.get("stats", {})
    n_all = len(bench["all_by_article"])
    try:
        label = OUT.relative_to(REPO_ROOT)
    except ValueError:
        label = OUT
    print(
        f"저장 완료 → {label} | 배지 {stats.get('badged', 0)}건 "
        f"/ 판정 {stats.get('listingsChecked', 0)}건 "
        f"/ 통합맵 {n_all}건 (생성 {bench.get('generated_at', '-')})"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
