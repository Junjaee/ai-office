// 자막 경로 — GET /api/caption?v=<영상 id>  헤더 X-Caption-Token: <CAPTION_TOKEN>
// 방송 출연 기록 자동화(automations/broadcast)가 유튜브 자동 자막을 받는 길이다.
// GitHub 서버에서는 유튜브가 자막 요청을 막아("Sign in to confirm you're not a bot") Worker 를 거친다.
// 설계: docs/superpowers/specs/2026-12-01-방송-출연-기록-design.md (3.1절 · 5.3절)
//
// 다른 /api/* 는 "나만 보는 사이트"라 토큰 없이도 받지만(사용자 결정 2026-09-29) 이 경로는 다르다.
// 유튜브로 요청을 대신 보내고 본문을 돌려주므로, 열어 두면 주소를 아는 누구나 우리 사이트를 유튜브 통로로 쓴다.
// 그래서 CAPTION_TOKEN 이 설정돼 있지 않아도 401 이다. 응답은 캐시하지 않고 어디에도 저장하지 않는다.
import { tokenEquals } from "./live.ts";

export type CaptionEnv = { CAPTION_TOKEN?: string };

const PLAYER_URL = "https://www.youtube.com/youtubei/v1/player";
// 안드로이드 앱인 척 묻는다 — 시청 페이지(/watch)에서 뽑는 길은 Worker 에서 429 로 막힌다(2026-12-01 시험)
const APP_VERSION = "20.10.38";
const APP_UA = `com.google.android.youtube/${APP_VERSION} (Linux; U; Android 14)`;
/** 한 요청 안에서 다시 묻는 횟수. 요청이 나가는 서버에 따라 절반쯤 LOGIN_REQUIRED 가 온다 */
const PLAYER_TRIES = 3;

type Track = { baseUrl?: string; languageCode?: string };
type Player = {
  playabilityStatus?: { status?: string };
  videoDetails?: { videoId?: string; title?: string; author?: string; channelId?: string; lengthSeconds?: string; isLiveContent?: boolean };
  captions?: { playerCaptionsTracklistRenderer?: { captionTracks?: Track[] } };
};
type Json3 = { events?: { tStartMs?: number; segs?: { utf8?: string }[] }[] };

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store" },
  });
}

async function askPlayer(videoId: string, fetchImpl: typeof fetch): Promise<Player> {
  const res = await fetchImpl(PLAYER_URL, {
    method: "POST",
    headers: { "Content-Type": "application/json", "User-Agent": APP_UA },
    body: JSON.stringify({ context: { client: { clientName: "ANDROID", clientVersion: APP_VERSION, hl: "ko" } }, videoId }),
  });
  return (await res.json()) as Player;
}

/** json3 자막 → [시작 ms, 글] 조각들. 글이 빈 조각은 뺀다 */
export function toSegments(data: Json3): [number, string][] {
  const out: [number, string][] = [];
  for (const e of data.events ?? []) {
    const text = (e.segs ?? []).map((s) => s.utf8 ?? "").join("").trim();
    if (text) out.push([e.tStartMs ?? 0, text]);
  }
  return out;
}

export async function handleCaption(request: Request, env: CaptionEnv, fetchImpl: typeof fetch = fetch): Promise<Response> {
  const token = request.headers.get("X-Caption-Token") ?? "";
  if (!env.CAPTION_TOKEN || !token || !tokenEquals(token, env.CAPTION_TOKEN)) return json({ error: "unauthorized" }, 401);

  const videoId = new URL(request.url).searchParams.get("v") ?? "";
  if (!/^[A-Za-z0-9_-]{11}$/.test(videoId)) return json({ error: "bad_request" }, 400);
  // 이 요청을 처리한 Cloudflare 위치. 유튜브로 나가는 주소가 위치마다 달라 막히는 비율도 다르다(진단용)
  const colo = String((request as { cf?: { colo?: unknown } }).cf?.colo ?? "");

  try {
    let player: Player = {};
    for (let i = 0; i < PLAYER_TRIES; i++) {
      player = await askPlayer(videoId, fetchImpl);
      if (player.playabilityStatus?.status === "OK") break;
    }
    if (player.playabilityStatus?.status !== "OK") return json({ error: "blocked", colo }, 503);

    const track = (player.captions?.playerCaptionsTracklistRenderer?.captionTracks ?? []).find((t) => t.languageCode === "ko");
    if (!track?.baseUrl) return json({ error: "no_captions" }, 404);

    const url = new URL(track.baseUrl);
    url.searchParams.set("fmt", "json3"); // 주소에 fmt 가 이미 있다 — 덧붙이면 빈 응답이 온다
    const res = await fetchImpl(url.toString(), { headers: { "User-Agent": APP_UA, "Accept-Language": "ko" } });
    const segments = toSegments((await res.json()) as Json3);

    const d = player.videoDetails ?? {};
    return json({
      videoId,
      title: d.title ?? "",
      author: d.author ?? "",
      channelId: d.channelId ?? "",
      lengthSeconds: Number(d.lengthSeconds ?? 0) || 0,
      isLive: Boolean(d.isLiveContent),
      language: "ko",
      colo,
      segments,
    });
  } catch {
    return json({ error: "upstream" }, 502); // 유튜브 응답을 못 읽었다. 원인을 응답에 싣지 않는다
  }
}
