"""방송 출연 기록 — do_work 흐름(일정 찾기 → 영상 찾기 → 자막 → 화자 나누기 → 저장·알림).

바깥 세계(캘린더·공식 창구·Worker·클로드·드라이브·텔레그램)는 전부 가짜다. 네트워크 없음.
"""
import argparse
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent.parent / "common"))
sys.path.insert(0, str(HERE))
import run_broadcast  # noqa: E402
from broadcast_calendar import KST  # noqa: E402
from broadcast_caption import Caption, CaptionBlocked  # noqa: E402
from broadcast_fakes import FakeDrive  # noqa: E402
from broadcast_polish import HOST  # noqa: E402
from broadcast_youtube import Video  # noqa: E402
from llm import LLMError  # noqa: E402
from run_broadcast import Deps, notify_text, safe_lines  # noqa: E402

KBS = "UCMLJc_D3jgFcS_48G7i4V0A"
CFG = {"calendar_id": "cal", "drive_parent_id": "P", "member": "이준석", "lookback_days": 14, "give_up_days": 13,
       "max_candidates": 2, "caption_base": "https://x", "notify_target": "preview", "tasks": ["find", "caption", "polish", "file"]}
FOLDER = "P/13. 방송_인터뷰/2026/20261112_KBS 전격시사"
T = ("2026-11-12T07:30:00+09:00", "2026-11-12T08:00:00+09:00")
START = datetime(2026, 11, 12, 7, 30, tzinfo=KST)
SEGS = ((0, "네. 안녕하세요."), (2100, "이준석 의원 나오셨습니다."), (5000, "안녕하세요."), (7000, "부동산 얘기부터"), (9000, "네, 그건"))


def ev(id, title, start, end):
    return {"id": id, "summary": title, "start": {"dateTime": start}, "end": {"dateTime": end}}


class FakeLLM:
    """화자 자리를 물으면 turns, 대목을 물으면 span 을 준다."""

    def __init__(self, error=None, span=None):
        self.error, self.span, self.calls = error, span, []

    def json(self, *, system, user, schema=None, retries=1):
        self.calls.append(schema)
        if self.error:
            raise self.error
        if "start_sec" in (schema or {}).get("required", []):
            return self.span
        return {"turns": [{"at": 0, "speaker": HOST}, {"at": 2, "speaker": "이준석"}]}


def raises(exc):
    def f(*a, **kw):
        raise exc() if isinstance(exc, type) else exc
    return f


@pytest.fixture
def deps():
    """2026-11-12 10:20. 일정은 전격시사 하나, 채널에는 본편(clip 24분)과 짧은 발췌(short 72초)가 올라와 있다."""
    d = Deps(events=None, uploads=None, search=None, durations=None, caption=None, llm=FakeLLM(), drive=FakeDrive(), notify=None,
             now=datetime(2026, 11, 12, 10, 20, tzinfo=KST))
    d.sent, d.caption_calls = [], []
    d.events = lambda since, until: [ev("a", "KBS1-R 전격시사", *T)]
    d.uploads = lambda channel, since: [
        Video("clip", "[전격시사] “…” -이준석 개혁신당 의원", datetime(2026, 11, 12, 7, 58, tzinfo=KST), channel),
        Video("short", "[전격시사] “…” -이준석 개혁신당 의원", datetime(2026, 11, 12, 8, 5, tzinfo=KST), channel)]
    lengths = {"clip": 1450, "short": 72}
    d.durations = lambda videos: [Video(v.video_id, v.title, v.published, v.channel_id, lengths.get(v.video_id, 0)) for v in videos]

    def caption(video_id):
        d.caption_calls.append(video_id)
        return Caption(video_id, "제목", "KBS 1라디오", KBS, 1450, SEGS)

    d.caption = caption
    d.notify = d.sent.append
    return d


def run_once(deps, dry_run=False, since="", until="", max_minutes=0):
    args = argparse.Namespace(dry_run=dry_run, since=since, until=until, max_minutes=max_minutes)
    return run_broadcast.do_work(CFG, args, lambda m: print(f"  · {m}"), deps)


