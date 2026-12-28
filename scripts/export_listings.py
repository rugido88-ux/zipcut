#!/usr/bin/env python3
"""집컷(ZipCut) 매물 DB → 정적 JSON 내보내기.

집컷 웹앱은 원래 브라우저에서 구글 시트를 gviz로 직접 읽었습니다. 그 방식은
시트가 공개되어 있어야 하고, 응답에 `agent_phone`(중개사 직통 번호)까지 그대로
들어 있습니다. 이 스크립트는 시트를 읽어 **허용 목록(SAFE_COLUMNS)에 있는 컬럼만**
골라 정적 JSON으로 떨어뜨립니다.

출력 (기본 --layout legacy — 지금 라이브·정기 브리핑과 100% 같은 구조)

    zipcut/data/listings.json            웹앱이 fetch하는 데이터 (GitHub Pages가 서빙)
    zipcut/data/listings.js              같은 내용을 window.ZC_LISTINGS_BOOT로 넣은 사본
                                         (네트워크가 막힌 피클 미니앱·오프라인 폴백용)

분리 구조 (--layout both | split — 지역 확장 대비, 2026-12-22 추가)

    zipcut/data/listings/index.json      목록 렌더링용 경량 인덱스(긴 설명 gongsi·parking 제외)
    zipcut/data/regions/{lawd_cd}.json   구별 상세 청크(전체 필드 + 구·동·source·dedup_key)
    (구 코드는 config/regions.json 의 lawd_cd. 미분류는 data/regions/_unclassified.json)

표준 파생 필드 (모든 listing 객체에 추가 — 기존 컬럼·순서는 그대로)

    gu, dong, source, dedup_key, region_chips
    · gu·dong: config/regions.json 의 법정동 코드표에서 제목·스펙으로 판별
    · source: "sheet:시트1" (원본 데이터셋 식별자)
    · dedup_key: article_id 가 있으면 "aid:<id>", 없으면 "sig:<제목|스펙|보증금|월세 해시>"
    · region_chips: 권역 칩(data-tag r:<키>) 중 이 매물이 걸리는 키 목록

운영자 QA 모드용 rank→중개사 번호는 **공개 저장소 밖**에만 씁니다(2단계 보안 분리):

    zipcut-src/private/qa-contacts.json   `ZIPCUT_QA_PIN` 환경변수가 있을 때만 생성.
                                          기본 경로는 저장소 밖이고, 공개 배포본에는
                                          올리지 않습니다(`node zipcut-src/build.mjs
                                          --with-admin --out-dir …` 로컬 빌드에서만 사용).

실행:

    python3 zipcut/scripts/export_listings.py            # 시트 읽어서 갱신(기본 legacy)
    python3 zipcut/scripts/export_listings.py --dry-run  # 파일 안 쓰고 요약·지역통계·중복점검만
    python3 zipcut/scripts/export_listings.py --layout both   # 기존 + 분리 구조 함께 생성
    ZIPCUT_QA_PIN=**** python3 zipcut/scripts/export_listings.py   # QA 연락처까지 갱신

시트를 읽는 경로(어댑터)는 scripts/sheet_adapters.py 에만 있습니다.
  gog(피클 기본 — 계정은 ZIPCUT_GOG_ACCOUNT 또는 --gog-account 로 지정) · google(표준 Google API — 맥북 이전 권장) ·
  csv(내려받은 CSV) · gviz(비상용)
  --source auto 는 피클에서 지금과 똑같이 gog → gviz 순으로 시도합니다.

이식성(개인 맥북 이전)
  · 모든 경로는 이 파일 위치 기준 상대경로로 풀립니다(Path(__file__).resolve().parents[1]).
    다른 위치를 쓰려면 환경변수로 덮어쓰세요:
      ZIPCUT_REPO_DIR   배포 저장소(zipcut) 루트
      ZIPCUT_SRC_DIR    편집용 원본(zipcut-src) 루트
      ZIPCUT_SRC_HTML   zipcut-src/index.html 경로
      ZIPCUT_REGIONS_CONFIG  config/regions.json 경로
      ZIPCUT_PRIVATE_PATTERNS_FILE  비공개 개인정보 패턴 파일 경로(config/private_patterns.json)
      ZIPCUT_QA_PATH    QA 연락처(저장소 밖) 경로
      ZIPCUT_GOG_ACCOUNT  gog 어댑터 계정(소스에 하드코딩하지 않음 — 비어 있으면 실패)
      ZIPCUT_SHEET_CSV / GOOGLE_APPLICATION_CREDENTIALS
  · 개인정보 토큰 정제 패턴 중 실제 거점·이름·연락처·핸들은 비공개 저장소
    zipcut-src/config/private_patterns.json 에만 있습니다(공개 소스인 이 파일에는 원문을 두지 않습니다).
  · 피클 전용 절대경로(/workspace 등)는 쓰지 않습니다.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_REPO_ROOT = SCRIPT_DIR.parent
REPO_ROOT = Path(os.environ.get("ZIPCUT_REPO_DIR", DEFAULT_REPO_ROOT)).expanduser().resolve()
SRC_ROOT = Path(os.environ.get("ZIPCUT_SRC_DIR", REPO_ROOT.parent / "zipcut-src")).expanduser().resolve()

from sheet_adapters import (  # noqa: E402  (같은 폴더 모듈 — 어댑터 경계)
    DEFAULT_GOG_ACCOUNT,
    DEFAULT_SHEET_TAB,
    DEFAULT_SPREADSHEET_ID,
    clean_cell,
    norm_header,
    read_rows as read_sheet_rows,
)

SPREADSHEET_ID = DEFAULT_SPREADSHEET_ID
SHEET_TAB = DEFAULT_SHEET_TAB
GOG_ACCOUNT = os.environ.get("ZIPCUT_GOG_ACCOUNT", DEFAULT_GOG_ACCOUNT)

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

# 표준 파생 필드(시트 컬럼이 아니라 이 스크립트가 계산). legacy JSON 에도 각 listing 안에 추가된다.
DERIVED_FIELDS = ["gu", "dong", "source", "dedup_key", "region_chips",
                  "exit_ease", "exit_reasons", "first_seen_at", "closed_days"]
DEFAULT_SOURCE_LABEL = f"sheet:{SHEET_TAB}"

# ── source_channel 확장 포인트 ─────────────────────────────────────────────────
# Phase 2에서 여러 공급 채널(구글 시트 외 직접 크롤링·API·중개사 협력 등)을 구분할 때 사용.
# 현재는 모든 매물이 "sheet:시트1" 로 고정되지만, 향후 아래와 같이 확장한다:
#
#   "sheet:시트1"       — 현재: 구글 시트 직접 입력
#   "crawl:naver"       — 미래: 네이버 부동산 크롤러
#   "api:직방"          — 미래: 직방 오픈 API
#   "partner:중개사코드" — 미래: 협력 중개사 직접 제공
#
# 사용 방법: build_listing_obj() 에서 obj["source_channel"] = DEFAULT_SOURCE_LABEL 처럼 세팅.
# 이 필드는 공개 JSON 에 포함되어도 되는 비-개인정보 메타데이터임.
# (SAFE_COLUMNS 에 넣지 않는 이유: 시트 원본 컬럼이 아니라 스크립트 파생값이기 때문)
SOURCE_CHANNEL = DEFAULT_SOURCE_LABEL  # Phase 2: 채널별로 다른 값으로 오버라이드

KST = timezone(timedelta(hours=9))
DATA_DIR = REPO_ROOT / "data"
JSON_PATH = DATA_DIR / "listings.json"
JS_PATH = DATA_DIR / "listings.js"
INDEX_PATH = DATA_DIR / "listings" / "index.json"
REGIONS_DIR = DATA_DIR / "regions"
QA_PATH = Path(os.environ.get("ZIPCUT_QA_PATH", SRC_ROOT / "private" / "qa-contacts.json"))
HTML_PATH = REPO_ROOT / "index.html"
# 편집용 원본 — 저장소 밖(워크스페이스)에 있는 빌드 소스. 있으면 여기도 같이 스탬프를 맞춥니다.
#   node zipcut-src/build.mjs 로 원본 → index.html(난독화·압축)을 다시 만듭니다.
SRC_HTML_PATH = Path(os.environ.get("ZIPCUT_SRC_HTML", SRC_ROOT / "index.html"))
SRC_JS_DATA_PATH = SRC_ROOT / "src" / "js" / "data" / "01-icons-data-loading.js"  # 3층 모듈 분리(2026-12-22) 후 경로
SRC_JS_DATA_PATH_LEGACY = SRC_ROOT / "src" / "js" / "01-icons-data-loading.js"  # 분리 전 단층 경로(맥북의 옛 체크아웃 호환)
BENCH_PATH = DATA_DIR / "market-benchmarks.json"
SAMPLE_PATH = DATA_DIR / "gwanak-sample.json"

# QA용 중개사 번호 파일을 푸는 운영자 PIN — 환경변수로만 받습니다(기본값 없음).
# 공개 저장소·배포본에 PIN이 들어가지 않도록 코드에 값을 적지 않습니다.
# 값이 없으면 QA 연락처 파일을 아예 만들지 않습니다(공개 JSON은 정상 갱신).
QA_PIN = os.environ.get("ZIPCUT_QA_PIN", "").strip()
QA_OBF_SALT = b"zipcut::qa-contacts::v1::"


# ── 지역 설정(config/regions.json) ───────────────────────────────────


def resolve_regions_path(explicit: str | None = None) -> Path | None:
    """config/regions.json 위치 — 명시 인자 → 환경변수 → zipcut/config → zipcut-src/config."""
    candidates = []
    if explicit:
        candidates.append(Path(explicit).expanduser())
    if os.environ.get("ZIPCUT_REGIONS_CONFIG"):
        candidates.append(Path(os.environ["ZIPCUT_REGIONS_CONFIG"]).expanduser())
    candidates += [REPO_ROOT / "config" / "regions.json", SRC_ROOT / "config" / "regions.json"]
    for cand in candidates:
        if cand.is_file():
            return cand.resolve()
    return None


def load_regions_config(explicit: str | None = None) -> dict:
    path = resolve_regions_path(explicit)
    if not path:
        raise RuntimeError(
            "config/regions.json 을 찾지 못했습니다. zipcut/ 또는 zipcut-src/ 아래에 두거나 "
            "ZIPCUT_REGIONS_CONFIG 로 경로를 지정하세요."
        )
    cfg = json.loads(path.read_text(encoding="utf-8"))
    if cfg.get("schema") != "zipcut.regions.v1":
        raise RuntimeError(f"regions.json schema가 zipcut.regions.v1 이 아닙니다: {cfg.get('schema')}")
    return cfg


class RegionIndex:
    """법정동 코드표·권역 키워드로 매물의 gu·dong·region_chips 를 판별한다."""

    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.gus = cfg.get("gus") or []
        self.gu_by_name = {g["name"]: g for g in self.gus}
        self.scope_rank = {"core": 0, "secondary": 1, "adjacent": 2}
        self.dongs = []  # (name, gu, code, rank)
        for g in self.gus:
            rank = self.scope_rank.get(g.get("scope"), 2)
            for d in g.get("dongs") or []:
                self.dongs.append((d["name"], g["name"], d.get("code", ""), rank))
        self.dong_aliases = cfg.get("dong_aliases") or {}
        self.chips = cfg.get("chips") or []

    def _find_dong(self, text: str) -> tuple[str, str, str]:
        explicit_gu = None
        for g in self.gus:
            if g["name"] in text:
                explicit_gu = g["name"]
                break
        cands = []
        for name, gu, code, rank in self.dongs:
            pos = text.find(name)
            if pos < 0:
                continue
            if explicit_gu and gu != explicit_gu:
                continue
            cands.append((rank, pos, name, gu, code))
        if not cands:
            # 법정동 전체 이름이 없으면 어간(‘신림역’·‘유송신림’ → 신림동)으로 한 번 더 찾는다.
            # 어간은 구를 넘어 겹칠 수 있어(신원동: 관악 행정동 vs 서초 법정동) 고유한 것만 쓴다.
            stem_count: dict[str, int] = {}
            for name, _gu, _code, _rank in self.dongs:
                stem = re.sub(r"(동|가)$", "", name)
                if len(stem) >= 2:
                    stem_count[stem] = stem_count.get(stem, 0) + 1
            for name, gu, code, rank in self.dongs:
                stem = re.sub(r"(동|가)$", "", name)
                if len(stem) < 2 or stem_count.get(stem, 0) != 1:
                    continue
                pos = text.find(stem)
                if pos < 0:
                    continue
                if explicit_gu and gu != explicit_gu:
                    continue
                cands.append((rank + 1, pos, name, gu, code))
        if not cands:
            for alias, target in self.dong_aliases.items():
                pos = text.find(alias)
                if pos < 0:
                    continue
                for name, gu, code, rank in self.dongs:
                    if name == target and (not explicit_gu or gu == explicit_gu):
                        cands.append((rank, pos, name, gu, code))
        if not cands:
            return ("미분류", "", "")
        cands.sort(key=lambda c: (c[0], c[1], -len(c[2])))
        _, _, name, gu, code = cands[0]
        return (gu, name, code)

    def classify(self, item: dict) -> tuple[str, str, str]:
        text = f"{item.get('title', '')} {item.get('spec', '')}"
        return self._find_dong(text)

    def chips_for(self, item: dict) -> list[str]:
        text = f"{item.get('title', '')} {item.get('spec', '')}"
        out = []
        for chip in self.chips:
            keys = chip.get("keywords") or [chip["key"]]
            if any(k and k in text for k in keys):
                out.append(chip["key"])
        return out

    def lawd_of(self, gu: str) -> str:
        g = self.gu_by_name.get(gu)
        return g["lawd_cd"] if g and g.get("lawd_cd") else "_unclassified"


# ── 경로 도우미 ──────────────────────────────────────────────────────


def display_path(path: Path) -> str:
    """저장소 안이면 상대 경로, 밖이면 절대 경로로 출력합니다."""
    try:
        return str(path.resolve().relative_to(REPO_ROOT))
    except ValueError:
        return str(path)


def rel(path: Path) -> Path:
    return path if path.is_absolute() else REPO_ROOT / path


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


# ── 공개 텍스트 개인정보 정제(P0-1) ──────────────────────────────────
#
# 시트(시트1) 원본은 운영자 본인 DB라 그대로 두고, **공개 export 산출물**에서만
# 개인 거점·운영 메모를 제거합니다(listings.json·listings.js·listings/index.json·
# regions/*.json 모두 같은 payload 를 씀 → 여기 한 곳만 거치면 전부 정제됨).
#
#   · parking  : '<개인 거점> 자차 12분' 같은 출퇴근 메모
#   · gongsi   : '<이름> 님 조건', '트랙 A/B', '<개인 거점> …', '자차 25분' 같은 운영자 메모
#   · title 등 : 제목에 끼어든 '<개인 거점> 자차 10분' 구절
#
# 세그먼트(' · ' 분리) 통째로 버리면 공적 정보(건축물용도·보증료 등)가 같이 날아가는
# 경우가 있어, 토큰이 괄호·하위 조각·구절에만 있으면 그 부분만 지우고 나머지는 남깁니다.
# 그래도 토큰이 남는 세그먼트는 통째로 버리며, build_payload 뒤 find_private_leaks 로
# 0건인지 확인하고 1건이라도 남으면 export 를 중단합니다.
#
# 공개 저장소 소스인 이 파일에는 실제 개인정보 토큰(거점·이름·연락처·핸들) 원문을 두지 않습니다.
# 그 패턴은 비공개 저장소 zipcut-src/config/private_patterns.json 에 있고, 아래 순서로 찾습니다:
#   1) 환경변수 ZIPCUT_PRIVATE_PATTERNS_FILE (명시 경로)
#   2) 형제 폴더 ../zipcut-src/config/private_patterns.json (= SRC_ROOT/config, 워크스페이스·맥 공통 구조)
# 패턴 파일이 없으면 조용히 넘기지 않습니다 — import 시 경고하고 일반 구조 패턴만 적용하며,
# main() 은 export 를 중단합니다.

PRIVATE_PATTERNS_ENV = "ZIPCUT_PRIVATE_PATTERNS_FILE"
PRIVATE_PATTERNS_SCHEMA = "zipcut.private_patterns.v1"
# 일반 구조 패턴 — 특정인·특정 건물을 지목하지 않는 운영 메모 표식이라 공개 코드에 둡니다.
GENERIC_PRIVATE_PATTERNS = [
    r"트랙\s*[AB]",
    r"TMAP\s*실시간",         # 개인 거점 기준 실시간 이동시간 메모
]
# 비공개 패턴 파일의 patterns + GENERIC_PRIVATE_PATTERNS (load_private_patterns 가 채웁니다)
PRIVATE_PATTERNS: list[str] = list(GENERIC_PRIVATE_PATTERNS)
PRIVATE_RE = re.compile("|".join(f"(?:{p})" for p in PRIVATE_PATTERNS), re.IGNORECASE)
# 실제로 읽은 비공개 패턴 파일 경로(None 이면 파일을 못 찾음 → main() 이 export 중단)
PRIVATE_PATTERNS_FILE: Path | None = None
# 목적지를 밝히지 않은 운영자 출퇴근 메모(예: '자차 약 25분(9.0km)', '650번 버스 11분(자차 18분 2.5km)')
COMMUTE_MEMO_RE = re.compile(r"자차\s*(?:약\s*)?\d+(?:\s*[~\u2013-]\s*\d+)?\s*분")
# 정제할 자유 텍스트 필드(SANITIZE_COLUMNS). 숫자·ID·좌표 등은 건드리지 않습니다.
SANITIZE_COLUMNS = ["badge", "title", "spec", "gongsi", "parking", "photo_url", "terrain", "active"]
# 개인 거점 이동 메모가 지워진 뒤 뒤따라 함께 지울 이동·거리 조각인지 판별
_TRAVEL_CONT_RE = re.compile(
    r"^\s*(?:도보|자차|대중교통|직선|약\s|\d+(?:\.\d+)?\s*(?:km|분)|\d+\s*호선|TMAP|실시간)",
    re.IGNORECASE,
)
_OPEN = "(（["
_CLOSE = ")）]"


class PrivatePatternsError(RuntimeError):
    """비공개 개인정보 패턴 파일이 없거나 형식이 잘못됐을 때."""


def resolve_private_patterns_path(explicit: str | None = None) -> Path | None:
    """비공개 패턴 파일 위치 — 명시 인자 → ZIPCUT_PRIVATE_PATTERNS_FILE → 형제 zipcut-src/config."""
    candidates: list[Path] = []
    if explicit:
        candidates.append(Path(explicit).expanduser())
    if os.environ.get(PRIVATE_PATTERNS_ENV):
        candidates.append(Path(os.environ[PRIVATE_PATTERNS_ENV]).expanduser())
    candidates.append(SRC_ROOT / "config" / "private_patterns.json")
    candidates.append(REPO_ROOT.parent / "zipcut-src" / "config" / "private_patterns.json")
    for cand in candidates:
        if cand.is_file():
            return cand.resolve()
    return None


def _compile_private_matchers() -> None:
    global PRIVATE_RE, _PLACE_COMMUTE_RE
    if not PRIVATE_PATTERNS:
        raise PrivatePatternsError("개인정보 패턴이 비어 있습니다.")
    PRIVATE_RE = re.compile("|".join(f"(?:{p})" for p in PRIVATE_PATTERNS), re.IGNORECASE)
    # '<개인 거점> 자차 10분' 처럼 토큰 뒤에 붙은 출퇴근 구절(제목 속 구절 제거용).
    # 거점 이름 원문은 PRIVATE_PATTERNS(비공개 파일)에서만 나옵니다.
    _PLACE_COMMUTE_RE = re.compile(
        r"(?:" + PRIVATE_RE.pattern + r")\s*(?:자차|도보|대중교통|직선)?\s*(?:약\s*)?"
        r"\d+(?:\s*[~\u2013-]\s*\d+)?\s*분(?:\s*[\d.,]+\s*km)?(?:\s*\([^)]*\))?",
        re.IGNORECASE,
    )


_PLACE_COMMUTE_RE = re.compile(r"(?!)")  # load_private_patterns 가 곧바로 다시 컴파일합니다


def load_private_patterns(explicit: str | None = None, *, required: bool = False) -> Path | None:
    """비공개 패턴 파일을 읽어 PRIVATE_PATTERNS·PRIVATE_RE 를 다시 만듭니다.

    파일이 없으면 required=True 는 PrivatePatternsError, 아니면 경고만 남기고
    일반 구조 패턴(GENERIC_PRIVATE_PATTERNS)만 적용한 상태로 둡니다.
    """
    global PRIVATE_PATTERNS, PRIVATE_PATTERNS_FILE
    path = resolve_private_patterns_path(explicit)
    if path is None:
        msg = (
            "비공개 개인정보 패턴 파일(config/private_patterns.json)을 찾지 못했습니다 — "
            f"환경변수 {PRIVATE_PATTERNS_ENV} 로 경로를 지정하거나 형제 폴더 "
            "zipcut-src/config/private_patterns.json 을 두세요."
        )
        if required:
            raise PrivatePatternsError(msg)
        print(f"[warn] {msg} 일반 구조 패턴만 적용됩니다.", file=sys.stderr)
        PRIVATE_PATTERNS = list(GENERIC_PRIVATE_PATTERNS)
        PRIVATE_PATTERNS_FILE = None
        _compile_private_matchers()
        return None
    try:
        cfg = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PrivatePatternsError(f"비공개 패턴 파일을 읽지 못했습니다: {path} ({exc})") from exc
    if not isinstance(cfg, dict) or cfg.get("schema") != PRIVATE_PATTERNS_SCHEMA:
        got = cfg.get("schema") if isinstance(cfg, dict) else type(cfg).__name__
        raise PrivatePatternsError(f"{path} schema 가 {PRIVATE_PATTERNS_SCHEMA} 가 아닙니다: {got}")
    raw_patterns = cfg.get("patterns")
    if not isinstance(raw_patterns, list) or not raw_patterns:
        raise PrivatePatternsError(f"{path} 에 patterns 배열이 없거나 비어 있습니다.")
    extra: list[str] = []
    for item in raw_patterns:
        pat = item.get("pattern") if isinstance(item, dict) else item
        if not isinstance(pat, str) or not pat.strip():
            raise PrivatePatternsError(f"{path} patterns 항목이 비어 있습니다: {item!r}")
        try:
            re.compile(pat)
        except re.error as exc:
            raise PrivatePatternsError(f"{path} patterns 정규식 오류({pat!r}): {exc}") from exc
        extra.append(pat)
    PRIVATE_PATTERNS = list(GENERIC_PRIVATE_PATTERNS) + extra
    PRIVATE_PATTERNS_FILE = path
    _compile_private_matchers()
    return path


# 모듈 import 시 비공개 패턴 파일을 자동으로 읽는다(없으면 경고 후 일반 구조 패턴만 적용).
load_private_patterns()


def _has_private(text: str) -> bool:
    return bool(PRIVATE_RE.search(text or ""))


def _split_outside_parens(text: str, sep: str) -> list[str]:
    """괄호 밖에서만 sep 로 나눕니다('·'가 괄호 안 내용 안에 있는 경우 보호)."""
    parts: list[str] = []
    depth = 0
    buf: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch in _OPEN:
            depth += 1
        elif ch in _CLOSE and depth > 0:
            depth -= 1
        if depth == 0 and text.startswith(sep, i):
            parts.append("".join(buf))
            buf = []
            i += len(sep)
            continue
        buf.append(ch)
        i += 1
    parts.append("".join(buf))
    return parts


def _strip_parens_with_private(seg: str) -> str:
    """토큰이 들어 있는 괄호 (…)만 지웁니다. 예: '… 약 79.3만 원(트랙 A 상한 75만 초과)' → '… 약 79.3만 원'"""
    while True:
        new = re.sub(r"\s*\([^()]*?(?:" + PRIVATE_RE.pattern + r")[^()]*?\)", "", seg, flags=re.IGNORECASE)
        if new == seg:
            return seg
        seg = new


def sanitize_public_text(text: str) -> str:
    """공개 텍스트 필드에서 개인 거점·운영 메모 조각을 제거합니다(시트 원본은 건드리지 않음)."""
    raw = (text or "").strip()
    if not raw or (not _has_private(raw) and not COMMUTE_MEMO_RE.search(raw)):
        return raw
    kept: list[str] = []
    for seg in _split_outside_parens(raw, " · "):
        s = seg.strip()
        if not s:
            continue
        if not _has_private(s) and not COMMUTE_MEMO_RE.search(s):
            kept.append(s)
            continue
        # 1) 괄호 안에만 토큰이 있으면 괄호만 지운다
        if _has_private(s):
            s = _strip_parens_with_private(s)
        # 2) '·'(공백 없음)로 이어진 하위 조각 단위 정제 — 토큰 조각 + 뒤따르는 이동·거리 조각 제거
        if (_has_private(s) or COMMUTE_MEMO_RE.search(s)) and "·" in s:
            parts = _split_outside_parens(s, "·")
            out_parts: list[str] = []
            i = 0
            while i < len(parts):
                p = parts[i]
                if _has_private(p) or COMMUTE_MEMO_RE.search(p):
                    j = i + 1
                    while j < len(parts) and _TRAVEL_CONT_RE.match(parts[j].strip()):
                        j += 1
                    i = j
                    continue
                out_parts.append(p.strip())
                i += 1
            s = "·".join(x for x in out_parts if x)
        # 3) 한 조각 안에 끼어든 출퇴근 구절만 제거(예: 제목 '<개인 거점> 자차 10분 2018년 신축급 2룸 전세')
        if _has_private(s):
            s2 = _PLACE_COMMUTE_RE.sub(" ", s)
            s = re.sub(r"\s{2,}", " ", s2).strip(" ·")
        # 4) 그래도 남는 토큰·출퇴근 메모 조각은 통째로 버림
        if _has_private(s) or COMMUTE_MEMO_RE.search(s):
            continue
        s = s.strip(" ·")
        if s:
            kept.append(s)
    out = " · ".join(kept)
    return re.sub(r"(?:\s*·\s*){2,}", " · ", out).strip(" ·")


def find_private_leaks(payload: dict) -> list[str]:
    """공개 payload 에 개인·운영 토큰이 남았는지 전수 스캔(남으면 export 중단용)."""
    hits: list[str] = []
    for item in payload.get("listings", []):
        for key, value in item.items():
            text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
            m = PRIVATE_RE.search(text or "")
            if m:
                hits.append(f"rank {item.get('rank', '?')} · {key}: {m.group(0)}")
    return hits


def count_private_hits(rows: list[list[str]]) -> dict[str, int]:
    """정제 전 시트 값(허용 컬럼만)에서 토큰별 출현 횟수 — 실행 로그용."""
    counts: dict[str, int] = {}
    if not rows:
        return counts
    header = [norm_header(h) for h in rows[0]]
    for row in rows[1:]:
        for i, h in enumerate(header):
            if h not in SANITIZE_COLUMNS:
                continue
            cell = row[i] if i < len(row) else ""
            for m in PRIVATE_RE.finditer(str(cell or "")):
                key = re.sub(r"\s+", " ", m.group(0))
                counts[key] = counts.get(key, 0) + 1
    return counts


# ── 페이로드 가공 ────────────────────────────────────────────────────

_WALK_RE = re.compile(r"도보\s*(\d+)\s*분")
_GONGSI_BAD_KW = ["초과", "불가", "주의", "미확인"]
_GONGSI_GOOD_KW = ["126%", "HUG", "버팀목", "통과", "안전", "가능"]


def compute_exit_ease(item: dict, bench_map: dict, existing: dict | None = None) -> dict:
    """exit_ease 파생 필드를 계산한다.

    Args:
        item:        listings 항목(SAFE_COLUMNS 화이트리스트 적용 후 객체)
        bench_map:   market-benchmarks.json의 all_by_article dict
        existing:    기존 listings.json의 같은 article_id 항목(first_seen_at 보존용). None 가능.

    Returns:
        dict with keys: exit_ease, exit_reasons, first_seen_at, closed_days
    """
    gongsi = item.get("gongsi", "") or ""
    aid = str(item.get("article_id", "") or "").strip()
    bm = bench_map.get(aid, {}) if aid else {}
    bucket = bm.get("bucket", "")

    # 필수 조건: gongsi에 BAD 없고 GOOD 포함, 그리고 bucket != 'suspect'
    has_bad = any(k in gongsi for k in _GONGSI_BAD_KW)
    has_good = any(k in gongsi for k in _GONGSI_GOOD_KW)
    is_suspect = bucket == "suspect"

    if has_bad or not has_good or is_suspect:
        ease = "none"
        reasons: list[str] = []
    else:
        score = 0
        reasons = []
        # a) diffPct <= 0
        diff = bm.get("diffPct")
        if diff is not None and bucket != "suspect":
            try:
                if float(diff) <= 0:
                    score += 1
                    reasons.append("시세 대비 저렴")
            except (TypeError, ValueError):
                pass
        # b) title 내 '도보 N분' N <= 10
        m = _WALK_RE.search(item.get("title", "") or "")
        if m and int(m.group(1)) <= 10:
            score += 1
            reasons.append(f"도보 {m.group(1)}분")
        # c) terrain에 '평지' 포함, 언덕/오르막 없음
        terrain = item.get("terrain", "") or ""
        if "평지" in terrain and "언덕" not in terrain and "오르막" not in terrain:
            score += 1
            reasons.append("평지")
        # d) parking에 엘리베이터 or 승강기
        parking = item.get("parking", "") or ""
        if "엘리베이터" in parking or "승강기" in parking:
            score += 1
            reasons.append("엘리베이터")

        if score >= 2:
            ease = "high"
        elif score == 1:
            ease = "mid"
        else:
            ease = "low"

    # first_seen_at: 기존 값 보존, 없으면 오늘 날짜로 신규 기록
    today_str = datetime.now(KST).date().isoformat()
    old_fsa = (existing or {}).get("first_seen_at") or ""
    first_seen_at = old_fsa if old_fsa else today_str

    # closed_days: 추후 실측용(계약완료 시 채울 예정)
    closed_days: int | None = None
    old_cd = (existing or {}).get("closed_days")
    if old_cd is not None:
        closed_days = old_cd

    return {
        "exit_ease": ease,
        "exit_reasons": reasons,
        "first_seen_at": first_seen_at,
        "closed_days": closed_days,
    }


def is_closed(item: dict) -> bool:
    return str(item.get("active", "")).strip() == "계약완료"


def is_active(item: dict) -> bool:
    raw = str(item.get("active", "")).strip()
    return not is_closed(item) and raw.upper() != "FALSE"  # 앱과 같은 판정(빈 칸은 활성으로 봅니다)


def make_dedup_key(item: dict) -> str:
    aid = str(item.get("article_id", "") or "").strip()
    if aid:
        return f"aid:{aid}"
    sig = "|".join([
        re.sub(r"\s+", " ", str(item.get("title", ""))).strip(),
        re.sub(r"\s+", " ", str(item.get("spec", ""))).strip(),
        str(item.get("deposit", "")).strip(),
        str(item.get("rent", "")).strip(),
    ])
    return "sig:" + hashlib.sha1(sig.encode("utf-8")).hexdigest()[:12]


def build_payload(rows: list[list[str]], source: str, regions: RegionIndex, source_label: str = DEFAULT_SOURCE_LABEL) -> tuple[dict, list[str], list[str]]:
    header = [norm_header(h) for h in rows[0]]
    kept = [h for h in header if h in SAFE_COLUMNS]
    dropped = [rows[0][i] for i, h in enumerate(header) if h and h not in SAFE_COLUMNS]
    missing = [c for c in SAFE_COLUMNS if c not in kept]
    order = [header.index(h) for h in kept]

    # exit_ease 계산에 쓸 시세 벤치마크 + 기존 JSON(first_seen_at 보존)
    bench = load_market_benchmarks()
    bench_map: dict = bench.get("all_by_article", {}) if bench else {}
    existing_map: dict[str, dict] = {}
    try:
        old_data = json.loads(JSON_PATH.read_text(encoding="utf-8"))
        for x in old_data.get("listings", []):
            aid = str(x.get("article_id", "") or "").strip()
            if aid:
                existing_map[aid] = x
    except (OSError, ValueError):
        pass

    listings = []
    for row in rows[1:]:
        cells = list(row) + [""] * (len(header) - len(row))
        item = {name: clean_cell(cells[idx]) for name, idx in zip(kept, order)}
        if not item.get("rank") or not item.get("title"):
            continue
        # 공개 산출물에만 개인 거점·운영 메모가 나가지 않게 정제(시트 원본은 그대로)
        for col in SANITIZE_COLUMNS:
            if col in item and item[col]:
                item[col] = sanitize_public_text(item[col])
        gu, dong, _code = regions.classify(item)
        item["gu"] = gu
        item["dong"] = dong
        item["source"] = source_label
        item["dedup_key"] = make_dedup_key(item)
        item["region_chips"] = regions.chips_for(item)
        # exit_ease 파생 필드
        aid_str = str(item.get("article_id", "") or "").strip()
        ee = compute_exit_ease(item, bench_map, existing_map.get(aid_str))
        item.update(ee)
        listings.append(item)

    stats = {
        "active": sum(1 for x in listings if is_active(x)),
        "closed": sum(1 for x in listings if is_closed(x)),
        "inactive": sum(1 for x in listings if not is_active(x) and not is_closed(x)),
    }
    duplicates = check_duplicates(listings)
    by_gu: dict[str, dict] = {}
    for g in regions.gus:
        by_gu[g["name"]] = {"lawd_cd": g["lawd_cd"], "count": 0, "active": 0, "closed": 0, "inactive": 0, "dongs": {}}
    for x in listings:
        slot = by_gu.setdefault(x["gu"], {"lawd_cd": regions.lawd_of(x["gu"]), "count": 0, "active": 0, "closed": 0, "inactive": 0, "dongs": {}})
        slot["count"] += 1
        if is_active(x):
            slot["active"] += 1
        elif is_closed(x):
            slot["closed"] += 1
        else:
            slot["inactive"] += 1
        if x.get("dong"):
            slot["dongs"][x["dong"]] = slot["dongs"].get(x["dong"], 0) + 1

    now = datetime.now(KST).replace(microsecond=0)
    payload = {
        "schema": "zipcut.listings.v1",
        "generated_at": now.isoformat(),
        "source": f"집컷(ZipCut) 매물 DB · {SHEET_TAB}",
        "redaction": "중개사 직통 연락처 등 내부·개인정보 컬럼은 내보내지 않습니다.",
        "read_via": source,
        "columns": kept,
        "derived_fields": DERIVED_FIELDS,
        "count": len(listings),
        "stats": stats,
        "regions": by_gu,
        "quality": {"duplicate_dedup_keys": duplicates},
        "listings": listings,
    }
    return payload, dropped, missing


def check_duplicates(listings: list[dict]) -> dict[str, list[str]]:
    """dedup_key 가 겹치는 매물(중복 의심)을 모은다. {dedup_key: [rank, ...]}"""
    seen: dict[str, list[str]] = {}
    for x in listings:
        seen.setdefault(x.get("dedup_key", ""), []).append(str(x.get("rank", "")))
    return {k: v for k, v in seen.items() if k and len(v) > 1}


# ── 분리 구조 (index + 지역 청크) ─────────────────────────────────────

INDEX_SUMMARY_FIELDS = [
    "rank", "gu", "dong", "badge", "title", "spec", "deposit", "rent", "maint",
    "active", "terrain", "coords", "article_id", "source", "dedup_key", "region_chips",
    "exit_ease", "exit_reasons",
]


def build_index_payload(payload: dict, regions: RegionIndex) -> dict:
    """목록 렌더링용 경량 인덱스 — 긴 설명(gongsi·parking)은 구별 청크에만 둔다."""
    summary = []
    for x in payload["listings"]:
        row = {k: x.get(k, "") for k in INDEX_SUMMARY_FIELDS}
        summary.append(row)
    region_files = {}
    for gu, slot in payload.get("regions", {}).items():
        lawd = slot.get("lawd_cd") or "_unclassified"
        region_files[gu] = {
            "lawd_cd": lawd,
            "file": f"data/regions/{lawd}.json",
            "count": slot.get("count", 0),
            "active": slot.get("active", 0),
            "closed": slot.get("closed", 0),
            "inactive": slot.get("inactive", 0),
            "dongs": slot.get("dongs", {}),
        }
    return {
        "schema": "zipcut.listings.index.v1",
        "generated_at": payload["generated_at"],
        "source": payload["source"],
        "read_via": payload["read_via"],
        "columns": payload["columns"],
        "derived_fields": DERIVED_FIELDS,
        "count": payload["count"],
        "stats": payload["stats"],
        "regions": region_files,
        "summary": summary,
    }


def write_split_files(payload: dict, regions: RegionIndex) -> list[tuple[Path, int]]:
    """data/listings/index.json + data/regions/{lawd_cd}.json 쓰기."""
    written: list[tuple[Path, int]] = []
    index_payload = build_index_payload(payload, regions)
    INDEX_PATH.parent.mkdir(parents=True, exist_ok=True)
    INDEX_PATH.write_text(json.dumps(index_payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    written.append((INDEX_PATH, INDEX_PATH.stat().st_size))

    groups: dict[str, list[dict]] = {}
    for x in payload["listings"]:
        lawd = regions.lawd_of(x["gu"])
        groups.setdefault(lawd, []).append(x)
    REGIONS_DIR.mkdir(parents=True, exist_ok=True)
    # 이전 실행에서 생긴 청크 중 이번에 없는 구는 지운다(구성 변경 시 잔여 파일 방지).
    expected = {f"{lawd}.json" for lawd in groups}
    for old in REGIONS_DIR.glob("*.json"):
        if old.name not in expected:
            old.unlink()
    for lawd, items in sorted(groups.items()):
        gu = items[0]["gu"] if items else ""
        chunk = {
            "schema": "zipcut.listings.region.v1",
            "gu": gu,
            "lawd_cd": lawd,
            "generated_at": payload["generated_at"],
            "count": len(items),
            "stats": {
                "active": sum(1 for x in items if is_active(x)),
                "closed": sum(1 for x in items if is_closed(x)),
                "inactive": sum(1 for x in items if not is_active(x) and not is_closed(x)),
            },
            "listings": items,
        }
        path = REGIONS_DIR / f"{lawd}.json"
        path.write_text(json.dumps(chunk, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        written.append((path, path.stat().st_size))
    return written


# ── QA 연락처(운영자 전용, 저장소 밖) ─────────────────────────────────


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
            if PHONE_RE.search(str(value)):
                hits.append(f"rank {item.get('rank', '?')} · {key}: {PHONE_RE.search(str(value)).group(0)}")
    return hits


def stamp_for(payload: dict) -> str:
    return payload["generated_at"].replace("-", "").replace(":", "").replace("+0900", "").replace("T", "")


def update_html_stamp(stamp: str) -> str | None:
    """index.html(과 편집용 원본·소스 JS 상수)의 LISTINGS_DATA_V(캐시 버스팅)를 새 값으로 바꿉니다.

    배포본 index.html은 minify·난독화된 파일이라 `const LISTINGS_DATA_V = "..."` 처럼
    공백이 남아 있지 않을 수 있어 정규식을 느슨하게 잡습니다. build.mjs도 같은 값을
    data/listings.json의 generated_at에서 채우므로 둘은 항상 같은 값으로 맞습니다.
    zipcut-src/src/js/01-icons-data-loading.js 의 상수도 같이 맞춰야 다음 assemble/build 와
    어긋나지 않습니다(파일이 없는 맥북 등에서는 그냥 건너뜁니다).
    """
    pattern = re.compile(r'(const\s+LISTINGS_DATA_V\s*=\s*["\'])([^"\']*)(["\'])')
    done: list[str] = []
    for path in (SRC_HTML_PATH, HTML_PATH, SRC_JS_DATA_PATH, SRC_JS_DATA_PATH_LEGACY):
        try:
            if not path.exists():
                continue
            html = path.read_text(encoding="utf-8")
        except OSError:
            continue
        match = pattern.search(html)
        if not match:
            continue
        old = match.group(2)
        if old != stamp:
            path.write_text(html[: match.start(2)] + stamp + html[match.end(2) :], encoding="utf-8")
        done.append(f"{display_path(path)}: {old} → {stamp}" if old != stamp else f"{display_path(path)}: {old} (변경 없음)")
    return " · ".join(done) if done else None


# ── 요약 출력 ────────────────────────────────────────────────────────


def print_region_report(payload: dict) -> None:
    print("── 지역별 통계 ──")
    for gu, slot in payload.get("regions", {}).items():
        if not slot.get("count"):
            continue
        dongs = ", ".join(f"{d} {n}" for d, n in sorted(slot.get("dongs", {}).items(), key=lambda kv: (-kv[1], kv[0])))
        print(f"  {gu} ({slot.get('lawd_cd', '-')}): {slot['count']}건 · 활성 {slot['active']} · 계약완료 {slot['closed']} · 비활성 {slot['inactive']}"
              + (f" · {dongs}" if dongs else ""))
    dups = payload.get("quality", {}).get("duplicate_dedup_keys", {})
    if dups:
        print(f"[warn] dedup_key 중복 의심 {len(dups)}건:")
        for key, ranks in dups.items():
            print(f"  - {key}: rank {', '.join(ranks)}")
    else:
        print("중복 점검: dedup_key 중복 0건")


def main() -> int:
    parser = argparse.ArgumentParser(description="집컷 매물 시트 → data/listings.json (+ 분리 구조)")
    parser.add_argument("--source", choices=["auto", "gog", "gviz", "google", "csv"], default="auto")
    parser.add_argument("--csv-path", default=None, help="--source csv 일 때 CSV 파일 경로(ZIPCUT_SHEET_CSV 대체)")
    parser.add_argument("--gog-account", default=GOG_ACCOUNT, help="gog 어댑터 계정(ZIPCUT_GOG_ACCOUNT)")
    parser.add_argument("--regions", default=None, help="config/regions.json 경로(ZIPCUT_REGIONS_CONFIG)")
    parser.add_argument("--layout", choices=["legacy", "both", "split"], default="legacy",
                        help="legacy=기존 listings.json·listings.js(기본) · both=기존+분리 · split=분리+listings.js 만")
    parser.add_argument("--dry-run", action="store_true", help="파일을 쓰지 않고 요약만 출력")
    parser.add_argument("--allow-phone-like", action="store_true", help="전화번호 형태 문자열이 있어도 내보냅니다")
    parser.add_argument("--no-js", action="store_true", help="data/listings.js는 만들지 않습니다")
    parser.add_argument("--strict-dedup", action="store_true", help="dedup_key 중복이 있으면 실패(exit 1)")
    args = parser.parse_args()

    if PRIVATE_PATTERNS_FILE is None:
        print(
            "[error] 비공개 개인정보 패턴 파일(config/private_patterns.json)이 없어 export를 중단합니다 — "
            f"환경변수 {PRIVATE_PATTERNS_ENV} 로 경로를 지정하거나 형제 폴더 "
            "zipcut-src/config/private_patterns.json 을 두세요.",
            file=sys.stderr,
        )
        return 1
    if args.source == "gog" and not (args.gog_account or "").strip():
        print(
            "[error] gog 계정이 비어 있습니다 — --gog-account <이메일> 또는 환경변수 ZIPCUT_GOG_ACCOUNT 를 "
            "지정하세요(또는 --source google|csv|gviz).",
            file=sys.stderr,
        )
        return 1

    try:
        regions_cfg = load_regions_config(args.regions)
    except Exception as exc:  # noqa: BLE001
        print(f"[error] 지역 설정을 읽지 못했습니다: {exc}", file=sys.stderr)
        return 1
    regions = RegionIndex(regions_cfg)

    try:
        rows, source = read_sheet_rows(
            args.source,
            spreadsheet_id=SPREADSHEET_ID,
            sheet_tab=SHEET_TAB,
            gog_account=args.gog_account,
            csv_path=args.csv_path,
            repo_root=REPO_ROOT,
        )
    except Exception as exc:  # noqa: BLE001
        print(f"[error] 시트를 읽지 못했습니다: {exc}", file=sys.stderr)
        return 1

    raw_private = count_private_hits(rows)
    payload, dropped, missing = build_payload(rows, source, regions)

    leaks = find_private_leaks(payload)
    if leaks:
        print("[error] 공개 산출물에 개인·운영 토큰이 남아 있어 중단합니다(정제 규칙 확인 필요):", file=sys.stderr)
        for hit in leaks:
            print(f"  - {hit}", file=sys.stderr)
        return 1
    if raw_private:
        before = ", ".join(f"{k} {v}" for k, v in sorted(raw_private.items(), key=lambda kv: (-kv[1], kv[0])))
        print(f"[ok] 개인정보·운영 메모 정제: 시트 원본 {sum(raw_private.values())}건({before}) → 공개 산출물 0건")

    print(f"시트 행 {len(rows) - 1}개 중 매물 {payload['count']}건 "
          f"(활성 {payload['stats']['active']} · 계약완료 {payload['stats']['closed']} · 비활성 {payload['stats']['inactive']}) — 읽기: {source}")
    if dropped:
        print(f"[info] 허용 목록에 없어 제외한 컬럼: {', '.join(dropped)}")
    if missing:
        print(f"[warn] 시트에 없어 비어 있는 컬럼: {', '.join(missing)}", file=sys.stderr)
    print_region_report(payload)

    dups = payload["quality"]["duplicate_dedup_keys"]
    if dups and args.strict_dedup:
        print(f"[error] dedup_key 중복 {len(dups)}건 — --strict-dedup 로 중단합니다.", file=sys.stderr)
        return 1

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
    wants_legacy = args.layout in ("legacy", "both")
    wants_split = args.layout in ("both", "split")

    if args.dry_run:
        print(json.dumps(payload, ensure_ascii=False, indent=1)[:2000])
        targets = []
        if wants_legacy:
            targets += [str(JSON_PATH.relative_to(REPO_ROOT)), str(JS_PATH.relative_to(REPO_ROOT))]
        elif not args.no_js:
            targets.append(str(JS_PATH.relative_to(REPO_ROOT)))
        if wants_split:
            targets += [str(INDEX_PATH.relative_to(REPO_ROOT)), str(REGIONS_DIR.relative_to(REPO_ROOT)) + "/{lawd_cd}.json"]
        print(f"[dry-run] {', '.join(targets)} 미기록 · layout={args.layout} · LISTINGS_DATA_V → {stamp}")
        if QA_PIN:
            print(f"[dry-run] {display_path(QA_PATH)}(저장소 밖·공개 배포 금지) 미기록")
        return 0

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if wants_legacy:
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

    if wants_split:
        for path, size in write_split_files(payload, regions):
            print(f"[ok] {path.relative_to(REPO_ROOT)} ({size:,} bytes)")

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
        if (REPO_ROOT / "data" / "qa-contacts.json").resolve() == QA_PATH.resolve():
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
