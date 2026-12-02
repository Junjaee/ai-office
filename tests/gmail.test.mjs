import { test } from "node:test";
import assert from "node:assert/strict";
import {
  LEDGER_COOLDOWN_MS, LEDGER_WATCH_QUERY, MAIL_COOLDOWN_MS, MAIL_WATCH_QUERY, OFFICE_COOLDOWN_MS, OFFICE_WATCH_QUERY,
  accessToken, coolEnough,
  countMessages, googleCreds, lastRunMs, newMailCount, resetTokenCache, shouldWake,
} from "../worker/gmail.ts";

const CREDS = { clientId: "id", clientSecret: "secret", refreshToken: "refresh" };

function fakeFetch(steps) {
  const calls = [];
  const impl = async (url, init) => {
    calls.push({ url, init });
    const step = steps.shift();
    if (step instanceof Error) throw step;
    return new Response(JSON.stringify(step.body ?? {}), { status: step.status ?? 200 });
  };
  impl.calls = calls;
  return impl;
}

test("구글 토큰 3개가 다 있어야 확인한다", () => {
  assert.deepEqual(googleCreds({ GOOGLE_CLIENT_ID: "a", GOOGLE_CLIENT_SECRET: "b", GOOGLE_REFRESH_TOKEN: "c" }),
    { clientId: "a", clientSecret: "b", refreshToken: "c" });
  assert.equal(googleCreds({ GOOGLE_CLIENT_ID: "a", GOOGLE_CLIENT_SECRET: "b" }), null);
  assert.equal(googleCreds({}), null);
});

test("검색어는 라벨이 안 붙은 국회 메일만 (파이썬이 붙이면 다음부터 안 잡힌다)", () => {
  assert.match(MAIL_WATCH_QUERY, /from:assembly\.go\.kr/);
  assert.match(MAIL_WATCH_QUERY, /-label:"재경위"/);
  assert.match(MAIL_WATCH_QUERY, /-label:"예결위"/);
  assert.match(MAIL_WATCH_QUERY, /-label:의원실/);   // 공용 메일함 사본은 파이썬도 빼므로 여기서도 빼야 계속 깨우지 않는다
});

test("쉬는 시간: 방금 깨웠으면 또 깨우지 않는다", () => {
  const now = 1_000_000;
  assert.equal(coolEnough(null, now), true);                          // 처음이면 바로
  assert.equal(coolEnough(now - 1000, now), false);                   // 1초 전에 깨움 → 쉰다
  assert.equal(coolEnough(now - MAIL_COOLDOWN_MS, now), true);        // 쉬는 시간이 지나면 다시
});

test("건수 세기: 목록이 있으면 길이, 없으면 추정치", () => {
  assert.equal(countMessages({ messages: [{ id: "a" }, { id: "b" }] }), 2);
  assert.equal(countMessages({ resultSizeEstimate: 7 }), 7);
  assert.equal(countMessages({ resultSizeEstimate: 0 }), 0);
  assert.equal(countMessages({}), 0);
  assert.equal(countMessages(null), 0);
});

test("액세스 토큰은 받아서 캐시한다 (매분 다시 받지 않는다)", async () => {
  resetTokenCache();
  const impl = fakeFetch([{ body: { access_token: "TOK", expires_in: 3600 } }]);
  const now = 1_000_000;

  assert.equal(await accessToken(CREDS, impl, now), "TOK");
  assert.equal(await accessToken(CREDS, impl, now + 60_000), "TOK");   // 캐시 사용 — 호출 1번뿐
  assert.equal(impl.calls.length, 1);
  assert.match(impl.calls[0].init.body, /grant_type=refresh_token/);
});

test("토큰이 만료되면 다시 받는다", async () => {
  resetTokenCache();
  const impl = fakeFetch([
    { body: { access_token: "T1", expires_in: 120 } },
    { body: { access_token: "T2", expires_in: 3600 } },
  ]);
  const now = 1_000_000;
  assert.equal(await accessToken(CREDS, impl, now), "T1");
  assert.equal(await accessToken(CREDS, impl, now + 121_000), "T2");
});

test("토큰 갱신 실패는 예외 (부르는 쪽에서 건너뛴다)", async () => {
  resetTokenCache();
  const impl = fakeFetch([{ status: 400, body: { error: "invalid_grant" } }]);
  await assert.rejects(() => accessToken(CREDS, impl, 1), /구글 토큰 갱신 실패/);
});

