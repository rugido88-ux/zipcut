/**
 * 집컷(ZipCut) 오픈채팅방 통합 봇 (공고/데일리픽/계약완료 자동 발송 + @집컷매니저 에이전트 연동)
 * 대상 앱 : 메신저봇R (갤럭시 S23) · 엔진 Rhino JS
 * 수정일  : 2026-12-20 (v3)
 * 개선점  :
 *  - v2: Api.canReply(ROOM_NAME) 체크 추가 → 세션 없을 때 발송 착각(거짓 완료 기록) 원천 차단
 *        단일 java.util.Timer 관리(중복 실행 방지) + 22:00까지 시간창 확장
 *        !강제발송 (오늘 발송 기록 무시하고 공고·픽·마감 미발송분/전체 재확인 발송) 추가
 *  - v3: 공고·픽·마감 JSON을 GitHub Pages(zipcut.kr) 대신 raw.githubusercontent.com 직통 URL로 읽음
 *        → 커밋 직후 CDN 캐시 지연 없이 즉시 반영
 *  - v3: safeRunAll에서 발송(sent)된 건 다음 건 전에 400ms 간격 → 메신저봇R 연속 발송 충돌 방지
 *  - v3: response() 명령 허용 목록에 !오늘픽상태·!오늘픽테스트를 !오늘픽 prefix와 별개로 명시
 *  - v3.1 (2026-12-28): 유저 명령어 3종 — !보증보험(!126)·!위반(!위반건축물)·!체크(!체크리스트)
 *         → Termux 에이전트 중계. !도움말 추가. 공백 trim 방어.
 */

// =====================================================================
// 1. 설정
// =====================================================================

const ROOM_NAME = "집컷 | 서울 보증보험 안전 전월세 찾기";

// 데이터 URL은 GitHub Pages(zipcut.kr) CDN 캐시를 거치지 않는 raw.githubusercontent.com 직통 주소 (커밋 직후 즉시 반영)
const NOTICE_URL = "https://raw.githubusercontent.com/rugido88-ux/zipcut/main/data/public-notice.json";
const PICK_URL   = "https://raw.githubusercontent.com/rugido88-ux/zipcut/main/data/daily-pick.json";
const CLOSED_URL = "https://raw.githubusercontent.com/rugido88-ux/zipcut/main/data/closed-notice.json";
const AGENT_URL  = "http://127.0.0.1:8787/ask";

const ADMIN_NAMES = ["방장", "집컷 에디터"];
const BOT_MENTIONS = ["@집컷매니저", "@집컷비서", "@집컷"];

const NOTICE_START_H = 8, NOTICE_START_M = 35;
const PICK_START_H   = 9, PICK_START_M   = 5;
const WINDOW_END_H   = 22, WINDOW_END_M  = 0;
const CLOSED_START_H = 8, CLOSED_START_M = 30;
const CLOSED_END_H   = 22, CLOSED_END_M  = 0;

const CHECK_INTERVAL_MS = 5 * 60 * 1000;
const FETCH_TIMEOUT_MS  = 8000;
const AGENT_TIMEOUT_MS  = 12000;
const MENTION_COOLDOWN_MS = 5000;
const SEND_GAP_MS         = 400; // 연속 발송(공고→픽→마감) 사이 간격
const BOT_VERSION         = "v3.1";

const DB_PICK_SENT     = "last_sent_date";
const DB_NOTICE_SENT   = "notice_last_sent_date";
const DB_CLOSED_BATCH  = "closed_last_batch_id";
const DB_LAST_LOG      = "last_run_log";
const TAG = "ZipCutBot";

var lastMentionAt = 0;

// =====================================================================
// 2. 시간(KST) · DB · 유틸
// =====================================================================

function pad2(n) { return (n < 10 ? "0" : "") + n; }

function kstParts() {
  var shifted = new Date(new Date().getTime() + 9 * 3600000);
  return {
    y: shifted.getUTCFullYear(),
    mo: shifted.getUTCMonth() + 1,
    d: shifted.getUTCDate(),
    h: shifted.getUTCHours(),
    mi: shifted.getUTCMinutes()
  };
}