def test_live_broadcast_saved_and_notified(deps):
    out = run_once(deps)
    assert deps.drive.path_exists(f"{FOLDER}/다듬은 글.md")
    assert deps.drive.read(f"{FOLDER}/자막 원본.txt").startswith("[00:00] ")
    assert "watch?v=clip" in deps.drive.read(f"{FOLDER}/방송 정보.md")
    assert "**이준석**: 안녕하세요. 부동산 얘기부터 네, 그건" in deps.drive.read(f"{FOLDER}/다듬은 글.md")
    assert len(deps.sent) == 1 and "KBS 전격시사" in deps.sent[0] and "drive.google.com/drive/folders/" in deps.sent[0]
    assert "화자를 나눈 글이 있습니다" in deps.sent[0] and "watch?v=clip" in deps.sent[0]
    assert out["counts"] == {"airings": 1, "saved": 1, "waiting": 0, "failed": 0, "unknown": 0}
    assert deps.caption_calls == ["clip"]                       # 짧은 영상은 부르지 않는다
    assert out["tasks"] == {"find": (True, "방송 일정 1건"), "caption": (True, "자막 1건 받음, 0건 대기"),
                            "polish": (True, "1건 다듬음"), "file": (True, "1건 저장"), "article": (True, "지면 인터뷰 없음")}


def test_second_run_does_nothing(deps):
    run_once(deps)
    deps.sent.clear()
    deps.caption_calls.clear()
    writes = deps.drive.writes
    out = run_once(deps)
    assert deps.sent == [] and deps.caption_calls == [] and out["counts"]["saved"] == 0
    assert deps.drive.writes == writes and out["lines"] == ["방송 1건 중 저장 0건, 대기 0건, 이미 저장 1건"]


def test_caption_blocked_waits_until_give_up_day(deps):
    deps.caption = raises(CaptionBlocked)
    assert run_once(deps)["counts"]["waiting"] == 1 and deps.sent == []
    assert not deps.drive.path_exists(FOLDER)
    deps.now = START + timedelta(days=13, hours=3)
    run_once(deps)
    assert deps.drive.path_exists(f"{FOLDER}/방송 정보.md") and not deps.drive.path_exists(f"{FOLDER}/자막 원본.txt")
    assert "영상 주소만 남겼습니다" in deps.sent[0] and "watch?v=clip" in deps.sent[0]
    assert "자막을 받지 못했습니다" in deps.drive.read(f"{FOLDER}/방송 정보.md")
    run_once(deps)
    assert len(deps.sent) == 1                                  # 다시 하지 않는다


def test_no_video_reports_missing_once(deps):
    deps.uploads = lambda ch, since: []
    run_once(deps)
    assert deps.sent == []
    deps.now = START + timedelta(days=13, hours=3)
    run_once(deps)
    run_once(deps)
    assert len(deps.sent) == 1 and "찾지 못했습니다" in deps.sent[0]


def test_caption_without_member_name_is_rejected(deps):
    deps.caption = lambda vid: Caption(vid, "제목", "채널", KBS, 1450, ((0, "다른 사람 인터뷰입니다"),))
    out = run_once(deps)
    assert out["counts"]["saved"] == 0 and out["counts"]["waiting"] == 1 and deps.sent == []


def test_polish_failure_saves_raw_only(deps):
    deps.llm = FakeLLM(error=LLMError("x"))
    out = run_once(deps)
    assert deps.drive.path_exists(f"{FOLDER}/자막 원본.txt") and not deps.drive.path_exists(f"{FOLDER}/다듬은 글.md")
    assert "자막 원본만 저장했습니다" in deps.sent[0]
    assert out["counts"]["saved"] == 1 and out["tasks"]["polish"] == (True, "0건 다듬음")


def test_notify_failure_is_retried_next_run(deps):
    tries = []

    def flaky(text):
        tries.append(text)
        if len(tries) == 1:
            raise RuntimeError("telegram")
        deps.sent.append(text)

    deps.notify = flaky
    run_once(deps)
    assert deps.sent == []
    run_once(deps)
    assert len(deps.sent) == 1 and "화자를 나눈 글이 있습니다" in deps.sent[0]
    assert deps.caption_calls == ["clip"]                       # 자막은 다시 받지 않는다


