"""방송 출연 기록 — 공식 창구로 영상 목록·길이를 받고 그 방송의 영상을 고른다. 가짜 세션, 네트워크 없음."""
import sys
from datetime import datetime
from pathlib import Path

import pytest
import requests

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from broadcast_calendar import KST, Airing  # noqa: E402
from broadcast_programs import Program  # noqa: E402
from broadcast_youtube import Video, YoutubeError, candidates, durations, rank, uploads, window  # noqa: E402

KBS = "UCMLJc_D3jgFcS_48G7i4V0A"


def dt(month, day, hour, minute):
    return datetime(2026, month, day, hour, minute, tzinfo=KST)


AIR = Airing("a", "KBS1-R 전격시사", dt(11, 12, 7, 30), dt(11, 12, 8, 0), Program("KBS 전격시사", ("전격시사",), (KBS,)))
REC = Airing("r", "[TV조선-청년내일]", dt(8, 24, 16, 20), dt(8, 24, 17, 50),
             Program("TV조선 청년내일", ("청년내일",), ("UCxxxxxxxxxxxxxxxxxxxxxx",), recorded=True))


def v(id, title, published, sec=0):
    return Video(id, title, published, KBS, sec)


def page(items, next=None):
    """playlistItems 응답 한 쪽. items = [(videoId, 제목, 게시 시각 ISO)]"""
    body = {"items": [{"snippet": {"title": t, "publishedAt": "2000-01-01T00:00:00Z", "resourceId": {"videoId": i}},
                       "contentDetails": {"videoId": i, "videoPublishedAt": at}} for i, t, at in items]}
    if next:
        body["nextPageToken"] = next
    return body


class Resp:
    def __init__(self, status, body):
        self.status_code, self._body = status, body

    def json(self):
        return self._body


class FakeSession:
    def __init__(self, pages=None, videos=None, status=200, error=None):
        self.pages, self.videos, self.status, self.error, self.calls = list(pages or []), videos or {}, status, error, []

    def get(self, url, params=None, timeout=None):
        self.calls.append({"url": url, "params": dict(params or {})})
        if self.error:
            raise self.error
        if self.status != 200:
            return Resp(self.status, {"error": {"message": "quotaExceeded"}})
        if url.endswith("/videos"):
            ids = params["id"].split(",")
            return Resp(200, {"items": [{"id": i, "contentDetails": {"duration": self.videos[i]}} for i in ids if i in self.videos]})
        return Resp(200, self.pages[len([c for c in self.calls if c["url"].endswith("/playlistItems")]) - 1])


def test_window_live_starts_at_midnight_of_the_day():        # 생중계 영상은 게시 시각이 일정 시작보다 이를 수 있다
    assert window(AIR) == (dt(11, 12, 0, 0), dt(11, 15, 7, 30))


def test_window_recorded_is_three_weeks_after_recording():
    """가보자GO 는 녹화 15일 뒤에 방영됐다 — 2주만 보다가 하루 차이로 놓쳤다(2026-12-02)."""
    assert window(REC) == (dt(8, 24, 16, 20), dt(9, 14, 16, 20))


def test_candidates_need_date_name_and_unused():
    vids = [v("main", "[전격시사] “…” -이준석 개혁신당 의원", dt(11, 12, 7, 58)),
            v("yday", "[전격시사] “…” -이준석 개혁신당 의원", dt(11, 11, 8, 0)),        # 전날
            v("other", "[전격시사] “…” -다른 의원", dt(11, 12, 8, 30)),                # 이름 없음
            v("late", "[전격시사] 이준석 …", dt(11, 16, 9, 0))]                        # 3일 넘음
    assert [x.video_id for x in candidates(AIR, vids, "이준석", set())] == ["main"]


