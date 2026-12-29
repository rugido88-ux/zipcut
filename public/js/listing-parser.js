/**
 * listing-parser.js
 * 카톡/당근/네이버 매물 텍스트 → 구조화 데이터 추출
 * 사용: const result = ListingParser.parse(text);
 */
(function (root, factory) {
  if (typeof module !== 'undefined' && module.exports) module.exports = factory();
  else root.ListingParser = factory();
})(typeof self !== 'undefined' ? self : this, function () {

  /* ── 1. 동네 → 구 매핑 ───────────────────── */
  var DONG_TO_GU = {
    // 관악구
    '관악': '관악구', '신림': '관악구', '봉천': '관악구', '낙성대': '관악구',
    '서림': '관악구', '인헌': '관악구', '남현': '관악구', '청룡': '관악구',
    '중앙': '관악구', '행운': '관악구', '난곡': '관악구', '관천': '관악구',
    // 동작구
    '동작': '동작구', '상도': '동작구', '노량진': '동작구', '사당': '동작구',
    '방배': '동작구', '대방': '동작구', '신대방': '동작구', '흑석': '동작구',
    '본동': '동작구', '이수': '동작구',
    // 마포구
    '마포': '마포구', '합정': '마포구', '홍대': '마포구', '상수': '마포구',
    '망원': '마포구', '공덕': '마포구', '아현': '마포구', '대흥': '마포구',
    '용강': '마포구', '도화': '마포구', '신수': '마포구', '서교': '마포구',
    '동교': '마포구', '연남': '마포구', '성산': '마포구', '상암': '마포구',
  };

  /* ── 2. 숫자 파싱 헬퍼 ───────────────────── */
  // "1억5천" → 15000, "3000만" → 3000, "5000" → 5000
  function parseKoreanMoney(str) {
    if (!str) return null;
    str = str.replace(/,/g, '').trim();

    var total = 0;

    // 억
    var okMatch = str.match(/(\d+(?:\.\d+)?)\s*억/);
    if (okMatch) total += parseFloat(okMatch[1]) * 10000;

    // 천 (단독: "1억5천" 의 5천, 또는 "5천만" )
    var cheonMatch = str.match(/(\d+)\s*천/);
    if (cheonMatch) total += parseInt(cheonMatch[1], 10) * 1000;

    // 만 (단독 or 끝)
    var manMatch = str.match(/(\d+)\s*만/);
    if (manMatch) total += parseInt(manMatch[1], 10);

    // 단순 숫자만 (단위 없음 → 만원으로 간주)
    if (total === 0) {
      var numMatch = str.match(/^(\d+)$/);
      if (numMatch) total = parseInt(numMatch[1], 10);
    }

    return total > 0 ? total : null;
  }

  /* ── 3. 면적 파싱 ────────────────────────── */
  // "24평" → 79.2㎡, "26㎡" → 26
  function parseArea(str) {
    if (!str) return null;
    var sqmMatch = str.match(/(\d+(?:\.\d+)?)\s*(?:㎡|m2|m²)/);
    if (sqmMatch) return parseFloat(sqmMatch[1]);
    var pyeongMatch = str.match(/(\d+(?:\.\d+)?)\s*평/);
    if (pyeongMatch) return Math.round(parseFloat(pyeongMatch[1]) * 3.305785);
    return null;
  }

  /* ── 4. 면적 → 구간 키 ───────────────────── */
  function areaToRange(sqm) {
    if (!sqm) return null;
    if (sqm < 20) return '~20㎡';
    if (sqm < 30) return '20~30㎡';
    if (sqm < 40) return '30~40㎡';
    return '40㎡~';
  }

  /* ── 5. 메인 파서 ────────────────────────── */
  function parse(text) {
    if (!text) return {};
    var t = text;

    var result = {
      region: null,         // '관악구' | '동작구' | '마포구'
      deposit: null,        // 만원
      rent: null,           // 만원/월
      admin_fee: null,      // 관리비 만원/월
      area_sqm: null,       // 전용면적 ㎡
      area_range: null,     // '~20㎡' | ...
      official_price: null, // 공시가격 만원
      type: null,           // 'jeonse' | 'wolse' | 'banjeonse' | null
      raw: {},
    };

    // ── 5-1. 동네/구 추출 ─────────────────
    // 직접 "관악구" / "동작구" / "마포구" 명시
    var guMatch = t.match(/([가-힣]{2,4}구)/g);
    if (guMatch) {
      var VALID_GU = ['관악구', '동작구', '마포구'];
      for (var i = 0; i < guMatch.length; i++) {
        if (VALID_GU.indexOf(guMatch[i]) >= 0) {
          result.region = guMatch[i];
          break;
        }
      }
    }
    // 동 이름으로 추론
    if (!result.region) {
      var dongMatch = t.match(/([가-힣]{2,5}동)/g);
      if (dongMatch) {
        for (var j = 0; j < dongMatch.length; j++) {
          var dong = dongMatch[j].replace('동', '');
          if (DONG_TO_GU[dong]) { result.region = DONG_TO_GU[dong]; break; }
        }
      }
    }
    // 키워드(합정, 신림 등) 로 추론
    if (!result.region) {
      var keys = Object.keys(DONG_TO_GU);
      for (var k = 0; k < keys.length; k++) {
        if (t.indexOf(keys[k]) >= 0) {
          result.region = DONG_TO_GU[keys[k]];
          break;
        }
      }
    }

    // ── 5-2. 거래 유형 ────────────────────
    var isJeonse   = /전세/.test(t);
    var isWolse    = /월세/.test(t);
    var isBan      = /반전세/.test(t);
    if (isBan)         result.type = 'banjeonse';
    else if (isJeonse) result.type = 'jeonse';
    else if (isWolse)  result.type = 'wolse';

    // ── 5-3. 보증금 추출 ─────────────────
    // 패턴: "전세 1억5천", "보증금 3000만", "보증 2000", "전세금 1억2000"
    var depositPatterns = [
      /(?:전세금?|보증금?|보증)\s*[:：]?\s*([\d억천만,\.]+)/,
      /전세\s+([\d억천만,\.]+)/,
    ];
    for (var d = 0; d < depositPatterns.length; d++) {
      var dm = t.match(depositPatterns[d]);
      if (dm) {
        result.deposit = parseKoreanMoney(dm[1]);
        result.raw.deposit_str = dm[1];
        if (result.deposit) break;
      }
    }

    // ── 5-4. 월세 추출 ───────────────────
    // 패턴: "월세 50만", "월 55", "월세50", "/ 50만원"
    if (result.type !== 'jeonse') {
      var rentPatterns = [
        /월세\s*[:：]?\s*([\d억천만,\.]+)/,
        /월\s+(\d+)\s*만?원?/,
        /\/\s*([\d]+)\s*만?원?/,
      ];
      for (var r = 0; r < rentPatterns.length; r++) {
        var rm = t.match(rentPatterns[r]);
        if (rm) {
          var rentVal = parseKoreanMoney(rm[1]);
          if (rentVal && rentVal < 1000) { // 월세는 999만 이하로 가정
            result.rent = rentVal;
            result.raw.rent_str = rm[1];
            break;
          }
        }
      }
    }

    // ── 5-5. 관리비 추출 ─────────────────
    var adminMatch = t.match(/관리비\s*[:：]?\s*([\d]+)\s*만?원?/);
    if (adminMatch) {
      var adminVal = parseInt(adminMatch[1], 10);
      // 숫자가 크면 만원 단위, 작으면 그대로
      if (adminVal > 100) adminVal = Math.round(adminVal / 10000); // 원 단위 → 만원
      result.admin_fee = adminVal;
      result.raw.admin_str = adminMatch[1];
    }

    // ── 5-6. 면적 추출 ───────────────────
    var areaPatterns = [
      /전용\s*([\d\.]+)\s*(?:㎡|m2)/,
      /([\d\.]+)\s*(?:㎡|m2|m²)/,
      /([\d\.]+)\s*평/,
    ];
    for (var a = 0; a < areaPatterns.length; a++) {
      var am = t.match(areaPatterns[a]);
      if (am) {
        var aVal = parseArea(am[0]);
        if (aVal && aVal > 5 && aVal < 300) { // 비현실 값 제외
          result.area_sqm = aVal;
          result.area_range = areaToRange(aVal);
          break;
        }
      }
    }

    // ── 5-7. 공시가격 추출 ───────────────
    var officialPatterns = [
      /공시가격?\s*[:：]?\s*([\d억천만,\.]+)/,
      /공시지가\s*[:：]?\s*([\d억천만,\.]+)/,
    ];
    for (var op = 0; op < officialPatterns.length; op++) {
      var opm = t.match(officialPatterns[op]);
      if (opm) {
        result.official_price = parseKoreanMoney(opm[1]);
        break;
      }
    }

    return result;
  }

  /* ── 6. 126% 안전 판정 ───────────────────── */
  // deposit ≤ official_price * 1.26 → 안전
  function check126(deposit, officialPrice) {
    if (!deposit || !officialPrice) return null;
    var limit = Math.floor(officialPrice * 1.26);
    return {
      safe: deposit <= limit,
      limit: limit,
      deposit: deposit,
      ratio: Math.round(deposit / officialPrice * 100),
    };
  }

  return { parse: parse, check126: check126, areaToRange: areaToRange };
});