def test_unknown_broadcast_notified_once(deps):
    deps.events = lambda a, b: [ev("u", "9:50 도착) OBS 뉴스 오늘 출연", "2026-11-11T09:50:00+09:00", "2026-11-11T10:30:00+09:00")]
    out = run_once(deps)
    run_once(deps)
    assert len(deps.sent) == 1 and "목록에 없는 방송 일정" in deps.sent[0] and "OBS 뉴스 오늘 출연" in deps.sent[0]
    assert out["counts"]["unknown"] == 1 and out["counts"]["airings"] == 0


def test_two_events_same_show_save_once(deps):                # Review Focus 4
    deps.events = lambda a, b: [ev("a", "KBS1-R 전격시사", *T), ev("a2", "7:20 도착) KBS1-R 전격시사", *T)]
    out = run_once(deps)
    assert out["counts"]["saved"] == 1 and len(deps.drive.folders_under("P/13. 방송_인터뷰/2026")) == 1


def test_recorded_show_asks_to_confirm(deps):
    deps.events = lambda a, b: [ev("r", "[TV조선-청년내일] (4시반 도착)", "2026-11-10T16:30:00+09:00", "2026-11-10T17:30:00+09:00")]
    run_once(deps)                                             # uploads 는 어느 채널에나 같은 가짜 목록을 준다
    assert "영상이 맞는지 확인해 주세요" in deps.sent[0]
    assert "영상이 맞는지 확인해 주세요" in deps.drive.read("P/13. 방송_인터뷰/2026/20261110_TV조선 청년내일/방송 정보.md")


def test_full_broadcast_is_clipped_before_polish(deps):
    """방송 전체 영상(60분 이상)은 의원이 나온 대목만 다듬는다. 자막 원본은 받은 전체를 둔다."""
    segs = tuple((i * 30_000, f"이준석 의원 말씀 {i}" if 84 <= i < 124 else f"다른 순서 {i}") for i in range(200))
    deps.uploads = lambda ch, since: [Video("full", "[FULL] 뉴스명당ㅣ이준석 인터뷰", datetime(2026, 11, 12, 7, 15, tzinfo=KST), ch)]
    deps.durations = lambda vids: [Video(v.video_id, v.title, v.published, v.channel_id, 6000) for v in vids]
    deps.caption = lambda vid: Caption(vid, "제목", "채널", KBS, 6000, segs)
    deps.llm = FakeLLM(span={"start_sec": 2520, "end_sec": 3720})
    run_once(deps)
    polished = deps.drive.read(f"{FOLDER}/다듬은 글.md")
    assert "이준석 의원 말씀 84" in polished and "다른 순서 0" not in polished
    assert "다른 순서 0" in deps.drive.read(f"{FOLDER}/자막 원본.txt")          # 원본은 전체


def test_dry_run_writes_nothing(deps):
    out = run_once(deps, dry_run=True)
    assert deps.drive.writes == 0 and deps.sent == [] and deps.caption_calls == []
    assert out["counts"]["airings"] == 1


def test_since_until_are_passed_to_calendar(deps):
    seen = []
    deps.events = lambda since, until: seen.append((since, until)) or []
    run_once(deps, since="2026-11-10", until="2026-11-11")
    assert seen == [(datetime(2026, 11, 10, tzinfo=KST), datetime(2026, 11, 12, tzinfo=KST))]
    seen.clear()
    run_once(deps)
    assert seen == [(deps.now - timedelta(days=14), deps.now)]


def test_failure_leaks_nothing(deps, capsys):                 # Review Focus 5
    deps.caption = raises(RuntimeError("[전격시사] 이준석 개혁신당 의원 9-6kcT2y2xs"))
    out = run_once(deps)
    printed = capsys.readouterr().out + json.dumps(out, ensure_ascii=False)
    for secret in ("전격시사", "KBS", "이준석", "9-6kcT2y2xs", "clip", "youtube"):
        assert secret not in printed
    assert out["counts"]["failed"] == 1 and out["tasks"]["caption"][0] is False


def test_success_output_has_no_titles(deps, capsys):
    out = run_once(deps)
    printed = capsys.readouterr().out + json.dumps(out, ensure_ascii=False)
    for secret in ("전격시사", "KBS", "이준석", "clip", "youtube", "drive.google"):
        assert secret not in printed


