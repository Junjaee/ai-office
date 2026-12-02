/** Cloudflare Worker 진입점 — /api/run · /api/status · /api/history · /api/review · /api/live · /api/stock · /api/speech · /api/caption 만 직접 처리하고 나머지는 vinext 에 넘긴다. */
import { handleImageOptimization, DEFAULT_DEVICE_SIZES, DEFAULT_IMAGE_SIZES } from "vinext/server/image-optimization";
import handler from "vinext/server/app-router-entry";
import { WORKSPACES } from "../app/workspaces/index";
import { GitHubClient } from "./github.ts";
import { createRunApiStores, handleHistory, handleReview, handleRun, handleStatus, type RunApiDeps } from "./run-api.ts";
import { handleLive, type R2Like } from "./live.ts";
import { handleStock } from "./stock.ts";
import { handleSpeechState, hasMarker, speechNext } from "./speech-state.ts";
import { handleCaption } from "./caption.ts";
import { SPEECH_WORKFLOW, activeChannels, fetchMeetings, isRunning, shouldWakeSpeech } from "./webcast.ts";
import { kstDateKey } from "./run-api.ts";
import { LEDGER_WATCH_JOB, MAIL_JOB, OFFICE_JOB, SCHEDULES, cronRequestId, dueJobs } from "./schedule.ts";
import {
  LEDGER_COOLDOWN_MS, LEDGER_WATCH_QUERY, MAIL_COOLDOWN_MS, MAIL_WATCH_QUERY, OFFICE_COOLDOWN_MS, OFFICE_WATCH_QUERY, lastRunMs,
  accessToken, coolEnough, googleCreds, newMailCount, shouldWake,
} from "./gmail.ts";

interface Env {
  ASSETS: Fetcher;
  /** fine-grained PAT (Cloudflare Secret / .dev.vars). 값은 절대 응답·로그에 내보내지 않는다 */
  GITHUB_TOKEN?: string;
  /** 공용 구글 토큰 — 1분마다 지메일에 새 상임위 메일이 있는지만 확인한다 (worker/gmail.ts) */
  GOOGLE_CLIENT_ID?: string;
  GOOGLE_CLIENT_SECRET?: string;
  GOOGLE_REFRESH_TOKEN?: string;
  /** R2 버킷 ai-office-live — 이 PC 자동화(호가 녹음 등)의 살아있음 신호·실시간 자료 (worker/live.ts) */
  LIVE?: R2Like;
  /** 그 자동화가 /api/live 에 보낼 때 쓰는 비밀 토큰(Cloudflare Secret / .dev.vars). 값은 응답·로그에 내보내지 않는다 */
  LIVE_TOKEN?: string;
  /** 자막 경로(/api/caption) 열쇠 — 없으면 그 경로는 항상 401 (worker/caption.ts) */
  CAPTION_TOKEN?: string;
  IMAGES?: {
    input(stream: ReadableStream): {
      transform(options: Record<string, unknown>): {
        output(options: { format: string; quality: number }): Promise<{ response(): Response }>;
      };
    };
  };
}

// 인스턴스(isolate) 메모리 — 하루 상한 카운터 · 최근 dispatch 시각 · /api/status 15초 캐시
const stores = createRunApiStores();

function depsFor(env: Env): RunApiDeps {
  return {
    ...stores,
    now: () => Date.now(),
    workspaces: WORKSPACES,
    github: env.GITHUB_TOKEN ? new GitHubClient(env.GITHUB_TOKEN) : null,
  };
}

/** 마지막으로 깨운 시각 — 실행이 도는 동안 또 깨우지 않는다(같은 isolate 안에서만 기억) */
let lastMailDispatchMs: number | null = null;
let lastLedgerDispatchMs: number | null = null;
let lastOfficeDispatchMs: number | null = null;

/** 검색어에 맞는 미처리 메일 수. 토큰이 없거나 실패하면 0(예약 처리는 그대로 진행한다). */
async function unreadCount(env: Env, query: string, nowMs: number): Promise<number> {
  const creds = googleCreds(env as unknown as Record<string, unknown>);
  if (!creds) return 0;
  try {
    const token = await accessToken(creds, fetch, nowMs);
    return await newMailCount(token, fetch, query);
  } catch (err) {
    console.error(`메일 확인 실패 — ${err instanceof Error ? err.message : String(err)}`);
    return 0;
  }
}

