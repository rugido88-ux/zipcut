#!/usr/bin/env python3
"""집컷(ZipCut) 시트 읽기 어댑터 — 플랫폼 의존 코드는 이 파일에만 있다.

export_listings.py 는 "행 목록(list[list[str]])"만 받아서 가공·검증·출력을 한다.
시트를 어디서 어떻게 읽는지(피클 `gog` CLI / 맥북 Google Sheets API / 내려받은 CSV)
는 아래 어댑터만 알고 있으므로, 개인 맥북으로 옮길 때는 이 파일과 환경변수만 바꾸면 된다.

어댑터 (source 값)
  gog     피클 워크스페이스의 `gog` CLI(Google 연결 계정)로 Sheets values API 를 읽는다.
          = 현재 피클 자동화(export_listings.py --source auto)의 기본 경로. 그대로 유지.
  google  표준 Google API(google-auth + google-api-python-client)로 읽는다.
          맥북 이전 시 권장. `pip install google-auth google-api-python-client` 후
          GOOGLE_APPLICATION_CREDENTIALS=/path/to/service-account.json 을 지정하고
          시트(공유 대상)에 서비스 계정 이메일을 writer 로 추가한다.
          (또는 `gcloud auth application-default login` 로 만든 ADC 사용)
  csv     시트에서 [파일 → 다운로드 → CSV]로 받은 파일을 읽는다. 표준 라이브러리만 사용.
          ZIPCUT_SHEET_CSV=/path/시트1.csv 또는 --csv-path.
  gviz    익명 gviz 엔드포인트 — 시트가 '제한됨'이면 302 로 막힌다(비상용, 보통 쓰지 않음).

auto 우선순위: GOOGLE_APPLICATION_CREDENTIALS 있음 → google → ZIPCUT_SHEET_CSV 있음 → csv
              → PATH 에 gog 있음 → gog → gviz.
gog 계정은 소스에 하드코딩하지 않습니다 — --gog-account 또는 환경변수 ZIPCUT_GOG_ACCOUNT 로
지정하며, 둘 다 비어 있으면 안내 메시지와 함께 실패합니다.

맥북 이전 체크리스트
  1) pip install google-auth google-api-python-client
  2) 구글 클라우드에서 서비스 계정 생성 → JSON 키 다운로드 → GOOGLE_APPLICATION_CREDENTIALS 로 지정
     (Sheets API 사용 설정 필요)
  3) 시트 `집컷(ZipCut) 매물 DB`(1YZIcn…XyjRM) 공유에 서비스 계정 이메일을 편집자로 추가
  4) `python3 zipcut/scripts/export_listings.py --source google --dry-run` 으로 확인
  대안: 시트를 CSV 로 내려받아 `--source csv --csv-path ~/Downloads/시트1.csv` —
        API 설정 없이 바로 쓸 수 있고, 나중에 google 로 갈아끼워도 나머지 코드는 그대로다.
"""

from __future__ import annotations

import csv
import io
import json
import os
import re
import shutil
import subprocess
import urllib.parse
import urllib.request
from pathlib import Path

DEFAULT_SPREADSHEET_ID = "1YZIcnGMwtuDSR_L7i-C83rbwqOi4lc2U1sia0bXyjRM"
DEFAULT_SHEET_TAB = "시트1"
# gog 어댑터 계정 — 소스에 하드코딩하지 않는다. --gog-account 또는 ZIPCUT_GOG_ACCOUNT 로 지정하며
# 둘 다 비어 있으면 read_rows_gog 가 안내 메시지와 함께 실패한다.
DEFAULT_GOG_ACCOUNT = os.environ.get("ZIPCUT_GOG_ACCOUNT", "")
SHEET_RANGE = "A1:Z2000"


def norm_header(name: str) -> str:
    return re.sub(r"\s+", "", str(name or "")).strip().lower()


def clean_cell(value) -> str:
    """셀 값을 앱이 기대하는 문자열 형태로 다듬습니다(줄바꿈은 공백으로)."""
    if value is None:
        return ""
    text = str(value).replace("\r\n", " ").replace("\n", " ").replace("\r", " ")
    return re.sub(r"[ \t\u00a0]+", " ", text).strip()