def test_safe_lines_are_counts_only():
    assert safe_lines({"airings": 2, "saved": 1, "waiting": 1, "failed": 0, "unknown": 0}) == ["방송 2건 중 저장 1건, 대기 1건"]
    assert safe_lines({"airings": 0, "saved": 0, "waiting": 0, "failed": 0, "unknown": 0}) == ["방송 일정 없음"]
    assert safe_lines({"airings": 3, "saved": 1, "waiting": 0, "failed": 1, "unknown": 2}) == [
        "방송 3건 중 저장 1건, 대기 0건, 이미 저장 1건, 실패 1건", "목록에 없는 방송 일정 2건"]


def test_notify_text_kinds(deps):
    from broadcast_calendar import airings
    from broadcast_programs import load_rules
    air = airings([ev("a", "KBS1-R 전격시사", *T)], load_rules(HERE.parent / "programs.yaml"), deps.now)[0]
    assert notify_text("missing", air) == "📻 KBS 전격시사 (11/12) 영상을 찾지 못했습니다. 2주 동안 찾아봤습니다."
    saved = notify_text("saved", air, Video("vid", "", START, KBS), "FID", polished=False, captioned=False)
    assert saved.splitlines() == ["📻 KBS 전격시사 (11/12) 저장했습니다", "https://drive.google.com/drive/folders/FID",
                                  "https://www.youtube.com/watch?v=vid", "자막을 받지 못해 영상 주소만 남겼습니다"]


def test_manual_range_never_gives_up(deps):
    """지난 방송을 날짜로 불러 돌릴 때는 포기 규칙을 쓰지 않는다 — 첫 시도가 곧 '2주 지남'이라 한 번 막히면 끝난 방송이 된다(2026-12-01 첫 실행)."""
    deps.caption = raises(CaptionBlocked)
    deps.now = START + timedelta(days=19)
    out = run_once(deps, since="2026-11-10", until="2026-11-14")
    assert out["counts"]["waiting"] == 1 and deps.sent == [] and not deps.drive.path_exists(FOLDER)
    deps.uploads = lambda ch, since: []
    run_once(deps, since="2026-11-10", until="2026-11-14")
    assert deps.sent == []                                      # "못 찾았다"도 알리지 않는다


def test_telegram_refusal_reason_is_printed(deps, capsys):
    """텔레그램이 거절한 까닭은 찍는다 — 텔레그램의 설명글이라 일정 내용이 들어 있지 않다."""
    deps.notify = raises(RuntimeError("텔레그램 전송 실패: Forbidden: bot was blocked by the user"))
    run_once(deps)
    printed = capsys.readouterr().out
    assert "Forbidden: bot was blocked by the user" in printed
    for secret in ("전격시사", "KBS", "이준석", "clip"):
        assert secret not in printed


def test_other_notify_errors_print_only_the_kind(deps, capsys):
    deps.notify = raises(RuntimeError("[전격시사] 이준석 개혁신당 의원"))
    run_once(deps)
    printed = capsys.readouterr().out
    assert "RuntimeError" in printed and "전격시사" not in printed and "이준석" not in printed


def test_preview_goes_to_my_own_chat():
    """나만 받는 대화방은 TELEGRAM_MY_CHAT_ID(내 텔레그램 번호) — 여러 자동화가 함께 쓰는 이름이다(사용자 결정 2026-12-01)."""
    assert run_broadcast.chat_env_key({"notify_target": "preview"}) == "TELEGRAM_MY_CHAT_ID"
    assert run_broadcast.chat_env_key({}) == "TELEGRAM_MY_CHAT_ID"
    assert run_broadcast.chat_env_key({"notify_target": "group"}) == "NOTICE_530_CHAT_ID"


# ───────── 검토(2026-12-01)에서 나온 것 ─────────

def _led(deps):
    return json.loads(deps.drive.read("P/13. 방송_인터뷰/_기록.json"))["events"]


def _lengths(table):
    return lambda vids: [Video(v.video_id, v.title, v.published, v.channel_id, table.get(v.video_id, 72)) for v in vids]


