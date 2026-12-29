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
 *   priorities  [{label, ratio}]    3축 레이블 + 0–100 비율 (optional, receipt)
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
  var AXIS_ROW_LABEL = ['이동', '비용', '컨디션'];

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

  /* 여우 이미지 drawImage (비율 유지, 중앙 정렬) */
  function drawFox(ctx, img, cy, maxH, maxW) {
    if (!img || !img.complete || !img.naturalWidth) return false;
    var ratio = img.naturalWidth / img.naturalHeight;
    var dh = maxH, dw = dh * ratio;
    if (dw > maxW) { dw = maxW; dh = dw / ratio; }
    ctx.drawImage(img, px((W - dw) / 2), px(cy), px(dw), px(dh));
    return true;
  }

  /* ── receipt 테마 (R2 — 옐로 악센트 영수증) ───────────── */
  function drawReceipt(ctx, opts, foxImg) {
    var typeKey   = (opts.typeKey  || 'SCV').toUpperCase();
    var typeName  =  opts.typeName || '';
    var headline  =  opts.headline || '';
    var pris      =  opts.priorities || [];          // [{label, ratio}] × 3
    /* priorities 가 없으면 기본값 */
    for (var pi = 0; pi < 3; pi++) {
      if (!pris[pi]) pris[pi] = { label: AXIS_SHORT[typeKey.charAt(pi)] || typeKey.charAt(pi), ratio: 65 };
    }

    /* 배경 */
    ctx.fillStyle = CREAM;
    ctx.fillRect(0, 0, W, H);

    /* 상단 노란 띠 */
    var topH = 170;
    ctx.fillStyle = YELLOW;
    ctx.fillRect(0, 0, W, topH);
    ctx.fillStyle = BLACK;
    ctx.font = 'bold 60px ' + FONT;
    ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
    ctx.fillText('집컷 집타입 카드', W / 2, topH / 2);

    var y = topH + 32;
    dotLine(ctx, 60, y, W - 60, 4, 14, LGRAY); y += 38;

    /* 유형 코드 — 큰 타이포 */
    ctx.font = 'bold 170px ' + FONT;
    ctx.textAlign = 'center'; ctx.textBaseline = 'top';
    ctx.fillStyle = BLACK;
    ctx.fillText(typeKey, W / 2, y); y += 190;

    /* 유형명 */
    ctx.font = 'bold 56px ' + FONT;
    ctx.fillStyle = INK2;
    ctx.textAlign = 'center'; ctx.textBaseline = 'top';
    var nmLines = wrapText(ctx, typeName, W / 2, y, W - 160, 70, 'center');
    y += nmLines * 70 + 32;

    dotLine(ctx, 60, y, W - 60, 4, 14, LGRAY); y += 44;

    /* 팩폭 카피 (한 줄 ~ 2줄) */
    ctx.font = 'bold 48px ' + FONT;
    ctx.fillStyle = BLACK;
    ctx.textAlign = 'center'; ctx.textBaseline = 'top';
    var hlLines = wrapText(ctx, '\u201c' + headline + '\u201d', W / 2, y, W - 160, 66, 'center');
    y += hlLines * 66 + 36;

    dotLine(ctx, 60, y, W - 60, 4, 14, LGRAY); y += 46;

    /* 3축 우선순위 + 비율 바 */
    var BAR_H = 30;
    for (var i = 0; i < 3; i++) {
      var pri = pris[i];
      /* 축 레이블 (왼쪽) + 비율 % (오른쪽) */
      ctx.font = '600 44px ' + FONT;
      ctx.fillStyle = '#666666';
      ctx.textAlign = 'left'; ctx.textBaseline = 'top';
      ctx.fillText((i + 1) + '순위  ' + pri.label, 80, y);
      ctx.font = 'bold 44px ' + FONT;
      ctx.fillStyle = BLACK;
      ctx.textAlign = 'right';
      ctx.fillText(Math.round(pri.ratio) + '%', W - 80, y);
      y += 58;
      /* 비율 바 */
      var barW = W - 160;
      ctx.fillStyle = '#E8E6D0';
      rrect(ctx, 80, y, barW, BAR_H, BAR_H / 2); ctx.fill();
      ctx.fillStyle = YELLOW;
      rrect(ctx, 80, y, Math.max(BAR_H, barW * pri.ratio / 100), BAR_H, BAR_H / 2); ctx.fill();
      y += BAR_H + (i < 2 ? 42 : 20);
    }

    dotLine(ctx, 60, y, W - 60, 4, 14, LGRAY); y += 44;

    /* 여우 이미지 (남은 공간 활용) */
    var foxAreaBottom = H - 330;
    var foxMaxH = Math.max(300, foxAreaBottom - y - 10);
    var foxOk = drawFox(ctx, foxImg, y, foxMaxH, 700);
    if (!foxOk) {
      ctx.fillStyle = '#F0EDD0';
      ctx.beginPath(); ctx.arc(W / 2, y + 180, 160, 0, Math.PI * 2); ctx.fill();
    }

    /* 바코드 */
    var bcY = H - 290;
    dotLine(ctx, 60, bcY - 20, W - 60, 4, 14, LGRAY);
    drawBarcode(ctx, 160, bcY, 760, 90, BLACK);

    /* 교환·환불 불가 */
    ctx.font = '400 34px ' + FONT;
    ctx.fillStyle = GRAY;
    ctx.textAlign = 'center'; ctx.textBaseline = 'top';
    ctx.fillText('교환·환불 불가  |  zipcut.kr', W / 2, H - 160);
  }

  /* ── magazine 테마 (M2) ────────────────────────────────── */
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
     *   typeKey   {string}            예: 'TCN'
     *   typeName  {string}            예: '출근 5분 새집 덕후'
     *   headline  {string}            한 줄 카피
     *   theme     {'receipt'|'magazine'}
     *   foxImgEl  {HTMLImageElement}  (optional, 미로드 시 placeholder)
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
     * @param {Object}   opts
     * @param {Function} cb(blob, canvas)
     */
    renderToBlob: function (opts, cb) {
      var canvas = document.createElement('canvas');
      var self = this;
      /* 폰트 준비 완료 후 렌더 */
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
