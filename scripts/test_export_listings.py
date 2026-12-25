#!/usr/bin/env python3
"""export_listings.py 단위 검증 — 네트워크·시트 없이(합성 행·합성 패턴) 지역 판별·중복·분리 구조·개인정보 정제를 검사한다.

가드 패턴 검증에는 실제 개인정보 토큰이 아니라 합성 패턴(테스트빌딩·예시단지·홍길동·samplehandle·
010-0000-0000)을 임시 JSON 파일에 담아 로더로 주입한다. 실제 패턴 파일은 비공개 저장소
zipcut-src/config/private_patterns.json 에만 있다.

사용: python3 scripts/test_export_listings.py   (또는 python3 -m unittest scripts/test_export_listings.py)
"""

from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest import mock

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

import export_listings as ex  # noqa: E402
import fetch_gwanak as fg  # noqa: E402
import sheet_adapters as sa  # noqa: E402

HEADER = ["rank", "badge", "title", "spec", "deposit", "rent", "maint", "gongsi", "parking",
          "active", "photo_url", "coords", "article_id", "terrain", "agent_phone"]

# 합성(가짜) 개인정보 패턴 — 실제 값과 무관하다. 실제 패턴은 zipcut-src/config/private_patterns.json.
SYNTHETIC_PATTERNS = [
    {"pattern": r"테스트빌딩", "kind": "place"},
    {"pattern": r"예시단지", "kind": "place"},
    {"pattern": r"홍길동", "kind": "name"},
    {"pattern": r"samplehandle", "kind": "handle"},
    {"pattern": r"010[-\s.]?0000[-\s.]?0000", "kind": "phone"},
]