def test_second_event_of_same_show_does_not_overwrite(deps):          # I1
    deps.events = lambda a, b: [ev("a", "KBS1-R 전격시사", *T), ev("a2", "7:20 도착) KBS1-R 전격시사", *T)]
    up = deps.uploads
    deps.uploads = lambda ch, since: up(ch, since) + [Video("full", "[전격시사] 풀영상 이준석", datetime(2026, 11, 12, 7, 0, tzinfo=KST), ch)]
    deps.durations = _lengths({"clip": 1450, "full": 6000})
    out = run_once(deps)
    assert out["counts"]["saved"] == 1 and len(deps.sent) == 1
    assert "watch?v=clip" in deps.drive.read(f"{FOLDER}/방송 정보.md") and not _led(deps).get("a2", {}).get("video_id")
    deps.now = START + timedelta(days=13, hours=3)
    run_once(deps)
    assert len(deps.sent) == 1                                  # 이미 저장한 방송에 "못 찾았다"가 가지 않는다


def test_caption_error_still_leaves_the_address_on_give_up_day(deps):  # I2
    from broadcast_caption import CaptionError
    deps.caption = raises(CaptionError("HTTP 502"))
    out = run_once(deps)
    assert out["counts"] == {"airings": 1, "saved": 0, "waiting": 1, "failed": 0, "unknown": 0}
    assert out["tasks"]["caption"][0] is False                  # 화면에는 오류로 보인다
    deps.now = START + timedelta(days=13, hours=3)
    run_once(deps)
    assert "watch?v=clip" in deps.drive.read(f"{FOLDER}/방송 정보.md")


def test_blocked_first_choice_is_not_replaced_by_the_second(deps):     # I4(a)
    deps.durations = _lengths({"clip": 1450, "short": 900})

    def caption(video_id):
        deps.caption_calls.append(video_id)
        if video_id == "clip":
            raise CaptionBlocked("막힘")
        return Caption(video_id, "제목", "채널", KBS, 900, SEGS)

    deps.caption = caption
    out = run_once(deps)
    assert out["counts"]["waiting"] == 1 and deps.caption_calls == ["clip"] and not deps.drive.path_exists(FOLDER)


def test_video_of_the_next_airing_is_not_taken(deps):                  # I4(b)
    deps.events = lambda a, b: [ev("mon", "KBS1-R 전격시사", "2026-11-09T07:30:00+09:00", "2026-11-09T08:00:00+09:00"),
                                ev("wed", "KBS1-R 전격시사", "2026-11-11T07:30:00+09:00", "2026-11-11T08:00:00+09:00")]
    deps.uploads = lambda ch, since: [Video("wedV", "[전격시사] 이준석", datetime(2026, 11, 11, 7, 58, tzinfo=KST), ch)]
    deps.durations = _lengths({"wedV": 1450})
    out = run_once(deps)
    assert out["counts"]["saved"] == 1 and out["counts"]["waiting"] == 1
    assert _led(deps)["wed"]["video_id"] == "wedV" and not _led(deps).get("mon", {}).get("video_id")


# ───────── 지난 방송 소급 (2단계) ─────────

OLD = ("2025-03-11T07:30:00+09:00", "2025-03-11T08:00:00+09:00")
OLD_FOLDER = "P/13. 방송_인터뷰/2025/20250311_KBS 전격시사"


@pytest.fixture
def old(deps):
    """2026-12-01 에 2025-03-11 방송을 부른다. 올린 영상 목록으로는 닿지 못해 채널 안 검색을 쓴다."""
    deps.now = datetime(2026, 12, 1, 15, 0, tzinfo=KST)
    deps.events = lambda a, b: [ev("o", "KBS1-R 전격시사", *OLD)]
    deps.uploads = raises(AssertionError("오래된 방송에 올린 영상 목록을 넘기면 안 된다"))
    deps.searches = []

    deps.dated = []

    def search(channel, query, after=None, before=None):
        if after is not None:                                   # 날짜를 준 검색(공식 창구, 한 번에 100단위)
            deps.dated.append((channel, query, f"{after:%m-%d}", f"{before:%m-%d}"))
            return []
        deps.searches.append((channel, query))
        return [Video("oldclip", "[전격시사] 이준석 의원", datetime(2025, 3, 11, 8, 10, tzinfo=KST), channel, 1450)]

    deps.search = search
    deps.durations = _lengths({"oldclip": 1450})
    return deps


def backfill(deps, **kw):
    return run_once(deps, since="2025-03-01", until="2025-03-31", **kw)


