#!/usr/bin/env python3
"""집컷(ZipCut) — 관악구 공공데이터 수집.

수집 항목
  1) 국토교통부 연립다세대 전월세 실거래가 (관악구 11620, 최근 2개월)
     → 보증금 3억 이하 · 월세 50만 원 이하 매물 최대 100건
  2) 국토교통부 건축HUB 건축물대장 표제부 (봉천동 32-12 등 샘플)
     → 위반건축물 여부(vltnBldYn), 주용도(mainPurpsCdNm), 사용승인일(useAprDay)
  3) 카카오 로컬 API (역세권) — 위 1)의 매물마다
     → 지번 주소 좌표 → 반경 2km 최근접 지하철역(SW8)
     → 직선거리 × 1.25 = 도보거리, 67m/분으로 도보시간
     → items[].nearest_station {name, line, straight_m, walk_m, walk_min, label}
     키가 없으면 이 단계만 건너뛰고 1)·2)는 그대로 진행한다.

출력: data/gwanak-sample.json
인증키: 환경변수 DATA_GO_KR_API_KEY (공공데이터포털 일반 인증키 Decoding)
        환경변수 KAKAO_REST_API_KEY (카카오 REST API 키)
        두 키 값은 로그·파일·에러 메시지 어디에도 남기지 않는다.

종료 코드 (워크플로우가 구분해서 대응한다)
  0 = 정상 반영(수집분 또는 직전 값 유지) · 1 = 데이터 이상(사람이 봐야 함)
  3 = 업스트림 도달 불가 — 워크플로우가 SYNC_OUTAGE_EXIT_CODE=3 을 주면 이 값으로 나가고
      (새 러너로 재시도하는 용도), 주지 않으면 0(경고만 남기고 종료) 으로 나간다

표준 라이브러리만 사용한다 (urllib + xml.etree.ElementTree + json).
"""

from __future__ import annotations

import json
import math
import os
import random
import re
import socket
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta

# ---------------------------------------------------------------- 설정
#
# 지역·경로는 이 파일 위치 기준으로 푼다(피클 워크스페이스 절대경로 없음).
#   ZIPCUT_REPO_DIR       배포 저장소 루트(기본: 이 파일의 부모의 부모 = repo 루트)
#   ZIPCUT_REGIONS_CONFIG config/regions.json 경로(기본: <repo>/config → <repo>/../zipcut-src/config)
# GitHub Actions 에서는 repo 루트에서 `python3 scripts/fetch_gwanak.py` 로 돌아도 같은 파일을 쓴다.
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = Path(os.environ.get("ZIPCUT_REPO_DIR", SCRIPT_DIR.parent)).expanduser().resolve()
DATA_DIR = REPO_ROOT / "data"