function kstDateString() { var p = kstParts(); return p.y + "-" + pad2(p.mo) + "-" + pad2(p.d); }
function kstTimeString() { var p = kstParts(); return pad2(p.h) + ":" + pad2(p.mi); }
function kstMinutes()    { var p = kstParts(); return p.h * 60 + p.mi; }

function inWindow(startH, startM, endH, endM) {
  var cur = kstMinutes();
  return cur >= (startH * 60 + startM) && cur <= (endH * 60 + endM);
}

function log(msg) {
  var line = "[집컷봇 " + kstDateString() + " " + kstTimeString() + "] " + msg;
  try { android.util.Log.i(TAG, line); } catch (e) {}
  return line;
}

function parseJson(text) {
  if (typeof JSON !== "undefined" && JSON && JSON.parse) return JSON.parse(text);
  return eval("(" + text + ")");
}

function dbGet(key) {
  try {
    if (typeof DataBase !== "undefined" && DataBase) {
      if (typeof DataBase.getDataBase === "function") return DataBase.getDataBase(key);
      if (typeof DataBase.getData === "function") return DataBase.getData(key);
    }
  } catch (e) {}
  try {
    if (typeof FileStream !== "undefined" && FileStream && typeof FileStream.read === "function") {
      return FileStream.read("/sdcard/msgbot/Bots/zipcut-daily/" + key + ".txt");
    }
  } catch (e2) {}
  return null;
}

function dbSet(key, val) {
  try {
    if (typeof DataBase !== "undefined" && DataBase) {
      if (typeof DataBase.setDataBase === "function") { DataBase.setDataBase(key, String(val)); return; }
      if (typeof DataBase.setData === "function") { DataBase.setData(key, String(val)); return; }
    }
  } catch (e) {}
  try {
    if (typeof FileStream !== "undefined" && FileStream && typeof FileStream.write === "function") {
      FileStream.write("/sdcard/msgbot/Bots/zipcut-daily/" + key + ".txt", String(val));
    }
  } catch (e2) {}
}

function fetchJson(baseUrl) {
  var url = baseUrl + (baseUrl.indexOf("?") >= 0 ? "&" : "?") + "v=" + new Date().getTime();
  var body = org.jsoup.Jsoup.connect(url)
    .ignoreContentType(true)
    .timeout(FETCH_TIMEOUT_MS)
    .get()
    .text();
  if (!body || body.length === 0) throw new Error("빈 응답");
  var data = parseJson(body);
  if (!data || !data.date) throw new Error("JSON 형식 오류");
  return data;
}

function askLocalAgent(room, sender, query) {
  var payload = JSON.stringify({ room: String(room), sender: String(sender), query: String(query) });
  var resp = org.jsoup.Jsoup.connect(AGENT_URL)
    .ignoreContentType(true)
    .header("Content-Type", "application/json; charset=utf-8")
    .requestBody(payload)
    .method(org.jsoup.Connection.Method.POST)
    .timeout(AGENT_TIMEOUT_MS)
    .execute()
    .body();
  var data = parseJson(resp);
  if (data && data.ok && data.reply) return String(data.reply);
  throw new Error(data && data.error ? data.error : "에이전트 응답 오류");
}

function canReplyTargetRoom() {
  try {
    if (typeof Api !== "undefined" && Api && typeof Api.canReply === "function") {
      return Api.canReply(ROOM_NAME) === true;
    }
  } catch (e) {}
  return false;
}

function sendWithFallback(message, replier) {
  var text = String(message);
  // 1) replier가 직접 들어온 경우(명령/메시지 수신 시)는 100% 확실한 replier 우선 사용
  if (replier && typeof replier.reply === "function") {
    replier.reply(text);
    return;
  }
  // 2) 백그라운드 타이머에서는 Api.canReply(ROOM_NAME) === true 일 때만 발송
  if (canReplyTargetRoom()) {
    var res = Api.replyRoom(ROOM_NAME, text);
    if (res === true || res === undefined) return;
  }
  throw new Error("세션 없음(방 알림 미수신 또는 방 밖에서 대기 필요)");
}