def test_old_airing_is_found_by_channel_search(old):
    out = backfill(old)
    assert out["counts"]["saved"] == 1 and "watch?v=oldclip" in old.drive.read(f"{OLD_FOLDER}/방송 정보.md")
    assert old.searches == [(KBS, "이준석 전격시사")]


def test_dated_search_is_the_second_chance(old):
    """채널 안 검색은 관련도순 500개까지만 준다. 거기 없는 방송은 그 날짜로 좁혀 공식 창구에 한 번 더 묻는다."""
    old.events = lambda a, b: [ev("o2", "KBS1-R 전격시사", "2025-03-20T07:30:00+09:00", "2025-03-20T08:00:00+09:00")]
    found = Video("dated", "[전격시사] 이준석 의원", datetime(2025, 3, 20, 8, 10, tzinfo=KST), KBS, 1450)
    plain = old.search
    old.search = lambda ch, q, after=None, before=None: [found] if after is not None else plain(ch, q)
    old.durations = _lengths({"dated": 1450})
    assert backfill(old)["counts"]["saved"] == 1
    assert _led(old)["o2"]["video_id"] == "dated"


def test_dated_search_is_not_used_when_channel_search_found_it(old):
    backfill(old)
    assert old.dated == []


def test_channel_search_runs_once_per_show(old):
    old.events = lambda a, b: [ev("o", "KBS1-R 전격시사", *OLD),
                               ev("o2", "KBS1-R 전격시사", "2025-03-20T07:30:00+09:00", "2025-03-20T08:00:00+09:00")]
    backfill(old)
    assert len(old.searches) == 1


def test_backfill_sends_no_messages_then_or_later(old):
    old.events = lambda a, b: [ev("o", "KBS1-R 전격시사", *OLD), ev("u", "OBS 뉴스 오늘 출연", *OLD)]
    backfill(old)
    assert old.sent == [] and _led(old)["o"]["notified"] == ["saved"] and _led(old)["u"]["notified"] == ["unknown"]


def test_backfill_rerun_retries_only_the_unpolished(old):
    old.llm = FakeLLM(error=LLMError("한도"))
    backfill(old)
    assert not old.drive.path_exists(f"{OLD_FOLDER}/다듬은 글.md") and _led(old)["o"]["polished"] is False
    old.llm = FakeLLM()
    assert backfill(old)["counts"]["saved"] == 1 and old.drive.path_exists(f"{OLD_FOLDER}/다듬은 글.md")
    old.caption_calls.clear()
    assert backfill(old)["counts"]["saved"] == 0 and old.caption_calls == []


def test_time_limit_leaves_the_rest_waiting(old):
    out = backfill(old, max_minutes=1e-9)
    assert out["counts"] == {"airings": 1, "saved": 0, "waiting": 1, "failed": 0, "unknown": 0} and old.caption_calls == []


def test_summary_says_how_many_had_no_video(old, capsys):
    """대기가 '영상을 못 찾아서'인지 '자막이 막혀서'인지 건수로 보인다(서버 첫 소급에서 14건이 왜 대기인지 알 수 없었다)."""
    old.search = lambda ch, q, after=None, before=None: []
    out = backfill(old)
    assert out["tasks"]["caption"] == (True, "자막 0건 받음, 1건 대기 (영상 못 찾음 1건)")
    assert "채널 안 검색 1번 — 영상 0개" in capsys.readouterr().out


class PanelLLM:
    """의원이 한 번도 말하지 않는다고 답한다 — 패널이 의원을 화제로 다룬 코너."""

    def json(self, *, system, user, schema=None, retries=1):
        return {"turns": [{"at": 0, "speaker": HOST}, {"at": 2, "speaker": "다른 출연자"}]}


def test_video_where_member_never_speaks_is_rejected_and_remembered(deps):
    """제목과 자막에 의원 이름이 있어도 의원이 말하지 않으면 그 방송의 영상이 아니다(2024-05-30 소급 실측)."""
    deps.llm = PanelLLM()
    out = run_once(deps)
    assert out["counts"]["saved"] == 0 and out["counts"]["waiting"] == 1 and not deps.drive.path_exists(FOLDER)
    assert _led(deps)["a"]["rejected"] == ["clip"] and deps.sent == []
    deps.caption_calls.clear()
    deps.llm = FakeLLM()
    run_once(deps)
    assert deps.caption_calls == []                             # 버린 영상을 다시 받지 않는다


