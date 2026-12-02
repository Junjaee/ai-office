"""방송 출연 기록 자동화.

530호 캘린더의 방송·라디오·유튜브 출연이 끝나면 그 영상의 자막을 받아 말한 사람을 나누고,
드라이브 `01. 의정활동/13. 방송_인터뷰` 에 방송마다 한 폴더씩 저장한 뒤 텔레그램으로 알린다.

사용:
  python run_broadcast.py                       # 실제 실행 (끝나면 상태 파일 커밋·push)
  python run_broadcast.py --dry-run             # 받지 않고 판별만(저장·알림·상태 파일 없음)
  옵션: --config 경로, --since YYYY-MM-DD --until YYYY-MM-DD (기본: 지난 14일), --max-minutes N

날짜를 손으로 주면 **지난 방송 소급**이다: 알림을 보내지 않고, 포기하지 않고, 한 달 넘은 방송은 채널 안 검색으로
영상을 찾고, 자막은 받았는데 화자를 못 나눈 방송은 다시 다듬는다. 같은 범위를 몇 번 돌려도 남은 것만 한다.

**공개 저장소라 출력·상태 파일·예외 문구에는 건수만 남긴다.** 일정 제목, 프로그램 이름, 영상 제목·주소,
자막은 드라이브와 텔레그램에만 간다. 방송 하나를 다루다 난 예외는 종류만 세고 넘어간다.
설계: docs/superpowers/specs/2026-12-01-방송-출연-기록-design.md
"""
from __future__ import annotations

import argparse
import os
import sys
import time
import traceback
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

import yaml

# AI 오피스 공통 모듈 (automations/common): 오류 문구, 상태 보고, 글 생성기
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "common"))
from errors import to_korean  # noqa: E402
from llm import LLMError  # noqa: E402
try:
    from report_status import report as report_status  # noqa: E402
except ImportError:  # 보고 모듈이 없으면 보고 없이 동작
    report_status = None

sys.path.insert(0, str(Path(__file__).resolve().parent))
from broadcast_calendar import Airing, airings, fetch_events  # noqa: E402
from broadcast_caption import Caption, CaptionBlocked, CaptionError, NoCaptions, fetch_caption  # noqa: E402
from broadcast_polish import PolishFailed, find_interview, raw_text, split_speakers  # noqa: E402
from broadcast_press import ARTICLE, WORD, PressError, article_md, pick  # noqa: E402
from broadcast_programs import load_rules  # noqa: E402
from broadcast_store import (  # noqa: E402
    INFO, POLISHED, RAW, ROOT_NAME, airing_folder, ensure_folder, entry, folder_name, info_md, load_ledger, put,
    save_ledger, used_videos,
)
from broadcast_youtube import (  # noqa: E402
    FULL_SEC, RECORDED_DAYS, Video, candidates, channel_search, details, durations, rank, search_window, uploads, window,
)

KST = timezone(timedelta(hours=9))
AUTOMATION_ID = "broadcast"
AUTOMATION_NAME = "방송 출연 기록"
DEPT = "brand"
HERE = Path(__file__).resolve().parent
RECORDED_NOTE = "녹화 방송 — 영상이 맞는지 확인해 주세요"
NO_CAPTION_NOTE = "자막을 받지 못했습니다"
TELEGRAM_FAIL = "텔레그램 전송 실패: "     # automations/common/telegram_bot.py 의 send_message 가 던지는 문구의 머리
SEARCH_AFTER_DAYS = 30                     # 이보다 오래된 방송은 올린 영상 목록(최신순)으로 닿기 어렵다 → 채널 안 검색
SETTLED_DAYS = 2                           # 올라온 지 이만큼 지났는데 자막이 없으면 앞으로도 없다


@dataclass
class Deps:
    """바깥 세계. 테스트는 가짜를 넣는다."""
    events: Callable[[datetime, datetime], list[dict]]
    uploads: Callable[[str, datetime], list[Video]]
    search: Callable[..., list[Video]]                 # (채널, 검색어[, 부터, 까지]) → 영상들. 지난 방송 소급 때만
    durations: Callable[[list[Video]], list[Video]]
    caption: Callable[[str], Caption]
    llm: Any
    drive: Any
    notify: Callable[[str], Any]
    now: datetime
    press_search: Callable[[str], list] | None = None          # 구글 뉴스 검색어 → 기사들(지면 인터뷰)
    press_fetch: Callable[[str], tuple[str, str]] | None = None  # 구글 뉴스 주소 → (원문 주소, 본문)
    sleep: Callable[[float], Any] = time.sleep