// =====================================================================
// 3. 자동 발송 본체 (공고 + 데일리 픽 + 계약완료 알림)
// =====================================================================

function checkAndSend(kind, url, dbKey, startH, startM, replier, force) {
  if (!force && !inWindow(startH, startM, WINDOW_END_H, WINDOW_END_M)) return kind + ": skip(시간대 아님)";
  var today = kstDateString();
  if (!force && dbGet(dbKey) === today) return kind + ": skip(오늘 이미 발송)";
  var data;
  try { data = fetchJson(url); } catch (e) { return kind + ": skip(불러오기 실패 - " + e + ")"; }
  if (String(data.date) !== today) return kind + ": skip(파일 날짜 " + data.date + ")";
  if (!data.message) return kind + ": skip(message 비어 있음)";
  try {
    sendWithFallback(data.message, replier);
  } catch (e2) {
    return kind + ": 실패(" + e2 + ")";
  }
  dbSet(dbKey, today);
  return kind + ": sent(" + today + " " + kstTimeString() + ")";
}

function checkClosedNotice(replier, force) {
  if (!force && !inWindow(CLOSED_START_H, CLOSED_START_M, CLOSED_END_H, CLOSED_END_M)) return "마감: skip(시간대 아님)";
  var today = kstDateString();
  var data;
  try { data = fetchJson(CLOSED_URL); } catch (e) { return "마감: skip(불러오기 실패 - " + e + ")"; }
  if (String(data.date) !== today) return "마감: skip(파일 날짜 " + data.date + ")";
  var batchId = String(data.batch_id || "");
  if (!batchId || !data.message) return "마감: skip(발송할 마감 건 없음)";
  if (!force && dbGet(DB_CLOSED_BATCH) === batchId) return "마감: skip(배치 이미 발송 " + batchId + ")";
  try {
    sendWithFallback(data.message, replier);
  } catch (e2) {
    return "마감: 실패(" + e2 + ")";
  }
  dbSet(DB_CLOSED_BATCH, batchId);
  return "마감: sent(" + batchId + ")";
}

function isSentResult(result) {
  return String(result).indexOf(": sent(") !== -1;
}

function pauseBetweenSends() {
  // 안드로이드 메신저봇R에서 연속 발송이 겹치지 않도록 다음 건 전에 짧은 간격을 둔다
  try { java.lang.Thread.sleep(SEND_GAP_MS); } catch (e) {}
}

function safeRunAll(replier, force) {
  var logs = [];
  var r;

  try { r = checkAndSend("공고", NOTICE_URL, DB_NOTICE_SENT, NOTICE_START_H, NOTICE_START_M, replier, force); } catch (e1) { r = "공고 error: " + e1; }
  logs.push(r);
  if (isSentResult(r)) pauseBetweenSends();

  try { r = checkAndSend("픽",   PICK_URL,   DB_PICK_SENT,   PICK_START_H,   PICK_START_M,   replier, force); } catch (e2) { r = "픽 error: " + e2; }
  logs.push(r);
  if (isSentResult(r)) pauseBetweenSends();

  try { r = checkClosedNotice(replier, force); } catch (e3) { r = "마감 error: " + e3; }
  logs.push(r);

  var summary = kstTimeString() + " | " + logs.join(" / ");
  log(summary);
  dbSet(DB_LAST_LOG, summary);
  return summary;
}

// =====================================================================
// 4. 명령어 & @집컷매니저 멘션 응답
// =====================================================================

function isAdmin(sender) {
  if (!ADMIN_NAMES || ADMIN_NAMES.length === 0) return true;
  var s = String(sender === null || sender === undefined ? "" : sender).replace(/^\s+|\s+$/g, "");
  for (var i = 0; i < ADMIN_NAMES.length; i++) {
    if (s === ADMIN_NAMES[i]) return true;
  }
  return false;
}

