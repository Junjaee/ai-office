// 임시 시험(2026-12-01): 유튜브 자동 자막을 Cloudflare 에서 받을 수 있는지 본다.
// GitHub 서버에서는 "Sign in to confirm you're not a bot" 으로 막혔다(diag.yml 의 youtube).
// 의원 방송·라디오 출연 기록 자동화의 설계를 정하려는 것이고, 결과를 보면 이 파일과 라우트를 지운다.
// 자막 본문은 돌려주지 않는다 — 단계별로 어디까지 됐는지와 글자 수만.

const UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36";

type Track = { baseUrl: string; languageCode: string; kind?: string };
export type ProbeStep = { step: string; ok: boolean; note: string };

function pickKo(tracks: Track[] | undefined): Track | undefined {
  return tracks?.find((t) => t.languageCode === "ko") ?? tracks?.[0];
}

async function captionChars(track: Track): Promise<{ status: number; chars: number }> {
  const url = new URL(track.baseUrl);
  url.searchParams.set("fmt", "json3"); // 주소에 fmt 가 이미 있다 — 덧붙이면 빈 응답이 온다
  const res = await fetch(url, { headers: { "User-Agent": UA, "Accept-Language": "ko" } });
  const text = await res.text();
  let chars = 0;
  try {
    const data = JSON.parse(text) as { events?: { segs?: { utf8?: string }[] }[] };
    for (const e of data.events ?? []) for (const s of e.segs ?? []) chars += (s.utf8 ?? "").trim().length;
  } catch {
    chars = 0; // 빈 응답이거나 JSON 이 아니면 못 받은 것
  }
  return { status: res.status, chars };
}

/** 영상 하나에 대해 두 길(시청 페이지 · 앱용 API)을 차례로 시험한다 */
export async function probeYoutube(videoId: string): Promise<ProbeStep[]> {
  const out: ProbeStep[] = [];
  let apiKey = "";

  // 길 1: 시청 페이지에 박혀 있는 자막 주소
  try {
    const res = await fetch(`https://www.youtube.com/watch?v=${videoId}&hl=ko`, { headers: { "User-Agent": UA, "Accept-Language": "ko" } });
    const html = await res.text();
    apiKey = html.match(/"INNERTUBE_API_KEY":"([^"]+)"/)?.[1] ?? "";
    const blocked = /Sign in to confirm|로봇이 아님|not a bot/i.test(html);
    const m = html.match(/"captionTracks":(\[.*?\])/);
    const tracks = m ? (JSON.parse(m[1]) as Track[]) : undefined;
    out.push({ step: "시청 페이지", ok: res.ok && !!tracks, note: `HTTP ${res.status}, ${html.length}자, 자막 목록 ${tracks?.length ?? 0}개${blocked ? ", 로봇 확인 문구 있음" : ""}` });
    const track = pickKo(tracks);
    if (track) {
      const got = await captionChars(track);
      out.push({ step: "시청 페이지 → 자막", ok: got.chars > 0, note: `HTTP ${got.status}, ${got.chars}자` });
    }
  } catch (e) {
    out.push({ step: "시청 페이지", ok: false, note: `오류 ${(e as Error).message.slice(0, 120)}` });
  }

  // 길 2: 앱(안드로이드)인 척 물어보는 API — 자막 도구들이 요즘 쓰는 길
  try {
    const res = await fetch(`https://www.youtube.com/youtubei/v1/player${apiKey ? `?key=${apiKey}` : ""}`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "User-Agent": "com.google.android.youtube/20.10.38 (Linux; U; Android 14)" },
      body: JSON.stringify({ context: { client: { clientName: "ANDROID", clientVersion: "20.10.38", hl: "ko" } }, videoId }),
    });
    const data = (await res.json()) as {
      playabilityStatus?: { status?: string; reason?: string };
      captions?: { playerCaptionsTracklistRenderer?: { captionTracks?: Track[] } };
    };
    const tracks = data.captions?.playerCaptionsTracklistRenderer?.captionTracks;
    const status = data.playabilityStatus?.status ?? "?";
    out.push({ step: "앱용 API", ok: res.ok && !!tracks, note: `HTTP ${res.status}, 재생 상태 ${status}${data.playabilityStatus?.reason ? ` (${data.playabilityStatus.reason.slice(0, 60)})` : ""}, 자막 목록 ${tracks?.length ?? 0}개` });
    const track = pickKo(tracks);
    if (track) {
      const got = await captionChars(track);
      out.push({ step: "앱용 API → 자막", ok: got.chars > 0, note: `HTTP ${got.status}, ${got.chars}자` });
    }
  } catch (e) {
    out.push({ step: "앱용 API", ok: false, note: `오류 ${(e as Error).message.slice(0, 120)}` });
  }
  return out;
}
