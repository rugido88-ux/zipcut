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

표준 라이브러리만 사용한다 (urllib + xml.etree.ElementTree + json).
"""

from __future__ import annotations

import json
import math
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta

# ---------------------------------------------------------------- 설정

LAWD_CD = "11620"  # 서울특별시 관악구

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

OUT_PATH = os.path.join("data", "gwanak-sample.json")
TIMEOUT = 30
RETRY_DELAY = 2.0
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
    2026-12-13 스케줄 실행이 단발 타임아웃(URLError: timed out)으로 스크립트째 죽어서
    워크플로우가 실패한 뒤, 예외를 밖으로 던지지 않도록 바꿨다.
    """
    query = urllib.parse.urlencode(params, safe="")  # serviceKey 는 Decoding 키 → 반드시 encode
    req = urllib.request.Request(
        f"{url}?{query}",
        headers={"User-Agent": "zipcut-data-sync/1.0", "Accept": "application/xml,text/xml,*/*"},
    )
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read() or b""
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        log(f"[http] 연결 실패: {exc}")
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
        if status == 0 or status >= 500:
            root = None
            meta = {"code": "NETWORK", "message": f"네트워크 오류/타임아웃 (status={status or '-'})"}
        else:
            root, meta = parse_payload(body)

        if root is not None:
            if items_of(root) or total_count_of(root) > 0:
                return root, meta, status
            if attempt < attempts:
                log(f"[{label}] 빈 응답(totalCount=0) — {RETRY_DELAY:.1f}초 후 재시도 ({attempt}/{attempts - 1})")
                time.sleep(RETRY_DELAY)
            continue

        if meta.get("code") == "NETWORK" and attempt < attempts:
            wait = RETRY_DELAY * attempt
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


# ---------------------------------------------------------------- 저장


def strip_stamp(payload: dict) -> dict:
    body = dict(payload)
    body.pop("updated_at", None)
    return body


def main() -> int:
    if not SECRET:
        log("오류: 환경변수 DATA_GO_KR_API_KEY 가 비어 있습니다. (GitHub Secrets 등록 여부를 확인하세요)")
        return 1
    log(f"인증키 확인: 설정됨 (길이 {len(SECRET)}자)")

    log(f"조회 대상 월: {', '.join(DEAL_MONTHS)}")
    rent = fetch_rent()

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

    buildings = [fetch_building(sample) for sample in BUILDING_SAMPLES]

    bldg_ok = any(b["ok"] for b in buildings)
    rent_ok = not rent["errors"] or bool(rent["items"])

    # 두 달 모두 "정상 응답인데 0건"이면 API가 빈 뼈대만 준 것으로 보고 기존 스냅샷을 지우지 않는다.
    if not rent["items"] and all(m.get("total_count", 0) == 0 for m in rent["months"].values()):
        log("오류: 실거래가 두 달 모두 0건 — API 응답 이상으로 판단해 파일을 갱신하지 않습니다.")
        for month, stat in rent["months"].items():
            log(f"  {month}: 조회 {stat['scanned']}건 / 전체 {stat['total_count']}건")
        return 1

    payload = {
        "region": {"lawd_cd": LAWD_CD, "name": "서울특별시 관악구"},
        "source": "공공데이터포털 (국토교통부)",
        "rent_trades": rent,
        "building_register": buildings,
        "summary": {
            "rent_ok": rent_ok,
            "rent_matched": rent["total_matched"],
            "building_register_ok": bldg_ok,
            "building_records": sum(len(b["records"]) for b in buildings),
            "stations": {
                "enabled": bool(KAKAO_REST_KEY),
                "matched": rent["stations"].get("matched", 0),
                "failed": rent["stations"].get("failed", 0),
            },
        },
    }

    if not rent_ok and not bldg_ok:
        log("오류: 두 API 모두 실패해 파일을 갱신하지 않습니다.")
        for err in rent["errors"]:
            log(f"  rent: {err}")
        for b in buildings:
            for err in b["errors"]:
                log(f"  bldg({b['label']}): {err}")
        return 1

    # 데이터가 그대로면 updated_at 도 그대로 둬서 불필요한 커밋을 만들지 않는다.
    os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
    previous = None
    try:
        with open(OUT_PATH, encoding="utf-8") as fp:
            previous = json.load(fp)
    except (OSError, json.JSONDecodeError):
        previous = None

    if previous and strip_stamp(previous) == strip_stamp(payload):
        payload["updated_at"] = previous.get("updated_at") or datetime.now(KST).isoformat(timespec="seconds")
        log("변경 없음: 기존 스냅샷과 동일 (updated_at 유지)")
    else:
        payload["updated_at"] = datetime.now(KST).isoformat(timespec="seconds")
        log("변경 있음: 스냅샷 갱신")

    with open(OUT_PATH, "w", encoding="utf-8") as fp:
        json.dump(payload, fp, ensure_ascii=False, indent=2)
        fp.write("\n")

    per_month = ", ".join(f"{m}={rent['months'][m]['collected']}" for m in rent["months"])
    log(
        f"저장 완료 → {OUT_PATH} | 실거래 {rent['total_matched']}건 "
        f"(월별: {per_month}) | 건축물대장 {'성공' if bldg_ok else '실패'} "
        f"| 역세권 {rent['stations'].get('matched', 0)}/{len(rent['items'])}건"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