const worker = {
  async fetch(request: Request, env: Env, ctx: ExecutionContext): Promise<Response> {
    const url = new URL(request.url);

    if (url.pathname === "/api/run") {
      return handleRun(request, env, depsFor(env));
    }

    if (url.pathname === "/api/status") {
      return handleStatus(request, env, depsFor(env));
    }

    if (url.pathname === "/api/history") {
      return handleHistory(request, depsFor(env));
    }

    if (url.pathname === "/api/review") {
      return handleReview(request, env, depsFor(env));
    }

    if (url.pathname === "/api/live") {
      return handleLive(request, env, { workspaces: WORKSPACES, now: () => Date.now() });
    }

    if (url.pathname === "/api/stock" || url.pathname.startsWith("/api/stock/")) {
      return handleStock(request, env, { now: () => Date.now() });
    }

    // 회의 발언 요약: 실행 중 상태·오늘 표시(R2), 다음 회의(캘린더)
    if (url.pathname === "/api/speech/state" || url.pathname === "/api/speech/mark") {
      return handleSpeechState(request, env);
    }
    if (url.pathname === "/api/speech/next") {
      const body = await speechNext(env as unknown as Record<string, unknown>, fetch, Date.now());
      return new Response(JSON.stringify(body), { headers: { "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store" } });
    }

    // 방송 출연 기록: 유튜브 자동 자막(토큰 필수)
    if (url.pathname === "/api/caption") return handleCaption(request, env);

    if (url.pathname === "/_vinext/image") {
      const allowedWidths = [...DEFAULT_DEVICE_SIZES, ...DEFAULT_IMAGE_SIZES];
      return handleImageOptimization(request, {
        fetchAsset: (path) => env.ASSETS.fetch(new Request(new URL(path, request.url))),
        transformImage: async (body, { width, format, quality }) => {
          if (!env.IMAGES) throw new Error("IMAGES binding is not configured");
          const result = await env.IMAGES.input(body).transform(width > 0 ? { width } : {}).output({ format, quality });
          return result.response();
        },
      }, allowedWidths);
    }

    return handler.fetch(request, env, ctx);
  },

  /** 1분마다 깨어나 "지금 돌 차례"인 자동화를 GitHub 에 요청한다.
   *
   * GitHub 의 예약(cron)은 부하가 높으면 지연되거나 버려져서(공식 문서, 실측 5분 예약이 4시간에 1번)
   * 시계를 이쪽으로 옮겼다 — 예약표는 worker/schedule.ts (사용자 결정 2026-09-17).
   * 하루 실행 상한(/api/run)은 사람이 누르는 버튼용이라 여기서는 적용하지 않는다.
   */
  async scheduled(controller: ScheduledController, env: Env, _ctx: ExecutionContext): Promise<void> {
    if (!env.GITHUB_TOKEN) {
      console.error("예약: GITHUB_TOKEN 이 없어 건너뜀");
      return;
    }
    const now = new Date(controller.scheduledTime);
    const jobs = dueJobs(SCHEDULES, now);

    const nowMs = now.getTime();
    const github = new GitHubClient(env.GITHUB_TOKEN);
    // 메모리의 "마지막으로 깨운 시각"은 Worker 가 새로 뜨면 사라진다 → 깨우기 직전에 GitHub 의 실제 실행 기록으로 한 번 더 확인한다.
    // (새 메일이 있을 때만 부르므로 평소에는 호출이 없다. 확인에 실패하면 깨우지 않는다 — 6시간 예약이 뒤를 받친다)
    const ranRecently = async (workflow: string, cooldownMs: number): Promise<number | null> => {
      const last = lastRunMs(await github.listRuns(30), workflow);
      return last !== null && nowMs - last < cooldownMs ? last : null;
    };
    // 상임위 메일·카드 문자는 시각이 아니라 "새 메일이 왔을 때" 돈다 — 매분 지메일만 가볍게 확인한다
    // (쉬는 시간 안이면 지메일을 아예 부르지 않는다)
    try {
      if (coolEnough(lastMailDispatchMs, nowMs, MAIL_COOLDOWN_MS)
          && shouldWake(await unreadCount(env, MAIL_WATCH_QUERY, nowMs), lastMailDispatchMs, nowMs, MAIL_COOLDOWN_MS)) {
        const recent = await ranRecently(MAIL_JOB.workflow, MAIL_COOLDOWN_MS);
        if (recent === null) jobs.push(MAIL_JOB);
        else lastMailDispatchMs = recent;
      }
    } catch (err) {
      console.error(`메일 깨우기 확인 실패 — ${err instanceof Error ? err.message : String(err)}`);
    }
    // 의원실 메일: 아직 손대지 않은(정리됨·대기 라벨이 없는) 메일이 있을 때만 깨운다
    try {
      if (coolEnough(lastOfficeDispatchMs, nowMs, OFFICE_COOLDOWN_MS)
          && shouldWake(await unreadCount(env, OFFICE_WATCH_QUERY, nowMs), lastOfficeDispatchMs, nowMs, OFFICE_COOLDOWN_MS)) {
        const recent = await ranRecently(OFFICE_JOB.workflow, OFFICE_COOLDOWN_MS);
        if (recent === null) jobs.push(OFFICE_JOB);
        else lastOfficeDispatchMs = recent;
      }
    } catch (err) {
      console.error(`의원실 메일 깨우기 확인 실패 — ${err instanceof Error ? err.message : String(err)}`);
    }
    // 6시간 예약과 같은 분이면 예약 쪽 하나만 깨운다
    try {
      if (!jobs.some((j) => j.workflow === LEDGER_WATCH_JOB.workflow)
          && coolEnough(lastLedgerDispatchMs, nowMs, LEDGER_COOLDOWN_MS)
          && shouldWake(await unreadCount(env, LEDGER_WATCH_QUERY, nowMs), lastLedgerDispatchMs, nowMs, LEDGER_COOLDOWN_MS)) {
        const recent = await ranRecently(LEDGER_WATCH_JOB.workflow, LEDGER_COOLDOWN_MS);
        if (recent === null) jobs.push(LEDGER_WATCH_JOB);
        else lastLedgerDispatchMs = recent;
      }
    } catch (err) {
      console.error(`가계부 깨우기 확인 실패 — ${err instanceof Error ? err.message : String(err)}`);
    }

    // 회의 발언 요약: 캘린더의 재경위·예결위 일정 시간대에만, 그 채널 실행이 없고 오늘 표시(건너뜀/끝남)가 없을 때 깨운다.
    // 국회 사이트는 부르지 않는다 — 방송 중인지는 워크플로가 본다 (worker/webcast.ts).
    const speechJobs: { xcode: string; windowEndMs: number }[] = [];
    try {
      const creds = googleCreds(env as unknown as Record<string, unknown>);
      if (creds) {
        const token = await accessToken(creds, fetch, nowMs);
        const active = activeChannels(await fetchMeetings(token, fetch, nowMs), nowMs);
        if (active.length > 0) {
          const runs = await github.listWorkflowRuns(SPEECH_WORKFLOW, 20);
          const today = kstDateKey(nowMs);
          for (const a of active) {
            const marked = env.LIVE
              ? (await hasMarker(env.LIVE, "skip", today, a.xcode)) || (await hasMarker(env.LIVE, "done", today, a.xcode))
              : false;
            if (shouldWakeSpeech({ active: true, running: isRunning(runs, a.xcode), marked, lastRunMs: lastRunMs(runs, SPEECH_WORKFLOW), nowMs })) {
              speechJobs.push(a);
            }
          }
        }
      }
    } catch (err) {
      console.error(`발언 요약 깨우기 확인 실패 — ${err instanceof Error ? err.message : String(err)}`);
    }

    if (jobs.length === 0 && speechJobs.length === 0) return;

    const requestId = cronRequestId(now);
    for (const a of speechJobs) {
      try {
        await github.dispatch(SPEECH_WORKFLOW, { request_id: requestId, xcode: a.xcode, window_end: new Date(a.windowEndMs).toISOString() });
        console.log(`발언 요약 실행 요청: 채널 ${a.xcode} ${requestId}`);
      } catch (err) {
        console.error(`발언 요약 실행 실패: 채널 ${a.xcode} — ${err instanceof Error ? err.message : String(err)}`);
      }
    }
    for (const job of jobs) {
      try {
        await github.dispatch(job.workflow, { request_id: requestId, ...(job.inputs ?? {}) });
        if (job.workflow === MAIL_JOB.workflow) lastMailDispatchMs = now.getTime();
        if (job.workflow === OFFICE_JOB.workflow) lastOfficeDispatchMs = now.getTime();
        // 6시간 예약으로 깨웠을 때도 기록 — 그 뒤 10분은 감시가 쉰다
        if (job.workflow === LEDGER_WATCH_JOB.workflow) lastLedgerDispatchMs = now.getTime();
        console.log(`예약 실행 요청: ${job.workflow} (${job.note}) ${requestId}`);
      } catch (err) {
        // 하나가 실패해도 나머지는 계속한다. 다음 분에 다시 기회가 온다
        console.error(`예약 실행 실패: ${job.workflow} — ${err instanceof Error ? err.message : String(err)}`);
      }
    }
  },
};

export default worker;