# ───────── 지면 인터뷰 기사 (3단계) ─────────

from broadcast_press import Found, PressError  # noqa: E402

PRESS_T = ("2026-11-10T14:00:00+09:00", "2026-11-10T15:00:00+09:00")
PRESS_FOLDER = "P/13. 방송_인터뷰/2026/20261110_한겨레 인터뷰"
BODY = "이준석 의원은 본지와의 인터뷰에서 이렇게 말했다. " * 40


@pytest.fixture
def press(deps):
    """2026-11-12 10:20. 일정은 한겨레 인터뷰(11/10) 하나, 구글 뉴스에는 그 기사가 올라와 있다."""
    deps.events = lambda a, b: [ev("p", "한겨레 인터뷰(530호)", *PRESS_T)]
    deps.queries, deps.fetched = [], []

    def search(query):
        deps.queries.append(query)
        return [Found('[인터뷰] 이준석 "개혁은 지금부터"', "한겨레", datetime(2026, 11, 11, 9, 0, tzinfo=KST), "G1")]

    def fetch(link):
        deps.fetched.append(link)
        return "https://www.hani.co.kr/arti/1.html", BODY

    deps.press_search, deps.press_fetch = search, fetch
    return deps


def test_press_article_saved_and_notified(press):
    out = run_once(press)
    md = press.drive.read(f"{PRESS_FOLDER}/기사.md")
    assert md.startswith('# [인터뷰] 이준석 "개혁은 지금부터"') and "hani.co.kr/arti/1.html" in md and BODY.strip() in md
    assert len(press.sent) == 1 and "한겨레 인터뷰" in press.sent[0] and "hani.co.kr/arti/1.html" in press.sent[0]
    assert press.queries == ["이준석 한겨레 when:3d"]        # 인터뷰한 지 이틀째 — 하루 여유를 둔다
    assert out["tasks"]["article"] == (True, "기사 1건 저장, 0건 대기")
    assert out["lines"] == ["지면 인터뷰 1건 중 저장 1건, 대기 0건"]
    assert out["counts"]["airings"] == 0                        # 방송 건수에는 섞지 않는다
    press.queries.clear()
    run_once(press)
    assert press.queries == [] and len(press.sent) == 1        # 다시 하지 않는다


def test_press_article_without_the_interview_is_not_saved(press):
    """그 매체가 의원을 다룬 다른 기사 — 제목에도 본문에도 '인터뷰'가 없으면 그 인터뷰의 기사가 아니다."""
    press.press_search = lambda q: [Found("이준석, 국감서 조달청 질타", "한겨레", datetime(2026, 11, 11, 9, 0, tzinfo=KST), "G2")]
    press.press_fetch = lambda link: ("https://www.hani.co.kr/arti/2.html", "이준석 의원은 국정감사에서 이렇게 따졌다. " * 40)
    out = run_once(press)
    assert out["tasks"]["article"] == (True, "기사 0건 저장, 1건 대기") and not press.drive.path_exists(PRESS_FOLDER)


def test_press_waits_then_reports_missing_once(press):
    press.press_search = lambda q: []
    run_once(press)
    assert press.sent == []
    press.now = datetime(2026, 11, 24, 10, 20, tzinfo=KST)      # 14일째
    run_once(press)
    run_once(press)
    assert len(press.sent) == 1 and "기사를 찾지 못했습니다" in press.sent[0]


def test_press_search_blocked_is_a_wait_not_a_failure(press):
    press.press_search = raises(PressError("구글 뉴스 막힘"))
    out = run_once(press)
    assert out["counts"]["failed"] == 0 and out["tasks"]["article"] == (True, "기사 0건 저장, 1건 대기 (검색 막힘 1건)")


def test_old_press_interview_is_left_alone_in_backfill(press):
    """구글 뉴스는 지난 기사를 거의 주지 않는다 — 오래된 인터뷰는 찾지 않는다(사용자 결정 2026-12-01)."""
    press.now = datetime(2027, 3, 1, 10, 0, tzinfo=KST)
    out = run_once(press, since="2026-11-01", until="2026-11-30")
    assert press.queries == [] and out["tasks"]["article"] == (True, "지면 인터뷰 없음")


