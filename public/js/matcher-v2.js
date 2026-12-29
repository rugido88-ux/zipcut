/**
 * matcher-v2.js — 집타입 12문항 순수 JS 매칭 스코어러
 *
 * scoreListing(listing, answers, marketMedians, buildingSafety)
 *   → { score, hardCut, hardCutReason, tags }
 *
 * rankListings(listings, answers, marketMedians, buildingSafety)
 *   → [{listing, score, tags}, ...]  (하드 컷 제외, score 내림차순)
 *
 * ES module 형태 — Node 테스트와 브라우저 모두 지원
 */

/* ── 태그 라벨 맵 ─────────────────────────── */
const TAG_LABELS = {
  station_close: "역 가까움",
  room_wide: "넓은 방",
  slope_cut: "평지",
  slope_ok_if_cheap: "경사 OK",
  new_interior: "새 인테리어",
  old_spacious: "넓은 구축",
  sunny_low: "저층 채광",
  high_floor: "높은 층",
  min_monthly: "월세 적음",
  min_deposit: "보증금 적음",
  insurance_cut: "보증보험 OK",
  check_registry: "등기부 확인",
  night_safe_required: "밤길 안전",
  night_safe_optional: "밤길 무관",
  home_gather: "넓은 거실",
  cafe_close: "카페 가까움",
  flexible_exit: "퇴실 자유",
  fixed_2yr: "2년 안정",
  price_cut: "시세 이하",
  vibe_ok: "취향 맞춤",
  elevator_cut: "엘리베이터 있음",
  elevator_ok_if_cheap: "엘베 없어도 OK",
  pet: "반려동물 가능",
  parking: "주차 가능",
  full_option: "풀옵션"
};

/* ── 가중치 (질문 ID별) ─────────────────── */
const WEIGHTS = {
  A1: 2, A2: 2, B1: 1.5, B2: 1.5, C1: 2, D1: 3,
  A3: 2, B6: 1.5, C4: 1, C5: 2, D3: 2, D4: 3
};

/* ── 헬퍼: 안전한 필드 접근 ────────────── */
function val(obj, key) {
  if (obj == null || key == null) return undefined;
  return obj[key];
}

/* ── 하드 컷 체크 ──────────────────────── */
function checkHardCut(listing, answers, buildingSafety) {
  // D1: 보증보험 필수인데 미지원
  if (answers.D1 === "insurance_cut" && val(listing, "insurance_eligible") === false) {
    return "보증보험 미지원";
  }

  // D3: 엘베 없으면 탈락인데, 4층 이상 + 엘베 없음
  if (answers.D3 === "elevator_cut" &&
      val(listing, "floor") >= 4 &&
      val(listing, "elevator") === false) {
    return "엘리베이터 없는 고층";
  }

  // D4: 필수 옵션 미지원
  if (answers.D4 && answers.D4 !== "none") {
    const opts = val(listing, "options");
    if (Array.isArray(opts) && !opts.includes(answers.D4)) {
      return "필수 옵션(" + TAG_LABELS[answers.D4] + ") 미지원";
    }
    // options 필드 자체가 없으면 중립(하드 컷 아님)
  }

  // A2: 오르막 탈락인데 오르막 경사
  if (answers.A2 === "slope_cut") {
    const grade = val(buildingSafety, "slope_grade");
    if (grade === "오르막" || grade === "오르막컷") {
      return "오르막 경사";
    }
  }

  return null;
}

