#!/usr/bin/env python3
"""집컷(ZipCut) 매물 DB → 정적 JSON 내보내기.

집컷 웹앱은 원래 브라우저에서 구글 시트를 gviz로 직접 읽었습니다. 그 방식은
시트가 공개되어 있어야 하고, 응답에 `agent_phone`(중개사 직통 번호)까지 그대로
들어 있습니다. 이 스크립트는 시트를 읽어 **허용 목록(SAFE_COLUMNS)에 있는 컬럼만**
골라 정적 JSON으로 떨어뜨립니다.

    zipcut/data/listings.json   웹앱이 fetch하는 데이터 (GitHub Pages가 서빙)
    zipcut/data/listings.js     같은 내용을 window.ZC_LISTINGS_BOOT로 넣은 사본
                                (네트워크가 막힌 피클 미니앱·오프라인 폴백용)

운영자 QA 모드용 rank→중개사 번호는 **공개 저장소 밖**에만 씁니다(2단계 보안 분리):

    zipcut-src/private/qa-contacts.json   `ZIPCUT_QA_PIN` 환경변수가 있을 때만 생성.
                                          기본 경로는 저장소 밖이고, 공개 배포본에는
                                          올리지 않습니다(`node zipcut-src/build.mjs
                                          --with-admin --out-dir …` 로컬 빌드에서만 사용).

실행:

    python3 zipcut/scripts/export_listings.py            # 시트 읽어서 갱신
    python3 zipcut/scripts/export_listings.py --dry-run  # 파일 안 쓰고 요약만
    ZIPCUT_QA_PIN=**** python3 zipcut/scripts/export_listings.py   # QA 연락처까지 갱신

시트를 읽는 두 가지 경로:
  gog   터미널의 Google 연결 계정(`--account`)으로 Sheets values API를 읽습니다(기본).
  gviz  익명 gviz 엔드포인트 — 시트가 '제한됨'이면 302로 막힙니다(비상용, 보통 쓰지 않음).

시트 '시트1'을 고친 뒤 이 스크립트를 실행하고 `data/listings.json`·`data/listings.js`·
`index.html`의 LISTINGS_DATA_V 를 커밋·푸시하면 웹앱과 미니앱이 같은 데이터를 봅니다.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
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
QA_PATH = Path(os.environ.get("ZIPCUT_QA_PATH", REPO_ROOT.parent / "zipcut-src" / "private" / "qa-contacts.json"))
HTML_PATH = REPO_ROOT / "index.html"
# 편집용 원본 — 저장소 밖(워크스페이스)에 있는 빌드 소스. 있으면 여기도 같이 스탬프를 맞춥니다.
#   node zipcut-src/build.mjs 로 원본 → index.html(난독화·압축)을 다시 만듭니다.
SRC_HTML_PATH = Path(os.environ.get("ZIPCUT_SRC_HTML", REPO_ROOT.parent / "zipcut-src" / "index.html"))

# QA용 중개사 번호 파일을 푸는 운영자 PIN — 환경변수로만 받습니다(기본값 없음).
# 공개 저장소·배포본에 PIN이 들어가지 않도록 코드에 값을 적지 않습니다.
# 값이 없으면 QA 연락처 파일을 아예 만들지 않습니다(공개 JSON은 정상 갱신).
QA_PIN = os.environ.get("ZIPCUT_QA_PIN", "").strip()
QA_OBF_SALT = b"zipcut::qa-contacts::v1::"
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
    # gog는 결과가 크면 values를 {omitted: list}로 줄이고 전체를 파일로 저장한다.
    # 그대로 순회하면 dict 키("omitted")가 글자 단위로 행이 되어 쓰레기 데이터가 된다.
    if isinstance(values, dict):
        omitted = values.get("omitted")
        saved = (payload.get("data") or {}).get("saved_to")
        if not omitted or not saved:
            raise RuntimeError(f"gog 응답을 읽지 못했습니다(values={str(values)[:150]})")
        full_path = None
        for cand in (Path(saved), REPO_ROOT.parent / saved, Path.cwd() / saved):
            if cand.exists():
                full_path = cand
                break
        if not full_path:
            raise RuntimeError(f"gog 대용량 응답 파일을 찾지 못했습니다: {saved}")
        full = json.loads(full_path.read_text(encoding="utf-8"))
        values = ((full.get("data") or {}).get("values")) or []
        if not isinstance(values, list):
            raise RuntimeError(f"gog 대용량 응답 형식이 예상과 다릅니다: {str(values)[:120]}")
    if not isinstance(values, list):
        raise RuntimeError(f"gog values 형식이 예상과 다릅니다: {str(values)[:120]}")
    return [[clean_cell(c) for c in row] for row in values]


def read_rows_gviz() -> list[list[str]]:
    url = (
        f"https://docs.google.com/spreadsheets/d/{SPREADSHEET_ID}/gviz/tq"
        f"?tqx=out:csv&sheet={urllib.parse.quote(SHEET_TAB)}"
    )
    req = urllib.request.Request(url, headers={"User-Agent": "zipcut-export/1.0"})
    with urllib.request.urlopen(req, timeout=30) as res:
        final_url = res.geturl()
        raw = res.read().decode("utf-8-sig", errors="replace")
    if "accounts.google.com" in final_url or "ServiceLogin" in raw[:2000]:
        raise RuntimeError(
            "gviz 익명 열람이 막혔습니다(시트가 '제한됨'). "
            "정상 상태입니다 — gog 계정으로 읽으세요(`--source gog` 기본)."
        )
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


def rank_key(raw) -> str:
    """시트 rank 셀 → 앱이 쓰는 문자열 키("32"). 32.0처럼 숫자로 읽히면 정수로 맞춥니다."""
    text = clean_cell(raw)
    try:
        num = float(text.replace(",", ""))
    except ValueError:
        return text
    return str(int(num)) if num == int(num) else text


def normalize_phone(raw) -> str:
    """번호 표기를 앱·문자 링크가 쓰기 좋은 형태로 맞춥니다(010-1234-5678)."""
    text = clean_cell(raw)
    digits = re.sub(r"\D", "", text)
    if len(digits) == 11:
        return f"{digits[:3]}-{digits[3:7]}-{digits[7:]}"
    if len(digits) == 10:
        return f"{digits[:3]}-{digits[3:6]}-{digits[6:]}"
    return text


def fnv1a32(data: bytes) -> int:
    h = 0x811C9DC5
    for byte in data:
        h = ((h ^ byte) * 0x01000193) & 0xFFFFFFFF
    return h


def qa_seed_words(pin: str) -> list[int]:
    """PIN → xorshift128 상태 4워드(splitmix32 확장). index.html의 JS 구현과 같아야 합니다."""
    x = fnv1a32(QA_OBF_SALT + pin.encode("utf-8"))
    words: list[int] = []
    for _ in range(4):
        x = (x + 0x9E3779B9) & 0xFFFFFFFF
        z = x
        z = ((z ^ (z >> 16)) * 0x85EBCA6B) & 0xFFFFFFFF
        z = ((z ^ (z >> 13)) * 0xC2B2AE35) & 0xFFFFFFFF
        z = (z ^ (z >> 16)) & 0xFFFFFFFF
        words.append(z)
    if not any(words):
        words[0] = 1
    return words


def qa_keystream(pin: str, size: int) -> bytes:
    """xorshift128 키스트림(워드당 4바이트, 빅엔디언)."""
    s = qa_seed_words(pin)
    out = bytearray()
    while len(out) < size:
        t = (s[0] ^ ((s[0] << 11) & 0xFFFFFFFF)) & 0xFFFFFFFF
        s = [s[1], s[2], s[3], (s[3] ^ (s[3] >> 19) ^ t ^ (t >> 8)) & 0xFFFFFFFF]
        out += s[3].to_bytes(4, "big")
    return bytes(out[:size])


def qa_xor(data: bytes, pin: str) -> bytes:
    return bytes(a ^ b for a, b in zip(data, qa_keystream(pin, len(data))))


def build_qa_contacts(rows: list[list[str]]) -> dict[str, str]:
    """시트의 rank·agent_phone만 골라 {rank: 번호}로 모읍니다(번호가 있는 행만)."""
    header = [norm_header(h) for h in rows[0]] if rows else []
    if "agent_phone" not in header or "rank" not in header:
        return {}
    i_rank = header.index("rank")
    i_phone = header.index("agent_phone")
    contacts: dict[str, str] = {}
    for row in rows[1:]:
        key = rank_key(row[i_rank]) if i_rank < len(row) else ""
        phone = normalize_phone(row[i_phone]) if i_phone < len(row) else ""
        if key and phone:
            contacts[key] = phone
    return contacts


def qa_contacts_payload(contacts: dict[str, str], pin: str) -> dict:
    """{rank: 번호} → 난독화된 qa-contacts.json 내용."""
    plain = json.dumps(contacts, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")
    encoded = base64.b64encode(qa_xor(plain, pin)).decode("ascii")
    return {
        "schema": "zipcut.qa-contacts.v1",
        "generated_at": datetime.now(KST).replace(microsecond=0).isoformat(),
        "source": "집컷 매물 DB · 시트1 agent_phone (운영자 QA 모드 전용)",
        "count": len(contacts),
        "cipher": "fnv1a32+splitmix32+xorshift128 keystream / utf-8 xor / base64",
        "note": "평문 연락처는 담지 않습니다. index.html이 QA 모드에서 PIN으로 풀어 카드에만 표시합니다.",
        "payload": encoded,
    }


def find_phone_like(payload: dict) -> list[str]:
    hits = []
    for item in payload["listings"]:
        for key, value in item.items():
            if PHONE_RE.search(value):
                hits.append(f"rank {item.get('rank', '?')} · {key}: {PHONE_RE.search(value).group(0)}")
    return hits


def display_path(path: Path) -> str:
    """저장소 안이면 상대 경로, 밖이면 절대 경로로 출력합니다."""
    try:
        return str(path.relative_to(REPO_ROOT))
    except ValueError:
        return str(path)


def stamp_for(payload: dict) -> str:
    return payload["generated_at"].replace("-", "").replace(":", "").replace("+0900", "").replace("T", "")


def update_html_stamp(stamp: str) -> str | None:
    """index.html(과 편집용 원본)의 LISTINGS_DATA_V(캐시 버스팅)를 새 값으로 바꿉니다.

    배포본 index.html은 minify·난독화된 파일이라 `const LISTINGS_DATA_V = "..."` 처럼
    공백이 남아 있지 않을 수 있어 정규식을 느슨하게 잡습니다. build.mjs도 같은 값을
    data/listings.json의 generated_at에서 채우므로 둘은 항상 같은 값으로 맞습니다.
    """
    pattern = re.compile(r'(const\s+LISTINGS_DATA_V\s*=\s*["\'])([^"\']*)(["\'])')
    done: list[str] = []
    for path in (SRC_HTML_PATH, HTML_PATH):
        try:
            if not path.exists():
                continue
        except OSError:
            continue
        try:
            html = path.read_text(encoding="utf-8")
        except OSError:
            continue
        match = pattern.search(html)
        if not match:
            continue
        old = match.group(2)
        if old != stamp:
            path.write_text(html[: match.start(2)] + stamp + html[match.end(2) :], encoding="utf-8")
        try:
            label = str(path.relative_to(REPO_ROOT))
        except ValueError:
            label = str(path)
        done.append(f"{label}: {old} → {stamp}" if old != stamp else f"{label}: {old} (변경 없음)")
    return " · ".join(done) if done else None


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

    contacts = build_qa_contacts(rows)
    if not QA_PIN:
        print("[info] ZIPCUT_QA_PIN 미설정 — 운영자 QA 연락처 파일은 갱신하지 않습니다(공개 배포본에는 넣지 않습니다).")
    elif contacts:
        print(f"[ok] QA 연락처 {len(contacts)}건(번호 있는 행) 난독화 준비 — 평문 노출 없음")
    else:
        print("[warn] 시트에 agent_phone 값이 있는 행이 없어 QA 연락처는 비어 있습니다.", file=sys.stderr)

    stamp = stamp_for(payload)
    if args.dry_run:
        print(json.dumps(payload, ensure_ascii=False, indent=1)[:2000])
        print(f"[dry-run] {JSON_PATH.relative_to(REPO_ROOT)} / {JS_PATH.relative_to(REPO_ROOT)} 미기록, LISTINGS_DATA_V → {stamp}")
        if QA_PIN:
            print(f"[dry-run] {display_path(QA_PATH)}(저장소 밖·공개 배포 금지) 미기록")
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

    if QA_PIN and contacts:
        qa_payload = qa_contacts_payload(contacts, QA_PIN)
        QA_PATH.parent.mkdir(parents=True, exist_ok=True)
        QA_PATH.write_text(json.dumps(qa_payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"[ok] {display_path(QA_PATH)} ({QA_PATH.stat().st_size:,} bytes · {len(contacts)}건 · 저장소 밖)")

        # 왕복 검증 — 같은 PIN으로 풀었을 때 시트 값이 그대로 나오는지, 평문 번호가 파일에 없는지
        written = json.loads(QA_PATH.read_text(encoding="utf-8"))
        plain = json.loads(qa_xor(base64.b64decode(written["payload"]), QA_PIN).decode("utf-8"))
        if plain != contacts:
            print("[error] qa-contacts.json 왕복 검증 실패 — 복호화 결과가 시트와 다릅니다.", file=sys.stderr)
            return 1
        if PHONE_RE.search(json.dumps({k: v for k, v in written.items() if k != "payload"}, ensure_ascii=False)):
            print("[error] qa-contacts.json 메타 영역에 전화번호 형태 값이 남아 있습니다.", file=sys.stderr)
            return 1
        print(f"[ok] qa-contacts.json 왕복 검증 {len(plain)}건 통과")
        if REPO_ROOT / "data" / "qa-contacts.json" == QA_PATH:
            print("[error] QA 파일이 공개 저장소(data/) 안으로 지정됐습니다 — ZIPCUT_QA_PATH를 저장소 밖으로 두세요.", file=sys.stderr)
            return 1

    changed = update_html_stamp(stamp)
    if changed:
        print(f"[ok] LISTINGS_DATA_V → {changed}")
    else:
        print("[warn] LISTINGS_DATA_V를 찾지 못해 캐시 버스팅 값을 못 바꿨습니다.", file=sys.stderr)
    if SRC_HTML_PATH.exists():
        print("[hint] 편집용 원본을 고쳤다면 `node zipcut-src/build.mjs`로 index.html/ assets/core.min.js를 다시 빌드해 함께 커밋하세요.")

    return 0


if __name__ == "__main__":
    sys.exit(main())