def _load_regions_cfg() -> dict:
    cands = [
        os.environ.get("ZIPCUT_REGIONS_CONFIG"),
        REPO_ROOT / "config" / "regions.json",
        REPO_ROOT.parent / "zipcut-src" / "config" / "regions.json",
    ]
    for cand in cands:
        if cand and Path(cand).is_file():
            try:
                return json.loads(Path(cand).read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
    return {}


_RC = _load_regions_cfg()


def _rc_gu(name: str) -> dict:
    for g in (_RC.get("gus") or []):
        if g.get("name") == name:
            return g
    return {}


_SAMPLE_GU = str((_RC.get("defaults") or {}).get("sample_gu") or "관악구")
LAWD_CD = str(_rc_gu(_SAMPLE_GU).get("lawd_cd") or "11620")  # 서울특별시 관악구(기본) — config/regions.json 에서

MAX_DEPOSIT = 30_000  # 만원 (3억 원)
MAX_MONTHLY_RENT = 50  # 만원
MAX_TRADES = 100
ROWS_PER_PAGE = 100
MAX_PAGES = 3

RENT_URL = "https://apis.data.go.kr/1613000/RTMSDataSvcRHRent/getRTMSDataSvcRHRent"
BLDG_URL = "https://apis.data.go.kr/1613000/BldRgstHubService/getBrTitleInfo"

# 건축물대장 표제부 검증 샘플 (sigunguCd, bjdongCd, bun, ji 는 4자리 zero-padding)
BUILDING_SAMPLES = [
    {
        "label": "봉천동 32-12",
        "sigunguCd": LAWD_CD,
        "bjdongCd": "10100",
        "bun": "0032",
        "ji": "0012",
    },
]

OUT_PATH = str(DATA_DIR / "gwanak-sample.json")

# 재시도·타임아웃 정책 ---------------------------------------------------
# 2026-12 GitHub 호스티드 러너에서 apis.data.go.kr 로 가는 '인증 호출'이 통째로 30초
# 타임아웃되는 회차가 반복됐다(러너 egress IP 대역에 따른 일시 차단 — 같은 코드가 국내
# 회선에서는 0.3초에 통과). 한 IP 에서 오래 붙잡고 재시도하는 것보다 빨리 실패해서
# '다른 러너(다른 IP)'로 다시 도는 편이 복구가 빠르므로, 시도당 타임아웃을 줄이고
# 재시도 간격은 지수 백오프 + 지터로 둔다.
TIMEOUT = int(os.environ.get("SYNC_HTTP_TIMEOUT", "20"))
RETRY_DELAY = 2.0
RETRY_MAX_DELAY = 20.0
PROBE_TIMEOUT = int(os.environ.get("SYNC_PROBE_TIMEOUT", "10"))
# 연속 연결 실패가 이만큼 쌓이면 업스트림이 죽은 것으로 보고 조기 종료한다(exit 3).
NETWORK_FAILURE_BUDGET = int(os.environ.get("SYNC_NETWORK_FAILURE_BUDGET", "4"))
# 기존 스냅샷이 이보다 오래되면 '조용한 실패'로 넘기지 않고 실패(exit 1)로 올린다.
STALE_HOURS = float(os.environ.get("SYNC_STALE_HOURS", "26"))
# 종료 코드
#   0 = 정상 반영 · 1 = 데이터 이상(사람이 봐야 함) · 3 = 업스트림 도달 불가(데이터는 직전 것 유지)
# 워크플로우가 exit 3 을 따로 처리하지 않는 상태에서는 '데이터는 그대로, 경고만 남기고' 끝나는 편이
# 낫기 때문에 기본값은 0(경고 종료)이고, 새 러너로 재시도하는 워크플로우는 SYNC_OUTAGE_EXIT_CODE=3
# 을 넣어 '재시도 필요'를 신호로 받는다.
EXIT_UPSTREAM_UNREACHABLE = int(os.environ.get("SYNC_OUTAGE_EXIT_CODE", "0"))
MONTH_GAP = 0.8

# 정상 응답 코드 (RTMS 계열 "000", 일반 오픈API "00")
SUCCESS_CODES = {"00", "000"}

SECRET = os.environ.get("DATA_GO_KR_API_KEY", "").strip()
KST = timezone(timedelta(hours=9))

# 카카오 로컬 API — 역세권 도보거리. 키가 비어 있으면 이 단계만 건너뛴다.
KAKAO_REST_KEY = os.environ.get("KAKAO_REST_API_KEY", "").strip()
KAKAO_ADDR_URL = "https://dapi.kakao.com/v2/local/search/address.json"
KAKAO_CATEGORY_URL = "https://dapi.kakao.com/v2/local/search/category.json"
STATION_CATEGORY = "SW8"  # 카카오 카테고리 그룹: 지하철역
STATION_RADIUS_M = 2000
WALK_DETOUR_FACTOR = 1.25  # 직선거리 → 추정 도보거리 보정계수
WALK_M_PER_MIN = 67  # 도보 속도 (m/분)
KAKAO_TIMEOUT = 15
KAKAO_MIN_INTERVAL = 0.06  # 연속 호출 사이 최소 간격(초) — 초당 호출 한도 보호
KAKAO_RETRY_DELAY = 1.5

SECRETS = [s for s in (SECRET, KAKAO_REST_KEY) if s]


# ---------------------------------------------------------------- 유틸


def redact(text: str) -> str:
    """로그에 키가 섞여 나가지 않도록 지운다."""
    s = str(text)
    for secret in SECRETS:
        s = s.replace(secret, "***")
        s = s.replace(urllib.parse.quote(secret, safe=""), "***")
    return s


def log(msg: str) -> None:
    print(redact(msg), flush=True)


def annotate(level: str, text: str) -> None:
    """GitHub Actions 에서 돌 때는 화면 상단에 경고/오류를 띄운다(일반 실행에서는 아무것도 안 함)."""
    if os.environ.get("GITHUB_ACTIONS") != "true":
        return
    print(f"::{level}::{redact(text)}", flush=True)


class UpstreamUnreachable(RuntimeError):
    """apis.data.go.kr 에 연결 자체가 되지 않는 상태 — 데이터가 아니라 회선/IP 문제."""


_network_failures = 0  # 연속 연결 실패 횟수 (응답이 한 번이라도 오면 0으로 돌아간다)


def backoff_delay(attempt: int) -> float:
    """2, 4, 8 … 초에 ±25% 지터를 섞는다(재시도가 같은 순간에 몰리지 않도록)."""
    base = min(RETRY_MAX_DELAY, RETRY_DELAY * (2 ** (attempt - 1)))
    return base * (0.75 + random.random() * 0.5)


def text_of(node, tag: str) -> str:
    el = node.find(tag)
    if el is None or el.text is None:
        return ""
    return el.text.strip()


def to_int(value: str, default: int = 0) -> int:
    try:
        return int(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        return default


def http_get(url: str, params: dict) -> tuple[int, bytes]:
    """URL 인코딩된 쿼리로 GET. HTTPError 도 본문을 그대로 돌려준다.

    연결 실패·타임아웃은 status 0 으로 돌려주고 호출한 쪽(request_with_retry)이 재시도한다.
    연속 실패가 NETWORK_FAILURE_BUDGET 에 닿으면 UpstreamUnreachable 을 올려
    아직 살아 있는 다른 구간을 태우지 않고 스크립트를 끝낸다(워크플로우가 새 러너로 재실행).
    2026-12-13 스케줄 실행이 단발 타임아웃(URLError: timed out)으로 스크립트째 죽어서
    워크플로우가 실패한 뒤, 예외를 밖으로 던지지 않도록 바꿨다.
    """
    global _network_failures
    query = urllib.parse.urlencode(params, safe="")  # serviceKey 는 Decoding 키 → 반드시 encode
    req = urllib.request.Request(
        f"{url}?{query}",
        headers={"User-Agent": "zipcut-data-sync/1.0", "Accept": "application/xml,text/xml,*/*"},
    )
    started = time.time()
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            body = resp.read()
            _network_failures = 0
            return resp.status, body
    except urllib.error.HTTPError as exc:
        _network_failures = 0  # 응답은 왔으니 회선은 열려 있다
        return exc.code, exc.read() or b""
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        _network_failures += 1
        log(
            f"[http] 연결 실패 {time.time() - started:.1f}s: {exc} "
            f"(연속 {_network_failures}/{NETWORK_FAILURE_BUDGET})"
        )
        if _network_failures >= NETWORK_FAILURE_BUDGET:
            raise UpstreamUnreachable(f"연속 {_network_failures}회 연결 실패") from exc
        return 0, b""


def parse_payload(body: bytes) -> tuple[ET.Element | None, dict]:
    """XML 루트와 응답 헤더(code/message)를 돌려준다. 실패면 root=None."""
    try:
        root = ET.fromstring(body)
    except ET.ParseError as exc:
        return None, {"code": "PARSE_ERROR", "message": redact(f"XML 파싱 실패: {exc}")}

    # 네임스페이스가 붙어 오는 경우를 대비해 태그에서 떼어낸다.
    for el in root.iter():
        if isinstance(el.tag, str) and "}" in el.tag:
            el.tag = el.tag.split("}", 1)[1]

    # 인증·요청 오류 형식: <OpenAPI_ServiceResponse><cmmMsgHeader>...
    if root.tag == "OpenAPI_ServiceResponse":
        header = root.find("cmmMsgHeader")
        err = text_of(header, "errMsg") if header is not None else "UNKNOWN_ERROR"
        reason = text_of(header, "returnAuthMsg") if header is not None else ""
        code = text_of(header, "returnReasonCode") if header is not None else ""
        return None, {"code": err or "ERROR", "message": redact(reason), "reasonCode": code}

    header = root.find("header")
    code = text_of(header, "resultCode") if header is not None else ""
    message = text_of(header, "resultMsg") if header is not None else ""
    # 국토부 RTMS 계열은 정상 응답을 "000", 대부분의 오픈API은 "00"으로 준다.
    if code not in SUCCESS_CODES:
        return None, {"code": code, "message": redact(message)}
    return root, {"code": code or "00", "message": message or "OK"}


def items_of(root: ET.Element) -> list[ET.Element]:
    body = root.find("body")
    if body is None:
        return []
    container = body.find("items")
    if container is None:
        return []
    return list(container.findall("item"))


def total_count_of(root: ET.Element) -> int:
    body = root.find("body")
    return to_int(text_of(body, "totalCount")) if body is not None else 0


def request_with_retry(url: str, params: dict, label: str, attempts: int = 3):
    """정상(000/00) 응답인데 결과가 비어 있거나 연결이 실패하면 잠시 뒤 다시 시도한다.

    공공데이터포털은 연속 호출에서 totalCount=0 인 빈 뼈대를 돌려주는 경우가 있어
    (202612 는 111건인데 바로 뒤 202611 이 0건으로 오는 식) 재시도를 넣었다.
    연결 실패·타임아웃·5xx 도 같은 횟수 안에서 재시도한다(간격은 시도할수록 늘린다).
    인증 오류처럼 재시도가 무의미한 응답은 바로 돌려준다.
    """
    root = None
    meta: dict = {"code": "", "message": ""}
    status = 0
    for attempt in range(1, attempts + 1):
        status, body = http_get(url, params)
        if status == 0 or status >= 500 or status == 429:
            root = None
            meta = {"code": "NETWORK", "message": f"네트워크 오류/타임아웃 (status={status or '-'})"}
        else:
            root, meta = parse_payload(body)

        if root is not None:
            if items_of(root) or total_count_of(root) > 0:
                return root, meta, status
            if attempt < attempts:
                wait = backoff_delay(attempt)
                log(f"[{label}] 빈 응답(totalCount=0) — {wait:.1f}초 후 재시도 ({attempt}/{attempts - 1})")
                time.sleep(wait)
            continue

        if meta.get("code") == "NETWORK" and attempt < attempts:
            wait = backoff_delay(attempt)
            log(f"[{label}] 네트워크 오류 — {wait:.1f}초 후 재시도 ({attempt}/{attempts - 1})")
            time.sleep(wait)
            continue
        return root, meta, status
    return root, meta, status


# ---------------------------------------------------------------- 카카오 역세권


def kakao_get_json(url: str, params: dict) -> tuple[int, dict]:
    """카카오 로컬 API GET → (status, payload). 오류 응답도 payload 로 돌려준다.

    Authorization 헤더에 키가 들어가므로, 오류 텍스트에는 요청 헤더·URL을 담지 않는다.
    """
    query = urllib.parse.urlencode(params, safe="")
    req = urllib.request.Request(
        f"{url}?{query}",
        headers={
            "Authorization": f"KakaoAK {KAKAO_REST_KEY}",
            "User-Agent": "zipcut-data-sync/1.0",
            "Accept": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=KAKAO_TIMEOUT) as resp:
            raw = resp.read() or b"{}"
            try:
                payload = json.loads(raw)
            except json.JSONDecodeError:
                return resp.status, {"error": "JSON 파싱 실패"}
            return resp.status, payload if isinstance(payload, dict) else {"error": "예상 밖 응답"}
    except urllib.error.HTTPError as exc:
        body = exc.read() or b""
        try:
            payload = json.loads(body)
        except json.JSONDecodeError:
            payload = {"error": body[:200].decode("utf-8", "replace")}
        return exc.code, payload if isinstance(payload, dict) else {"error": "오류 응답"}
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return 0, {"error": redact(exc)}


def kakao_call(url: str, params: dict, label: str) -> tuple[int, dict]:
    """호출 간 최소 간격을 두고, 429(한도)만 한 번 재시도한다."""
    status, payload = kakao_get_json(url, params)
    if status == 429:
        log(f"[kakao:{label}] 호출 한도(429) — {KAKAO_RETRY_DELAY:.1f}초 후 재시도")
        time.sleep(KAKAO_RETRY_DELAY)
        status, payload = kakao_get_json(url, params)
    if KAKAO_MIN_INTERVAL:
        time.sleep(KAKAO_MIN_INTERVAL)
    return status, payload


def kakao_error_text(status: int, payload: dict) -> str:
    detail = ", ".join(
        str(part)
        for part in (payload.get("errorType"), payload.get("message") or payload.get("msg"))
        if part
    ) if isinstance(payload, dict) else ""
    if status == 401:
        base = "카카오 인증 실패(401) — KAKAO_REST_API_KEY 값·종류(REST API 키)를 확인하세요"
    elif status == 403:
        base = "카카오 호출 거부(403) — 앱의 카카오맵(로컬) 사용 설정·쿼터를 확인하세요"
    elif status == 429:
        base = "카카오 호출 한도 초과(429)"
    elif status == 0:
        return f"카카오 연결 실패: {payload.get('error') or '네트워크 오류'}"
    else:
        base = f"카카오 오류(status={status})"
    return f"{base}: {detail}" if detail else base


def kakao_geocode(address: str) -> dict:
    """지번 주소 → {'x', 'y', 'matched'} 또는 {'error'}."""
    status, payload = kakao_call(
        KAKAO_ADDR_URL,
        {"query": address, "analyze_type": "similar", "size": 1},
        f"addr:{address}",
    )
    if status != 200:
        return {"error": kakao_error_text(status, payload)}
    for doc in payload.get("documents") or []:
        x, y = doc.get("x"), doc.get("y")
        if x and y:
            return {"x": str(x), "y": str(y), "matched": doc.get("address_name") or address}
    return {"error": "주소 검색 결과 없음"}


def line_from_category(category_name: str, place_name: str = "") -> str:
    """'교통,수송 > 지하철,전철 > 수도권2호선' → '2호선'."""
    tail = ""
    if category_name:
        parts = [p.strip() for p in category_name.split(">") if p.strip()]
        if parts:
            tail = parts[-1]
    if tail.startswith("수도권") and len(tail) > 3:
        tail = tail[3:]
    if tail and ("호선" in tail or tail.endswith("선")):
        return tail
    match = re.search(r"(\d+호선)", place_name or "")
    return match.group(1) if match else ""


def walk_estimate(straight_m: float) -> tuple[int, int]:
    """직선거리 → (추정 도보거리 m, 도보시간 분)."""
    walk_m = int(math.floor(straight_m * WALK_DETOUR_FACTOR + 0.5))
    walk_min = max(1, int(math.floor(walk_m / WALK_M_PER_MIN + 0.5)))
    return walk_m, walk_min


def clean_station_name(place_name: str, line: str) -> str:
    """'서울대입구역 2호선' → '서울대입구역' (카카오 역명에 붙는 노선명 제거)."""
    name = (place_name or "").strip()
    name = re.sub(r"\s+(?:수도권)?\d+호선$", "", name)
    if line:
        name = re.sub(rf"\s+{re.escape(line)}$", "", name)
    name = re.sub(r"\s+(?:수도권)?[가-힣]+선$", "", name)
    name = name.strip()
    if name and not name.endswith("역") and len(name) > 1:
        name = f"{name}역"
    return name


def build_station(place: dict, straight_m: float) -> dict:
    raw_name = place.get("place_name") or ""
    line = line_from_category(place.get("category_name") or "", raw_name)
    name = clean_station_name(raw_name, line)
    walk_m, walk_min = walk_estimate(straight_m)
    label = f"{name}({line}) 도보 약 {walk_min}분" if line else f"{name} 도보 약 {walk_min}분"
    return {
        "name": name,
        "line": line,
        "straight_m": int(math.floor(straight_m + 0.5)),
        "walk_m": walk_m,
        "walk_min": walk_min,
        "label": label,
    }


def haversine_m(x1, y1, x2, y2) -> float:
    """경도/위도 좌표 사이 직선거리(m). 응답에 distance 가 없을 때만 쓴다."""
    try:
        lon1, lat1, lon2, lat2 = map(float, (x1, y1, x2, y2))
    except (TypeError, ValueError):
        return 0.0
    radius = 6_371_000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = p2 - p1
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlambda / 2) ** 2
    return 2 * radius * math.asin(math.sqrt(min(1.0, a)))


def kakao_nearest_station(x: str, y: str) -> dict:
    """좌표 → {'station': {...}} 또는 {'error'}."""
    status, payload = kakao_call(
        KAKAO_CATEGORY_URL,
        {
            "category_group_code": STATION_CATEGORY,
            "x": x,
            "y": y,
            "radius": STATION_RADIUS_M,
            "sort": "distance",
            "size": 1,
        },
        "station",
    )
    if status != 200:
        return {"error": kakao_error_text(status, payload)}
    docs = payload.get("documents") or []
    if not docs:
        return {"error": f"반경 {STATION_RADIUS_M}m 내 지하철역 없음"}
    place = docs[0]
    straight = to_int(place.get("distance"), -1)
    if straight < 0:
        straight = int(math.floor(haversine_m(x, y, place.get("x"), place.get("y")) + 0.5))
    return {"station": build_station(place, float(straight))}


def is_basement_floor(floor: str) -> bool:
    """지하·반지하 여부 (층 <= 0). 숫자로 읽히지 않으면 False."""
    try:
        return int(str(floor).replace(",", "").strip()) <= 0
    except (TypeError, ValueError):
        return False


def station_address(item: dict) -> str:
    parts = ["서울", "관악구", item.get("umd_nm", ""), item.get("jibun", "")]
    return " ".join(p for p in parts if p).strip()


def enrich_stations(items: list[dict], max_errors: int = 5) -> dict:
    """매물마다 최근접 지하철역·도보거리/시간과 반지하 플래그를 붙인다.

    같은 지번이 여러 건이면 좌표 조회는 한 번만(지번 캐시),
    같은 좌표면 역 조회도 한 번만(좌표 캐시).
    """
    stats = {
        "enabled": True,
        "radius_m": STATION_RADIUS_M,
        "walk_detour_factor": WALK_DETOUR_FACTOR,
        "walk_m_per_min": WALK_M_PER_MIN,
        "items": len(items),
        "matched": 0,
        "failed": 0,
        "address_calls": 0,
        "address_cache_hits": 0,
        "station_calls": 0,
        "station_cache_hits": 0,
        "errors": [],
    }
    address_cache: dict[str, dict] = {}
    station_cache: dict[tuple[str, str], dict] = {}

    def note_error(address: str, stage: str, message: str) -> None:
        if len(stats["errors"]) < max_errors:
            stats["errors"].append({"address": address, "stage": stage, "error": message})

    for item in items:
        item["is_basement"] = is_basement_floor(item.get("floor"))
        address = station_address(item)

        geo = address_cache.get(address)
        if geo is None:
            geo = kakao_geocode(address)
            address_cache[address] = geo
            stats["address_calls"] += 1
            if "error" in geo:
                log(f"[station] 주소 조회 실패 {address} — {geo['error']}")
        else:
            stats["address_cache_hits"] += 1
        if "error" in geo:
            item["nearest_station"] = None
            stats["failed"] += 1
            note_error(address, "address", geo["error"])
            continue

        key = (geo["x"], geo["y"])
        found = station_cache.get(key)
        if found is None:
            found = kakao_nearest_station(geo["x"], geo["y"])
            station_cache[key] = found
            stats["station_calls"] += 1
            if "error" in found:
                log(f"[station] 역 조회 실패 {address} — {found['error']}")
        else:
            stats["station_cache_hits"] += 1
        if "error" in found:
            item["nearest_station"] = None
            stats["failed"] += 1
            note_error(address, "station", found["error"])
            continue

        item["nearest_station"] = found["station"]
        stats["matched"] += 1

    log(
        f"[station] 매물 {stats['items']}건 중 {stats['matched']}건 역세권 계산 / 실패 {stats['failed']}건 "
        f"(주소 호출 {stats['address_calls']}·캐시 {stats['address_cache_hits']}, "
        f"역 호출 {stats['station_calls']}·캐시 {stats['station_cache_hits']})"
    )
    return stats


# ---------------------------------------------------------------- 수집


def recent_months(count: int = 2) -> list[str]:
    """이번 달부터 거슬러 올라간 'YYYYMM' 목록 (KST 기준).

    월을 코드에 박아 두면 해가 바뀌는 순간 조용히 옛 달만 조회하게 되므로,
    실행 시점 기준으로 만든다. DEAL_MONTHS 환경변수로 덮어쓸 수 있다.
    """
    now = datetime.now(KST)
    months: list[str] = []
    year, month = now.year, now.month
    for _ in range(count):
        months.append(f"{year}{month:02d}")
        month -= 1
        if month == 0:
            year, month = year - 1, 12
    return months


DEAL_MONTHS = [
    m.strip() for m in os.environ.get("DEAL_MONTHS", "").split(",") if m.strip()
] or recent_months(2)  # 최신월 → 이전월 순


def fetch_rent() -> dict:
    """연립다세대 전월세 실거래가 — 조건 통과 매물만 추린다."""
    result = {
        "endpoint": RENT_URL,
        "lawd_cd": LAWD_CD,
        "criteria": {
            "max_deposit_manwon": MAX_DEPOSIT,
            "max_monthly_rent_manwon": MAX_MONTHLY_RENT,
            "max_items": MAX_TRADES,
        },
        "months": {},
        "total_matched": 0,
        "items": [],
        "errors": [],
    }
    collected: list[dict] = []

    for month_index, month in enumerate(DEAL_MONTHS):
        if month_index:
            time.sleep(MONTH_GAP)
        month_stat = {
            "scanned": 0,
            "pages_fetched": 0,
            "total_count": 0,
            "collected": 0,
        }
        result["months"][month] = month_stat
        for page in range(1, MAX_PAGES + 1):
            params = {
                "serviceKey": SECRET,
                "LAWD_CD": LAWD_CD,
                "DEAL_YMD": month,
                "numOfRows": ROWS_PER_PAGE,
                "pageNo": page,
            }
            root, meta, status = request_with_retry(RENT_URL, params, month)
            if root is None:
                err = {"month": month, "status": status, **meta}
                result["errors"].append(err)
                log(f"[rent:{month}] 오류 status={status} code={meta.get('code')} msg={meta.get('message')}")
                break

            items = items_of(root)
            month_stat["pages_fetched"] += 1
            month_stat["total_count"] = total_count_of(root)
            month_stat["scanned"] += len(items)

            # 1페이지 앞부분 몇 건을 그대로 남겨 두면 필터가 왜 걸렸는지 나중에 확인하기 쉽다.
            if page == 1:
                month_stat["raw_preview"] = [
                    {
                        "dealamt_deposit": text_of(it, "deposit"),
                        "dealamt_rent": text_of(it, "monthlyRent"),
                        "umd_nm": text_of(it, "umdNm"),
                        "jibun": text_of(it, "jibun"),
                        "house_type": text_of(it, "houseType"),
                        "contract_type": text_of(it, "contractType"),
                    }
                    for it in items[:3]
                ]

            for item in items:
                if len(collected) >= MAX_TRADES:
                    break
                deposit = to_int(text_of(item, "deposit"))
                rent = to_int(text_of(item, "monthlyRent"))
                if deposit > MAX_DEPOSIT or rent > MAX_MONTHLY_RENT:
                    continue
                deal_date = "-".join(
                    part.zfill(2)
                    for part in (
                        text_of(item, "dealYear"),
                        text_of(item, "dealMonth"),
                        text_of(item, "dealDay"),
                    )
                    if part
                )
                collected.append(
                    {
                        "deal_month": month,
                        "deal_date": deal_date,
                        "deposit_manwon": deposit,
                        "monthly_rent_manwon": rent,
                        "umd_nm": text_of(item, "umdNm"),
                        "jibun": text_of(item, "jibun"),
                        "exclu_use_ar_m2": text_of(item, "excluUseAr"),
                        "floor": text_of(item, "floor"),
                        "build_year": text_of(item, "buildYear"),
                        "house_type": text_of(item, "houseType"),
                        "contract_type": text_of(item, "contractType"),
                        "use_rr_right": text_of(item, "useRRRight"),
                    }
                )
                month_stat["collected"] += 1

            # 100건이 찼어도 첫 페이지는 모두 조회해 월별 전체 건수를 남긴다.
            if len(collected) >= MAX_TRADES:
                break
            if month_stat["scanned"] >= month_stat["total_count"] or not items:
                break

        log(
            f"[rent:{month}] 조회 {month_stat['scanned']}건 / 전체 {month_stat['total_count']}건 "
            f"/ 조건 통과 후 수집 {month_stat['collected']}건"
            + (" (상한 100건 도달 후 통계만 수집)" if month_stat["collected"] and len(collected) >= MAX_TRADES else "")
        )

    collected.sort(key=lambda x: (x["monthly_rent_manwon"], x["deposit_manwon"]))
    result["items"] = collected[:MAX_TRADES]
    result["total_matched"] = len(result["items"])
    return result


def fetch_building(sample: dict) -> dict:
    """건축물대장 표제부 — 위반건축물 여부·주용도·사용승인일."""
    out = {
        "query": {k: v for k, v in sample.items() if k != "label"},
        "label": sample["label"],
        "ok": False,
        "records": [],
        "errors": [],
    }
    params = {
        "serviceKey": SECRET,
        "sigunguCd": sample["sigunguCd"],
        "bjdongCd": sample["bjdongCd"],
        "bun": sample["bun"],
        "ji": sample["ji"],
        "numOfRows": 10,
        "pageNo": 1,
    }
    root, meta, status = request_with_retry(BLDG_URL, params, f"bldg:{sample['label']}")
    if root is None:
        out["errors"].append({"status": status, **meta})
        log(f"[bldg:{sample['label']}] 오류 status={status} code={meta.get('code')} msg={meta.get('message')}")
        return out

    for item in items_of(root):
        out["records"].append(
            {
                "vltn_bld_yn": text_of(item, "vltnBldYn"),  # 위반건축물 여부
                "main_purps": text_of(item, "mainPurpsCdNm"),  # 주용도
                "use_apr_day": text_of(item, "useAprDay"),  # 사용승인일
                "plat_plc": text_of(item, "platPlc"),  # 대지위치
                "new_plat_plc": text_of(item, "newPlatPlc"),
                "bld_nm": text_of(item, "bldNm"),
                "tot_area_m2": text_of(item, "totArea"),
                "hhld_cnt": text_of(item, "hhldCnt"),
                "grnd_flr_cnt": text_of(item, "grndFlrCnt"),
                "ugrnd_flr_cnt": text_of(item, "ugrndFlrCnt"),
                "strct": text_of(item, "strctCdNm"),
                "roof": text_of(item, "roofCdNm"),
                "etc_purps": text_of(item, "etcPurps"),
            }
        )
    out["ok"] = bool(out["records"])
    log(
        f"[bldg:{sample['label']}] 응답 성공 status={status} 레코드 {len(out['records'])}건 "
        + (
            "| 주용도={} 위반={} 사용승인일={}".format(
                out["records"][0]["main_purps"],
                out["records"][0]["vltn_bld_yn"],
                out["records"][0]["use_apr_day"],
            )
            if out["records"]
            else "| 레코드 없음"
        )
    )
    return out


# ---------------------------------------------------------------- 실거래 시세 벤치마크 (배지)
#
# 목적: 집컷 매물이 '같은 동네·같은 조건 실거래'의 중앙값보다 확실히 싼지 판정해
#       매물 카드에 '실거래 대비 -2,100만' 배지를 붙인다. 노이즈 제로가 최우선이라,
#       조건이 하나라도 어긋나면 배지를 붙이지 않고 이유를 남긴다.
#
# 비교군(코호트) = 같은 법정동 + 같은 건물유형 + 전용면적 ±15% + 같은 연식대 + 순수 전세
#                  (월세 0원 · 반전세 제외) + 지하/반지하 제외 · 해제 계약 제외
# 배지 조건 = 표본 4건 이상 · 서로 다른 건물 2동 이상 · 중앙값 대비 1,500만 원 이상
#             그리고 7% 이상 저렴

# 벤치마크 대상 법정동·구 — config/regions.json 의 benchmarks.districts / months 에서 온다(없으면 기본값).
_BENCH_CFG = (_RC.get("benchmarks") or {})
BENCH_DISTRICTS = [
    (str(d["lawd_cd"]), str(d["gu"])) for d in (_BENCH_CFG.get("districts") or [])
] or [
    ("11620", "관악구"),
    ("11590", "동작구"),
    ("11440", "마포구"),
    ("11560", "영등포구"),
]
BENCH_MONTH_COUNT = int(_BENCH_CFG.get("months") or 6)
BENCH_MONTHS = [
    m.strip() for m in os.environ.get("BENCH_MONTHS", "").split(",") if m.strip()
] or recent_months(BENCH_MONTH_COUNT)

BENCH_TYPES = [
    ("villa", "연립다세대", "https://apis.data.go.kr/1613000/RTMSDataSvcRHRent/getRTMSDataSvcRHRent"),
    ("officetel", "오피스텔", "https://apis.data.go.kr/1613000/RTMSDataSvcOffiRent/getRTMSDataSvcOffiRent"),
    ("apt", "아파트", "https://apis.data.go.kr/1613000/RTMSDataSvcAptRent/getRTMSDataSvcAptRent"),
]

BENCH_PAGE_ROWS = 1000
BENCH_MAX_PAGES = 8
BENCH_CALL_GAP = 0.12  # 연속 호출 사이 간격(초) — 공공데이터포털 초당 한도 보호

AREA_TOLERANCE = 0.15  # 전용면적 ±15% (바깥 한계)
# 전용면적이 가까운 실거래를 먼저 쓰고, 표본이 모자랄 때만 바깥 한계까지 넓힌다.
# 같은 ±15% 안이라도 7평과 9평은 값이 다르기 때문에, 넓은 밴드는 표본이 많을 때만 인정한다.
AREA_BANDS = [(0.07, 4), (0.12, 6), (0.15, 10)]
MIN_COHORT_SAMPLES = 4  # 표본 4건 미만이면 판단하지 않는다
MIN_COHORT_BUILDINGS = 2  # 같은 건물 거래만으로는 코호트로 인정하지 않는다
MIN_DIFF_MANWON = 1500  # 중앙값 대비 최소 1,500만 원 저렴
MIN_DIFF_PCT = 7.0  # 그리고 최소 7% 저렴
MAX_DIFF_PCT = 25.0  # 25% 넘게 싸면 배지 대신 '확인 필요'로 돌린다 (대개 입력 오류·다른 조건)
MIN_JEONSE_DEPOSIT = 3000  # 만원 — 이보다 낮은 '전세'는 실거래 신고 오류로 본다
MAX_JEONSE_DEPOSIT = 100000  # 만원

# 연식대 — 신축/준신축/구축을 섞으면 시세 비교가 무너진다
ERA_BUCKETS = [
    (2018, "new", "2018년 이후"),
    (2013, "semi", "2013~2017년"),
    (0, "old", "2012년 이전"),
]

# 매물 시트의 건물유형 표기 → 비교군 건물유형
CLASS_LABELS = {
    "villa": "다세대·빌라",
    "officetel": "오피스텔",
    "apt": "아파트",
}

LISTINGS_PATH = str(DATA_DIR / "listings.json")
BENCH_OUT_PATH = str(DATA_DIR / "market-benchmarks.json")


def bench_listing_districts() -> list[tuple[str, str]]:
    """listings.json 에 매물이 올라온 구 중 아직 BENCH_DISTRICTS 에 없는 구(법정동 코드, 이름).

    config/regions.json 의 benchmarks.districts 는 핵심 4개 구만 적혀 있어서, 매물이 새 권역
    (용산·구로·서초·강남·광명·금천 등)으로 늘어나도 그 동네 실거래 비교군이 없어 배지가 붙지
    않는다. config 의 gus(법정동 코드·동 목록)로 매물이 있는 구를 판정해 자동으로 덧붙인다.
    """
    try:
        payload = json.loads(Path(LISTINGS_PATH).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    rows = payload.get("listings") if isinstance(payload, dict) else None
    active = [r for r in (rows or []) if isinstance(r, dict) and is_active_listing(r)]
    if not active:
        return []
    gu_names = {str(r.get("gu") or "").strip() for r in active}
    blob = "\n".join(f"{r.get('title') or ''} {r.get('dong') or ''}" for r in active)
    have = {code for code, _ in BENCH_DISTRICTS}
    out: list[tuple[str, str]] = []
    for g in (_RC.get("gus") or []):
        code, name = str(g.get("lawd_cd") or ""), str(g.get("name") or "")
        if not code or not name or code in have:
            continue
        hit = name in gu_names or any(
            str(d.get("name") or "") and re.search(re.escape(str(d["name"])) + r"(?=\s|·|$)", blob)
            for d in (g.get("dongs") or [])
        )
        if hit:
            out.append((code, name))
            have.add(code)
    return out


def benchmark_districts() -> list[tuple[str, str]]:
    """실거래를 받을 구 목록 — config 의 benchmarks.districts + 매물이 있는 나머지 구."""
    return BENCH_DISTRICTS + bench_listing_districts()


def to_float(value, default: float = 0.0) -> float:
    try:
        return float(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        return default


def median_of(values: list[float]) -> float:
    ordered = sorted(values)
    n = len(ordered)
    if not n:
        return 0.0
    mid = n // 2
    if n % 2:
        return float(ordered[mid])
    return (ordered[mid - 1] + ordered[mid]) / 2.0


def quantile_of(values: list[float], q: float) -> float:
    """정렬된 값들의 q 분위(0~1). 표본 분포를 함께 보여 주려고 쓴다."""
    ordered = sorted(values)
    if not ordered:
        return 0.0
    pos = (len(ordered) - 1) * q
    low = int(math.floor(pos))
    high = min(low + 1, len(ordered) - 1)
    if low == high:
        return float(ordered[low])
    return ordered[low] + (ordered[high] - ordered[low]) * (pos - low)


def era_of(year: int) -> tuple[str, str]:
    for cutoff, key, label in ERA_BUCKETS:
        if year >= cutoff:
            return key, label
    return "old", "2012년 이전"


def class_of_listing_type(type_text: str) -> str | None:
    """매물 spec 첫 칸의 건물유형 표기를 비교군 유형으로 옮긴다."""
    s = re.sub(r"\s+", "", str(type_text or ""))
    if not s:
        return None
    if "오피스텔" in s:
        return "officetel"
    if "아파트" in s or "주상복합" in s:
        return "apt"
    if "도시형" in s:
        # 원룸형 도시형생활주택은 연립·다세대 계열로 신고되는 경우가 많아 같은 유형으로 본다
        return "villa"
    if any(k in s for k in ("다세대", "빌라", "연립", "연립주택")):
        return "villa"
    return None


def parse_bench_row(item, cls: str, lawd: str, month: str) -> dict | None:
    """전월세 실거래 1건 → 비교군 원장 행. 순수 전세가 아니면 None."""
    if to_int(text_of(item, "monthlyRent")) != 0:
        return None  # 순수 전세만 (반전세는 전월세전환율 왜곡으로 제외)
    deposit = to_int(text_of(item, "deposit"))
    if deposit < MIN_JEONSE_DEPOSIT or deposit > MAX_JEONSE_DEPOSIT:
        return None
    area = to_float(text_of(item, "excluUseAr"))
    year = to_int(text_of(item, "buildYear"))
    if area <= 0 or year <= 0:
        return None
    floor = text_of(item, "floor")
    if is_basement_floor(floor) or "옥탑" in floor:
        return None  # 지하·반지하·옥탑은 같은 건물 안에서도 시세가 다르다
    if text_of(item, "cdealType") or text_of(item, "cdealDay"):
        return None  # 해제(취소) 신고분
    return {
        "cls": cls,
        "lawd": lawd,
        "month": month,
        "umd": text_of(item, "umdNm"),
        "jibun": text_of(item, "jibun"),
        "area": area,
        "year": year,
        "deposit": deposit,
        "house": text_of(item, "houseType"),
        "contract": text_of(item, "contractType"),
    }


def fetch_benchmark_trades() -> dict:
    """매물이 있는 구 × 최근 6개월 × 3유형 전월세 실거래 — 배지 비교군 원장."""
    districts = benchmark_districts()
    result: dict = {
        "months": BENCH_MONTHS,
        "districts": [{"lawd_cd": c, "name": n} for c, n in districts],
        "rows": [],
        "sources": {},
        "errors": [],
        "calls": 0,
    }
    unsubscribed: set[str] = set()
    for lawd, gungu in districts:
        for month in BENCH_MONTHS:
            for cls, label, url in BENCH_TYPES:
                tag = f"{gungu} {month} {label}"
                if cls in unsubscribed:
                    # 같은 유형이 이미 '미등록 서비스키'로 되돌아왔으면 남은 달은 부르지 않는다
                    result["sources"][tag] = {"reported": 0, "received": 0, "pure_jeonse": 0, "not_subscribed": True}
                    continue
                kept = 0
                total = 0
                page = 1
                fetched = 0
                while page <= BENCH_MAX_PAGES:
                    params = {
                        "serviceKey": SECRET,
                        "LAWD_CD": lawd,
                        "DEAL_YMD": month,
                        "numOfRows": BENCH_PAGE_ROWS,
                        "pageNo": page,
                    }
                    root, meta, status = request_with_retry(url, params, tag, attempts=2)
                    result["calls"] += 1
                    if root is None:
                        result["errors"].append({"source": tag, "status": status, **meta})
                        if str(meta.get("code")) == "SERVICE_KEY_IS_NOT_REGISTERED_ERROR":
                            unsubscribed.add(cls)
                            log(f"[bench:{tag}] 이 인증키로는 '{label}' 전월세 API가 등록되어 있지 않습니다 — 이 유형은 건너뜁니다.")
                        else:
                            log(f"[bench:{tag}] 오류 status={status} code={meta.get('code')} msg={meta.get('message')}")
                        break
                    items = items_of(root)
                    total = total_count_of(root) or total
                    for item in items:
                        row = parse_bench_row(item, cls, lawd, month)
                        if row is not None:
                            result["rows"].append(row)
                            kept += 1
                    fetched += len(items)
                    # 서버가 numOfRows 를 100으로 깎아 주는 경우가 있어 받은 건수로 판단한다
                    if not items or fetched >= total:
                        break
                    page += 1
                    time.sleep(BENCH_CALL_GAP)
                result["sources"][tag] = {"reported": total, "received": fetched, "pure_jeonse": kept}
                time.sleep(BENCH_CALL_GAP)
    log(
        f"[bench] 실거래 {len(result['rows'])}건 수집 "
        f"(호출 {result['calls']}회 · 오류 {len(result['errors'])}건)"
        + (f" · 미등록 유형: {', '.join(sorted(unsubscribed))}" if unsubscribed else "")
    )
    result["not_subscribed"] = sorted(unsubscribed)
    return result


def load_bench_listings() -> list[dict]:
    """매물 시트 내보내기(data/listings.json)에서 '지금 노출 중' 매물만 읽는다."""
    try:
        with open(LISTINGS_PATH, encoding="utf-8") as fp:
            payload = json.load(fp)
    except (OSError, json.JSONDecodeError) as exc:
        log(f"[bench] 매물 JSON을 읽지 못했습니다: {exc}")
        return []
    rows = payload.get("listings") if isinstance(payload, dict) else None
    return [r for r in (rows or []) if isinstance(r, dict)]


def is_active_listing(row: dict) -> bool:
    status = str(row.get("active") or "").strip()
    if status == "계약완료":
        return False
    return status.upper() != "FALSE"


def parse_listing_terms(row: dict) -> dict:
    """매물 제목·스펙 문자열에서 법정동·유형·전용면적·준공연도를 뽑는다."""
    title = str(row.get("title") or "")
    spec = str(row.get("spec") or "")
    type_text = spec.split("·")[0].strip()
    area_m = re.search(r"전용\s*([\d.]+)\s*㎡", spec)
    # '2023년 준공' 뿐 아니라 '2023.08 준공' · '2026.11 사용승인' · '2020.10.15 사용승인' 처럼
    # 날짜까지 적는 표기도 받는다.
    year_m = re.search(
        r"((?:19|20)\d{2})(?:\s*년|[.\-]\s*\d{1,2}(?:[.\-]\s*\d{1,2})?(?=\s*(?:준공|사용승인|신축|입주)))",
        spec,
    )
    return {
        "title": title,
        "spec": spec,
        "type_text": type_text,
        "area": to_float(area_m.group(1)) if area_m else 0.0,
        "year": to_int(year_m.group(1)) if year_m else 0,
        "rank": row.get("rank"),
        "article_id": str(row.get("article_id") or "").strip(),
        "deposit": to_int(row.get("deposit")),
        "rent": to_float(row.get("rent")),   # 소수점 월세("28.6" 등) 오인식 방지
    }


def resolve_dong(title: str, known_dongs: set[str]) -> str | None:
    """제목에서 실제 법정동을 고른다.

    중개사가 '봉천동 인헌동 · …'처럼 상위 동네와 실제 법정동을 함께 적는 경우가 있어,
    실거래 데이터에 실제로 존재하는 법정동 중 제목에서 가장 뒤에 나온 것을 쓴다.
    """
    best = None
    best_key = (-1, -1)
    for dong in known_dongs:
        pos = title.rfind(dong)
        if pos < 0:
            continue
        # 긴 이름을 먼저(신공덕동 > 공덕동), 같으면 제목 뒤쪽에 나온 쪽(봉천동 인헌동 > 봉천동)
        key = (len(dong), pos)
        if key > best_key:
            best, best_key = dong, key
    return best


def cohort_of(rows_by_key: dict, cls: str, umd: str, era_key: str, area: float) -> tuple[list[dict], float]:
    """같은 동·유형·연식대에서 전용면적이 가장 가까운 실거래부터 모은다."""
    pool = [r for r in rows_by_key.get((cls, umd, era_key), []) if r["area"] > 0]
    for tolerance, need in AREA_BANDS:
        band = [r for r in pool if abs(r["area"] - area) <= area * tolerance]
        if len(band) >= need:
            return band, tolerance
    outer = AREA_BANDS[-1][0]
    return [r for r in pool if abs(r["area"] - area) <= area * outer], outer


def build_benchmarks(trades: dict, listings: list[dict]) -> dict:
    """실거래 원장 + 매물 목록 → 매물별 배지 판정 결과."""
    rows = trades["rows"]
    rows_by_key: dict = {}
    for row in rows:
        era_key, _ = era_of(row["year"])
        rows_by_key.setdefault((row["cls"], row["umd"], era_key), []).append(row)

    known_dongs = {r["umd"] for r in rows if r["umd"]}
    entries: dict = {}
    skipped: list = []
    suspects: list = []
    all_by_article: dict = {}  # articleId → 통합 레코드 (bucket 으로 상태 구분)
    checked = 0

    for row in listings:
        if not is_active_listing(row):
            continue
        terms = parse_listing_terms(row)
        label = f"#{terms['rank']} {terms['title'][:40]}"

        if terms["rent"] > 0:
            skipped.append({"rank": terms["rank"], "title": terms["title"], "reason": "전세가 아님(월세)"})
            continue
        cls = class_of_listing_type(terms["type_text"])
        if not cls:
            skipped.append({"rank": terms["rank"], "title": terms["title"], "reason": f"건물유형 판정 불가({terms['type_text']})"})
            continue
        if terms["area"] <= 0:
            skipped.append({"rank": terms["rank"], "title": terms["title"], "reason": "전용면적 없음"})
            continue
        if terms["year"] <= 0:
            skipped.append({"rank": terms["rank"], "title": terms["title"], "reason": "준공연도 없음"})
            continue
        umd = resolve_dong(terms["title"], known_dongs)
        if not umd:
            skipped.append({"rank": terms["rank"], "title": terms["title"], "reason": "수집한 실거래에 없는 법정동(또는 미확인)"})
            continue
        if terms["deposit"] < MIN_JEONSE_DEPOSIT:
            skipped.append({"rank": terms["rank"], "title": terms["title"], "reason": f"보증금 {terms['deposit']}만 — 전세로 보기 어려움"})
            continue

        checked += 1
        era_key, era_label = era_of(terms["year"])
        cohort, used_tol = cohort_of(rows_by_key, cls, umd, era_key, terms["area"])
        buildings = {(r["jibun"] or f"{r['month']}-{i}") for i, r in enumerate(cohort)}
        base = {
            "rank": terms["rank"],
            "title": terms["title"],
            "sampleCount": len(cohort),
            "buildingCount": len(buildings),
        }
        if len(cohort) < MIN_COHORT_SAMPLES:
            skipped.append({**base, "reason": "표본 부족"})
            if terms["article_id"]:
                all_by_article[terms["article_id"]] = {
                    "articleId": terms["article_id"], "rank": terms["rank"],
                    "deposit": terms["deposit"], "medianDepositManwon": None,
                    "diffManwon": None, "diffPct": None,
                    "sampleCount": len(cohort), "buildingCount": len(buildings),
                    "cohortLabel": None, "bucket": "normal", "reason": "표본 부족",
                }
            continue
        if len(buildings) < MIN_COHORT_BUILDINGS:
            skipped.append({**base, "reason": "표본이 한 건물에 몰림"})
            if terms["article_id"]:
                all_by_article[terms["article_id"]] = {
                    "articleId": terms["article_id"], "rank": terms["rank"],
                    "deposit": terms["deposit"], "medianDepositManwon": None,
                    "diffManwon": None, "diffPct": None,
                    "sampleCount": len(cohort), "buildingCount": len(buildings),
                    "cohortLabel": None, "bucket": "normal", "reason": "표본이 한 건물에 몰림",
                }
            continue

        med = median_of([r["deposit"] for r in cohort])
        diff = terms["deposit"] - med
        pct = (diff / med * 100.0) if med else 0.0
        areas = [r["area"] for r in cohort]
        deposits = [r["deposit"] for r in cohort]
        cohort_label = (
            f"{umd} {CLASS_LABELS.get(cls, cls)} · {era_label} · "
            f"전용 {min(areas):.1f}~{max(areas):.1f}㎡ · 순수 전세"
        )
        if diff > -MIN_DIFF_MANWON or pct > -MIN_DIFF_PCT:
            reason = f"할인 폭 미달({diff:+,.0f}만 · {pct:+.1f}%)"
            skipped.append({**base, "reason": reason})
            # 표본이 계산된 매물이므로 all_by_article 에도 등록
            if terms["article_id"]:
                all_by_article[terms["article_id"]] = {
                    "articleId": terms["article_id"],
                    "rank": terms["rank"],
                    "deposit": terms["deposit"],
                    "medianDepositManwon": int(round(med / 10.0) * 10),
                    "diffManwon": int(round(diff / 10.0) * 10),
                    "diffPct": round(pct, 1),
                    "sampleCount": len(cohort),
                    "buildingCount": len(buildings),
                    "cohortLabel": cohort_label,
                    "bucket": "normal",
                    "reason": reason,
                }
            continue
        if pct <= -MAX_DIFF_PCT:
            # 중앙값보다 25% 넘게 싸면 대개 시트 값 오류·다른 계약 조건이다. 사용자에게는 안 보여 주고 확인 대상으로 남긴다.
            suspect_entry = {
                **base,
                "deposit": terms["deposit"],
                "medianDepositManwon": int(round(med / 10.0) * 10),
                "diffManwon": int(round(diff / 10.0) * 10),
                "diffPct": round(pct, 1),
                "cohortLabel": cohort_label,
                "reason": "할인 폭 과대 — 시트 보증금·월세를 확인하세요",
            }
            suspects.append(suspect_entry)
            if terms["article_id"]:
                all_by_article[terms["article_id"]] = {
                    "articleId": terms["article_id"],
                    "rank": terms["rank"],
                    "deposit": terms["deposit"],
                    "medianDepositManwon": suspect_entry["medianDepositManwon"],
                    "diffManwon": suspect_entry["diffManwon"],
                    "diffPct": suspect_entry["diffPct"],
                    "sampleCount": len(cohort),
                    "buildingCount": len(buildings),
                    "cohortLabel": cohort_label,
                    "bucket": "suspect",
                    "reason": suspect_entry["reason"],
                }
            log(f"[bench] 확인 필요 {label} → {diff:+,.0f}만({pct:+.1f}%) · {cohort_label}")
            continue

        diff_rounded = int(round(diff / 10.0) * 10)
        years = sorted({r["year"] for r in cohort})
        nearest = sorted(cohort, key=lambda r: abs(r["area"] - terms["area"]))[:3]
        key = terms["article_id"] or f"{terms['title']}|{terms['spec']}"
        entries[key] = {
            "key": key,
            "articleId": terms["article_id"],
            "rank": terms["rank"],
            "title": terms["title"],
            "deposit": terms["deposit"],
            "medianDepositManwon": int(round(med / 10.0) * 10),
            "diffManwon": diff_rounded,
            "diffPct": round(pct, 1),
            "sampleCount": len(cohort),
            "buildingCount": len(buildings),
            "areaBandPct": round(used_tol * 100),
            "cohortLabel": cohort_label,
            "basisLabel": f"최근 {len(BENCH_MONTHS)}개월 동일 조건 {len(cohort)}건 중앙값 기준",
            "badgeText": f"실거래 중앙값 대비 -{abs(diff_rounded):,}만 (표본 {len(cohort)}건)",
            "buildYearRange": [years[0], years[-1]],
            "houseTypes": sorted({r["house"] for r in cohort if r["house"]}),
            "cohortDepositRange": [min(deposits), max(deposits)],
            "cohortDeciles": [
                int(round(quantile_of(deposits, q) / 10.0) * 10) for q in (0.1, 0.25, 0.5, 0.75, 0.9)
            ],
            "nearest": [
                {"area": round(r["area"], 1), "year": r["year"], "deposit": r["deposit"], "month": r["month"], "jibun": r["jibun"]}
                for r in nearest
            ],
        }
        log(f"[bench] 배지 {label} → {entries[key]['badgeText']} · {cohort_label}")
        if terms["article_id"]:
            all_by_article[terms["article_id"]] = {
                "articleId": terms["article_id"],
                "rank": terms["rank"],
                "deposit": terms["deposit"],
                "medianDepositManwon": entries[key]["medianDepositManwon"],
                "diffManwon": entries[key]["diffManwon"],
                "diffPct": entries[key]["diffPct"],
                "sampleCount": len(cohort),
                "buildingCount": len(buildings),
                "cohortLabel": cohort_label,
                "bucket": "badge",
                "reason": entries[key]["badgeText"],
            }

    month_min, month_max = min(BENCH_MONTHS), max(BENCH_MONTHS)
    return {
        "schema": "zipcut.market-benchmarks.v1",
        "source": "국토교통부 전월세 실거래가 (공공데이터포털)",
        "window": {
            "months": sorted(BENCH_MONTHS),
            "monthRange": f"{month_min}~{month_max}",
            "districts": [{"lawd_cd": c, "name": n} for c, n in benchmark_districts()],
            "types": [{"key": k, "label": l} for k, l, _ in BENCH_TYPES],
        },
        "rules": {
            "pureJeonseOnly": True,
            "areaTolerancePct": int(AREA_TOLERANCE * 100),
            "areaBands": [{"pct": int(t * 100), "minSamples": n} for t, n in AREA_BANDS],
            "eraBuckets": [{"key": k, "label": l, "since": c} for c, k, l in ERA_BUCKETS],
            "minSamples": MIN_COHORT_SAMPLES,
            "minBuildings": MIN_COHORT_BUILDINGS,
            "minDiffManwon": MIN_DIFF_MANWON,
            "minDiffPct": MIN_DIFF_PCT,
        },
        "stats": {
            "transactions": len(rows),
            "cohorts": len(rows_by_key),
            "listingsChecked": checked,
            "badged": len(entries),
            "suspects": len(suspects),
            "skipped": len(skipped),
        },
        "entries": entries,
        "suspects": suspects,
        "skipped": skipped,
        "all_by_article": all_by_article,
        "sources": {
            tag: stat for tag, stat in sorted(trades.get("sources", {}).items()) if stat.get("reported")
        },
        "apiErrors": trades.get("errors", [])[:8],
        "notSubscribedTypes": trades.get("not_subscribed", []),
    }


def run_benchmarks(previous: dict | None) -> dict | None:
    """벤치마크 수집·판정 실행. 실패하면 None(기존 값을 유지한다)."""
    trades = fetch_benchmark_trades()
    if len(trades["rows"]) < 500:
        log(f"[bench] 실거래 {len(trades['rows'])}건 — 수집 실패로 보고 벤치마크를 갱신하지 않습니다.")
        return None
    bench = build_benchmarks(trades, load_bench_listings())
    bench["errors"] = trades["errors"][:5]
    log(
        f"[bench] 매물 {bench['stats']['listingsChecked']}건 판정 → 배지 {bench['stats']['badged']}건 "
        f"(제외 {bench['stats']['skipped']}건)"
    )
    if previous and previous.get("entries") == bench["entries"] and previous.get("generated_at"):
        # 판정 결과가 그대로면 생성 시각도 유지한다(불필요한 커밋 방지)
        bench["generated_at"] = previous["generated_at"]
    else:
        bench["generated_at"] = datetime.now(KST).isoformat(timespec="seconds")
    return bench


# ---------------------------------------------------------------- 저장


def strip_stamp(payload: dict) -> dict:
    """updated_at·last_success_at 만 다른 두 스냅샷을 '같은 내용'으로 보기 위한 비교용 사본."""
    body = dict(payload)
    body.pop("updated_at", None)
    body.pop("last_success_at", None)
    return body


def load_snapshot() -> dict | None:
    """직전 스냅샷. 실패한 구간을 이 값으로 메우는 데 쓴다."""
    try:
        with open(OUT_PATH, encoding="utf-8") as fp:
            data = json.load(fp)
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def snapshot_age_hours() -> float | None:
    """마지막 '실제 수집'이 몇 시간 전인지. 마지막 성공 시각이 없으면 updated_at 으로 대신한다."""
    previous = load_snapshot()
    if not previous:
        return None
    stamp = previous.get("last_success_at") or previous.get("updated_at")
    try:
        when = datetime.fromisoformat(str(stamp))
    except (TypeError, ValueError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=KST)
    return (datetime.now(KST) - when).total_seconds() / 3600


def _give_up(reason: str) -> int:
    """업스트림에 닿지 못했을 때의 종료. 데이터가 아직 새것이면 경고(3), 오래됐으면 실패(1)."""
    log(f"오류: {reason}")
    log(f"      → 기존 스냅샷은 그대로 두고 이번 갱신만 건너뜁니다 (연속 연결 실패 {_network_failures}회).")
    age = snapshot_age_hours()
    if age is None:
        log("      기존 스냅샷이 없어 이번 동기화는 실패로 처리합니다.")
        annotate("error", f"공공데이터 동기화 실패: {reason} (기존 스냅샷 없음)")
        return 1
    log(f"      기존 스냅샷 나이: {age:.1f}시간 (기준 {STALE_HOURS:.0f}시간)")
    if age > STALE_HOURS:
        log("      기준을 넘었습니다 → 실패로 처리합니다(새 러너로 다시 시도해야 함).")
        annotate("error", f"공공데이터 스냅샷이 {age:.0f}시간째 갱신되지 않았습니다: {reason}")
        return 1
    log("      아직 기준 안이라 경고로 넘깁니다(exit %d)." % EXIT_UPSTREAM_UNREACHABLE)
    annotate("warning", f"공공데이터 동기화를 건너뜁니다(기존 데이터 유지): {reason}")
    return EXIT_UPSTREAM_UNREACHABLE


def _carried_exit(rent: dict, bldg_errors: list[dict]) -> int:
    """직전 값을 이어 쓴 회차의 종료 코드.

    인증 오류처럼 재시도로 풀리지 않는 응답은 바로 실패로 올리고(exit 1),
    연결 문제로 버었 때는 스냅샷이 STALE_HOURS 를 넘겼을 때만 실패로 올린다.
    """
    codes = [str(e.get("code")) for e in ((rent.get("last_attempt") or {}).get("errors") or [])]
    codes += [str(e.get("code")) for e in bldg_errors]
    hard = sorted({c for c in codes if c and c != "NETWORK"})
    if hard:
        log(f"오류: 직전 스냅샷으로 대체한 건 맞지만, 고쳤야 할 응답이 왔습니다: {', '.join(hard)}")
        annotate("error", f"공공데이터 API 오류({', '.join(hard)}) — 인증키·활용신청 상태를 확인하세요")
        return 1
    age = snapshot_age_hours()
    if age is not None and age > STALE_HOURS:
        log(f"오류: 스냅샷이 {age:.0f}시간째 새 데이터를 못 받았습니다 (기준 {STALE_HOURS:.0f}시간).")
        annotate("error", f"공공데이터 스냅샷이 {age:.0f}시간째 갱신되지 않았습니다")
        return 1
    return 0


def probe_upstream(attempts: int = 2) -> bool:
    """수집 전에 회선을 먼저 찔러 본다 — 키 없는 요청이 아니라 '인증 호출 1건'으로.

    게이트웨이는 키 없는 요청에 401 을 즉시 돌려주지만(그래서 도달 판정이 안 된다),
    실제 문제는 '인증 호출'이 해외 러너 IP 에서 30초 타임아웃으로 버려지는 것이다.
    그래서 실제와 같은 인증 호출을 1건만 보내 보고, 한 번이라도 응답(200·401·429 등)이 오면
    회선은 열린 것으로 본다. 막힌 러너에서 30초 타임아웃을 여러 번 태우지 않도록 여기서 끝낸다.
    """
    global _network_failures
    try:
        remote_ip = socket.gethostbyname("apis.data.go.kr")
    except OSError as exc:
        remote_ip = "DNS 실패"
        log(f"[probe] DNS 조회 실패: {exc}")

    params = {
        "serviceKey": SECRET,
        "LAWD_CD": LAWD_CD,
        "DEAL_YMD": DEAL_MONTHS[0],
        "numOfRows": 1,
        "pageNo": 1,
    }
    for attempt in range(1, attempts + 1):
        started = time.time()
        try:
            if SECRET:
                status, body = http_get(RENT_URL, params)
            else:
                req = urllib.request.Request(RENT_URL, headers={"User-Agent": "zipcut-data-sync/1.0"})
                try:
                    with urllib.request.urlopen(req, timeout=PROBE_TIMEOUT) as resp:
                        status, body = resp.status, b""
                except urllib.error.HTTPError as exc:
                    status, body = exc.code, b""
        except UpstreamUnreachable:
            log("[probe] 연결 실패가 예산을 넘었습니다 — 회선이 막힌 것으로 봅니다.")
            return False
        elapsed = time.time() - started
        if status:
            _network_failures = 0
            code = ""
            if body:
                _, meta = parse_payload(body)
                code = f" · {meta.get('code')}"
            log(f"[probe] apis.data.go.kr 도달 OK — HTTP {status} ({elapsed:.2f}s · {remote_ip}{code})")
            return True
        log(f"[probe] apis.data.go.kr 무응답 {elapsed:.1f}s ({attempt}/{attempts} · {remote_ip})")
        if attempt < attempts:
            time.sleep(backoff_delay(attempt))
    return False


def main() -> int:
    if not SECRET:
        log("오류: 환경변수 DATA_GO_KR_API_KEY 가 비어 있습니다. (GitHub Secrets 등록 여부를 확인하세요)")
        return 1
    log(f"인증키 확인: 설정됨 (길이 {len(SECRET)}자)")

    # 직전 스냅샷 — 이번에 못 받은 구간은 이 값으로 메운다(빈 값으로 덮어쓰지 않는다).
    previous = load_snapshot()
    previous_rent = previous.get("rent_trades") if previous else None
    previous_bldg = previous.get("building_register") if previous else None
    previous_bench = previous.get("market_benchmarks") if previous else None

    # 1) 수집 전 회선 점검 — 막힌 러너에서 몇 분을 재시도로 태우지 않고 바로 새 러너로 넘긴다.
    if not probe_upstream():
        return _give_up("공공데이터포털 게이트웨이 무응답 (러너 egress IP 차단 가능성)")

    log(f"조회 대상 월: {', '.join(DEAL_MONTHS)}")
    try:
        rent = fetch_rent()
    except UpstreamUnreachable as exc:
        return _give_up(f"실거래 수집 중 연결 두절: {exc}")

    # 실거래 수집이 비면 직전 스냅샷을 그대로 쓴다(부분 실패 시 기존 데이터 유지).
    rent_carried = False
    if not rent["items"] and isinstance(previous_rent, dict) and previous_rent.get("items"):
        log(
            f"[rent] 이번 수집 0건 → 직전 스냅샷 {len(previous_rent['items'])}건을 유지합니다"
            " (빈 목록으로 덮어쓰지 않음)."
        )
        kept = json.loads(json.dumps(previous_rent, ensure_ascii=False))
        kept["carried_over"] = True
        kept["errors"] = rent["errors"]
        kept["last_attempt"] = {"months": rent["months"], "errors": rent["errors"]}
        rent = kept
        rent_carried = True

    # 직전 값도 없이 두 달 모두 "정상 응답인데 0건"이면 API가 빈 뼈대만 준 것으로 본다.
    if not rent["items"] and all(m.get("total_count", 0) == 0 for m in rent["months"].values()):
        log("오류: 실거래가 두 달 모두 0건 — API 응답 이상으로 판단해 파일을 갱신하지 않습니다.")
        for month, stat in rent["months"].items():
            log(f"  {month}: 조회 {stat['scanned']}건 / 전체 {stat['total_count']}건")
        return 1

    if KAKAO_REST_KEY:
        log(f"카카오 키 확인: 설정됨 (길이 {len(KAKAO_REST_KEY)}자)")
        rent["stations"] = enrich_stations(rent["items"])
    else:
        log("KAKAO_REST_API_KEY 없음 → 역세권(카카오) 단계만 건너뜀. 공공데이터 수집은 정상 진행")
        for item in rent["items"]:
            item["is_basement"] = is_basement_floor(item.get("floor"))
        rent["stations"] = {
            "enabled": False,
            "reason": "KAKAO_REST_API_KEY 미설정",
            "items": len(rent["items"]),
            "matched": 0,
            "failed": 0,
        }

    network_error = None
    bldg_errors: list[dict] = []
    try:
        buildings = [fetch_building(sample) for sample in BUILDING_SAMPLES]
        bldg_errors = [e for b in buildings for e in (b.get("errors") or [])]
    except UpstreamUnreachable as exc:
        network_error = str(exc)
        bldg_errors = [{"code": "NETWORK", "message": str(exc)}]
        log(f"[bldg] 연결 두절 — 건축물대장은 직전 레코드로 대체합니다: {exc}")
        buildings = []

    bldg_carried = False
    if not any(b.get("ok") for b in buildings) and isinstance(previous_bldg, list) and previous_bldg:
        buildings = [dict(b, carried_over=True) for b in previous_bldg if isinstance(b, dict)]
        bldg_carried = bool(buildings)
        if bldg_carried:
            log(f"[bldg] 수집 실패 → 직전 건축물대장 레코드 {len(buildings)}건을 유지합니다.")
    bldg_ok = any(b.get("ok") for b in buildings)

    try:
        bench = run_benchmarks(previous_bench if isinstance(previous_bench, dict) else None)
    except UpstreamUnreachable as exc:
        network_error = network_error or str(exc)
        log(f"[bench] 연결 두절 → 직전 벤치마크 판정을 그대로 둡니다: {exc}")
        bench = None
    if bench is None and isinstance(previous_bench, dict):
        bench = previous_bench
        log("[bench] 수집 실패 → 직전 벤치마크 판정을 그대로 유지합니다.")

    rent_ok = bool(rent["items"])

    payload = {
        "region": {"lawd_cd": LAWD_CD, "name": f"서울특별시 {_SAMPLE_GU}"},
        "source": "공공데이터포털 (국토교통부)",
        "rent_trades": rent,
        "building_register": buildings,
        "summary": {
            "rent_ok": rent_ok,
            "rent_matched": rent["total_matched"],
            "rent_carried_over": rent_carried,
            "building_register_ok": bldg_ok,
            "building_register_carried_over": bldg_carried,
            "building_records": sum(len(b["records"]) for b in buildings),
            "network_error": network_error,
            "stations": {
                "enabled": bool(KAKAO_REST_KEY),
                "matched": rent["stations"].get("matched", 0),
                "failed": rent["stations"].get("failed", 0),
            },
        },
    }
    if bench:
        # 워크플로우가 커밋하는 파일은 data/gwanak-sample.json 뿐이라,
        # 프론트엔드가 배지를 읽을 수 있게 같은 판정을 여기에도 싣는다.
        payload["market_benchmarks"] = bench

    if not rent_ok and not bldg_ok:
        log("오류: 두 API 모두 실패해 파일을 갱신하지 않습니다.")
        for err in rent["errors"]:
            log(f"  rent: {err}")
        for b in buildings:
            for err in b["errors"]:
                log(f"  bldg({b['label']}): {err}")
        return 1

    # 데이터 기준일(updated_at)은 '이번에 실제로 받은 때'만 올린다.
    # 직전 값을 이어 쓰는 회차에서는 올리지 않아, 화면의 기준일이 실제 수집일과 어긋나지 않게 한다.
    now = datetime.now(KST).isoformat(timespec="seconds")
    prev_stamp = previous.get("updated_at") if previous else None
    prev_success = (previous.get("last_success_at") if previous else None) or prev_stamp
    carried = rent_carried or bldg_carried

    if previous and strip_stamp(previous) == strip_stamp(payload):
        payload["updated_at"] = prev_stamp or now
        payload["last_success_at"] = prev_success or now
        log("변경 없음: 기존 스냅샷과 동일 (updated_at 유지)")
    else:
        payload["updated_at"] = (prev_stamp or now) if carried else now
        payload["last_success_at"] = (prev_success or now) if carried else now
        log(
            "변경 있음: 스냅샷 갱신"
            + (" (직전 수집분 유지 — 부분 실패)" if carried else "")
        )

    # 데이터가 그대로면 updated_at 도 그대로 둬서 불필요한 커밋을 만들지 않는다.
    os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)

    with open(OUT_PATH, "w", encoding="utf-8") as fp:
        json.dump(payload, fp, ensure_ascii=False, indent=2)
        fp.write("\n")

    if bench:
        with open(BENCH_OUT_PATH, "w", encoding="utf-8") as fp:
            json.dump(bench, fp, ensure_ascii=False, indent=2)
            fp.write("\n")
        log(
            f"저장 완료 → {BENCH_OUT_PATH} | 배지 {bench['stats']['badged']}건 "
            f"/ 판정 {bench['stats']['listingsChecked']}건 (실거래 {bench['stats']['transactions']}건)"
        )

    per_month = ", ".join(f"{m}={rent['months'][m]['collected']}" for m in rent["months"])
    log(
        f"저장 완료 → {OUT_PATH} | 실거래 {rent['total_matched']}건 "
        f"(월별: {per_month}) | 건축물대장 {'성공' if bldg_ok else '실패'} "
        f"| 역세권 {rent['stations'].get('matched', 0)}/{len(rent['items'])}건"
        + (f" | 시세 배지 {bench['stats']['badged']}건" if bench else "")
    )
    if carried:
        return _carried_exit(rent, bldg_errors)
    return 0


if __name__ == "__main__":
    sys.exit(main())