class MissingEnv(RuntimeError):
    """필요한 환경변수가 없다. 메시지에는 이름만 담는다."""


def _env(*names: str) -> list[str]:
    values = [(os.environ.get(n) or "").strip() for n in names]
    missing = [n for n, v in zip(names, values) if not v]
    if missing:
        raise MissingEnv(f"환경변수 없음: {', '.join(missing)}")
    return values


def chat_env_key(cfg: dict) -> str:
    """알림 받는 대화방의 환경변수 이름. preview = 나만 받는 대화방, group = 530 알림방.

    TELEGRAM_MY_CHAT_ID 는 사용자 본인의 텔레그램 번호다 — 여러 자동화가 함께 쓴다(사용자 결정 2026-12-01).
    봇은 먼저 말을 건 사람에게만 보낼 수 있다: 530 알림 봇에서 '시작'을 누르지 않았으면 "chat not found" 로 거절된다.
    TELEGRAM_CHAT_ID 는 주말 일정 알림이 쓰는 이름이다. 지금은 같은 번호지만 그쪽 받는 사람이 바뀔 수 있어 섞어 쓰지 않는다.
    """
    return "NOTICE_530_CHAT_ID" if (cfg.get("notify_target") or "preview") == "group" else "TELEGRAM_MY_CHAT_ID"


def build_deps(cfg: dict, dry_run: bool) -> Deps:
    """환경변수로 실제 바깥 세계를 만든다. 시험 실행은 텔레그램·클로드 없이도 돈다."""
    import requests

    from google_drive import DriveClient
    from llm import LLM
    from telegram_bot import send_message, telegram_env

    sys.path.insert(0, str(HERE.parent / "weekend"))
    from weekend_calendar import calendar_service

    import broadcast_press

    api_key, caption_token = _env("YOUTUBE_API_KEY", "CAPTION_TOKEN")
    session = requests.Session()
    news = requests.Session()                                   # 구글 뉴스·기사 누리집은 브라우저처럼 부른다
    news.headers["User-Agent"] = broadcast_press.USER_AGENT
    calendar = calendar_service()

    def search(channel: str, query: str, after: datetime | None = None, before: datetime | None = None) -> list[Video]:
        """날짜를 안 주면 채널 안 검색(한도 없음, 관련도순 500개), 주면 공식 창구의 검색(100단위, 그 기간 전부)."""
        ids = (channel_search(channel, query) if after is None
               else search_window(channel, query, after, before, api_key, session))
        return details(ids, api_key, session)

    notify: Callable[[str], Any] = lambda text: None  # noqa: E731
    if not dry_run:
        token, chat = telegram_env(chat_env_key(cfg), "NOTICE_530_BOT_TOKEN")
        notify = lambda text: send_message(token, chat, text)  # noqa: E731

    return Deps(
        events=lambda since, until: fetch_events(calendar, cfg["calendar_id"], since, until),
        uploads=lambda channel, since: uploads(channel, since, api_key, session),
        search=search,
        durations=lambda videos: durations(videos, api_key, session),
        caption=lambda video_id: fetch_caption(cfg["caption_base"], caption_token, video_id, session),
        llm=LLM(["claude_cli", "gemini"]),
        drive=DriveClient(),
        notify=notify,
        now=datetime.now(KST),
        press_search=lambda query: broadcast_press.search(query, news),
        press_fetch=lambda link: broadcast_press.fetch(link, news),
    )


def safe_lines(stats: dict) -> list[str]:
    """공개되는 요약 — 건수만. 일정 제목·프로그램 이름·영상 제목을 넣지 않는다."""
    press = stats.get("press", 0)
    if not stats["airings"] and not stats["unknown"] and not press:
        return ["방송 일정 없음"]
    lines: list[str] = []
    if stats["airings"]:
        line = f"방송 {stats['airings']}건 중 저장 {stats['saved']}건, 대기 {stats['waiting']}건"
        already = stats["airings"] - stats["saved"] - stats["waiting"] - stats["failed"]
        if already > 0:
            line += f", 이미 저장 {already}건"
        if stats["failed"]:
            line += f", 실패 {stats['failed']}건"
        lines.append(line)
    if stats["unknown"]:
        lines.append(f"목록에 없는 방송 일정 {stats['unknown']}건")
    if press:
        lines.append(f"지면 인터뷰 {press}건 중 저장 {stats.get('press_saved', 0)}건, 대기 {stats.get('press_waiting', 0)}건")
    return lines