def test_regular_run_ignores_broadcasts_older_than_two_weeks(press, monkeypatch):
    """기사를 기다리느라 캘린더를 45일 전까지 읽는다 — 그 안의 오래된 방송을 다시 건드리면 안 된다."""
    monkeypatch.setitem(CFG, "press_lookback_days", 45)
    seen = {}

    def events(since, until):
        seen["days"] = (press.now - since).days
        return [ev("old", "KBS1-R 전격시사", "2026-10-20T07:30:00+09:00", "2026-10-20T08:00:00+09:00"),
                ev("oldu", "OBS 뉴스 오늘 출연", "2026-10-20T09:00:00+09:00", "2026-10-20T10:00:00+09:00")]

    press.events = events
    out = run_once(press)
    assert seen["days"] == 45 and out["counts"]["airings"] == 0 and out["counts"]["unknown"] == 0 and press.sent == []


def test_backfill_rests_when_captions_keep_getting_blocked(old):
    """유튜브의 막힘은 몇 분씩 뭉친다. 막혔는데 쉬지 않고 다음 방송을 두드리면 한 번의 실행이 통째로 헛돈다(2026-12-01 소급 실측)."""
    old.events = lambda a, b: [ev(f"o{i}", "KBS1-R 전격시사", f"2025-03-{10 + i}T07:30:00+09:00", f"2025-03-{10 + i}T08:00:00+09:00")
                               for i in range(4)]
    old.search = lambda ch, q, after=None, before=None: [] if after is not None else [
        Video(f"v{i}", "[전격시사] 이준석 의원", datetime(2025, 3, 10 + i, 8, 10, tzinfo=KST), ch, 1450) for i in range(4)]
    old.durations = _lengths({f"v{i}": 1450 for i in range(4)})
    old.caption = raises(CaptionBlocked)
    rests = []
    old.sleep = rests.append
    assert backfill(old)["counts"]["waiting"] == 4
    assert rests == [120, 240, 300]                             # 첫 막힘 뒤부터, 길어지되 5분까지


def test_regular_run_does_not_rest(deps):
    deps.caption = raises(CaptionBlocked)
    rests = []
    deps.sleep = rests.append
    run_once(deps)
    assert rests == []


def test_regular_run_waits_three_weeks_for_a_recorded_show(press, monkeypatch):
    """녹화 방송은 방영까지 2주가 넘게 걸리기도 한다 — 예약 실행이 14일째에 버리거나 13일째에 포기하면 안 된다."""
    monkeypatch.setitem(CFG, "press_lookback_days", 45)
    press.events = lambda a, b: [ev("r", "[TV조선-청년내일] (4시반 도착)", "2026-11-12T16:30:00+09:00", "2026-11-12T17:30:00+09:00")]
    press.uploads = lambda ch, since: []
    press.now = datetime(2026, 11, 29, 10, 20, tzinfo=KST)    # 17일째
    out = run_once(press)
    assert out["counts"]["airings"] == 1 and out["counts"]["waiting"] == 1 and press.sent == []
    press.now = datetime(2026, 12, 3, 18, 20, tzinfo=KST)     # 녹화 21일 뒤의 첫 실행 — 이제 그만둔다
    run_once(press)
    assert len(press.sent) == 1 and "찾지 못했습니다" in press.sent[0]


def test_video_on_the_members_own_channel_needs_no_name_in_captions(deps, monkeypatch):
    """의원 채널의 대담 영상은 자막에 이름이 안 나올 수 있다 — 상대가 '대표님'이라고만 부른다(2026-09-11 전인구 대담)."""
    own = "UC1BidQrI74hWSIN3EMdvTVQ"
    monkeypatch.setitem(CFG, "member_channel", own)
    deps.uploads = lambda ch, since: [Video("own", "[전격시사] 이준석 대담", datetime(2026, 11, 12, 7, 58, tzinfo=KST), own)]
    deps.durations = _lengths({"own": 1450})
    deps.caption = lambda vid: Caption(vid, "제목", "이준석", own, 1450, ((0, "대표님 안녕하세요."), (2000, "네 안녕하세요.")))
    assert run_once(deps)["counts"]["saved"] == 1