def write_patterns_file(path: Path, patterns, schema: str = ex.PRIVATE_PATTERNS_SCHEMA) -> Path:
    path.write_text(json.dumps({
        "schema": schema,
        "updated_at": "2026-01-01",
        "description": "합성 테스트 패턴",
        "patterns": patterns,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def rows_fixture():
    return [
        HEADER,
        ["1", "", "봉천동 · 서울대입구역 도보 9분 분리형 1.5룸", "다세대 · 전용 28.1㎡", "22000", "25", "10",
         "126% 여유 통과", "주차 가능", "TRUE", "", "37.48,126.95", "1001", "완전 평지", "010-0000-0000"],
        ["2", "", "신림동 · 신림역 인근 투룸", "다세대 · 전용 26.5㎡", "19000", "10", "12",
         "126% 확인 필요", "", "TRUE", "", "", "1002", "언덕길", ""],
        ["3", "", "용산구 효창동 2-15 예시빌라", "다세대 · 전용 28.57㎡", "24150", "0", "10",
         "126% 여유", "주차", "TRUE", "", "", "1003", "", ""],
        ["4", "", "예시빌딩 · 신림역 인근 2016년 다세대 2룸", "다세대 · 전용 26.49㎡", "19000", "10", "12",
         "여유", "", "계약완료", "", "", "1004", "", ""],
        ["5", "", "미상빌딩 1동", "오피스텔", "12000", "30", "11", "확인 필요", "", "FALSE", "", "", "1005", "", ""],
        # rank 6 은 rank 1 과 같은 article_id → dedup_key 중복 의심
        ["6", "", "봉천동 · 서울대입구역 도보 9분 분리형 1.5룸", "다세대 · 전용 28.1㎡", "22000", "25", "10",
         "126% 여유 통과", "주차 가능", "TRUE", "", "37.48,126.95", "1001", "완전 평지", ""],
    ]


class ExportListingsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # 합성 패턴 주입 — 실제 비공개 패턴 파일과 무관하게 정제 로직을 검증한다.
        cls._tmp = tempfile.TemporaryDirectory()
        cls.patterns_path = write_patterns_file(Path(cls._tmp.name) / "private_patterns.json", SYNTHETIC_PATTERNS)
        ex.load_private_patterns(str(cls.patterns_path), required=True)
        cls.cfg = ex.load_regions_config()
        cls.regions = ex.RegionIndex(cls.cfg)
        cls.payload, cls.dropped, cls.missing = ex.build_payload(rows_fixture(), "csv", cls.regions)

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()
        # 모듈 상태를 기본 자동 탐색(형제 zipcut-src/config/private_patterns.json)으로 되돌린다.
        ex.load_private_patterns()

    # ── 기본 export 로직 ──────────────────────────────────────────────

    def test_secrets_column_not_exported(self):
        self.assertNotIn("agent_phone", self.payload["columns"])
        self.assertIn("agent_phone", self.dropped)
        self.assertEqual(self.payload["count"], 6)

    def test_region_classification(self):
        by_rank = {x["rank"]: x for x in self.payload["listings"]}
        self.assertEqual((by_rank["1"]["gu"], by_rank["1"]["dong"]), ("관악구", "봉천동"))
        self.assertEqual((by_rank["2"]["gu"], by_rank["2"]["dong"]), ("관악구", "신림동"))
        self.assertEqual((by_rank["3"]["gu"], by_rank["3"]["dong"]), ("용산구", "효창동"))
        # 법정동 전체 이름이 없어도 ‘신림역’ 어간으로 신림동을 찾는다
        self.assertEqual((by_rank["4"]["gu"], by_rank["4"]["dong"]), ("관악구", "신림동"))
        self.assertEqual(by_rank["5"]["gu"], "미분류")

    def test_standard_fields(self):
        row = next(x for x in self.payload["listings"] if x["rank"] == "1")
        self.assertEqual(row["source"], "sheet:시트1")
        self.assertEqual(row["dedup_key"], "aid:1001")
        self.assertIn("서울대입구", row["region_chips"])
        self.assertIn("봉천", row["region_chips"])

    def test_dedup_check(self):
        dups = self.payload["quality"]["duplicate_dedup_keys"]
        self.assertEqual(dups.get("aid:1001"), ["1", "6"])

    def test_region_stats(self):
        stats = self.payload["regions"]
        self.assertEqual(stats["관악구"]["count"], 4)
        self.assertEqual(stats["관악구"]["dongs"]["봉천동"], 2)
        self.assertEqual(self.payload["regions"]["미분류"]["lawd_cd"], "_unclassified")

    def test_split_index_is_lightweight(self):
        index = ex.build_index_payload(self.payload, self.regions)
        self.assertEqual(index["schema"], "zipcut.listings.index.v1")
        self.assertEqual(len(index["summary"]), 6)
        for row in index["summary"]:
            self.assertNotIn("gongsi", row)
            self.assertNotIn("parking", row)
        self.assertEqual(index["regions"]["관악구"]["file"], "data/regions/11620.json")
        # 상세 청크에는 긴 설명이 그대로 남는다
        full = next(x for x in self.payload["listings"] if x["rank"] == "1")
        self.assertIn("gongsi", full)

    def test_regions_config_schema(self):
        self.assertEqual(self.cfg["schema"], "zipcut.regions.v1")
        gu = {g["name"]: g for g in self.cfg["gus"]}
        self.assertEqual(gu["관악구"]["lawd_cd"], "11620")
        self.assertEqual(gu["동작구"]["lawd_cd"], "11590")
        self.assertIn("봉천동", [d["name"] for d in gu["관악구"]["dongs"]])
        self.assertTrue(all(len(d["code"]) == 10 for g in self.cfg["gus"] for d in g["dongs"]))

    def test_sanitize_removes_private_base_segments(self):
        # parking: 개인 거점 세그먼트만 통째로 빠지고 공적 정보는 남는다
        self.assertEqual(
            ex.sanitize_public_text("주차 가능 · 테스트빌딩 자차 12분 · 입주 즉시"),
            "주차 가능 · 입주 즉시",
        )
        self.assertEqual(
            ex.sanitize_public_text("주차 1대 · 예시단지 자차 29분·13.3km·대중교통 58분 · 즉시입주"),
            "주차 1대 · 즉시입주",
        )
        # 괄호 밖 '·' 조각이 여러 개 붙은 개인 거점 줄도 전부 제거
        self.assertEqual(
            ex.sanitize_public_text("주차 가능 · 테스트빌딩 자차 34분·10.3km(TMAP 실시간)·대중교통 36분 · 엘리베이터"),
            "주차 가능 · 엘리베이터",
        )

    def test_sanitize_removes_operator_memo_but_keeps_facts(self):
        # gongsi: 하위 '·' 조각 안의 개인 거점 메모만 제거
        self.assertEqual(
            ex.sanitize_public_text("건축물용도 공동주택·위반건축물 없음·테스트빌딩 자차 약 25분"),
            "건축물용도 공동주택·위반건축물 없음",
        )
        # 괄호 안 운영 기준만 지우고 월 실부담 계산은 남긴다
        self.assertEqual(
            ex.sanitize_public_text("월 실부담 이자 53만−지원 30만+월세 46+관리비 10 = 약 79만 원(트랙 A 상한 75만 초과)"),
            "월 실부담 이자 53만−지원 30만+월세 46+관리비 10 = 약 79만 원",
        )
        # 트랙 세그먼트·합성 이름 메모·괄호 안 출퇴근 메모는 통째로 버린다
        for s in (
            "126% 여유 · ⚠️ 트랙 B 적재(전용 16.96㎡ 반전세 — 홍길동 님 조건 23㎡ 미달) · 확인매물",
            "126% 여유 · 트랙 B(월 실부담 … 홍길동 님 기준 초과) · 확인매물",
            "126% 여유 · 자차 약 25분(6.8km·TMAP 실시간 12/16 16:45) · 확인매물",
        ):
            self.assertEqual(ex.sanitize_public_text(s), "126% 여유 · 확인매물")

    def test_sanitize_title_keeps_property_phrase(self):
        self.assertEqual(
            ex.sanitize_public_text("신림동 · 테스트빌딩 자차 10분 2018년 신축급 2룸 전세"),
            "신림동 · 2018년 신축급 2룸 전세",
        )

    def test_sanitize_removes_synthetic_handle_and_phone(self):
        # 합성 핸들·합성 휴대폰 패턴이 패턴 파일에서 로드돼 걸러진다
        self.assertEqual(ex.sanitize_public_text("문의 samplehandle · 010-0000-0000"), "")
        self.assertEqual(ex.sanitize_public_text("상담 010-0000-0000"), "")

    def test_build_payload_has_no_private_leaks(self):
        rows = rows_fixture() + [[
            "7", "", "봉천동 · 테스트빌딩 자차 10분 2018년 신축급 2룸 전세", "다세대", "14000", "0", "25",
            "무융자 · 테스트빌딩 도보 22분 · ⚠️ 트랙 B 적재(홍길동 님 조건 23㎡ 미달)",
            "주차 가능 · 예시단지 자차 30분·11.6km·대중교통 34분 · 입주 즉시",
            "TRUE", "", "", "1007", "언덕길", "",
        ]]
        payload, _dropped, _missing = ex.build_payload(rows, "csv", self.regions)
        self.assertEqual(ex.find_private_leaks(payload), [])
        self.assertEqual(ex.find_phone_like(payload), [])
        row = next(x for x in payload["listings"] if x["rank"] == "7")
        self.assertEqual(row["title"], "봉천동 · 2018년 신축급 2룸 전세")
        self.assertEqual(row["parking"], "주차 가능 · 입주 즉시")
        self.assertEqual(row["gongsi"], "무융자")
        self.assertNotIn("트랙", row["gongsi"])
        self.assertNotIn("테스트빌딩", row["gongsi"])

    # ── 가드 함수 ────────────────────────────────────────────────────────

    def test_find_private_leaks_reports_token(self):
        dirty = {"listings": [
            {"rank": "9", "title": "신림동 · 테스트빌딩 자차 10분 전세", "parking": "깨끗함"},
            {"rank": "10", "title": "깨끗한 매물", "region_chips": ["예시단지"]},
        ]}
        hits = ex.find_private_leaks(dirty)
        self.assertEqual(len(hits), 2)
        self.assertTrue(any("rank 9" in h and "title" in h and "테스트빌딩" in h for h in hits))
        self.assertTrue(any("rank 10" in h and "region_chips" in h and "예시단지" in h for h in hits))
        self.assertEqual(ex.find_private_leaks({"listings": [{"rank": "1", "title": "깨끗한 매물"}]}), [])

    def test_find_phone_like_detects_phone(self):
        hits = ex.find_phone_like({"listings": [{"rank": "7", "gongsi": "문의 010-1234-5678"}]})
        self.assertEqual(len(hits), 1)
        self.assertIn("010-1234-5678", hits[0])
        hits2 = ex.find_phone_like({"listings": [{"rank": "8", "title": "사무실 02-1234-5678"}]})
        self.assertEqual(len(hits2), 1)
        self.assertEqual(ex.find_phone_like({"listings": [{"rank": "1", "title": "깨끗한 매물"}]}), [])
        # 합성 픽스처가 만든 payload 에는 전화번호 형태 값이 없다(agent_phone 컬럼은 제외됨)
        self.assertEqual(ex.find_phone_like(self.payload), [])

    def test_count_private_hits_counts_sheet_tokens(self):
        rows = [
            HEADER,
            ["9", "", "테스트빌딩 자차 10분 전세", "다세대", "10000", "0", "10",
             "예시단지 도보 5분 · 트랙 A 적재", "주차 가능", "TRUE", "", "", "2001", "", "010-0000-0000"],
        ]
        counts = ex.count_private_hits(rows)
        self.assertEqual(counts.get("테스트빌딩"), 1)
        self.assertEqual(counts.get("예시단지"), 1)
        self.assertEqual(counts.get("트랙 A"), 1)
        # agent_phone 은 SANITIZE_COLUMNS 밖이라 세지 않는다
        self.assertNotIn("010-0000-0000", counts)

    # ── 비공개 패턴 로더 ─────────────────────────────────────────────────

    def test_private_patterns_loaded_into_guard(self):
        self.assertEqual(ex.PRIVATE_PATTERNS_FILE, self.patterns_path.resolve())
        self.assertEqual(ex.GENERIC_PRIVATE_PATTERNS, [r"트랙\s*[AB]", r"TMAP\s*실시간"])
        for p in ex.GENERIC_PRIVATE_PATTERNS:
            self.assertIn(p, ex.PRIVATE_PATTERNS)
        for item in SYNTHETIC_PATTERNS:
            self.assertIn(item["pattern"], ex.PRIVATE_PATTERNS)
        self.assertIsNotNone(ex.PRIVATE_RE.search("테스트빌딩"))
        self.assertIsNotNone(ex.PRIVATE_RE.search("트랙 A"))
        self.assertIsNotNone(ex._PLACE_COMMUTE_RE.search("테스트빌딩 자차 10분"))

    def test_resolve_explicit_beats_env(self):
        tmpdir = Path(self._tmp.name)
        env_path = write_patterns_file(tmpdir / "env_patterns.json", [{"pattern": r"환경토큰"}])
        with mock.patch.dict(os.environ, {ex.PRIVATE_PATTERNS_ENV: str(env_path)}):
            self.assertEqual(ex.resolve_private_patterns_path(), env_path.resolve())
            self.assertEqual(ex.resolve_private_patterns_path(str(self.patterns_path)), self.patterns_path.resolve())
            # env 경로를 explicit 없이 로드하면 env 패턴이 걸린다
            try:
                loaded = ex.load_private_patterns(required=True)
                self.assertEqual(loaded, env_path.resolve())
                self.assertIsNotNone(ex.PRIVATE_RE.search("환경토큰"))
                self.assertIsNone(ex.PRIVATE_RE.search("테스트빌딩"))
            finally:
                ex.load_private_patterns(str(self.patterns_path), required=True)
        self.assertIsNotNone(ex.PRIVATE_RE.search("테스트빌딩"))

    def test_missing_patterns_file_is_loud_and_main_aborts(self):
        tmpdir = Path(self._tmp.name)
        fake_repo = tmpdir / "solo" / "zipcut"
        fake_repo.mkdir(parents=True, exist_ok=True)
        empty_env = {k: v for k, v in os.environ.items() if k != ex.PRIVATE_PATTERNS_ENV}
        with mock.patch.dict(os.environ, empty_env, clear=True), \
                mock.patch.object(ex, "SRC_ROOT", tmpdir / "nosrc"), \
                mock.patch.object(ex, "REPO_ROOT", fake_repo):
            self.assertIsNone(ex.resolve_private_patterns_path())
            with self.assertRaises(ex.PrivatePatternsError):
                ex.load_private_patterns(required=True)
            buf = io.StringIO()
            try:
                with redirect_stderr(buf):
                    got = ex.load_private_patterns(required=False)
                self.assertIsNone(got)
                self.assertIn("[warn]", buf.getvalue())
                self.assertIn(ex.PRIVATE_PATTERNS_ENV, buf.getvalue())
                self.assertEqual(ex.PRIVATE_PATTERNS, ex.GENERIC_PRIVATE_PATTERNS)
                self.assertIsNone(ex.PRIVATE_PATTERNS_FILE)
                self.assertIsNotNone(ex.PRIVATE_RE.search("트랙 B"))
                self.assertIsNone(ex.PRIVATE_RE.search("테스트빌딩"))
                # 패턴 파일이 없으면 main() 이 export 를 중단한다(조용히 통과하지 않음)
                err = io.StringIO()
                with mock.patch.object(sys, "argv", ["export_listings.py", "--dry-run"]), redirect_stderr(err):
                    self.assertEqual(ex.main(), 1)
                self.assertIn("private_patterns.json", err.getvalue())
            finally:
                ex.load_private_patterns(str(self.patterns_path), required=True)

    def test_bad_patterns_file_raises(self):
        tmpdir = Path(self._tmp.name)
        bad_schema = write_patterns_file(tmpdir / "bad_schema.json", [{"pattern": "x"}], schema="zipcut.other.v1")
        bad_regex = write_patterns_file(tmpdir / "bad_regex.json", [{"pattern": "("}])
        empty = write_patterns_file(tmpdir / "empty.json", [])
        for path in (bad_schema, bad_regex, empty):
            with self.assertRaises(ex.PrivatePatternsError):
                ex.load_private_patterns(str(path), required=True)
        # 실패해도 기존(합성) 패턴 상태는 유지된다
        self.assertIsNotNone(ex.PRIVATE_RE.search("테스트빌딩"))

    def test_real_private_patterns_file_schema_when_present(self):
        path = ex.resolve_private_patterns_path()
        if not path:
            self.skipTest("비공개 패턴 파일 없음(공개 전용 clone)")
        cfg = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(cfg.get("schema"), ex.PRIVATE_PATTERNS_SCHEMA)
        self.assertTrue(isinstance(cfg.get("patterns"), list) and cfg["patterns"])

    # ── 시트 어댑터: gog 계정 기본값 제거 ────────────────────────────────

    def test_gog_account_has_no_hardcoded_email(self):
        self.assertNotIn("@", sa.DEFAULT_GOG_ACCOUNT)
        self.assertEqual(sa.DEFAULT_GOG_ACCOUNT, os.environ.get("ZIPCUT_GOG_ACCOUNT", ""))

    def test_gog_without_account_fails_with_guidance(self):
        empty_env = {k: v for k, v in os.environ.items() if k != "ZIPCUT_GOG_ACCOUNT"}
        with mock.patch.dict(os.environ, empty_env, clear=True):
            with self.assertRaises(RuntimeError) as cm:
                sa.read_rows_gog(account="")
            self.assertIn("ZIPCUT_GOG_ACCOUNT", str(cm.exception))
            with self.assertRaises(RuntimeError) as cm2:
                sa.read_rows("gog", gog_account="")
            self.assertIn("ZIPCUT_GOG_ACCOUNT", str(cm2.exception))


class FetchGwanakRentParseTest(unittest.TestCase):
    """parse_listing_terms: 소수점 월세("28.6" 등)를 전세로 오인식하지 않는다."""

    def _terms(self, rent_val):
        row = {"title": "테스트 · 봉천동 1룸", "spec": "다세대 · 전용 20.0㎡ · 2020년 준공",
               "deposit": "20000", "rent": rent_val, "rank": "1", "article_id": "1"}
        return fg.parse_listing_terms(row)

    def test_integer_rent_is_nonzero(self):
        """정수 월세(30) → rent > 0 (월세로 분류)"""
        self.assertGreater(self._terms("30")["rent"], 0)

    def test_decimal_rent_is_nonzero(self):
        """소수점 월세("28.6") → rent > 0 (ValueError→0 버그 수정 확인)"""
        self.assertGreater(self._terms("28.6")["rent"], 0)

    def test_decimal_rent_149(self):
        """실 버그 케이스 — #149 썬하이빌 rent="21.1" → 월세로 분류"""
        self.assertGreater(self._terms("21.1")["rent"], 0)

    def test_zero_rent_is_jeonse(self):
        """월세 0 → rent == 0 (전세로 분류)"""
        self.assertEqual(self._terms("0")["rent"], 0.0)

    def test_empty_rent_is_jeonse(self):
        """월세 미기재("") → rent == 0 (전세로 분류)"""
        self.assertEqual(self._terms("")["rent"], 0.0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
