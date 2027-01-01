/**
 * 집컷 인스타 스토리 카드 Canvas 생성기 (1080×1920)
 * 테마: 'receipt' (R2 옐로 악센트 영수증) | 'magazine' (M2 옐로 팝 매거진 — 2027-01-01 결선 우승 원안 1:1)
 * 외부 URL 0, 서버비 0 — 순수 브라우저 Canvas API (M2 폰트도 data: URI로 내장)
 *
 * opts:
 *   typeKey     {string}            예: 'TCN'
 *   typeName    {string}            예: '출근 5분 새집 덕후'
 *   headline    {string}            한 줄 팩폭 카피
 *   theme       {'receipt'|'magazine'}
 *   foxImgEl    {HTMLImageElement}  (optional)
 *   requests    {string}            요청사항 한 줄 (R2 전용, 예: '언덕 없이·1층 빼주세요')
 *   priorities  [{label, ratio}]    3축 레이블 + 0–100 비율 (optional, R2 fallback)
 */
(function (global) {
  'use strict';

  var W = 1080, H = 1920;
  var YELLOW = '#F7C242';
  var BLACK  = '#191F28';
  var WHITE  = '#FFFFFF';
  var CREAM  = '#FFFEF5';
  var GRAY   = '#8A8A8A';
  var LGRAY  = '#BFBFBF';
  var INK2   = '#4E5968';
  var FONT   = '"Pretendard Variable",Pretendard,-apple-system,BlinkMacSystemFont,"Apple SD Gothic Neo",system-ui,sans-serif';

  /* 집타입 코드 한 글자 → 짧은 한글 레이블 */
  var AXIS_SHORT = { T:'역세권', S:'넓은 공간', C:'월 고정비', H:'초기 목돈', N:'신축', V:'가성비' };

  /* 코드 풀이용 — 한 글자 → 더 짧은 레이블 */
  var AXIS_GLOSS = { T:'역세권', S:'넓음', C:'월고정비', H:'초기목돈', N:'신축', V:'가성비' };

  /* 8유형 번호표 */
  var TYPE_ORDER = ['TCN','TCV','THN','THV','SCN','SCV','SHN','SHV'];

  function typeIndexLabel(typeKey) {
    var idx = TYPE_ORDER.indexOf((typeKey || '').toUpperCase());
    var num = idx >= 0 ? idx + 1 : 1;
    var pad = num < 10 ? '0' + num : '' + num;
    return 'TYPE ' + pad + '/08';
  }

  function typeGlossLine(typeKey) {
    return (typeKey || '').toUpperCase().split('').map(function(c) {
      return c + ' ' + (AXIS_GLOSS[c] || c);
    }).join('  ·  ');
  }

  /* ── 헬퍼 ─────────────────────────────────────────────── */

  function px(n) { return Math.round(n); }

  /* 모서리 둥근 사각형 (ctx.roundRect 미지원 대비) */
  function rrect(ctx, x, y, w, h, r) {
    ctx.beginPath();
    ctx.moveTo(px(x + r), px(y));
    ctx.lineTo(px(x + w - r), px(y));
    ctx.quadraticCurveTo(px(x + w), px(y), px(x + w), px(y + r));
    ctx.lineTo(px(x + w), px(y + h - r));
    ctx.quadraticCurveTo(px(x + w), px(y + h), px(x + w - r), px(y + h));
    ctx.lineTo(px(x + r), px(y + h));
    ctx.quadraticCurveTo(px(x), px(y + h), px(x), px(y + h - r));
    ctx.lineTo(px(x), px(y + r));
    ctx.quadraticCurveTo(px(x), px(y), px(x + r), px(y));
    ctx.closePath();
  }

  /* 점선 수평선 */
  function dotLine(ctx, x1, y, x2, dotSz, gap, color) {
    ctx.save();
    ctx.strokeStyle = color || LGRAY;
    ctx.lineWidth = dotSz;
    ctx.setLineDash([dotSz, gap]);
    ctx.lineDashOffset = 0;
    ctx.beginPath();
    ctx.moveTo(px(x1), px(y));
    ctx.lineTo(px(x2), px(y));
    ctx.stroke();
    ctx.setLineDash([]);
    ctx.restore();
  }

  /* 텍스트 자동 줄바꿈 → 그린 줄 수 반환
     · keep-all: 공백(어절) 단위로만 줄바꿈하고 '!'·'?'·',' 는 앞 어절에 붙여
       느낌표만 다음 줄로 떨어지는 외톨이 줄바꿈을 막는다
     · 두 줄이 될 때는 한쪽만 짧게 남지 않도록 균형 잡힌 분기점을 고른다
       (문장부호·연결어미 뒤 선호, 조사·의존어로 줄 시작 방지)
     · 한 어절이 maxW 보다 길면 글자 단위로 강제 분할 */
  function wrapText(ctx, text, x, y, maxW, lineH, align) {
    if (!text) return 0;
    ctx.textAlign    = align || 'center';
    ctx.textBaseline = 'top';
    var words = String(text).trim().split(/\s+/).filter(Boolean);
    if (!words.length) return 0;
    var lines = [];

    if (ctx.measureText(words.join(' ')).width <= maxW) {
      lines = [words.join(' ')];
    } else {
      /* 1) 2줄 균형 분기점 탐색 — 양쪽 모두 maxW 안에 들어올 때만 */
      var best = -1, bestScore = -1;
      for (var k = 1; k < words.length; k++) {
        var l1 = words.slice(0, k).join(' ');
        var l2 = words.slice(k).join(' ');
        var w1 = ctx.measureText(l1).width;
        var w2 = ctx.measureText(l2).width;
        if (w1 > maxW || w2 > maxW) continue;
        var score = Math.min(w1, w2);
        if (/[?!,.\u2026]$/.test(l1)) score += 40;            /* 문장부호 뒤에서 끊기 선호 */
        if (/(고|서|면|게|지|요)$/.test(l1)) score += 20;      /* 연결·종결 어미 뒤 선호 */
        if (/^(게|다|못|수|거|것|중|만|때)$/.test(words[k])) score -= 60; /* 의존어로 줄 시작 방지 */
        if (score > bestScore) { bestScore = score; best = k; }
      }
      if (best > 0) {
        lines = [words.slice(0, best).join(' '), words.slice(best).join(' ')];
      } else {
        /* 2) 3줄 이상이거나 균형 분기점이 없으면 어절 greedy 줄바꿈 */
        var line = '';
        words.forEach(function (w) {
          var t = line ? line + ' ' + w : w;
          if (line && ctx.measureText(t).width > maxW) { lines.push(line); line = w; }
          else line = t;
        });
        if (line) lines.push(line);
      }
      /* 3) 한 어절이 maxW 보다 길면 글자 단위로 강제 분할 */
      var out = [];
      lines.forEach(function (l) {
        if (ctx.measureText(l).width <= maxW) { out.push(l); return; }
        var cur = '';
        Array.from(l).forEach(function (ch) {
          if (cur && ctx.measureText(cur + ch).width > maxW) { out.push(cur); cur = ch; }
          else cur += ch;
        });
        if (cur) out.push(cur);
      });
      lines = out;
    }
    lines.forEach(function (l, idx) { ctx.fillText(l, px(x), px(y + idx * lineH)); });
    return lines.length;
  }

  /* 장식용 바코드 (결정론적 패턴) */
  function drawBarcode(ctx, x, y, bw, bh, color) {
    ctx.save();
    ctx.fillStyle = color || BLACK;
    var bars = 56, spacing = bw / (bars * 1.75);
    var seed = 0xDEAD;
    for (var i = 0; i < bars; i++) {
      seed = (seed * 1664525 + 1013904223) >>> 0;
      var h = bh * (0.35 + (seed % 1000) / 1000 * 0.65);
      var w = spacing * (0.55 + (i % 3) * 0.2);
      ctx.fillRect(px(x + i * bw / bars), px(y + bh - h), px(w), px(h));
    }
    ctx.restore();
  }

  /* 하트 바코드 (R2 전용) — 중앙에 하트 컷아웃 */
  function drawHeartBarcode(ctx, x, y, bw, bh, color) {
    ctx.save();
    ctx.fillStyle = color || BLACK;
    var bars = 56;
    var cx = x + bw / 2;
    var seed = 0xDEAD;
    var heartGap = 100; // 하트 양옆 공백 너비

    for (var i = 0; i < bars; i++) {
      seed = (seed * 1664525 + 1013904223) >>> 0;
      var barX = x + i * bw / bars;
      var barW = (bw / (bars * 1.75)) * (0.55 + (i % 3) * 0.2);
      var barH = bh * (0.35 + (seed % 1000) / 1000 * 0.65);
      var barCx = barX + barW / 2;
      if (Math.abs(barCx - cx) < heartGap / 2) continue; // 하트 영역 스킵
      ctx.fillRect(px(barX), px(y + bh - barH), px(barW), px(barH));
    }

    /* 하트 (YELLOW 필, BLACK 아웃라인) */
    var hx = cx, hy = y + bh / 2 + 4, r = 32;
    ctx.beginPath();
    ctx.moveTo(px(hx), px(hy + r));
    ctx.bezierCurveTo(px(hx - r * 2.4), px(hy + r * 0.3), px(hx - r * 2.6), px(hy - r * 1.4), px(hx), px(hy - r * 0.4));
    ctx.bezierCurveTo(px(hx + r * 2.6), px(hy - r * 1.4), px(hx + r * 2.4), px(hy + r * 0.3), px(hx), px(hy + r));
    ctx.closePath();
    ctx.fillStyle = YELLOW;
    ctx.fill();
    ctx.strokeStyle = BLACK;
    ctx.lineWidth = 4;
    ctx.stroke();

    ctx.restore();
  }

  /* 여우 이미지 drawImage (비율 유지, 중앙 정렬) */
  function drawFox(ctx, img, cy, maxH, maxW) {
    if (!img || !img.complete || !img.naturalWidth) return false;
    var ratio = img.naturalWidth / img.naturalHeight;
    var dh = maxH, dw = dh * ratio;
    if (dw > maxW) { dw = maxW; dh = dw / ratio; }
    ctx.drawImage(img, px((W - dw) / 2), px(cy), px(dw), px(dh));
    return true;
  }

  /* ── R2 receipt 테마 (옐로 악센트 영수증 + 요청사항 + 하트 바코드) ── */
  function drawReceipt(ctx, opts, foxImg) {
    var typeKey   = (opts.typeKey  || 'SCV').toUpperCase();
    var typeName  =  opts.typeName || '';
    var headline  =  opts.headline || '';
    var requests  =  opts.requests || '안전한 집이면 충분해요';

    /* 배경: 버터 크림 */
    ctx.fillStyle = CREAM;
    ctx.fillRect(0, 0, W, H);

    /* 상단 노란 띠 */
    var topH = 168;
    ctx.fillStyle = YELLOW;
    ctx.fillRect(0, 0, W, topH);
    ctx.fillStyle = BLACK;
    ctx.font = 'bold 56px ' + FONT;
    ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
    ctx.fillText('집컷 집타입 카드', W / 2, topH / 2 - 8);
    ctx.font = '500 32px ' + FONT;
    ctx.fillText(typeKey + ' · 나의 필터', W / 2, topH / 2 + 30);

    var y = topH + 28;
    dotLine(ctx, 60, y, W - 60, 4, 14, LGRAY); y += 36;

    /* 유형 코드 — 큰 타이포 */
    ctx.font = 'bold 148px ' + FONT;
    ctx.textAlign = 'center'; ctx.textBaseline = 'top';
    ctx.fillStyle = BLACK;
    ctx.fillText(typeKey, W / 2, y); y += 162;

    /* 유형명 */
    ctx.font = 'bold 52px ' + FONT;
    ctx.fillStyle = INK2;
    ctx.textAlign = 'center'; ctx.textBaseline = 'top';
    var nmLines = wrapText(ctx, typeName, W / 2, y, W - 160, 62, 'center');
    y += nmLines * 62 + 20;

    dotLine(ctx, 60, y, W - 60, 4, 14, LGRAY); y += 30;

    /* 팩폭 카피 */
    ctx.font = 'bold 46px ' + FONT;
    ctx.fillStyle = BLACK;
    ctx.textAlign = 'center'; ctx.textBaseline = 'top';
    var hlLines = wrapText(ctx, '\u201c' + headline + '\u201d', W / 2, y, W - 160, 60, 'center');
    y += hlLines * 60 + 24;

    dotLine(ctx, 60, y, W - 60, 4, 14, LGRAY); y += 28;

    /* 요청사항 레이블 */
    ctx.font = '600 34px ' + FONT;
    ctx.fillStyle = GRAY;
    ctx.textAlign = 'left'; ctx.textBaseline = 'top';
    ctx.fillText('요청사항', 80, y);
    y += 42;

    /* 요청사항 노란 pill 태그 */
    ctx.font = 'bold 40px ' + FONT;
    var reqMeasure = ctx.measureText(requests).width;
    var reqPillW = Math.min(reqMeasure + 72, W - 160);
    ctx.save();
    rrect(ctx, 80, y, reqPillW, 68, 34);
    ctx.fillStyle = YELLOW;
    ctx.fill();
    ctx.restore();
    ctx.fillStyle = BLACK;
    ctx.textAlign = 'left'; ctx.textBaseline = 'middle';
    ctx.fillText(requests, 116, y + 34);
    y += 68 + 28;

    dotLine(ctx, 60, y, W - 60, 4, 14, LGRAY); y += 32;

    /* 여우 이미지 */
    var foxAreaBottom = H - 300;
    var foxMaxH = Math.max(300, foxAreaBottom - y - 10);
    var foxOk = drawFox(ctx, foxImg, y, foxMaxH, 680);
    if (!foxOk) {
      ctx.fillStyle = '#F0EDD0';
      ctx.beginPath(); ctx.arc(W / 2, y + 150, 130, 0, Math.PI * 2); ctx.fill();
    }

    /* 하트 바코드 */
    var bcY = H - 278;
    dotLine(ctx, 60, bcY - 22, W - 60, 4, 14, LGRAY);
    drawHeartBarcode(ctx, 160, bcY, 760, 86, BLACK);

    /* 풋터 */
    ctx.font = '400 34px ' + FONT;
    ctx.fillStyle = GRAY;
    ctx.textAlign = 'center'; ctx.textBaseline = 'top';
    ctx.fillText('교환·환불 불가  |  zipcut.kr', W / 2, H - 148);
  }

  /* ══════════════════════════════════════════════════════════════
     M2 · 옐로 팝 매거진 — 2027-01-01 2차 결선 만장일치 우승 원안 1:1
     원본: downloads/zipcut-story-worldcup-v2-final.html #tpl-M2 (1080×1920)
     · 배경 #FAF8F3 · 노란 원 #F7C242(800px) · 잉크 #191F28
     · 타이틀 ZCPop(Black Han Sans) 196px / lh .98 / ls -.03em / left 40
     · 모노 ZCMono(JetBrains Mono) · 커버 Pretendard 800 66px / lh 1.22 / ls -.045em
     · 폰트 6종은 M2_FONT_CSS(data: woff2)로 내장 — 외부 요청 0
     ══════════════════════════════════════════════════════════════ */
  var M2_BG     = '#FAF8F3';
  var M2_INK    = '#191F28';
  var M2_YELLOW = '#F7C242';
  var M2_SUB    = '#55524B';
  var M2_POP    = '"ZCPop",' + FONT;
  var M2_MONO   = '"ZCMono",' + FONT;

  /* 유형별 매거진 카피
     · TCN은 결선 우승 원안 문구 그대로
     · head  : 초굵은 2줄 타이틀 (유형명 어절 유지 · 두 줄 균형)
     · cover : 커버 2줄 서브카피 (2줄째는 시리즈 공통 '2027 서울 첫 집')
     · tag   : 검은 바 안 3개 수치 (기준 50 · 기준 30 · 걱정 20, 합 100) */
  var M2_COPY = {
    TCN: { head: ['출근 5분', '새집 덕후'],   cover: ['평지 신축만 모은',    '2027 서울 첫 집'], tag: '평지 50 · 신축 30 · 등기부 불안 20' },
    TCV: { head: ['역 앞 실속', '자취러'],    cover: ['역세권 알뜰만 모은',  '2027 서울 첫 집'], tag: '역세권 50 · 가성비 30 · 관리비 폭탄 20' },
    THN: { head: ['역세권 새집', '입문자'],   cover: ['첫 목돈 가벼운',      '2027 서울 첫 집'], tag: '역세권 50 · 새집 30 · 월세 함정 20' },
    THV: { head: ['첫 자취', '생존왕'],       cover: ['보증금 아낀 알뜰한',  '2027 서울 첫 집'], tag: '역세권 50 · 가성비 30 · 등기부 함정 20' },
    SCN: { head: ['넓고 예쁜', '집순이'],     cover: ['넓고 새집만 모은',    '2027 서울 첫 집'], tag: '넓은 방 50 · 새집 30 · 보증금 부담 20' },
    SCV: { head: ['가성비', '대왕방러'],      cover: ['한 평 더 넓은',       '2027 서울 첫 집'], tag: '넓은 방 50 · 가성비 30 · 출퇴근 거리 20' },
    SHN: { head: ['넓은 새집', '첫자취'],     cover: ['보증금 아끼고 넓은',  '2027 서울 첫 집'], tag: '넓은 방 50 · 새집 30 · 관리비 상승 20' },
    SHV: { head: ['통장 지키는', '큰방러'],   cover: ['통장 지키는 알뜰한',  '2027 서울 첫 집'], tag: '넓은 방 50 · 가성비 30 · 관리 상태 20' }
  };

  /* 내장 폰트 (SIL OFL) — Black Han Sans 8유형 타이틀 서브셋 + JetBrains Mono 500·600·700·800 */
  var M2_FONT_CSS = [
    '@font-face{font-family:"ZCPop";font-style:normal;font-weight:400;font-display:block;src:url(data:font/woff2;base64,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) format("woff2");}',
    '@font-face{font-family:"ZCMono";font-style:normal;font-weight:500;font-display:block;src:url(data:font/woff2;base64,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) format("woff2");}',
    '@font-face{font-family:"ZCMono";font-style:normal;font-weight:600;font-display:block;src:url(data:font/woff2;base64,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) format("woff2");}',
    '@font-face{font-family:"ZCMono";font-style:normal;font-weight:700;font-display:block;src:url(data:font/woff2;base64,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) format("woff2");}',
    '@font-face{font-family:"ZCMono";font-style:normal;font-weight:800;font-display:block;src:url(data:font/woff2;base64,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) format("woff2");}'
  ].join('');
  var _m2FontsInjected = false;
  function ensureMagazineFontCss() {
    if (_m2FontsInjected || typeof document === 'undefined' || !document.createElement) return;
    _m2FontsInjected = true;
    if (document.getElementById('zc-m2-fonts')) return;
    var st = document.createElement('style');
    st.id = 'zc-m2-fonts';
    st.textContent = M2_FONT_CSS;
    (document.head || document.documentElement).appendChild(st);
  }

  /* 내장 글자가 준비된 다음에 그린다 — data: URI라 즉시, 만일을 대비해 최대 2.5초만 기다림 */
  function preloadMagazineFonts(text, cb) {
    ensureMagazineFontCss();
    if (typeof document === 'undefined' || !document.fonts || !document.fonts.load) { cb(); return; }
    var settled = false;
    function fin() { if (!settled) { settled = true; cb(); } }
    var jobs = [];
    function add(spec, chars) {
      try { jobs.push(document.fonts.load(spec, chars).then(function () {}, function () {})); } catch (e) {}
    }
    add('400 196px "ZCPop"', text || '집컷');
    add('500 23px "ZCMono"', 'SEOUL RENTAL ISSUE');
    add('600 24px "ZCMono"', 'STREET 0123456789');
    add('700 28px "ZCMono"', '0123456789 zipcut.kr');
    add('800 38px "ZCMono"', '0123456789 TCN-');
    add('800 66px "Pretendard Variable"', text || '집컷');
    add('900 42px "Pretendard Variable"', 'ZIP CUT');
    try { Promise.all(jobs).then(fin, fin); } catch (e) { fin(); }
    setTimeout(fin, 2500);
  }

  /* 캔버스 글자 간격 — ctx.letterSpacing 미지원(구형 Safari)이면 글자 단위로 직접 배치 */
  function hasCanvasTrack(ctx) { return 'letterSpacing' in ctx; }

  function m2Width(ctx, text, font, tracking, fixedSize) {
    if (!text) return 0;
    var tr = tracking || 0;
    ctx.save();
    ctx.font = font;
    if (fixedSize) {
      /* 고정폭 ZCMono: 글자마다 0.6em + 자간, CSS처럼 마지막 글자 뒤 자간까지 폭에 포함 */
      var cs = Array.from(String(text));
      var t = 0;
      for (var k = 0; k < cs.length; k++) {
        t += (cs[k].codePointAt(0) < 0x2E80 ? fixedSize * 0.6 : ctx.measureText(cs[k]).width) + tr;
      }
      ctx.restore();
      return t;
    }
    if (hasCanvasTrack(ctx)) {
      ctx.letterSpacing = tr + 'px';
      var w = ctx.measureText(text).width;
      ctx.restore();
      return w;
    }
    var chars = Array.from(String(text));
    var total = 0;
    for (var i = 0; i < chars.length; i++) {
      total += ctx.measureText(chars[i]).width;
      if (i < chars.length - 1) total += tr;
    }
    ctx.restore();
    return total;
  }

  /* 자간을 적용해 한 줄 그리기 — x는 정렬 기준선(left/center/right), y는 baseline
     · o.fixedSize: 고정폭 ZCMono(0.6em) 전용. 캔버스는 고정폭 글자 폭을 정수로 반올림해
       DOM보다 좁아지므로(14.4→14), 글자마다 0.6em+자간을 소수점까지 그대로 써서
       CSS letter-spacing과 같은 자리에 놓는다. 한글(폴백 Pretendard)은 실측 폭 사용 */
  function m2Text(ctx, text, x, y, o) {
    if (!text) return 0;
    ctx.save();
    ctx.font = o.font;
    ctx.fillStyle = o.color || M2_INK;
    ctx.textBaseline = 'alphabetic';
    if (o.alpha != null) ctx.globalAlpha = ctx.globalAlpha * o.alpha;
    var tr = o.tracking || 0;
    var w = 0;
    if (o.fixedSize) {
      var chars = Array.from(String(text));
      var advs = [], total = 0, i;
      for (i = 0; i < chars.length; i++) {
        var adv = (chars[i].codePointAt(0) < 0x2E80)
          ? (o.fixedSize * 0.6)
          : ctx.measureText(chars[i]).width;
        advs.push(adv);
        total += adv + tr;
      }
      var cx = x;
      if (o.align === 'center') cx = x - total / 2;
      else if (o.align === 'right') cx = x - total;
      ctx.textAlign = 'left';
      for (i = 0; i < chars.length; i++) {
        ctx.fillText(chars[i], cx, y);
        cx += advs[i] + tr;
      }
      w = total;
    } else if (hasCanvasTrack(ctx)) {
      ctx.letterSpacing = tr + 'px';
      ctx.textAlign = o.align || 'left';
      ctx.fillText(text, x, y);
      w = ctx.measureText(text).width;
    } else {
      var chars2 = Array.from(String(text));
      var ws = [], total2 = 0, j;
      for (j = 0; j < chars2.length; j++) { ws.push(ctx.measureText(chars2[j]).width); total2 += ws[j]; }
      total2 += tr * Math.max(0, chars2.length - 1);
      var cx2 = x;
      if (o.align === 'center') cx2 = x - total2 / 2;
      else if (o.align === 'right') cx2 = x - total2;
      ctx.textAlign = 'left';
      for (j = 0; j < chars2.length; j++) {
        ctx.fillText(chars2[j], cx2, y);
        cx2 += ws[j] + tr;
      }
      w = total2;
    }
    ctx.restore();
    return w;
  }

  function m2FontReady(spec, text) {
    try {
      return !!(typeof document !== 'undefined' && document.fonts && document.fonts.check &&
                document.fonts.check(spec, text || 'A'));
    } catch (e) { return false; }
  }

  /* 원안에 없는 유형명이 와도 어절을 깨지 않고 2줄로 균형 분할 */
  function m2SplitTitle(typeName) {
    var words = String(typeName || '').trim().split(/\s+/).filter(Boolean);
    if (!words.length) return ['집컷', '매거진'];
    if (words.length === 1) {
      var s = words[0];
      var half = Math.ceil(s.length / 2);
      return [s.slice(0, half), s.slice(half)];
    }
    var best = null;
    for (var k = 1; k < words.length; k++) {
      var l1 = words.slice(0, k).join(' '), l2 = words.slice(k).join(' ');
      var c1 = l1.replace(/\s/g, '').length, c2 = l2.replace(/\s/g, '').length;
      var score = Math.min(c1, c2) * 10 - Math.abs(c1 - c2);
      if (!best || score > best.score) best = { score: score, lines: [l1, l2] };
    }
    return best.lines;
  }

  /* 원안 외 유형용 커버 카피 — 2줄 headline은 그대로, 한 줄이면 폭 기준으로 2줄 분할 */
  function m2CoverLines(ctx, text, font, tracking, maxW) {
    var raw = String(text || '').trim();
    if (!raw) return ['', ''];
    if (raw.indexOf('\n') >= 0) {
      var parts = raw.split('\n');
      return [parts[0].trim(), (parts[1] || '').trim()];
    }
    if (m2Width(ctx, raw, font, tracking) <= maxW) return [raw, ''];
    var words = raw.split(/\s+/).filter(Boolean);
    var best = null;
    for (var k = 1; k < words.length; k++) {
      var l1 = words.slice(0, k).join(' '), l2 = words.slice(k).join(' ');
      var w1 = m2Width(ctx, l1, font, tracking), w2 = m2Width(ctx, l2, font, tracking);
      if (w1 > maxW || w2 > maxW) continue;
      var score = Math.min(w1, w2);
      if (!best || score > best.score) best = { score: score, lines: [l1, l2] };
    }
    if (best) return best.lines;
    var mid = Math.ceil(words.length / 2);
    return [words.slice(0, mid).join(' '), words.slice(mid).join(' ')];
  }

  /* 푸터 집+열쇠구멍 아이콘 — 원안 SVG(1024 viewBox) 경로 그대로 44px 타일로 */
  function drawM2House(ctx, x, y, s) {
    function rr(x0, y0, w, h, r) {
      ctx.beginPath();
      ctx.moveTo(x0 + r, y0);
      ctx.lineTo(x0 + w - r, y0);
      ctx.quadraticCurveTo(x0 + w, y0, x0 + w, y0 + r);
      ctx.lineTo(x0 + w, y0 + h - r);
      ctx.quadraticCurveTo(x0 + w, y0 + h, x0 + w - r, y0 + h);
      ctx.lineTo(x0 + r, y0 + h);
      ctx.quadraticCurveTo(x0, y0 + h, x0, y0 + h - r);
      ctx.lineTo(x0, y0 + r);
      ctx.quadraticCurveTo(x0, y0, x0 + r, y0);
      ctx.closePath();
    }
    ctx.save();
    ctx.translate(x, y);
    ctx.scale(s / 1024, s / 1024);
    /* 노란 타일 */
    rr(0, 0, 1024, 1024, 224); ctx.fillStyle = M2_YELLOW; ctx.fill();
    /* 굴뚝 · 지붕 · 몸통 */
    ctx.fillStyle = M2_INK;
    rr(656, 232, 84, 196, 18); ctx.fill();
    ctx.beginPath();
    ctx.moveTo(512, 182);
    ctx.bezierCurveTo(526, 182, 540, 188, 551, 198);
    ctx.lineTo(830, 456);
    ctx.bezierCurveTo(852, 476, 838, 514, 807, 514);
    ctx.lineTo(217, 514);
    ctx.bezierCurveTo(186, 514, 172, 476, 194, 456);
    ctx.lineTo(473, 198);
    ctx.bezierCurveTo(484, 188, 498, 182, 512, 182);
    ctx.closePath(); ctx.fill();
    ctx.beginPath();
    ctx.moveTo(276, 476); ctx.lineTo(748, 476); ctx.lineTo(748, 782);
    ctx.bezierCurveTo(748, 818, 719, 846, 684, 846);
    ctx.lineTo(340, 846);
    ctx.bezierCurveTo(305, 846, 276, 818, 276, 782);
    ctx.closePath(); ctx.fill();
    /* 열쇠 구멍 (노란 컷아웃) */
    ctx.fillStyle = M2_YELLOW;
    ctx.beginPath(); ctx.arc(512, 542, 74, 0, Math.PI * 2); ctx.fill();
    ctx.beginPath();
    ctx.moveTo(466, 576); ctx.lineTo(558, 576); ctx.lineTo(584, 748);
    ctx.bezierCurveTo(586, 762, 576, 774, 562, 774);
    ctx.lineTo(462, 774);
    ctx.bezierCurveTo(448, 774, 438, 762, 440, 748);
    ctx.closePath(); ctx.fill();
    ctx.restore();
  }

  function drawMagazine(ctx, opts, foxImg) {
    var typeKey  = (opts.typeKey || 'SCV').toUpperCase();
    var typeName = opts.typeName || '';
    var headline = String(opts.headline || '').replace(/\s*\n\s*/g, ' ').trim();

    /* 유형 번호 01~08 — 헤더 STREET ISSUE · 스탬프 · TYPE 번호에 동적 연동 */
    var idx = TYPE_ORDER.indexOf(typeKey);
    var num = idx >= 0 ? idx + 1 : 1;
    var issue = (num < 10 ? '0' : '') + num;

    var copy = M2_COPY[typeKey];
    var headLines  = copy ? copy.head.slice() : m2SplitTitle(typeName);
    var coverLines = copy ? copy.cover.slice()
                          : m2CoverLines(ctx, headline || typeName, '800 66px ' + FONT, -2.97, 968);
    var tagText = copy ? copy.tag : '';
    if (!copy && opts.priorities && opts.priorities.length) {
      tagText = opts.priorities.slice(0, 3).map(function (p) { return p.label + ' ' + p.ratio; }).join(' · ');
    }

    var popOk  = m2FontReady('400 196px "ZCPop"', headLines.join(''));
    var monoOk = m2FontReady('700 28px "ZCMono"', '0123456789');
    /* 고정폭 ZCMono는 글자별 소수점 배치용 fixedSize까지 함께 넘긴다 */
    function mono(weight, size) {
      return { font: weight + ' ' + size + 'px ' + (monoOk ? M2_MONO : FONT), size: monoOk ? size : 0 };
    }
    function sans(weight, size) { return { font: weight + ' ' + size + 'px ' + FONT, size: 0 }; }

    /* ── 배경: 크림 화이트 ── */
    ctx.fillStyle = M2_BG;
    ctx.fillRect(0, 0, W, H);

    /* ── 상단 헤더: ZIP CUT / STREET ISSUE 0N · 2027 + 8px 룰 ── */
    var fZip = sans(900, 42), fStreet = mono(600, 24);
    m2Text(ctx, 'ZIP CUT', 56, 92, { font: fZip.font, tracking: -1.26, color: M2_INK });
    m2Text(ctx, 'STREET ISSUE ' + issue + ' · 2027', 1024, 92, { font: fStreet.font, fixedSize: fStreet.size, tracking: 3.36, align: 'right', color: M2_SUB });
    ctx.fillStyle = M2_INK;
    ctx.fillRect(56, 116, 968, 8);

    /* ── 중앙 노란 원 (800px) ── */
    ctx.beginPath();
    ctx.arc(540, 896, 400, 0, Math.PI * 2);
    ctx.fillStyle = M2_YELLOW;
    ctx.fill();

    /* ── 초굵은 2줄 타이틀: ZCPop 196px · lh .98 · ls -.03em · left 40 ── */
    var headSize = 196;
    var headTrack = -0.03 * headSize;
    var headFont = popOk ? ('400 196px ' + M2_POP) : ('900 196px ' + FONT);
    var widest = Math.max(
      m2Width(ctx, headLines[0] || '', headFont, headTrack),
      m2Width(ctx, headLines[1] || '', headFont, headTrack)
    );
    if (widest > 984) {                       /* 1080 - left 40 - right 56 */
      headSize = Math.max(88, Math.floor(196 * 984 / widest));
      headTrack = -0.03 * headSize;
      headFont = popOk ? ('400 ' + headSize + 'px ' + M2_POP) : ('900 ' + headSize + 'px ' + FONT);
    }
    var headBase = 0.7755 * headSize;         /* 줄 박스 top → baseline (원안 196px에서 152) */
    var headLh = 0.98 * headSize;
    m2Text(ctx, headLines[0], 40, 150 + headBase, { font: headFont, tracking: headTrack, color: M2_INK });
    if (headLines[1]) {
      m2Text(ctx, headLines[1], 40, 150 + headLh + headBase, { font: headFont, tracking: headTrack, color: M2_INK });
    }

    /* ── 여우: 660×773 박스 contain + drop-shadow(0 22px 26px rgba(120,84,0,.20)) ── */
    var fx = 210, fy = 520, fw = 660, fh = 773;
    if (foxImg && foxImg.naturalWidth > 0) {
      var ratio = foxImg.naturalWidth / foxImg.naturalHeight;
      var dh = fh, dw = dh * ratio;
      if (dw > fw) { dw = fw; dh = dw / ratio; }
      ctx.save();
      ctx.shadowColor = 'rgba(120,84,0,0.20)';
      ctx.shadowBlur = 26;
      ctx.shadowOffsetY = 22;
      ctx.drawImage(foxImg, fx + (fw - dw) / 2, fy + (fh - dh) / 2, dw, dh);
      ctx.restore();
    } else {
      ctx.save();
      ctx.fillStyle = '#E8B33A';
      ctx.beginPath(); ctx.ellipse(540, 906, 250, 300, 0, 0, Math.PI * 2); ctx.fill();
      ctx.restore();
    }

    /* ── 우상단 원형 스탬프: 검은 원 200px · 8° 회전 · 십자 눈금 틱 ── */
    ctx.save();
    ctx.translate(936, 640);
    ctx.rotate(8 * Math.PI / 180);
    ctx.save();
    ctx.shadowColor = 'rgba(25,31,40,0.25)';
    ctx.shadowBlur = 24;
    ctx.shadowOffsetY = 12;
    ctx.beginPath(); ctx.arc(0, 0, 100, 0, Math.PI * 2);
    ctx.fillStyle = M2_INK; ctx.fill();
    ctx.restore();
    ctx.fillStyle = M2_INK;
    ctx.fillRect(0, -116, 3, 22);
    ctx.fillRect(0, 94, 3, 22);
    ctx.fillRect(-116, 0, 22, 3);
    ctx.fillRect(94, 0, 22, 3);
    var fStampB = mono(800, 38), fStampS = mono(600, 19);
    m2Text(ctx, typeKey + '-' + issue, 0, 0.2, { font: fStampB.font, fixedSize: fStampB.size, tracking: -0.76, align: 'center', color: M2_YELLOW });
    m2Text(ctx, 'TYPE · ' + issue, 0, 29, { font: fStampS.font, fixedSize: fStampS.size, tracking: 3.04, align: 'center', color: M2_YELLOW, alpha: 0.82 });
    ctx.restore();

    /* ── 우측 세로 텍스트: SEOUL RENTAL ISSUE — 2027 ── */
    ctx.save();
    ctx.translate(1035.3, 950);
    ctx.rotate(Math.PI / 2);
    var fSide = mono(500, 23);
    m2Text(ctx, 'SEOUL RENTAL ISSUE — 2027', 0, 0, { font: fSide.font, fixedSize: fSide.size, tracking: 6.9, color: M2_INK, alpha: 0.55 });
    ctx.restore();

    /* ── 커버 2줄 서브카피: Pretendard 800 66px · lh 1.22 · ls -.045em ── */
    var coverFont = sans(800, 66);
    var coverTrack = -2.97;
    if (coverLines[0]) m2Text(ctx, coverLines[0], 56, 1330 + 63, { font: coverFont.font, tracking: coverTrack, color: M2_INK });
    if (coverLines[1]) m2Text(ctx, coverLines[1], 56, 1330 + 80.52 + 63, { font: coverFont.font, tracking: coverTrack, color: M2_INK });

    /* ── 검은 태그 바: 3개 수치 (padding 12×22 · ZCMono 700 28px) ── */
    if (tagText) {
      var tagFont = mono(700, 28);
      var tw = m2Width(ctx, tagText, tagFont.font, 1.12, tagFont.size);
      var tagW = Math.min(Math.round(tw + 44), 968);
      ctx.fillStyle = M2_INK;
      ctx.fillRect(56, 1518, tagW, 56);
      m2Text(ctx, tagText, 78, 1556, { font: tagFont.font, fixedSize: tagFont.size, tracking: 1.12, color: M2_YELLOW });
    }

    /* ── 최하단 푸터 바: 112px 풀블리드 ── */
    ctx.fillStyle = M2_INK;
    ctx.fillRect(0, 1808, W, 112);
    drawM2House(ctx, 56, 1842, 44);
    var fStripL = sans(800, 34), fStripR = mono(700, 32);
    m2Text(ctx, '집컷 ZIP CUT', 114, 1873.5, { font: fStripL.font, tracking: 1.02, color: WHITE });
    m2Text(ctx, 'zipcut.kr', 1024, 1874.6, { font: fStripR.font, fixedSize: fStripR.size, tracking: 0.32, align: 'right', color: M2_YELLOW });
  }

  /* ── 공개 API ──────────────────────────────────────────── */
  var StoryCardGen = {
    W: W, H: H,

    /**
     * @param {HTMLCanvasElement} canvas
     * @param {Object} opts
     *   typeKey   {string}
     *   typeName  {string}
     *   headline  {string}
     *   theme     {'receipt'|'magazine'}
     *   foxImgEl  {HTMLImageElement}  (optional)
     *   requests  {string}            요청사항 (R2 전용)
     */
    render: function (canvas, opts) {
      canvas.width  = W;
      canvas.height = H;
      var ctx = canvas.getContext('2d');
      ctx.clearRect(0, 0, W, H);
      var fox = (opts.foxImgEl && opts.foxImgEl.complete && opts.foxImgEl.naturalWidth > 0)
        ? opts.foxImgEl : null;
      if (opts.theme === 'magazine') drawMagazine(ctx, opts, fox);
      else                           drawReceipt(ctx,  opts, fox);
    },

    /**
     * Canvas → Blob 변환 후 콜백
     */
    renderToBlob: function (opts, cb) {
      var canvas = document.createElement('canvas');
      var self = this;
      var doRender = function () {
        self.render(canvas, opts);
        canvas.toBlob(function (blob) { cb(blob, canvas); }, 'image/png');
      };
      var go = function () {
        if (document.fonts && document.fonts.ready) {
          document.fonts.ready.then(doRender, doRender);
        } else {
          doRender();
        }
      };
      if (opts && opts.theme === 'magazine') {
        /* 매거진은 내장 ZCPop·ZCMono 글자가 준비된 뒤 그린다 */
        var tk = String(opts.typeKey || '').toUpperCase();
        var cp = M2_COPY[tk];
        var sample = cp ? (cp.head.join('') + cp.cover.join('') + cp.tag) : (opts.typeName || '집컷');
        preloadMagazineFonts(sample, go);
      } else {
        go();
      }
    }
  };

  global.StoryCardGen = StoryCardGen;
})(window);
