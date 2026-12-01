import { test } from "node:test";
import assert from "node:assert/strict";
import { handleCaption } from "../worker/caption.ts";

const CHANNEL = "UCMLJc_D3jgFcS_48G7i4V0A";
const track = (lang) => ({ baseUrl: `https://www.youtube.com/api/timedtext?v=x&fmt=srv3&lang=${lang}`, languageCode: lang, kind: "asr" });
const player = (lang) => ({
  playabilityStatus: { status: "OK" },
  videoDetails: { videoId: "9-6kcT2y2xs", title: "제목", author: "KBS 1라디오", channelId: CHANNEL, lengthSeconds: "1450", isLiveContent: false },
  captions: { playerCaptionsTracklistRenderer: { captionTracks: [track(lang)] } },
});
const okPlayer = player("ko");
const playerWithOnlyEnglish = player("en");
const blockedPlayer = { playabilityStatus: { status: "LOGIN_REQUIRED", reason: "로그인하여 봇이 아님을 확인하세요." } };
const json3 = {
  events: [
    { tStartMs: 0, segs: [{ utf8: "네. " }, { utf8: "안녕하세요." }] },
    { tStartMs: 1000, segs: [{ utf8: "\n" }] },
    { tStartMs: 1500, segs: [{ utf8: " " }] },
    { tStartMs: 2100, segs: [{ utf8: "오늘은" }] },
    { tStartMs: 3000 },
  ],
};

function req(v, token) {
  return new Request(`https://ai-office.example/api/caption?v=${v}`, { headers: token ? { "X-Caption-Token": token } : {} });
}

/** 가짜 fetch — player 응답(배열이면 부를 때마다 다음 것, 마지막 것은 되풀이)과 자막 응답. 부른 주소를 calls 에 모은다 */
function fake(players, captions) {
  const queue = Array.isArray(players) ? [...players] : [players];
  const f = async (input) => {
    const url = String(input);
    f.calls.push(url);
    if (url.includes("youtubei/v1/player")) {
      const body = queue.length > 1 ? queue.shift() : queue[0];
      return new Response(JSON.stringify(body), { status: 200 });
    }
    return new Response(JSON.stringify(captions ?? {}), { status: 200 });
  };
  f.calls = [];
  return f;
}

test("토큰이 없으면 401 — Worker 에 토큰이 설정돼 있지 않아도", async () => {
  assert.equal((await handleCaption(req("9-6kcT2y2xs"), { CAPTION_TOKEN: "t" }, fake())).status, 401);
  assert.equal((await handleCaption(req("9-6kcT2y2xs", "t"), {}, fake())).status, 401);
  assert.equal((await handleCaption(req("9-6kcT2y2xs", "x"), { CAPTION_TOKEN: "t" }, fake())).status, 401);
});

test("영상 id 가 11자가 아니면 400, 유튜브를 부르지 않는다", async () => {
  const f = fake();
  assert.equal((await handleCaption(req("short", "t"), { CAPTION_TOKEN: "t" }, f)).status, 400);
  assert.equal(f.calls.length, 0);
});

test("자막 조각을 시작 시각과 함께 돌려준다", async () => {
  const body = await (await handleCaption(req("9-6kcT2y2xs", "t"), { CAPTION_TOKEN: "t" }, fake(okPlayer, json3))).json();
  assert.deepEqual(body.segments, [[0, "네. 안녕하세요."], [2100, "오늘은"]]); // 빈 조각(" ", "\n", segs 없음)은 빠진다
  assert.equal(body.channelId, CHANNEL);
  assert.equal(body.lengthSeconds, 1450);
  assert.equal(body.language, "ko");
  assert.equal(body.isLive, false);
});

test("자막 주소의 fmt 를 json3 로 바꿔 부른다(덧붙이지 않는다)", async () => {
  const f = fake(okPlayer, json3);
  await handleCaption(req("9-6kcT2y2xs", "t"), { CAPTION_TOKEN: "t" }, f);
  const u = new URL(f.calls.find((c) => c.includes("timedtext")));
  assert.deepEqual(u.searchParams.getAll("fmt"), ["json3"]);
});

test("LOGIN_REQUIRED 면 세 번까지 다시 부르고, 그래도 안 되면 503 blocked", async () => {
  const f = fake(blockedPlayer);
  const res = await handleCaption(req("9-6kcT2y2xs", "t"), { CAPTION_TOKEN: "t" }, f);
  assert.equal(res.status, 503);
  assert.deepEqual(await res.json(), { error: "blocked", colo: "" });
  assert.equal(f.calls.filter((c) => c.includes("youtubei/v1/player")).length, 3);
});

test("두 번째에 풀리면 200", async () => {
  const res = await handleCaption(req("9-6kcT2y2xs", "t"), { CAPTION_TOKEN: "t" }, fake([blockedPlayer, okPlayer], json3));
  assert.equal(res.status, 200);
});

test("ko 자막이 없으면 404 no_captions", async () => {
  const res = await handleCaption(req("9-6kcT2y2xs", "t"), { CAPTION_TOKEN: "t" }, fake(playerWithOnlyEnglish));
  assert.equal(res.status, 404);
  assert.deepEqual(await res.json(), { error: "no_captions" });
});

test("유튜브 응답을 못 읽으면 502 upstream", async () => {
  const broken = async () => new Response("<html>", { status: 200 });
  const res = await handleCaption(req("9-6kcT2y2xs", "t"), { CAPTION_TOKEN: "t" }, broken);
  assert.equal(res.status, 502);
});

test("모든 응답에 Cache-Control: no-store", async () => {
  for (const res of [
    await handleCaption(req("short", "t"), { CAPTION_TOKEN: "t" }, fake()),
    await handleCaption(req("9-6kcT2y2xs"), { CAPTION_TOKEN: "t" }, fake()),
    await handleCaption(req("9-6kcT2y2xs", "t"), { CAPTION_TOKEN: "t" }, fake(okPlayer, json3)),
  ])
    assert.equal(res.headers.get("Cache-Control"), "no-store");
});

test("어느 Cloudflare 위치에서 불렀는지(colo)를 응답에 싣는다 — 위치에 따라 유튜브가 막는 비율이 다르다", async () => {
  const at = (r) => Object.assign(r, { cf: { colo: "ICN" } });
  const ok = await (await handleCaption(at(req("9-6kcT2y2xs", "t")), { CAPTION_TOKEN: "t" }, fake(okPlayer, json3))).json();
  assert.equal(ok.colo, "ICN");
  const blocked = await (await handleCaption(at(req("9-6kcT2y2xs", "t")), { CAPTION_TOKEN: "t" }, fake(blockedPlayer))).json();
  assert.deepEqual(blocked, { error: "blocked", colo: "ICN" });
});