function statusText() {
  var today = kstDateString();
  var noticeDate = "?", pickDate = "?", closedBatch = "?";
  try { noticeDate = String(fetchJson(NOTICE_URL).date); } catch (e) { noticeDate = "오류"; }
  try { pickDate   = String(fetchJson(PICK_URL).date); }   catch (e) { pickDate = "오류"; }
  try { closedBatch = String(fetchJson(CLOSED_URL).batch_id || "없음"); } catch (e) { closedBatch = "오류"; }
  return "집컷 자동발송 상태 " + BOT_VERSION + " (" + today + " " + kstTimeString() + " KST)\n"
    + "· 방: " + ROOM_NAME + " (세션 " + (canReplyTargetRoom() ? "활성" : "없음") + ")\n"
    + "· 공고(08:35~22:00): 파일 " + noticeDate + " / 발송 " + (dbGet(DB_NOTICE_SENT) || "없음") + "\n"
    + "· 데일리픽(09:05~22:00): 파일 " + pickDate + " / 발송 " + (dbGet(DB_PICK_SENT) || "없음") + "\n"
    + "· 마감알림(08:30~22:00): 배치 " + closedBatch + " / 발송 " + (dbGet(DB_CLOSED_BATCH) || "없음") + "\n"
    + "· 최근 실행: " + (dbGet(DB_LAST_LOG) || "기록 없음");
}

function stripMention(text) {
  var out = text;
  for (var i = 0; i < BOT_MENTIONS.length; i++) {
    out = out.split(BOT_MENTIONS[i]).join("");
  }
  return out.replace(/^\s+|\s+$/g, "");
}

function hasMention(text) {
  for (var i = 0; i < BOT_MENTIONS.length; i++) {
    if (text.indexOf(BOT_MENTIONS[i]) !== -1) return true;
  }
  return false;
}