# ── gog (피클 호환 경로) ─────────────────────────────────────────────


def read_rows_gog(spreadsheet_id: str = DEFAULT_SPREADSHEET_ID, sheet_tab: str = DEFAULT_SHEET_TAB,
                  account: str = DEFAULT_GOG_ACCOUNT, repo_root: Path | None = None) -> list[list[str]]:
    account = (account or "").strip()
    if not account:
        raise RuntimeError(
            "gog 계정이 지정되지 않았습니다 — --gog-account <이메일> 또는 환경변수 "
            "ZIPCUT_GOG_ACCOUNT 로 Google 연결 계정을 지정하세요."
        )
    cmd = [
        "gog",
        "--readonly",
        "--account",
        account,
        "sheets",
        "get",
        spreadsheet_id,
        f"{sheet_tab}!{SHEET_RANGE}",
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
        roots = [Path.cwd(), repo_root.parent if repo_root else Path.cwd(), repo_root or Path.cwd()]
        for cand in (Path(saved), *[root / saved for root in roots]):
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


# ── google (표준 Google Sheets API — 맥북 이전용) ─────────────────────


def read_rows_google(spreadsheet_id: str = DEFAULT_SPREADSHEET_ID, sheet_tab: str = DEFAULT_SHEET_TAB) -> list[list[str]]:
    """google-auth + google-api-python-client 로 읽는다.

    자격증명: GOOGLE_APPLICATION_CREDENTIALS(서비스 계정 JSON) 또는 ADC(gcloud auth application-default login).
    시트 공유에 서비스 계정 이메일이 편집자로 있어야 한다.
    """
    try:
        from googleapiclient.discovery import build  # type: ignore
    except ImportError as exc:  # pragma: no cover - 맥북 설치 안내
        raise RuntimeError(
            "Google API 라이브러리가 없습니다. `pip install google-auth google-api-python-client` 후 "
            "다시 실행하거나, --source csv 로 시트 CSV 를 읽으세요."
        ) from exc
    scopes = ["https://www.googleapis.com/auth/spreadsheets.readonly"]
    creds_path = os.environ.get("GOOGLE_APPLICATION_CREDENTIALS", "").strip()
    try:
        if creds_path:
            from google.oauth2 import service_account  # type: ignore
            creds = service_account.Credentials.from_service_account_file(creds_path, scopes=scopes)
        else:
            import google.auth  # type: ignore
            creds, _ = google.auth.default(scopes=scopes)
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"Google 자격증명을 읽지 못했습니다(GOOGLE_APPLICATION_CREDENTIALS={creds_path or '미설정'}): {exc}") from exc
    try:
        service = build("sheets", "v4", credentials=creds, cache_discovery=False)
        result = service.spreadsheets().values().get(
            spreadsheetId=spreadsheet_id, range=f"{sheet_tab}!{SHEET_RANGE}"
        ).execute()
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"Google Sheets API 오류: {exc}") from exc
    values = result.get("values") or []
    if not isinstance(values, list):
        raise RuntimeError(f"Google Sheets values 형식이 예상과 다릅니다: {str(values)[:120]}")
    return [[clean_cell(c) for c in row] for row in values]


# ── csv (수동 내려받기 — 표준 라이브러리) ──────────────────────────────


def read_rows_csv(csv_path: str | os.PathLike) -> list[list[str]]:
    path = Path(csv_path).expanduser()
    if not path.exists():
        raise RuntimeError(f"CSV 파일을 찾지 못했습니다: {path}")
    raw = path.read_text(encoding="utf-8-sig", errors="replace")
    if raw.lstrip().startswith("{"):
        # gviz JSON(setResponse) 형식이면 그 안의 table 을 읽는다.
        match = re.search(r"setResponse\(([\s\S]*)\);?\s*$", raw)
        if match:
            payload = json.loads(match.group(1))
            table = payload.get("table") or {}
            labels = [clean_cell((c or {}).get("label") or "") for c in (table.get("cols") or [])]
            rows = []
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
            return ([labels] + rows) if any(labels) else rows
    return [[clean_cell(c) for c in row] for row in csv.reader(io.StringIO(raw))]


