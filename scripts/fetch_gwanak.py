#!/usr/bin/env python3
"""집컷(ZipCut) — 관악구 공공데이터 수집.

수집 항목
  1) 국토교통부 연립다세대 전월세 실거래가 (관악구 11620, 최근 2개월)
     → 보증금 3억 이하 · 월세 50만 원 이하 매물 최대 20건
  2) 국토교통부 건축HUB 건축물대장 표제부 (봉천동 32-12 등 샘플)
     → 위반건축물 여부(vltnBldYn), 주용도(mainPurpsCdNm), 사용승인일(useAprDay)

출력: data/gwanak-sample.json
인증키: 환경변수 DATA_GO_KR_API_KEY (공공데이터포털 일반 인증키 Decoding)
        키 값은 로그·파일·에러 메시지 어디에도 남기지 않는다.

표준 라이브러리만 사용한다 (urllib + xml.etree.ElementTree + json).
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta

# ---------------------------------------------------------------- 설정

LAWD_CD = "11620"  # 서울특별시 관악구
DEAL_MONTHS = ["202612", "202611"]  # 최신월 → 이전월 순

MAX_DEPOSIT = 30_000  # 만원 (3억 원)
MAX_MONTHLY_RENT = 50  # 만원
MAX_TRADES = 20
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


# ---------------------------------------------------------------- 유틸


def redact(text: str) -> str:
    """로그에 키가 섞여 나가지 않도록 지운다."""
    s = str(text)
    if SECRET:
        s = s.replace(SECRET, "***")
        s = s.replace(urllib.parse.quote(SECRET, safe=""), "***")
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
    """URL 인코딩된 쿼리로 GET. HTTPError 도 본문을 그대로 돌려준다."""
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
    """정상(000/00) 응답인데 결과가 비어 있으면 잠시 뒤 다시 시도한다.

    공공데이터포털은 연속 호출에서 totalCount=0 인 빈 뼈대를 돌려주는 경우가 있어
    (202612 는 111건인데 바로 뒤 202611 이 0건으로 오는 식) 재시도를 넣었다.
    인증 오류처럼 재시도가 무의미한 응답은 바로 돌려준다.
    """
    root = None
    meta: dict = {"code": "", "message": ""}
    status = 0
    for attempt in range(1, attempts + 1):
        status, body = http_get(url, params)
        root, meta = parse_payload(body)
        if root is None:
            return root, meta, status
        if items_of(root) or total_count_of(root) > 0:
            return root, meta, status
        if attempt < attempts:
            log(f"[{label}] 빈 응답(totalCount=0) — {RETRY_DELAY:.1f}초 후 재시도 ({attempt}/{attempts - 1})")
            time.sleep(RETRY_DELAY)
    return root, meta, status


# ---------------------------------------------------------------- 수집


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

            # 20건이 찼어도 첫 페이지는 모두 조회해 월별 전체 건수를 남긴다.
            if len(collected) >= MAX_TRADES:
                break
            if month_stat["scanned"] >= month_stat["total_count"] or not items:
                break

        log(
            f"[rent:{month}] 조회 {month_stat['scanned']}건 / 전체 {month_stat['total_count']}건 "
            f"/ 조건 통과 후 수집 {month_stat['collected']}건"
            + (" (상한 20건 도달 후 통계만 수집)" if month_stat["collected"] and len(collected) >= MAX_TRADES else "")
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

    rent = fetch_rent()
    buildings = [fetch_building(sample) for sample in BUILDING_SAMPLES]

    bldg_ok = any(b["ok"] for b in buildings)
    rent_ok = not rent["errors"] or bool(rent["items"])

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
        f"(월별: {per_month}) | 건축물대장 {'성공' if bldg_ok else '실패'}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