function response(room, msg, sender, isGroupChat, replier, imageDB, packageName) {
  var text = String(msg === null || msg === undefined ? "" : msg);

  // 방에서 메시지가 오면 세션이 열린 김에 오늘 미발송분이 있을 경우 보충 발송
  if (String(room) === ROOM_NAME) {
    try { safeRunAll(replier, false); } catch (e0) {}
  }

  // 1) @집컷매니저 멘션 → Termux 로컬 에이전트 호출
  if (hasMention(text)) {
    var now = new Date().getTime();
    if (now - lastMentionAt < MENTION_COOLDOWN_MS) return;
    lastMentionAt = now;

    var q = stripMention(text);
    try {
      var reply = askLocalAgent(room, sender, q);
      replier.reply(reply);
    } catch (e) {
      replier.reply("잠시 연결이 원활하지 않아요. 집컷 웹앱에서 바로 확인하실 수 있어요 👉 https://zipcut.kr/");
      log("에이전트 호출 실패: " + e);
    }
    return;
  }

  // 2) 유저 명령어 — 모든 사용자 (에이전트 중계)
  //   쉬운 별칭: !보증보험, !위반, !체크  (docs/BRAND-CONSTITUTION.md §4-12)
  //   구 명령어 하위 호환: !126, !위반건축물, !체크리스트
  var cmdText = text.replace(/^\s+|\s+$/g, "").replace(/^!\s+/, "!");
  var userQuery = null;

  if (cmdText === "!도움말" || cmdText === "!help") {
    replier.reply(
      "집컷 명령어 안내 (" + BOT_VERSION + ")\n\n"
      + "!126 · !보증보험 — 보증금 안전 진단 (126% 기준)\n"
      + "!위반건축물 · !위반 — 위반건축물 여부 조회\n"
      + "!체크리스트 · !체크 — 계약 전 체크리스트\n"
      + "!도움말 — 이 안내\n\n"
      + "@집컷매니저 에게 질문하면 뭐든 답해 드려요"
    );
    return;
  }

  if (cmdText.indexOf("!보증보험") === 0 || cmdText.indexOf("!126") === 0) {
    userQuery = "보증보험 안전 진단 " + cmdText.replace(/^!(보증보험|126)\s*/, "");
  } else if (cmdText.indexOf("!위반건축물") === 0 || cmdText.indexOf("!위반") === 0) {
    userQuery = "위반건축물 확인 " + cmdText.replace(/^!위반(건축물)?\s*/, "");
  } else if (cmdText.indexOf("!체크리스트") === 0 || cmdText.indexOf("!체크") === 0) {
    userQuery = "계약 전 체크리스트 " + cmdText.replace(/^!체크(리스트)?\s*/, "");
  }

  if (userQuery !== null) {
    try {
      var agentReply = askLocalAgent(room, sender, userQuery.replace(/\s+$/g, ""));
      replier.reply(agentReply);
    } catch (e) {
      replier.reply("잠시 연결이 원활하지 않아요. 집컷 웹앱에서 바로 확인하실 수 있어요 👉 https://zipcut.kr/");
      log("유저 명령 에이전트 호출 실패: " + e);
    }
    return;
  }

  // 3) 방장 전용 테스트/수동 명령
  if (
    text.indexOf("!오늘픽") !== 0 &&
    text.indexOf("!오늘픽상태") !== 0 &&
    text.indexOf("!오늘픽테스트") !== 0 &&
    text.indexOf("!공고테스트") !== 0 &&
    text.indexOf("!마감테스트") !== 0 &&
    text.indexOf("!지금발송") !== 0 &&
    text.indexOf("!강제발송") !== 0
  ) return;
  if (!isAdmin(sender)) return;

  if (text.indexOf("!지금발송") === 0) {
    replier.reply("수동 점검 결과:\n" + safeRunAll(replier, false));
    return;
  }

  if (text.indexOf("!강제발송") === 0) {
    replier.reply("강제 발송 결과:\n" + safeRunAll(replier, true));
    return;
  }

  if (text.indexOf("!공고테스트") === 0) {
    try {
      var n = fetchJson(NOTICE_URL);
      replier.reply("[테스트·공고 " + n.date + "]\n" + n.message);
    } catch (e1) {
      replier.reply("공고 불러오기 실패: " + e1);
    }
    return;
  }

  if (text.indexOf("!오늘픽테스트") === 0) {
    try {
      var p = fetchJson(PICK_URL);
      replier.reply("[테스트·픽 " + p.date + "]\n" + p.message);
    } catch (e2) {
      replier.reply("픽 불러오기 실패: " + e2);
    }
    return;
  }

  if (text.indexOf("!마감테스트") === 0) {
    try {
      var c = fetchJson(CLOSED_URL);
      replier.reply("[테스트·마감 " + (c.batch_id || "없음") + "]\n" + (c.message || "(현재 마감 알림 없음)"));
    } catch (e3) {
      replier.reply("마감알림 불러오기 실패: " + e3);
    }
    return;
  }

  if (text.indexOf("!오늘픽상태") === 0) {
    replier.reply(statusText());
    return;
  }
}

// =====================================================================
// 5. 단일 타이머 스케줄러 (중복 실행 방지)
// =====================================================================

function stopScheduler() {
  try {
    if (typeof global !== "undefined" && global.__zipcutTimer) {
      global.__zipcutTimer.cancel();
      global.__zipcutTimer = null;
    }
  } catch (e) {}
}

function startScheduler() {
  stopScheduler();
  var timer = new java.util.Timer(true);
  var task = new java.util.TimerTask({
    run: function () { safeRunAll(null, false); }
  });
  timer.schedule(task, 0, CHECK_INTERVAL_MS);
  try {
    if (typeof global !== "undefined") global.__zipcutTimer = timer;
  } catch (e) {}
}

function onStartCompile() {
  stopScheduler();
}

startScheduler();