# ── gviz (익명 — 비상용) ─────────────────────────────────────────────


def read_rows_gviz(spreadsheet_id: str = DEFAULT_SPREADSHEET_ID, sheet_tab: str = DEFAULT_SHEET_TAB) -> list[list[str]]:
    url = (
        f"https://docs.google.com/spreadsheets/d/{spreadsheet_id}/gviz/tq"
        f"?tqx=out:csv&sheet={urllib.parse.quote(sheet_tab)}"
    )
    req = urllib.request.Request(url, headers={"User-Agent": "zipcut-export/1.0"})
    with urllib.request.urlopen(req, timeout=30) as res:
        final_url = res.geturl()
        raw = res.read().decode("utf-8-sig", errors="replace")
    if "accounts.google.com" in final_url or "ServiceLogin" in raw[:2000]:
        raise RuntimeError(
            "gviz 익명 열람이 막혔습니다(시트가 '제한됨'). "
            "정상 상태입니다 — gog 계정 또는 Google API/CSV 어댑터로 읽으세요(`--source gog|google|csv`)."
        )
    match = re.search(r"setResponse\(([\s\S]*)\);?\s*$", raw)
    if not match:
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


# ── 공개 진입점 ──────────────────────────────────────────────────────


def available_sources() -> dict[str, bool]:
    return {
        "google": bool(os.environ.get("GOOGLE_APPLICATION_CREDENTIALS", "").strip()),
        "csv": bool(os.environ.get("ZIPCUT_SHEET_CSV", "").strip()),
        "gog": bool(shutil.which("gog")),
    }


def read_rows(source: str = "auto", *, spreadsheet_id: str = DEFAULT_SPREADSHEET_ID,
              sheet_tab: str = DEFAULT_SHEET_TAB, gog_account: str = "",
              csv_path: str | None = None, repo_root: Path | None = None) -> tuple[list[list[str]], str]:
    """시트 행([헤더, ...행])을 읽고 (rows, 실제로 쓴 source)를 돌려준다."""
    gog_account = (gog_account or os.environ.get("ZIPCUT_GOG_ACCOUNT", "")).strip()
    csv_file = csv_path or os.environ.get("ZIPCUT_SHEET_CSV", "").strip()

    def try_source(name: str, strict: bool) -> tuple[list[list[str]] | None, str | None]:
        try:
            if name == "gog":
                rows = read_rows_gog(spreadsheet_id, sheet_tab, gog_account, repo_root)
            elif name == "google":
                rows = read_rows_google(spreadsheet_id, sheet_tab)
            elif name == "csv":
                if not csv_file:
                    raise RuntimeError("ZIPCUT_SHEET_CSV(또는 --csv-path)가 없습니다")
                rows = read_rows_csv(csv_file)
            elif name == "gviz":
                rows = read_rows_gviz(spreadsheet_id, sheet_tab)
            else:
                raise RuntimeError(f"알 수 없는 source: {name}")
            if len(rows) < 2:
                raise RuntimeError(f"{name} 응답에 데이터 행이 없습니다")
            return rows, name
        except Exception as exc:  # noqa: BLE001 - 폴백 사유를 그대로 보여준다
            if strict:
                raise RuntimeError(f"{name} 읽기 실패: {exc}") from exc
            return None, str(exc)

    if source == "auto":
        order = []
        avail = available_sources()
        if avail["google"]:
            order.append("google")
        if avail["csv"]:
            order.append("csv")
        if avail["gog"]:
            order.append("gog")
        order.append("gviz")
        reasons = []
        for name in order:
            rows, why = try_source(name, strict=False)
            if rows is not None:
                return rows, name
            reasons.append(f"{name}: {why}")
        raise RuntimeError("모든 시트 읽기 경로가 실패했습니다 → " + " | ".join(reasons))

    rows, why = try_source(source, strict=True)
    assert rows is not None
    return rows, source