def test_live_stream_published_before_the_slot_still_counts():
    vids = [v("full", "[FULL] 뉴스명당ㅣ이준석 인터뷰", dt(11, 12, 7, 15))]             # 프로그램 시작(07:15) < 일정 시작(07:30)
    assert [x.video_id for x in candidates(AIR, vids, "이준석", set())] == ["full"]


def test_used_video_is_excluded():                           # Review Focus 4
    vids = [v("main", "이준석 …", dt(11, 12, 7, 58))]
    assert candidates(AIR, vids, "이준석", {"main"}) == []


def test_rank_drops_shorts_prefers_clip_then_longest():
    got = rank([v("short", "", dt(11, 12, 8, 5), 72), v("full", "", dt(11, 12, 9, 0), 6600),
                v("clip", "", dt(11, 12, 7, 58), 1450), v("clip2", "", dt(11, 12, 8, 1), 900)])
    assert [x.video_id for x in got] == ["clip", "clip2", "full"]


def test_rank_same_length_takes_the_earlier_upload():      # 같은 녹화를 두 번 올린 것 — 포기하지 않는다(소급 실측)
    got = rank([v("b", "", dt(11, 12, 8, 1), 1450), v("a", "", dt(11, 12, 8, 0), 1450)])
    assert [x.video_id for x in got] == ["a", "b"]


def test_rank_prefers_clips_published_on_the_airing_day():
    """다음 날 같은 프로그램에 올라온, 의원을 다룬 더 긴 영상이 그 방송의 기록이 되면 안 된다(2026-01-13 전격시사 실측)."""
    got = rank([v("nextday", "", dt(11, 13, 8, 38), 1701), v("real", "", dt(11, 12, 8, 0), 1566)], dt(11, 12, 7, 30))
    assert [x.video_id for x in got] == ["real", "nextday"]
    late = rank([v("nextday", "", dt(11, 13, 0, 20), 1701)], dt(11, 12, 23, 0))     # 당일 것이 없으면 그대로
    assert [x.video_id for x in late] == ["nextday"]


def test_rank_unknown_length_is_dropped():
    assert rank([v("a", "", dt(11, 12, 8, 0), 0)]) == []      # 길이를 못 받은 영상은 고르지 않는다


def test_uploads_reads_published_time_and_stops_when_page_is_old():
    s = FakeSession(pages=[page([("n1", "새 영상", "2026-11-11T22:58:00Z")], next="p2"),      # = KST 11-12 07:58
                           page([("o1", "옛 영상", "2026-11-01T00:00:00Z")], next="p3"),
                           page([("o2", "더 옛 영상", "2026-10-01T00:00:00Z")])])
    got = uploads(KBS, dt(11, 12, 0, 0), "KEY", s)
    assert [x.video_id for x in got] == ["n1", "o1"] and len(s.calls) == 2                    # 세 번째 쪽은 안 받는다
    assert got[0].published == dt(11, 12, 7, 58) and got[0].title == "새 영상" and got[0].channel_id == KBS
    assert s.calls[0]["params"]["playlistId"] == "UUMLJc_D3jgFcS_48G7i4V0A"
    assert s.calls[1]["params"]["pageToken"] == "p2"


def test_uploads_respects_max_pages():
    fresh = [page([(f"n{i}", "새 영상", "2026-11-12T01:00:00Z")], next=f"p{i}") for i in range(9)]
    s = FakeSession(pages=fresh)
    uploads(KBS, dt(11, 12, 0, 0), "KEY", s, max_pages=3)
    assert len(s.calls) == 3


def test_durations_parses_iso():
    got = durations([v("a", "", dt(11, 12, 8, 0)), v("b", "", dt(11, 12, 8, 0)), v("c", "", dt(11, 12, 8, 0)),
                     v("gone", "", dt(11, 12, 8, 0))], "KEY",
                    FakeSession(videos={"a": "PT24M10S", "b": "PT1H26M33S", "c": "PT55S"}))
    assert [x.length_sec for x in got] == [1450, 5193, 55, 0]                                 # 응답에 없는 영상은 0