test("새 메일 세기: 검색어를 붙이고 토큰을 헤더에 넣는다", async () => {
  const impl = fakeFetch([{ body: { messages: [{ id: "m1" }] } }]);
  assert.equal(await newMailCount("TOK", impl), 1);
  assert.match(impl.calls[0].url, /gmail\.googleapis\.com/);
  assert.match(impl.calls[0].url, /q=from%3Aassembly\.go\.kr/);
  assert.equal(impl.calls[0].init.headers.authorization, "Bearer TOK");
});

test("새 메일이 없으면 0", async () => {
  const impl = fakeFetch([{ body: { resultSizeEstimate: 0 } }]);
  assert.equal(await newMailCount("TOK", impl), 0);
});

test("지메일 오류는 예외", async () => {
  const impl = fakeFetch([{ status: 403, body: {} }]);
  await assert.rejects(() => newMailCount("TOK", impl), /지메일 확인 실패 \(HTTP 403\)/);
});

test("카드 문자 검색어: [카드SMS] 제목이고 가계부가 라벨을 붙인 것은 뺀다", () => {
  assert.match(LEDGER_WATCH_QUERY, /subject:"\[카드SMS\]"/);
  assert.match(LEDGER_WATCH_QUERY, /-label:카드동기화완료/);
  assert.match(LEDGER_WATCH_QUERY, /newer_than:2d/);
  // 월 탭이 없어 보류된 문자(파이썬이 대기 라벨을 붙인다)는 깨우는 사유가 아니다 — 안 빼면 탭이 생길 때까지 계속 깨운다
  assert.match(LEDGER_WATCH_QUERY, /-label:카드동기화대기/);
});

test("의원실 메일 검색어: 정리됨·대기 라벨이 붙은 것은 뺀다 (안 빼면 처리 못 한 메일이 계속 깨운다)", () => {
  assert.match(OFFICE_WATCH_QUERY, /^label:의원실 /);
  assert.match(OFFICE_WATCH_QUERY, /-label:의원실-정리됨/);
  assert.match(OFFICE_WATCH_QUERY, /-label:의원실-대기/);
  assert.match(OFFICE_WATCH_QUERY, /newer_than:2d/);
  assert.equal(OFFICE_COOLDOWN_MS, 5 * 60 * 1000);
});

test("가계부 깨우기: 새 메일이 있고 쉬는 시간이 지났을 때만 (쉬는 시간 10분)", () => {
  assert.equal(LEDGER_COOLDOWN_MS, 10 * 60 * 1000);
  assert.equal(shouldWake(1, null, 1_000, LEDGER_COOLDOWN_MS), true);
  assert.equal(shouldWake(0, null, 1_000, LEDGER_COOLDOWN_MS), false);
  assert.equal(shouldWake(3, 1_000, 1_000 + LEDGER_COOLDOWN_MS - 1, LEDGER_COOLDOWN_MS), false);
  assert.equal(shouldWake(3, 1_000, 1_000 + LEDGER_COOLDOWN_MS, LEDGER_COOLDOWN_MS), true);
});

test("lastRunMs: 그 워크플로의 가장 최근 시작 시각 (메모리가 비워져도 쉬는 시간을 지키려고 실제 실행 기록을 본다)", () => {
  const runs = [
    { path: ".github/workflows/news.yml", run_started_at: "2026-10-02T03:20:00Z" },
    { path: ".github/workflows/ledger.yml", run_started_at: "2026-10-02T03:17:26Z" },
    { path: ".github/workflows/ledger.yml", run_started_at: "2026-10-02T03:18:26Z" },
    { path: ".github/workflows/old-ledger.yml", run_started_at: "2026-10-02T03:19:59Z" },   // 이름 끝이 같아도 다른 파일
    { path: ".github/workflows/ledger.yml", run_started_at: null, updated_at: "bad" },
  ];
  assert.equal(lastRunMs(runs, "ledger.yml"), Date.parse("2026-10-02T03:18:26Z"));
  assert.equal(lastRunMs(runs, "mail.yml"), null);
  assert.equal(lastRunMs([], "ledger.yml"), null);
  // 쉬는 시간 판단: 마지막 실행이 10분 안이면 깨우지 않는다
  const last = lastRunMs(runs, "ledger.yml");
  assert.equal(coolEnough(last, last + LEDGER_COOLDOWN_MS - 1, LEDGER_COOLDOWN_MS), false);
  assert.equal(coolEnough(last, last + LEDGER_COOLDOWN_MS, LEDGER_COOLDOWN_MS), true);
});
