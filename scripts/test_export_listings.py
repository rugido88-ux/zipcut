#!/usr/bin/env python3
"""export_listings.py 단위 검증 — 네트워크·시트 없이(합성 행) 지역 판별·중복·분리 구조를 검사한다.

사용: python3 scripts/test_export_listings.py   (또는 python3 -m unittest scripts/test_export_listings.py)
"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

import export_listings as ex  # noqa: E402

HEADER = ["rank", "badge", "title", "spec", "deposit", "rent", "maint", "gongsi", "parking",
          "active", "photo_url", "coords", "article_id", "terrain", "agent_phone"]


def rows_fixture():
    return [
        HEADER,
        ["1", "", "봉천동 · 서울대입구역 도보 9분 분리형 1.5룸", "다세대 · 전용 28.1㎡", "22000", "25", "10",
         "126% 여유 통과", "주차 가능", "TRUE", "", "37.48,126.95", "1001", "완전 평지", "010-1111-2222"],
        ["2", "", "신림동 · 신림역 인근 투룸", "다세대 · 전용 26.5㎡", "19000", "10", "12",
         "126% 확인 필요", "", "TRUE", "", "", "1002", "언덕길", ""],
        ["3", "", "용산구 효창동 2-15 H파크빌", "다세대 · 전용 28.57㎡", "24150", "0", "10",
         "126% 여유", "주차", "TRUE", "", "", "1003", "", ""],
        ["4", "", "유송신림 · 신림역 인근 2016년 다세대 2룸", "다세대 · 전용 26.49㎡", "19000", "10", "12",
         "여유", "", "계약완료", "", "", "1004", "", ""],
        ["5", "", "미상빌딩 1동", "오피스텔", "12000", "30", "11", "확인 필요", "", "FALSE", "", "", "1005", "", ""],
        # rank 6 은 rank 1 과 같은 article_id → dedup_key 중복 의심
        ["6", "", "봉천동 · 서울대입구역 도보 9분 분리형 1.5룸", "다세대 · 전용 28.1㎡", "22000", "25", "10",
         "126% 여유 통과", "주차 가능", "TRUE", "", "37.48,126.95", "1001", "완전 평지", ""],
    ]


class ExportListingsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cfg = ex.load_regions_config()
        cls.regions = ex.RegionIndex(cls.cfg)
        cls.payload, cls.dropped, cls.missing = ex.build_payload(rows_fixture(), "csv", cls.regions)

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
            ex.sanitize_public_text("주차 가능 · 호산빌딩 자차 12분 · 입주 즉시"),
            "주차 가능 · 입주 즉시",
        )
        self.assertEqual(
            ex.sanitize_public_text("주차 1대 · 마포한강아이파크 자차 29분·13.3km·대중교통 58분 · 즉시입주"),
            "주차 1대 · 즉시입주",
        )
        # 괄호 밖 '·' 조각이 여러 개 붙은 호산빌딩 줄도 전부 제거
        self.assertEqual(
            ex.sanitize_public_text("주차 가능 · 호산빌딩 자차 34분·10.3km(TMAP 실시간)·대중교통 36분 · 엘리베이터"),
            "주차 가능 · 엘리베이터",
        )

    def test_sanitize_removes_operator_memo_but_keeps_facts(self):
        # gongsi: 하위 '·' 조각 안의 개인 거점 메모만 제거
        self.assertEqual(
            ex.sanitize_public_text("건축물용도 공동주택·위반건축물 없음·호산빌딩 자차 약 25분"),
            "건축물용도 공동주택·위반건축물 없음",
        )
        # 괄호 안 운영 기준만 지우고 월 실부담 계산은 남긴다
        self.assertEqual(
            ex.sanitize_public_text("월 실부담 이자 53만−지원 30만+월세 46+관리비 10 = 약 79만 원(트랙 A 상한 75만 초과)"),
            "월 실부담 이자 53만−지원 30만+월세 46+관리비 10 = 약 79만 원",
        )
        # 트랙 세그먼트·도경 님 메모·괄호 안 출퇴근 메모는 통째로 버린다
        for s in (
            "126% 여유 · ⚠️ 트랙 B 적재(전용 16.96㎡ 반전세 — 도경 님 조건 23㎡ 미달) · 확인매물",
            "126% 여유 · 트랙 B(월 실부담 … 도경 님 기준 초과) · 확인매물",
            "126% 여유 · 자차 약 25분(6.8km·TMAP 실시간 12/16 16:45) · 확인매물",
        ):
            self.assertEqual(ex.sanitize_public_text(s), "126% 여유 · 확인매물")

    def test_sanitize_title_keeps_property_phrase(self):
        self.assertEqual(
            ex.sanitize_public_text("신림동 · 호산빌딩 자차 10분 2018년 신축급 2룸 전세"),
            "신림동 · 2018년 신축급 2룸 전세",
        )

    def test_build_payload_has_no_private_leaks(self):
        rows = rows_fixture() + [[
            "7", "", "봉천동 · 호산빌딩 자차 10분 2018년 신축급 2룸 전세", "다세대", "14000", "0", "25",
            "무융자 · 호산빌딩 도보 22분 · ⚠️ 트랙 B 적재(도경 님 조건 23㎡ 미달)",
            "주차 가능 · 마포한강아이파크 자차 30분·11.6km·대중교통 34분 · 입주 즉시",
            "TRUE", "", "", "1007", "언덕길", "",
        ]]
        payload, _dropped, _missing = ex.build_payload(rows, "csv", self.regions)
        self.assertEqual(ex.find_private_leaks(payload), [])
        row = next(x for x in payload["listings"] if x["rank"] == "7")
        self.assertEqual(row["title"], "봉천동 · 2018년 신축급 2룸 전세")
        self.assertEqual(row["parking"], "주차 가능 · 입주 즉시")
        self.assertNotIn("트랙", row["gongsi"])
        self.assertNotIn("호산빌딩", row["gongsi"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
