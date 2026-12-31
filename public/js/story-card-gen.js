/**
 * 집컷 인스타 스토리 카드 Canvas 생성기 (1080×1920)
 * 테마: 'receipt' (R2 옐로 악센트 영수증) | 'magazine' (M2 옐로 팝 매거진)
 * 외부 URL 0, 서버비 0 — 순수 브라우저 Canvas API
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

  /* ── M2 magazine 테마 (옐로 팝 매거진 — wave2 최종 우승작 1:1 반영) ─── */
  function drawMagazine(ctx, opts, foxImg) {
    var typeKey  = (opts.typeKey  || 'TCN').toUpperCase();
    var typeName =  (opts.typeName || '').trim();
    var headline =  (opts.headline || '').trim();
    var prios    = Array.isArray(opts.priorities) ? opts.priorities : [];

    var BG     = '#FAF8F2';
    var NAVY   = '#131B26';
    var POP_Y  = '#FFD24A';
    var MONO   = '"SF Mono","Menlo","Monaco","Roboto Mono",monospace';
    var padX   = 58;

    /* 배경: 웜 크림 매거진 페이퍼 */
    ctx.fillStyle = BG;
    ctx.fillRect(0, 0, W, H);

    /* ── 상단 매스트헤드 ── */
    ctx.fillStyle = NAVY;
    ctx.font = '900 44px ' + FONT;
    ctx.textAlign = 'left'; ctx.textBaseline = 'top';
    ctx.fillText('ZIP CUT', padX, 58);

    ctx.fillStyle = NAVY;
    ctx.font = '600 24px ' + MONO;
    ctx.textAlign = 'right'; ctx.textBaseline = 'top';
    ctx.fillText('STREET ISSUE 01 · 2027', W - padX, 72);

    /* 굵은 상단 구분선 */
    ctx.fillStyle = NAVY;
    ctx.fillRect(padX, 118, W - padX * 2, 7);

    /* ── 유형명 — 거대한 다크 네이비 2줄 타이포 ── */
    var words = typeName.split(/\s+/).filter(Boolean);
    var titleLines = [];
    if (words.length >= 4) {
      var mid = Math.ceil(words.length / 2);
      titleLines = [words.slice(0, mid).join(' '), words.slice(mid).join(' ')];
    } else if (words.length === 3) {
      titleLines = [words.slice(0, 2).join(' '), words[2]];
    } else if (words.length === 2) {
      titleLines = [words[0], words[1]];
    } else if (typeName) {
      titleLines = [typeName];
    }

    ctx.fillStyle = NAVY;
    ctx.font = '900 132px ' + FONT;
    ctx.textAlign = 'left'; ctx.textBaseline = 'top';
    var titleY = 158;
    var titleLH = 154;
    if (titleLines.length === 2) {
      ctx.fillText(titleLines[0], padX, titleY, W - padX * 2);
      ctx.fillText(titleLines[1], padX, titleY + titleLH, W - padX * 2);
    } else {
      wrapText(ctx, typeName, padX, titleY, W - padX * 2, titleLH, 'left');
    }

    /* ── 중앙 옐로 팝 원 + 여우 일러스트 ── */
    var circX = W / 2 - 12;
    var circY = 918;
    var circR = 376;

    ctx.save();
    ctx.beginPath();
    ctx.arc(circX, circY, circR, 0, Math.PI * 2);
    ctx.fillStyle = POP_Y;
    ctx.fill();
    ctx.restore();

    /* 여우 — 원 위아래로 살짝 튀어나오게 배치 */
    var foxOk = false;
    if (foxImg && foxImg.complete && foxImg.naturalWidth > 0) {
      var fMaxH = 820, fMaxW = 790;
      var ratio = foxImg.naturalWidth / foxImg.naturalHeight;
      var fw = fMaxW, fh = fw / ratio;
      if (fh > fMaxH) { fh = fMaxH; fw = fh * ratio; }
      var fx = circX - fw / 2;
      var fy = circY - fh / 2 - 6;
      ctx.drawImage(foxImg, px(fx), px(fy), px(fw), px(fh));
      foxOk = true;
    }
    if (!foxOk) {
      ctx.fillStyle = '#F5C43D';
      ctx.beginPath(); ctx.arc(circX, circY, 220, 0, Math.PI * 2); ctx.fill();
    }

    /* ── 우상단 다크 네이비 원형 스탬프 + 십자 틱 마크 ── */
    var stX = 928, stY = 640, stR = 104;
    ctx.save();
    ctx.translate(stX, stY);
    ctx.rotate(0.18);
    /* 바깥 크롭 틱 4개 */
    ctx.strokeStyle = NAVY;
    ctx.lineWidth = 4;
    for (var ti = 0; ti < 4; ti++) {
      var ang = ti * Math.PI / 2;
      ctx.beginPath();
      ctx.moveTo(Math.cos(ang) * (stR + 2), Math.sin(ang) * (stR + 2));
      ctx.lineTo(Math.cos(ang) * (stR + 22), Math.sin(ang) * (stR + 22));
      ctx.stroke();
    }
    /* 원형 배지 */
    ctx.beginPath();
    ctx.arc(0, 0, stR, 0, Math.PI * 2);
    ctx.fillStyle = NAVY;
    ctx.fill();
    /* 텍스트 */
    ctx.fillStyle = POP_Y;
    ctx.font = '900 36px ' + MONO;
    ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
    ctx.fillText(typeKey + '-01', 0, -14);
    ctx.fillStyle = 'rgba(255,210,74,0.82)';
    ctx.font = '600 20px ' + MONO;
    ctx.fillText('TYPE · 01', 0, 22);
    ctx.restore();

    /* ── 우측 세로 마이크로 텍스트 ── */
    ctx.save();
    ctx.translate(W - 44, 1180);
    ctx.rotate(Math.PI / 2);
    ctx.fillStyle = 'rgba(19,27,38,0.58)';
    ctx.font = '600 21px ' + MONO;
    ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
    ctx.fillText('SEOUL RENTAL ISSUE — 2027', 0, 0);
    ctx.restore();

    /* ── 하단 좌측 한 줄 카피 (2줄) ── */
    ctx.fillStyle = NAVY;
    ctx.font = '800 58px ' + FONT;
    ctx.textAlign = 'left'; ctx.textBaseline = 'top';
    var hLines = wrapText(ctx, headline, padX, 1368, 760, 74, 'left');

    /* ── 하단 좌측 다크 네이비 태그 바 (3축 + 비율 또는 라벨) ── */
    var tagText;
    if (prios.length >= 3) {
      tagText = prios.slice(0, 3).map(function (p) {
        return p.label + (p.ratio != null ? ' ' + p.ratio : '');
      }).join('  ·  ');
    } else {
      var axLabels = [typeKey[0], typeKey[1], typeKey[2]].map(function (c) {
        return AXIS_SHORT[c] || c;
      });
      tagText = axLabels.join('  ·  ');
    }
    var barY = 1368 + Math.max(hLines, 1) * 74 + 28;
    ctx.font = '700 29px ' + FONT;
    var tw = Math.min(ctx.measureText(tagText).width + 44, W - padX * 2);
    ctx.fillStyle = NAVY;
    ctx.fillRect(padX, px(barY), px(tw), 56);
    ctx.fillStyle = POP_Y;
    ctx.textAlign = 'left'; ctx.textBaseline = 'middle';
    ctx.fillText(tagText, padX + 22, px(barY + 29), W - padX * 2 - 44);

    /* ── 최하단 풀폭 다크 네이비 푸터 ── */
    var stripH = 112;
    ctx.fillStyle = NAVY;
    ctx.fillRect(0, H - stripH, W, stripH);

    /* 좌측 노란 정사각 집 아이콘 + 집컷 ZIP CUT */
    var icX = padX, icY = H - stripH / 2 - 22, icS = 44;
    ctx.fillStyle = POP_Y;
    rrect(ctx, icX, icY, icS, icS, 10);
    ctx.fill();
    /* 집 심볼 */
    ctx.fillStyle = NAVY;
    ctx.beginPath();
    ctx.moveTo(icX + icS / 2, icY + 10);
    ctx.lineTo(icX + icS - 9, icY + 22);
    ctx.lineTo(icX + 9, icY + 22);
    ctx.closePath();
    ctx.fill();
    ctx.fillRect(icX + 13, icY + 21, 18, 13);

    ctx.fillStyle = WHITE;
    ctx.font = '800 38px ' + FONT;
    ctx.textAlign = 'left'; ctx.textBaseline = 'middle';
    ctx.fillText('집컷 ZIP CUT', icX + icS + 16, H - stripH / 2 + 2);

    /* 우측 zipcut.kr */
    ctx.fillStyle = POP_Y;
    ctx.font = '700 32px ' + MONO;
    ctx.textAlign = 'right'; ctx.textBaseline = 'middle';
    ctx.fillText('zipcut.kr', W - padX, H - stripH / 2 + 2);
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
      if (document.fonts && document.fonts.ready) {
        document.fonts.ready.then(doRender);
      } else {
        doRender();
      }
    }
  };

  global.StoryCardGen = StoryCardGen;
})(window);