def test_durations_asks_fifty_at_a_time():
    vids = [v(f"id{i}", "", dt(11, 12, 8, 0)) for i in range(120)]
    s = FakeSession(videos={})
    durations(vids, "KEY", s)
    assert [len(c["params"]["id"].split(",")) for c in s.calls] == [50, 50, 20]


def test_api_error_hides_key_and_url():
    with pytest.raises(YoutubeError) as e:
        uploads(KBS, dt(11, 12, 0, 0), "SECRETKEY", FakeSession(status=403))
    assert "SECRETKEY" not in str(e.value) and "googleapis" not in str(e.value) and "403" in str(e.value)


def test_connection_error_hides_key_and_url():
    boom = requests.ConnectionError("HTTPSConnectionPool(host='www.googleapis.com'): /youtube/v3/playlistItems?key=SECRETKEY")
    with pytest.raises(YoutubeError) as e:
        uploads(KBS, dt(11, 12, 0, 0), "SECRETKEY", FakeSession(error=boom))
    assert "SECRETKEY" not in str(e.value) and "googleapis" not in str(e.value)
    assert e.value.__cause__ is None and e.value.__suppress_context__                         # traceback 에도 원래 문구가 안 찍힌다


def test_uploads_keeps_paging_until_it_reaches_the_day():
    """많이 올리는 채널(하루 150개)은 방송 날에 닿으려면 수십 쪽을 넘겨야 한다 — 여섯 쪽에서 멈추면 못 찾는다(2026-12-01 실측)."""
    fresh = [page([(f"n{i}", "새 영상", "2026-11-20T01:00:00Z")], next=f"p{i}") for i in range(40)]
    target = page([("hit", "그날 영상", "2026-11-11T22:58:00Z")], next="older")
    old = page([("o1", "옛 영상", "2026-11-01T00:00:00Z")], next="more")
    s = FakeSession(pages=fresh + [target, old, page([("o2", "더 옛 영상", "2026-10-01T00:00:00Z")])])
    got = uploads(KBS, dt(11, 12, 0, 0), "KEY", s)
    assert "hit" in [x.video_id for x in got]
    assert len(s.calls) == 42                                                                 # 그날을 지난 쪽에서 멈춘다


def test_candidates_prefer_titles_naming_the_program():      # 검토 I4(c) — 같은 채널의 다른 코너가 의원을 다룬 영상
    vids = [v("panel", "이준석 발언 놓고 패널 공방", dt(11, 12, 9, 0)),
            v("main", "[전격시사] 인터뷰 -이준석 개혁신당 의원", dt(11, 12, 7, 58))]
    assert [x.video_id for x in candidates(AIR, vids, "이준석", set())] == ["main"]
    assert [x.video_id for x in candidates(AIR, vids[:1], "이준석", set())] == ["panel"]     # 이름 든 것이 없으면 지금처럼


def test_candidates_stop_before_the_next_airing_of_the_same_show():   # 검토 I4(b)
    vids = [v("next", "[전격시사] 이준석 …", dt(11, 14, 7, 58))]
    assert [x.video_id for x in candidates(AIR, vids, "이준석", set())] == ["next"]
    assert candidates(AIR, vids, "이준석", set(), before=dt(11, 14, 0, 0)) == []


def test_details_reads_title_time_and_length():
    class Res:
        status_code = 200

        def json(self):
            return {"items": [{"id": "abc", "snippet": {"title": "제목", "publishedAt": "2025-03-10T23:00:00Z", "channelId": KBS},
                               "contentDetails": {"duration": "PT24M10S"}}]}

    class Session:
        def get(self, url, params=None, timeout=None):
            return Res()

    from broadcast_youtube import details
    assert details(["abc"], "KEY", Session()) == [Video("abc", "제목", datetime(2025, 3, 11, 8, 0, tzinfo=KST), KBS, 1450)]