/* ── 항목별 점수 계산 (0~1) ──────────── */
function scoreItem(qid, answer, listing, buildingSafety) {
  const NEUTRAL = 0.5;

  switch (qid) {
    case "A1": {
      if (answer === "station_close") {
        const d = val(listing, "distance_to_station");
        if (d == null) return NEUTRAL;
        return d <= 5 ? 1.0 : 0.0;
      }
      // room_wide
      const area = val(listing, "area_m2");
      if (area == null) return NEUTRAL;
      return area >= 26 ? 1.0 : 0.0;
    }

    case "A2": {
      if (answer === "slope_cut") {
        // 하드 컷에서 처리됨 — 여기선 평지일 때 보너스
        const grade = val(buildingSafety, "slope_grade");
        if (grade == null) return NEUTRAL;
        return (grade === "평지") ? 1.0 : 0.3;
      }
      // slope_ok_if_cheap: 경사에 관대
      const grade = val(buildingSafety, "slope_grade");
      if (grade == null) return NEUTRAL;
      return 0.7; // 무관하므로 약간의 중립 보너스
    }

    case "B1": {
      const year = val(listing, "built_year");
      if (year == null) return NEUTRAL;
      if (answer === "new_interior") {
        return year >= 2015 ? 1.0 : 0.0;
      }
      // old_spacious: 구축이어도 넓으면 OK
      const area = val(listing, "area_m2");
      if (area == null) return NEUTRAL;
      return (year < 2015 && area >= 30) ? 1.0 : (area >= 30 ? 0.7 : 0.3);
    }

    case "B2": {
      const floor = val(listing, "floor");
      if (floor == null) return NEUTRAL;
      if (answer === "sunny_low") return floor <= 2 ? 1.0 : 0.0;
      return floor >= 3 ? 1.0 : 0.0; // high_floor
    }

    case "C1": {
      if (answer === "min_monthly") {
        const monthly = val(listing, "monthly");
        if (monthly == null) return NEUTRAL;
        return monthly <= 50 ? 1.0 : 0.0;
      }
      // min_deposit
      const deposit = val(listing, "deposit");
      if (deposit == null) return NEUTRAL;
      return deposit <= 5000 ? 1.0 : 0.0;
    }

    case "D1": {
      // 하드 컷에서 처리 — 여기선 보증보험 여부 보너스
      if (answer === "insurance_cut") {
        const eligible = val(listing, "insurance_eligible");
        if (eligible == null) return NEUTRAL;
        return eligible ? 1.0 : 0.0;
      }
      return NEUTRAL; // check_registry: 중립
    }

    case "A3": {
      if (answer === "night_safe_required") {
        const safe = val(buildingSafety, "night_safe");
        if (safe == null) return NEUTRAL;
        return safe === "안전" ? 1.0 : (safe === "보통" ? 0.5 : 0.0);
      }
      return NEUTRAL; // night_safe_optional
    }

    case "B6": {
      const area = val(listing, "area_m2");
      if (area == null) return NEUTRAL;
      if (answer === "home_gather") return area >= 33 ? 1.0 : 0.0;
      return 0.7; // cafe_close: 넓이 무관
    }

    case "C4": {
      const ease = val(listing, "exit_ease");
      if (ease == null) return NEUTRAL;
      if (answer === "flexible_exit") return ease ? 1.0 : 0.0;
      return NEUTRAL; // fixed_2yr
    }

    case "C5": {
      if (answer === "price_cut") {
        const mp = val(listing, "market_price");
        const monthly = val(listing, "monthly");
        if (mp == null || monthly == null) return NEUTRAL;
        return monthly <= mp + 10 ? 1.0 : 0.0; // 시세+10만 이내
      }
      return NEUTRAL; // vibe_ok
    }

    case "D3": {
      // 하드 컷에서 처리 — 여기선 엘베 존재 보너스
      if (answer === "elevator_cut") {
        const ev = val(listing, "elevator");
        if (ev == null) return NEUTRAL;
        return ev ? 1.0 : 0.3;
      }
      return NEUTRAL; // elevator_ok_if_cheap
    }

    case "D4": {
      if (answer === "none") return NEUTRAL;
      // 하드 컷에서 처리 — 여기선 보유 시 보너스
      const opts = val(listing, "options");
      if (!Array.isArray(opts)) return NEUTRAL;
      return opts.includes(answer) ? 1.0 : 0.0;
    }

    default:
      return NEUTRAL;
  }
}

/* ── 질문 ID → 답변값 매핑 ───────────── */
const QID_TO_ANSWER_KEY = {
  A1: "A1", A2: "A2", B1: "B1", B2: "B2", C1: "C1", D1: "D1",
  A3: "A3", B6: "B6", C4: "C4", C5: "C5", D3: "D3", D4: "D4"
};

/* ── 메인 스코어 함수 ──────────────────── */
export function scoreListing(listing, answers, marketMedians, buildingSafety) {
  // 하드 컷 체크
  const hardCutReason = checkHardCut(listing, answers, buildingSafety);
  if (hardCutReason) {
    return { score: -1, hardCut: true, hardCutReason: hardCutReason, tags: [] };
  }

  let totalWeight = 0;
  let totalScore = 0;
  const contributions = [];

  for (const qid of Object.keys(WEIGHTS)) {
    const answer = answers[qid];
    if (answer == null) continue; // 미답변 문항 스킵

    const w = WEIGHTS[qid];
    const s = scoreItem(qid, answer, listing, buildingSafety);
    totalWeight += w;
    totalScore += w * s;

    if (s >= 0.7) {
      contributions.push({ qid, answer, score: s, weight: w, weighted: w * s });
    }
  }

  const normalized = totalWeight > 0 ? Math.round((totalScore / totalWeight) * 100) : 50;

  // 태그: 기여 상위 2~3개
  contributions.sort(function (a, b) { return b.weighted - a.weighted; });
  const tags = contributions.slice(0, 3).map(function (c) {
    return TAG_LABELS[c.answer] || c.answer;
  });

  return {
    score: normalized,
    hardCut: false,
    hardCutReason: null,
    tags: tags
  };
}

/* ── 전체 목록 순위 함수 ───────────────── */
export function rankListings(listings, answers, marketMedians, buildingSafety) {
  const results = [];

  for (const listing of listings) {
    // 개별 매물에 대한 buildingSafety 조회
    const bs = (typeof buildingSafety === "object" && buildingSafety !== null)
      ? (buildingSafety.buildings ? buildingSafety.buildings[listing.id] : buildingSafety[listing.id]) || buildingSafety
      : buildingSafety;

    const result = scoreListing(listing, answers, marketMedians, bs);
    if (!result.hardCut) {
      results.push({ listing: listing, score: result.score, tags: result.tags });
    }
  }

  results.sort(function (a, b) { return b.score - a.score; });
  return results;
}
