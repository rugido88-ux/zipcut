#!/usr/bin/env python3
"""집컷(ZipCut) 매물 DB → 정적 JSON 내보내기.

집컷 웹앱은 원래 브라우저에서 구글 시트를 gviz로 직접 읽었습니다. 그 방식은
시트가 공개되어 있어야 하고, 응답에 `agent_phone`(중개사 직통 번호)까지 그대로
들어 있습니다. 이 스크립트는 시트를 읽어 **허용 목록(SAFE_COLUMNS)에 있는 컬럼만**
골라 정적 JSON으로 떨어뜨립니다.

    zipcut/data/listings.json   웹앱이 fetch하는 데이터 (GitHub Pages가 서빙)
    zipcut/data/listings.js     같은 내용을 window.ZC_LISTINGS_BOOT로 넣은 사본
                                (네트워크가 막힌 피클 미니앱·오프라인 폴백용)

실행:

    python3 zipcut/scripts/export_listings.py            # 시트 읽어서 갱신
    python3 zipcut/scripts/export_listings.py --dry-run  # 파일 안 쓰고 요약만

시트를 읽는 두 가지 경로:
  gog   터미널의 Google 연결 계정(`--account`)으로 Sheets values API를 읽습니다(기본).
  gviz  공개 gviz 엔드포인트를 익명으로 읽습니다. gog가 막혔을 때(쿼터·권한) 대비용.

시트 '시트1'을 고친 뒤 이 스크립트를 실행하고 아래 파일들을 커밋·푸시하면 웹앱과
미니앱이 같은 데이터를 봅니다. (index.html의 캐시 버스팅 값 LISTINGS_DATA_V도
같이 갱신됩니다.)
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

SPREADSHEET_ID = "1YZIcnGMwtuDSR_L7i-C83rbwqOi4lc2U1sia0bXyjRM"
SHEET_TAB = "시트1"
GOG_ACCOUNT = "rugido88@gmail.com"

# 여기 없는 컬럼은 절대 내보내지 않습니다(새 컬럼이 생기면 조용히 빠지고 경고만 남습니다).
# agent_phone·연락처·동호수 같은 개인정보성 컬럼은 의도적으로 제외 목록이 아니라
# 허용 목록 방식으로 막습니다. 새로 쓸 컬럼이 생기면 여기에 직접 추가하세요.
SAFE_COLUMNS = [
    "rank",
    "badge",
    "title",
    "spec",
    "deposit",
    "rent",
    "maint",
    "gongsi",
    "parking",
    "active",
    "photo_url",
    "article_id",
    "coords",
    "terrain",
]

KST = timezone(timedelta(hours=9))
REPO_ROOT = Path(__file__).resolve().parents[1]
JSON_PATH = REPO_ROOT / "data" / "listings.json"
JS_PATH = REPO_ROOT / "data" / "listings.js"
HTML_PATH = REPO_ROOT / "index.html"
BENCH_PATH = REPO_ROOT / "data" / "market-benchmarks.json"
SAMPLE_PATH = REPO_ROOT / "data" / "gwanak-sample.json"


def load_market_benchmarks() -> dict | None:
    """실거래 시세 배지 판정(fetch_gwanak.py 결과)을 읽는다.

    data/market-benchmarks.json → 없으면 워크플로우가 매일 커밋하는
    data/gwanak-sample.json의 market_benchmarks 사본을 쓴다.
    """
    for path in (BENCH_PATH, SAMPLE_PATH):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        bench = data if path == BENCH_PATH else data.get("market_benchmarks")
        if isinstance(bench, dict) and isinstance(bench.get("entries"), dict):
            return bench
    return None


def benchmark_script_block(bench: dict | None) -> str:
    """미니앱·오프라인 화면이 쓸 배지 스냅샷 — entries만 추려 페이지 옆에 싣는다."""
    if not bench or not bench.get("entries"):
        return ""
    window = bench.get("window") or {}
    compact = {
        "generated_at": bench.get("generated_at"),
        "window": {"monthRange": window.get("monthRange")},
        "stats": bench.get("stats"),
        "entries": bench["entries"],
    }
    return (
        "/* 실거래 시세 배지 스냅샷 — scripts/fetch_gwanak.py 판정을 그대로 싣습니다. */\n"
        "window.ZC_MARKET_BENCH_EMBED = "
        + json.dumps(compact, ensure_ascii=False, separators=(",", ":"))
        + ";\n"
    )

PHONE_RE = re.compile(r"(01[016789][-\s.]?\d{3,4}[-\s.]?\d{4}|0\d{1,2}[-\s.]\d{3,4}[-\s.]\d{4})")


def norm_header(name: str) -> str:
    return re.sub(r"\s+", "", str(name or "")).strip().lower()


def clean_cell(value) -> str:
    """셀 값을 앱이 기대하는 문자열 형태로 다듬습니다(줄바꿈은 공백으로)."""
    if value is None:
        return ""
    text = str(value).replace("\r\n", " ").replace("\n", " ").replace("\r", " ")
    return re.sub(r"[ \t\u00a0]+", " ", text).strip()


def read_rows_gog() -> list[list[str]]:
    cmd = [
        "gog",
        "--readonly",
        "--account",
        GOG_ACCOUNT,
        "sheets",
        "get",
        SPREADSHEET_ID,
        f"{SHEET_TAB}!A1:Z2000",
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"gog 실패(exit {proc.returncode}): {(proc.stderr or proc.stdout)[:300]}")
    try:
        payload = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"gog 응답을 JSON으로 읽지 못했습니다: {exc}") from exc
    if not payload.get("ok"):
        raise RuntimeError(f"gog 오류: {payload.get('code')} {payload.get('message')}")
    values = (payload.get("data") or {}).get("values") or []
    return [[clean_cell(c) for c in row] for row in values]


def read_rows_gviz() -> list[list[str]]:
    url = (
        f"https://docs.google.com/spreadsheets/d/{SPREADSHEET_ID}/gviz/tq"
        f"?tqx=out:csv&sheet={urllib.parse.quote(SHEET_TAB)}"
    )
    req = urllib.request.Request(url, headers={"User-Agent": "zipcut-export/1.0"})
    with urllib.request.urlopen(req, timeout=30) as res:
        raw = res.read().decode("utf-8-sig", errors="replace")
    match = re.search(r"setResponse\(([\s\S]*)\);?\s*$", raw)
    if not match:
        # CSV로 떨어졌으면 직접 표로 바꿉니다.
        import csv
        import io

        return [[clean_cell(c) for c in row] for row in csv.reader(io.StringIO(raw))]
    payload = json.loads(match.group(1))
    table = payload.get("table") or {}
    cols = table.get("cols") or []
    labels = [clean_cell(c.get("label") or "") for c in cols]
    rows: list[list[str]] = []
    for row in table.get("rows") or []:
        cells = []
        for cell in row.get("c") or []:
            if not cell:
                cells.append("")
                continue
            shown = cell.get("f")
            if shown in (None, ""):
                shown = cell.get("v")
            if isinstance(shown, bool):
                shown = "TRUE" if shown else "FALSE"
            cells.append(clean_cell(shown))
        rows.append(cells)
    if any(labels):
        return [labels] + rows
    return rows


def read_rows(source: str) -> tuple[list[list[str]], str]:
    """시트 행을 읽습니다. gog 실패 시 gviz로 자동 폴백합니다."""
    if source in ("auto", "gog"):
        try:
            rows = read_rows_gog()
            if len(rows) >= 2:
                return rows, "gog"
            raise RuntimeError("gog 응답에 데이터 행이 없습니다")
        except Exception as exc:  # noqa: BLE001 - 폴백 사유를 그대로 보여줍니다
            if source == "gog":
                raise
            print(f"[warn] gog 읽기 실패 → gviz 폴백: {exc}", file=sys.stderr)
    rows = read_rows_gviz()
    if len(rows) < 2:
        raise RuntimeError("gviz 응답에 데이터 행이 없습니다")
    return rows, "gviz"


def build_payload(rows: list[list[str]], source: str) -> tuple[dict, list[str], list[str]]:
    header = [norm_header(h) for h in rows[0]]
    kept = [h for h in header if h in SAFE_COLUMNS]
    dropped = [rows[0][i] for i, h in enumerate(header) if h and h not in SAFE_COLUMNS]
    missing = [c for c in SAFE_COLUMNS if c not in kept]
    order = [header.index(h) for h in kept]

    listings = []
    for row in rows[1:]:
        cells = list(row) + [""] * (len(header) - len(row))
        item = {name: clean_cell(cells[idx]) for name, idx in zip(kept, order)}
        if not item.get("rank") or not item.get("title"):
            continue
        listings.append(item)

    def is_closed(item: dict) -> bool:
        return str(item.get("active", "")).strip() == "계약완료"

    def is_active(item: dict) -> bool:
        raw = str(item.get("active", "")).strip()
        return not is_closed(item) and raw.upper() != "FALSE"  # 앱과 같은 판정(빈 칸은 활성으로 봅니다)

    now = datetime.now(KST).replace(microsecond=0)
    payload = {
        "schema": "zipcut.listings.v1",
        "generated_at": now.isoformat(),
        "source": f"집컷(ZipCut) 매물 DB · {SHEET_TAB}",
        "redaction": "중개사 직통 연락처 등 내부·개인정보 컬럼은 내보내지 않습니다.",
        "read_via": source,
        "columns": kept,
        "count": len(listings),
        "stats": {
            "active": sum(1 for x in listings if is_active(x)),
            "closed": sum(1 for x in listings if is_closed(x)),
            "inactive": sum(1 for x in listings if not is_active(x) and not is_closed(x)),
        },
        "listings": listings,
    }
    return payload, dropped, missing


def find_phone_like(payload: dict) -> list[str]:
    hits = []
    for item in payload["listings"]:
        for key, value in item.items():
            if PHONE_RE.search(value):
                hits.append(f"rank {item.get('rank', '?')} · {key}: {PHONE_RE.search(value).group(0)}")
    return hits


def stamp_for(payload: dict) -> str:
    return payload["generated_at"].replace("-", "").replace(":", "").replace("+0900", "").replace("T", "")


def update_html_stamp(stamp: str) -> str | None:
    """index.html의 LISTINGS_DATA_V(캐시 버스팅)를 새 값으로 바꿉니다."""
    if not HTML_PATH.exists():
        return None
    html = HTML_PATH.read_text(encoding="utf-8")
    pattern = re.compile(r'(const LISTINGS_DATA_V = ")([^"]*)(")')
    match = pattern.search(html)
    if not match:
        return None
    old = match.group(2)
    if old == stamp:
        return f"{old} (변경 없음)"
    HTML_PATH.write_text(html[: match.start(2)] + stamp + html[match.end(2) :], encoding="utf-8")
    return f"{old} → {stamp}"


def main() -> int:
    parser = argparse.ArgumentParser(description="집컷 매물 시트 → data/listings.json")
    parser.add_argument("--source", choices=["auto", "gog", "gviz"], default="auto")
    parser.add_argument("--dry-run", action="store_true", help="파일을 쓰지 않고 요약만 출력")
    parser.add_argument("--allow-phone-like", action="store_true", help="전화번호 형태 문자열이 있어도 내보냅니다")
    parser.add_argument("--no-js", action="store_true", help="data/listings.js는 만들지 않습니다")
    args = parser.parse_args()

    try:
        rows, source = read_rows(args.source)
    except Exception as exc:  # noqa: BLE001
        print(f"[error] 시트를 읽지 못했습니다: {exc}", file=sys.stderr)
        return 1

    payload, dropped, missing = build_payload(rows, source)

    print(f"시트 행 {len(rows) - 1}개 중 매물 {payload['count']}건 "
          f"(활성 {payload['stats']['active']} · 계약완료 {payload['stats']['closed']} · 비활성 {payload['stats']['inactive']}) — 읽기: {source}")
    if dropped:
        print(f"[info] 허용 목록에 없어 제외한 컬럼: {', '.join(dropped)}")
    if missing:
        print(f"[warn] 시트에 없어 비어 있는 컬럼: {', '.join(missing)}", file=sys.stderr)

    hits = find_phone_like(payload)
    if hits and not args.allow_phone_like:
        print("[error] 전화번호 형태 값이 남아 있어 중단합니다(공개 JSON에 연락처는 넣지 않습니다):", file=sys.stderr)
        for hit in hits:
            print(f"  - {hit}", file=sys.stderr)
        print("        의도한 값이면 --allow-phone-like로 다시 실행하세요.", file=sys.stderr)
        return 1
    if hits:
        print(f"[warn] 전화번호 형태 값 {len(hits)}건을 --allow-phone-like로 통과시켰습니다.", file=sys.stderr)

    stamp = stamp_for(payload)
    if args.dry_run:
        print(json.dumps(payload, ensure_ascii=False, indent=1)[:2000])
        print(f"[dry-run] {JSON_PATH.relative_to(REPO_ROOT)} / {JS_PATH.relative_to(REPO_ROOT)} 미기록, "
              f"LISTINGS_DATA_V → {stamp}")
        return 0

    JSON_PATH.parent.mkdir(parents=True, exist_ok=True)
    JSON_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"[ok] {JSON_PATH.relative_to(REPO_ROOT)} ({JSON_PATH.stat().st_size:,} bytes)")

    if not args.no_js:
        js_text = (
            "/* 집컷 매물 스냅샷 — 네트워크가 막힌 화면(피클 미니앱·오프라인) 폴백용. "
            "scripts/export_listings.py가 생성합니다. */\n"
            "window.ZC_LISTINGS_BOOT = "
            + json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
            + ";\n"
        )
        js_text += benchmark_script_block(load_market_benchmarks())
        JS_PATH.write_text(js_text, encoding="utf-8")
        print(f"[ok] {JS_PATH.relative_to(REPO_ROOT)} ({JS_PATH.stat().st_size:,} bytes)")

    changed = update_html_stamp(stamp)
    if changed:
        print(f"[ok] index.html LISTINGS_DATA_V: {changed}")
    else:
        print("[warn] index.html에서 LISTINGS_DATA_V를 찾지 못해 캐시 버스팅 값을 못 바꿨습니다.", file=sys.stderr)

    return 0


if __name__ == "__main__":
    sys.exit(main())
