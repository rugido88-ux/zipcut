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

  /* 텍스트 자동 줄바꿈 → 그린 줄 수 반환 */
  function wrapText(ctx, text, x, y, maxW, lineH, align) {
    if (!text) return 0;
    ctx.textAlign   = align || 'center';
    ctx.textBaseline = 'top';
    var chars = Array.from(text);
    var line  = '';
    var lines = [];
    for (var i = 0; i < chars.length; i++) {
      var test = line + chars[i];
      if (ctx.measureText(test).width > maxW && line.length > 0) {
        lines.push(line); line = chars[i];
      } else { line = test; }
    }
    lines.push(line);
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
    var topH = 190;
    ctx.fillStyle = YELLOW;
    ctx.fillRect(0, 0, W, topH);
    ctx.fillStyle = BLACK;
    ctx.font = 'bold 56px ' + FONT;
    ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
    ctx.fillText('집컷 집타입 카드', W / 2, topH / 2 - 10);
    ctx.font = '500 32px ' + FONT;
    ctx.fillText(typeKey + ' · 나의 필터', W / 2, topH / 2 + 32);

    var y = topH + 36;
    dotLine(ctx, 60, y, W - 60, 4, 14, LGRAY); y += 44;

    /* 유형 코드 — 큰 타이포 */
    ctx.font = 'bold 158px ' + FONT;
    ctx.textAlign = 'center'; ctx.textBaseline = 'top';
    ctx.fillStyle = BLACK;
    ctx.fillText(typeKey, W / 2, y); y += 178;

    /* 유형명 */
    ctx.font = 'bold 52px ' + FONT;
    ctx.fillStyle = INK2;
    ctx.textAlign = 'center'; ctx.textBaseline = 'top';
    var nmLines = wrapText(ctx, typeName, W / 2, y, W - 160, 66, 'center');
    y += nmLines * 66 + 26;

    dotLine(ctx, 60, y, W - 60, 4, 14, LGRAY); y += 38;

    /* 팩폭 카피 */
    ctx.font = 'bold 46px ' + FONT;
    ctx.fillStyle = BLACK;
    ctx.textAlign = 'center'; ctx.textBaseline = 'top';
    var hlLines = wrapText(ctx, '\u201c' + headline + '\u201d', W / 2, y, W - 160, 62, 'center');
    y += hlLines * 62 + 30;

    dotLine(ctx, 60, y, W - 60, 4, 14, LGRAY); y += 36;

    /* 요청사항 레이블 */
    ctx.font = '600 34px ' + FONT;
    ctx.fillStyle = GRAY;
    ctx.textAlign = 'left'; ctx.textBaseline = 'top';
    ctx.fillText('요청사항', 80, y);
    y += 46;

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
    y += 68 + 36;

    dotLine(ctx, 60, y, W - 60, 4, 14, LGRAY); y += 40;

    /* 여우 이미지 */
    var foxAreaBottom = H - 300;
    var foxMaxH = Math.max(260, foxAreaBottom - y - 10);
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

  /* ── M2 magazine 테마 (옐로 팝 매거진 + TCN-01 스탬프) ─── */
  function drawMagazine(ctx, opts, foxImg) {
    var typeKey  = (opts.typeKey  || 'SCV').toUpperCase();
    var typeName =  opts.typeName || '';
    var headline =  opts.headline || '';

    /* 배경: 다크 */
    ctx.fillStyle = BLACK;
    ctx.fillRect(0, 0, W, H);

    /* 노란 원 디스크 (오른쪽 상단) */
    ctx.save();
    ctx.beginPath();
    ctx.arc(W + 20, -120, 760, 0, Math.PI * 2);
    ctx.fillStyle = YELLOW;
    ctx.fill();
    ctx.restore();

    /* 집타입 코드 배지 (노란 필, 왼쪽 상단) */
    var bx = 72, by = 92, bw = 180, bh = 68, br = 34;
    ctx.save();
    rrect(ctx, bx, by, bw, bh, br);
    ctx.fillStyle = YELLOW;
    ctx.fill();
    ctx.restore();
    ctx.fillStyle = BLACK;
    ctx.font = 'bold 42px ' + FONT;
    ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
    ctx.fillText(typeKey, px(bx + bw / 2), px(by + bh / 2));

    /* 유형명 — 큰 흰 타이포 */
    ctx.fillStyle = WHITE;
    ctx.font = 'bold 108px ' + FONT;
    ctx.textAlign = 'left'; ctx.textBaseline = 'top';
    var nameLines = wrapText(ctx, typeName, 72, 215, W - 144, 118, 'left');

    /* 여우 이미지 */
    var foxY = 215 + nameLines * 118 + 40;
    var foxMaxH = 580;
    var foxOk = drawFox(ctx, foxImg, foxY, foxMaxH, 740);
    if (!foxOk) {
      ctx.fillStyle = '#2A2A2E';
      ctx.beginPath(); ctx.arc(W / 2, foxY + 280, 220, 0, Math.PI * 2); ctx.fill();
    }

    /* TCN-01 스탬프 (오른쪽 하단 여우 옆, 살짝 회전) */
    var stampX = W - 148, stampY = foxY + foxMaxH - 60;
    ctx.save();
    ctx.translate(px(stampX), px(stampY));
    ctx.rotate(0.28);
    /* 원형 아웃라인 */
    ctx.beginPath();
    ctx.arc(0, 0, 76, 0, Math.PI * 2);
    ctx.strokeStyle = YELLOW;
    ctx.lineWidth = 5;
    ctx.stroke();
    /* 내부 텍스트 */
    ctx.fillStyle = YELLOW;
    ctx.font = 'bold 34px ' + FONT;
    ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
    ctx.fillText(typeKey, 0, -14);
    ctx.font = '500 22px ' + FONT;
    ctx.fillText('No.01', 0, 18);
    ctx.restore();

    /* 가는 흰 구분선 */
    var divY = foxY + foxMaxH + 50;
    ctx.fillStyle = 'rgba(255,255,255,0.12)';
    ctx.fillRect(0, px(divY), W, 2);

    /* 한 줄 카피 */
    ctx.fillStyle = WHITE;
    ctx.font = 'bold 70px ' + FONT;
    ctx.textAlign = 'center'; ctx.textBaseline = 'top';
    wrapText(ctx, headline, W / 2, divY + 60, W - 160, 86);

    /* 3 axis 소형 태그 */
    var axLabels = [typeKey[0], typeKey[1], typeKey[2]].map(function (c) {
      return AXIS_SHORT[c] || c;
    });
    ctx.fillStyle = 'rgba(255,255,255,0.45)';
    ctx.font = '400 40px ' + FONT;
    ctx.textAlign = 'center'; ctx.textBaseline = 'top';
    ctx.fillText(axLabels.join('  ·  '), W / 2, divY + 220);

    /* 하단 블랙 스트립 (M2 스펙) */
    var stripH = 165;
    ctx.fillStyle = BLACK;
    ctx.fillRect(0, H - stripH, W, stripH);
    /* 옐로 상단 액센트 선 */
    ctx.fillStyle = YELLOW;
    ctx.fillRect(0, H - stripH, W, 6);
    ctx.fillStyle = WHITE;
    ctx.font = 'bold 56px ' + FONT;
    ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
    ctx.fillText('집컷  ·  zipcut.kr', W / 2, H - stripH / 2 + 3);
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