def press_text(kind: str, airing: Airing, url: str = "", folder_id: str = "") -> str:
    """지면 인터뷰의 텔레그램 알림 글."""
    head = f"📰 {airing.program.name} ({airing.start.month}/{airing.start.day})"
    if kind == "missing":
        return f"{head} 기사를 찾지 못했습니다. {airing.program.days}일 동안 찾아봤습니다."
    return "\n".join([f"{head} 기사를 저장했습니다", f"https://drive.google.com/drive/folders/{folder_id}", url])


def notify_text(kind: str, airing: Airing, video: Video | None = None, folder_id: str = "", polished: bool = False,
                captioned: bool = True) -> str:
    """텔레그램 알림 글. 받는 사람에게만 가므로 프로그램 이름과 주소를 적는다."""
    name = airing.program.name if airing.program else ""
    day = f"{airing.start.month}/{airing.start.day}"
    if kind == "unknown":
        return f"📻 목록에 없는 방송 일정이 있습니다: {airing.title} ({day}). 프로그램 목록에 더할까요?"
    if kind == "missing":
        weeks = "3주" if airing.program is not None and airing.program.recorded else "2주"
        return f"📻 {name} ({day}) 영상을 찾지 못했습니다. {weeks} 동안 찾아봤습니다."
    lines = [f"📻 {name} ({day}) 저장했습니다", f"https://drive.google.com/drive/folders/{folder_id}"]
    if video is not None:
        lines.append(f"https://www.youtube.com/watch?v={video.video_id}")
    if not captioned:
        lines.append("자막을 받지 못해 영상 주소만 남겼습니다")
    elif polished:
        lines.append("화자를 나눈 글이 있습니다")
    else:
        lines.append("자막 원본만 저장했습니다")
    if airing.program is not None and airing.program.recorded:
        lines.append(RECORDED_NOTE)
    return "\n".join(lines)


def _day(text: str | None) -> datetime | None:
    text = (text or "").strip()
    return datetime.strptime(text, "%Y-%m-%d").replace(tzinfo=KST) if text else None


class _Run:
    """한 번의 실행. 기록(ledger)과 건수를 들고 방송을 하나씩 다룬다."""

    def __init__(self, cfg: dict, deps: Deps, progress, dry_run: bool, manual_range: bool = False):
        self.cfg, self.deps, self.progress, self.dry = cfg, deps, progress, dry_run
        self.manual = manual_range
        self.member = cfg["member"]
        self.parent = cfg["drive_parent_id"]
        self.stats = {"airings": 0, "saved": 0, "waiting": 0, "failed": 0, "unknown": 0}
        self.captioned = self.polished = self.caption_errors = self.no_video = 0
        self.press_n = {"total": 0, "saved": 0, "waiting": 0, "blocked": 0}
        self.blocked_streak = 0                                  # 자막이 연달아 막힌 방송 수
        self.days: dict[str, set[datetime]] = {}                 # 프로그램 → 이번 범위에서 방송한 날들(0시)
        self.pools: dict[tuple[str, str], list[Video]] = {}      # (채널, 프로그램) → 채널 안 검색 결과
        found = deps.drive.find(self.parent, ROOT_NAME)
        # 시험 실행은 폴더도 만들지 않는다
        self.root_id = found["id"] if found else (None if dry_run else ensure_folder(deps.drive, self.parent, ROOT_NAME))
        self.ledger = load_ledger(deps.drive, self.root_id) if self.root_id else {"version": 1, "events": {}}
        # 방송 폴더 이름(날짜_프로그램) → 그 방송을 맡은 일정. 도착 시각을 따로 적은 일정이 같은 방송을 또 집지 않게 한다
        self.keys = {e["key"]: eid for eid, e in self.ledger["events"].items() if e.get("key")}

    # ── 기록·알림 ──
    def _save_ledger(self) -> None:
        if not self.dry:
            save_ledger(self.deps.drive, self.root_id, self.ledger)

    def _notify_once(self, airing: Airing, kind: str, text: str) -> None:
        """그 일정에 그 종류의 알림을 한 번만. 보내기에 실패하면 기록하지 않아 다음 실행에서 다시 보낸다."""
        if self.dry:
            return
        e = entry(self.ledger, airing.event_id)
        if kind in e["notified"]:
            return
        if self.manual:                     # 소급 — 수백 통을 보내지 않는다. 보낸 것으로 적어 나중에도 가지 않게 한다
            e["notified"].append(kind)      # 기록 파일은 do_work 가 끝에 한 번 쓴다
            return
        try:
            self.deps.notify(text)
        except Exception as exc:  # noqa: BLE001 - 알림이 안 가도 저장은 끝난 것이다
            # 텔레그램의 거절 설명("Forbidden: bot was blocked by the user")은 찍는다 — 봇 토큰은 가려져 있고
            # 우리가 보낸 글은 들어 있지 않다. 그 밖의 예외는 문구에 무엇이 섞였을지 몰라 종류만 찍는다.
            text_ = str(exc)
            why = text_[len(TELEGRAM_FAIL):] if text_.startswith(TELEGRAM_FAIL) else type(exc).__name__
            self.progress(f"알림 1건 실패 — {why} (다음 실행에서 다시 보냄)")
            return
        e["notified"].append(kind)
        self._save_ledger()

    # ── 지면 인터뷰 하나 ──
    def press(self, airing: Airing) -> None:
        """그 매체가 인터뷰 뒤에 낸 기사를 구글 뉴스에서 찾아 본문을 저장한다.

        구글 뉴스는 지난 기사를 거의 주지 않아(2026-12-01 실측) 기다리는 기간(매체마다 14~45일)이 지난 인터뷰는
        찾지 않는다 — 소급에서도 마찬가지다(사용자 결정). 그 매체가 의원을 다룬 다른 기사를 집지 않으려고,
        제목이나 본문에 '인터뷰'가 있는 것만 받는다.
        """
        program, age = airing.program, self.deps.now - airing.start
        if age > timedelta(days=program.days):
            return
        n = self.press_n
        n["total"] += 1
        if self.keys.setdefault(folder_name(airing), airing.event_id) != airing.event_id:
            return
        e = self.ledger["events"].get(airing.event_id) or {}
        if e.get("saved_at"):
            self._notify_once(airing, "saved", press_text("saved", airing, e.get("article_url", ""), e.get("folder_id", "")))
            return
        if "missing" in e.get("notified", []):
            return
        n["waiting"] += 1
        if self.dry:
            return
        try:
            found = pick(self.deps.press_search(f"{self.member} {program.sources[0]} when:{age.days + 2}d"), airing, self.member)
        except PressError:
            n["blocked"] += 1                                   # 구글이 이번에는 막았다 — 다음 실행에서 다시
            return
        for item in found[:4]:
            try:
                url, text = self.deps.press_fetch(item.link)
            except PressError:
                continue
            if len(text) < 600 or self.member not in text or (WORD not in item.title and WORD not in text):
                continue
            folder = airing_folder(self.deps.drive, self.parent, airing)
            put(self.deps.drive, folder, ARTICLE, article_md(airing, item, url, text, self.deps.now), "text/markdown")
            entry(self.ledger, airing.event_id).update(
                article_url=url, saved_at=self.deps.now.isoformat(timespec="seconds"), folder_id=folder,
                key=folder_name(airing))
            self._save_ledger()
            n["waiting"] -= 1
            n["saved"] += 1
            self._notify_once(airing, "saved", press_text("saved", airing, url, folder))
            return
        if not self.manual and age >= timedelta(days=program.days - 1):      # 마지막 날 — 한 번 알리고 그만둔다
            self._notify_once(airing, "missing", press_text("missing", airing))

    # ── 방송 하나 ──
    def unknown(self, airing: Airing) -> None:
        self.stats["unknown"] += 1
        self._notify_once(airing, "unknown", notify_text("unknown", airing))

    def handle(self, airing: Airing) -> None:
        self.stats["airings"] += 1
        if self.keys.setdefault(folder_name(airing), airing.event_id) != airing.event_id:
            return                                              # 같은 날 같은 프로그램의 다른 일정이 맡았다
        e = self.ledger["events"].get(airing.event_id) or {}
        # 소급에서는 자막은 받았는데 화자를 못 나눈 방송을 다시 다듬는다(클로드 한도에 걸린 날의 것)
        redo = self.manual and e.get("captioned") and not e.get("polished")
        if e.get("saved_at") and not redo:                      # 끝난 방송 — 못 보낸 알림만 다시
            video = Video(e["video_id"], "", airing.start, "") if e.get("video_id") else None
            self._notify_once(airing, "saved", notify_text("saved", airing, video, e.get("folder_id", ""),
                                                           bool(e.get("polished")), bool(e.get("captioned", True))))
            return
        if "missing" in e.get("notified", []):                  # 못 찾았다고 이미 알렸다
            return

        # 포기는 예약 실행이 2주 동안 여러 번 해 보고 안 됐을 때의 일이다. 날짜를 손으로 줘서 지난 방송을 부를 때는
        # 첫 시도가 곧 "2주 지남"이라, 유튜브가 한 번 막기만 해도 끝난 방송이 돼 버린다 — 그때는 포기하지 않는다.
        # 녹화 방송은 방영까지 2주가 넘게 걸리기도 해서 영상을 찾는 마지막 날(RECORDED_DAYS)까지 기다린다
        last = RECORDED_DAYS if airing.program.recorded else int(self.cfg.get("give_up_days", 13))
        giving_up = not self.manual and self.deps.now - airing.start >= timedelta(days=last)
        ranked = self._find_videos(airing, e.get("video_id"), e.get("rejected") or ())
        if self.dry:
            self.progress(f"시험 실행 — 영상 후보 {len(ranked)}개")
            self.stats["waiting"] += 1
            return

        # 유튜브의 막힘은 몇 분씩 뭉친다. 소급에서 막혔는데 쉬지 않고 다음 방송을 두드리면 한 번의 실행이 통째로
        # 헛돌고(26분에 2건 — 2026-12-01), 두드릴수록 막힘이 길어진다. 연달아 막히면 2분·4분·5분 쉬었다 간다.
        if self.manual and ranked and self.blocked_streak:
            self.deps.sleep(min(120 * self.blocked_streak, 300))
        video, caption, settled = self._fetch_caption(ranked)
        self.no_video += not ranked
        if caption is None:
            if e.get("saved_at"):                               # 다시 다듬으려던 방송 — 저장해 둔 것을 그대로 둔다
                self.stats["waiting"] += 1
            elif video is not None and (giving_up or settled):  # 영상은 찾았다 — 주소만이라도 남긴다
                self._save(airing, video, None, None)
            else:
                if giving_up:
                    self._notify_once(airing, "missing", notify_text("missing", airing))
                self.stats["waiting"] += 1
            return
        polished = self._polish(airing, video, caption)
        if polished and f"**{self.member}**: " not in polished:
            # 제목과 자막에 의원 이름이 있어도 의원이 한 번도 말하지 않는다 — 패널이 의원을 화제로 다룬 코너다.
            # 버린 영상을 적어 두고(다시 받지 않는다) 다음 실행에서 다음 후보를 본다.
            self.polished -= 1
            entry(self.ledger, airing.event_id).setdefault("rejected", []).append(video.video_id)
            self._save_ledger()
            self.stats["waiting"] += 1
            return
        self.captioned += 1
        self._save(airing, video, caption, polished)

    def _old(self, airing: Airing) -> bool:
        return self.manual and self.deps.now - airing.start > timedelta(days=SEARCH_AFTER_DAYS)

    def _channel_videos(self, airing: Airing, channel: str) -> list[Video]:
        if self._old(airing):
            key = (channel, airing.program.name)
            if key not in self.pools:                           # 프로그램마다 한 번만 찾는다
                self.pools[key] = self.deps.search(channel, f"{self.member} {airing.program.aliases[0]}")
                self.progress(f"채널 안 검색 1번 — 영상 {len(self.pools[key])}개")
            return self.pools[key]
        return self.deps.uploads(channel, window(airing)[0])

    def _find_videos(self, airing: Airing, own: str | None = None, rejected=()) -> list[Video]:
        seen: dict[str, Video] = {}
        for channel in airing.program.channels:
            for v in self._channel_videos(airing, channel):
                seen.setdefault(v.video_id, v)
        day = airing.start.replace(hour=0, minute=0, second=0, microsecond=0)
        later = [d for d in self.days.get(airing.program.name, ()) if d > day]
        before = min(later) if later and not airing.program.recorded else None
        used = (used_videos(self.ledger) - {own}) | set(rejected)
        picked = candidates(airing, list(seen.values()), self.member, used, before)
        if not picked and self._old(airing):                    # 채널 안 검색에 안 잡혔다 — 그 날짜로 좁혀 한 번 더
            for channel in airing.program.channels:
                for v in self.deps.search(channel, self.member, *window(airing)):
                    seen.setdefault(v.video_id, v)
            picked = candidates(airing, list(seen.values()), self.member, used, before)
        if not picked:
            return []
        start = None if airing.program.recorded else airing.start
        return rank(self.deps.durations(picked), start)[: int(self.cfg.get("max_candidates", 2))]

    def _fetch_caption(self, ranked: list[Video]) -> tuple[Video | None, Caption | None, bool]:
        """고른 순서대로 자막을 받는다. (영상, 자막, 확정) — 자막을 못 받았으면 (찾은 영상 또는 None, None, 확정).

        다음 후보로 넘어가는 것은 앞 후보가 확실히 아닐 때만이다: 자막에 의원 이름이 없거나, 올라온 지 한참 됐는데
        자막이 없을 때. 잠깐 막힌 것(503)이나 길이 고장 난 것(401·502)에 2순위로 넘어가면, 1순위가 받아질 수 있었는데도
        2순위가 그 방송의 기록으로 굳는다(검토 2026-12-01). 확정 = 찾은 영상에 자막이 앞으로도 없다.
        """
        fallback: Video | None = None
        for video in ranked:
            try:
                caption = self.deps.caption(video.video_id)
            except NoCaptions:
                fallback = fallback or video
                if self.deps.now - video.published > timedelta(days=SETTLED_DAYS):
                    continue
                return fallback, None, False                    # 갓 올라온 영상 — 자막이 곧 붙는다
            except (CaptionBlocked, CaptionError) as exc:
                self.caption_errors += isinstance(exc, CaptionError)
                self.blocked_streak += 1
                return fallback or video, None, False
            self.blocked_streak = 0
            # 의원이 안 나오는 영상 — 이 후보는 버린다. 의원 본인 채널의 영상은 예외다: 상대가 '대표님'이라고만 불러
            # 자막에 이름이 한 번도 안 나오기도 한다(2026-09-11 전인구 대담).
            own = video.channel_id and video.channel_id == self.cfg.get("member_channel")
            if self.member not in caption.text and not own:
                continue
            return video, caption, False
        return fallback, None, fallback is not None

    def _polish(self, airing: Airing, video: Video, caption: Caption) -> str | None:
        """말한 사람을 나눈 글. 안 되면 None(원본만 저장한다)."""
        try:
            segments = caption.segments
            if max(video.length_sec, caption.length_sec) >= FULL_SEC:       # 방송 전체 — 의원이 나온 대목만
                hint = int((airing.start - video.published).total_seconds() // 60) if video.published < airing.start else -1
                segments = find_interview(caption, self.member, hint, self.deps.llm)
            text = split_speakers(segments, self.member, self.deps.llm)
        except (PolishFailed, LLMError) as exc:
            self.progress(f"화자 나누기 1건 실패 — {type(exc).__name__}")
            return None
        self.polished += 1
        return text

    def _save(self, airing: Airing, video: Video, caption: Caption | None, polished: str | None) -> None:
        drive, now = self.deps.drive, self.deps.now
        folder = airing_folder(drive, self.parent, airing)
        if caption is not None:
            put(drive, folder, RAW, raw_text(caption.segments) + "\n")       # 받은 자막 전체(방송 전체 영상이어도)
        if polished:
            head = f"# {airing.program.name} ({airing.start:%Y-%m-%d})\n\n"
            put(drive, folder, POLISHED, head + polished + "\n", "text/markdown")
        note = NO_CAPTION_NOTE if caption is None else (RECORDED_NOTE if airing.program.recorded else "")
        put(drive, folder, INFO, info_md(airing, video, now, bool(polished), note), "text/markdown")

        e = entry(self.ledger, airing.event_id)
        e.update(video_id=video.video_id, saved_at=now.isoformat(timespec="seconds"), polished=bool(polished),
                 captioned=caption is not None, folder_id=folder, key=folder_name(airing))
        self._save_ledger()                                     # 알림보다 먼저 — 알림이 실패해도 다시 받지 않는다
        self.stats["saved"] += 1
        self._notify_once(airing, "saved", notify_text("saved", airing, video, folder, bool(polished), caption is not None))


# ───────────────────────── 여기만 채운다 ─────────────────────────

def do_work(cfg: dict, args: argparse.Namespace, progress, deps: Deps | None = None) -> dict:
    """캘린더의 끝난 방송 일정마다: 영상 찾기 → 자막 받기 → 화자 나누기 → 저장·알림.

    기록 파일이 깨져 있거나 캘린더·환경변수가 안 되면 예외를 그대로 던진다(전체 실패).
    방송 하나를 다루다 난 예외는 여기서 잡아 종류만 세고 다음 방송으로 간다 — 예외 문구에 제목이 섞일 수 있다.
    """
    dry_run = bool(getattr(args, "dry_run", False))
    deps = deps or build_deps(cfg, dry_run)
    lookback = int(cfg.get("lookback_days", 14))
    # 지면 인터뷰의 기사는 늦게 나온다(월간지는 한 달 뒤). 그래서 캘린더는 더 멀리 읽되, 방송은 지난 lookback 일만 다룬다
    reach = max(lookback, int(cfg.get("press_lookback_days", 0)))
    since = _day(getattr(args, "since", "")) or deps.now - timedelta(days=reach)
    until_day = _day(getattr(args, "until", ""))
    until = until_day + timedelta(days=1) if until_day else deps.now

    rules = load_rules(HERE / "programs.yaml")
    found = airings(deps.events(since, until), rules, deps.now)
    run = _Run(cfg, deps, progress, dry_run, manual_range=bool(until_day or _day(getattr(args, "since", ""))))
    recent = deps.now - timedelta(days=lookback)
    recorded_since = deps.now - timedelta(days=RECORDED_DAYS + 1)
    if not run.manual:
        found = [a for a in found if a.start >= recent or (a.program is not None and (
            a.program.kind == "press" or (a.program.recorded and a.start >= recorded_since)))]
    for airing in found:
        if airing.program is not None:
            run.days.setdefault(airing.program.name, set()).add(
                airing.start.replace(hour=0, minute=0, second=0, microsecond=0))
    limit = float(getattr(args, "max_minutes", 0) or 0)       # 소급은 몇 시간 걸린다 — 작업이 끊기기 전에 스스로 멈춘다
    deadline = time.monotonic() + limit * 60 if limit > 0 else None
    for airing in found:
        if airing.program is None:
            run.unknown(airing)
            continue
        if deadline is not None and time.monotonic() >= deadline:
            run.stats["airings"] += 1                           # 남은 방송은 다음 실행에서
            run.stats["waiting"] += 1
            continue
        try:
            if airing.program.kind == "press":
                run.press(airing)
            else:
                run.handle(airing)
        except Exception as exc:  # noqa: BLE001 - 한 방송이 실패해도 나머지는 한다. 문구는 찍지 않는다(제목이 섞일 수 있다)
            run.stats["failed"] += 1
            progress(f"방송 1건 실패 — {type(exc).__name__}")

    if run.manual:
        run._save_ledger()                                      # 보내지 않고 적어 둔 알림 표시
    s = run.stats
    n = run.press_n
    if n["total"]:
        s.update(press=n["total"], press_saved=n["saved"], press_waiting=n["waiting"])
    article_note = "지면 인터뷰 없음" if not n["total"] else (
        f"기사 {n['saved']}건 저장, {n['waiting']}건 대기" + (f" (검색 막힘 {n['blocked']}건)" if n["blocked"] else ""))
    ok = s["failed"] == 0 and run.caption_errors == 0
    find_note = f"방송 일정 {s['airings']}건" + (f", 목록에 없는 방송 {s['unknown']}건" if s["unknown"] else "")
    return {
        "counts": dict(s),
        "lines": safe_lines(s),
        "tasks": {
            "find": (True, find_note),
            "caption": (ok, f"자막 {run.captioned}건 받음, {s['waiting']}건 대기"
                        + (f" (영상 못 찾음 {run.no_video}건)" if run.no_video else "")),
            "polish": (True, f"{run.polished}건 다듬음"),
            "file": (ok, f"{s['saved']}건 저장"),
            "article": (True, article_note),
        },
    }


# ───────────────────────── 아래는 템플릿 그대로 ─────────────────────────

def parse_args(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=AUTOMATION_NAME)
    p.add_argument("--dry-run", action="store_true", help="받지 않고 판별만 (저장·알림·상태 파일 없음)")
    p.add_argument("--config", default=str(HERE / "config.actions.yaml"), help="설정 파일 경로")
    p.add_argument("--since", default="", help="이 날부터의 일정 (YYYY-MM-DD, 기본: 지난 14일)")
    p.add_argument("--until", default="", help="이 날까지의 일정 (YYYY-MM-DD, 기본: 지금)")
    p.add_argument("--max-minutes", type=float, default=0, help="이만큼 지나면 남은 방송은 다음 실행으로 (0 = 끝까지)")
    return p.parse_args(argv)


def load_config(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def build_summary(counts: dict, elapsed_sec: float) -> str:
    """카드 부제 한 줄 — 건수와 걸린 시간."""
    took = f"{elapsed_sec / 60:.1f}분" if elapsed_sec >= 60 else f"{int(elapsed_sec)}초"
    return ", ".join(safe_lines(counts) + [took])


def build_tasks(cfg: dict, task_results: dict) -> list[dict]:
    """상태 JSON v2 의 tasks[]. 설정 `tasks:` 에 있는 id 만 만든다(원천은 app/workspaces/assembly.ts)."""
    out: list[dict] = []
    for tid in cfg.get("tasks") or []:
        ok, text = task_results.get(tid, (True, ""))
        out.append({"id": tid, "status": "done" if ok else "error", "summary": text})
    return out


def _report(cfg: dict, **kw) -> None:
    """office_repo 가 설정돼 있고 보고 모듈이 있을 때만 상태 파일을 쓰고 push 한다."""
    repo = (cfg.get("office_repo") or "").strip()
    if repo and report_status:
        report_status(repo, automation_id=AUTOMATION_ID, name=AUTOMATION_NAME, dept=DEPT,
                      next_run=cfg.get("next_run", ""), link=cfg.get("result_link", ""),
                      workspace=cfg.get("office_workspace", "assembly"), **kw)


def run(argv: list[str], work=None) -> int:
    """실행. 실패해도 상태 파일에 한국어 원인을 남긴 뒤 1 을 돌려준다. dry-run 은 보고하지 않는다."""
    args = parse_args(argv)
    cfg = load_config(args.config)
    started_at = datetime.now(KST).isoformat(timespec="seconds")
    started = time.monotonic()
    work = work or do_work
    progress = lambda m: print(f"  · {m}")  # noqa: E731

    try:
        result = work(cfg, args, progress)
    except Exception as exc:  # noqa: BLE001 - 원인을 상태 파일에 남기고 실패로 끝낸다
        traceback.print_exc()
        summary = to_korean(exc)
        detail = f"{type(exc).__name__}: {str(exc)[:300]}"
        print(f"{summary} ({detail})", file=sys.stderr)
        if not args.dry_run:
            _report(cfg, ok=False, summary=summary, log_lines=[summary, detail],
                    started_at=started_at, duration_sec=int(time.monotonic() - started))
        return 1

    counts = dict(result.get("counts") or {})
    lines = list(result.get("lines") or [])
    task_results = dict(result.get("tasks") or {})
    ok = counts.get("failed", 0) == 0 and all(v[0] for v in task_results.values())
    summary = build_summary(counts, time.monotonic() - started)
    print(summary)
    if not args.dry_run:
        _report(cfg, ok=ok, summary=summary, counts=counts, log_lines=[summary] + lines[:4],
                tasks=build_tasks(cfg, task_results), started_at=started_at,
                duration_sec=int(time.monotonic() - started))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(run(sys.argv[1:]))
