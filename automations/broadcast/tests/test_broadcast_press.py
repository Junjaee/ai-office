"""방송 출연 기록 — 지면 인터뷰 기사 찾기·본문 받기. 가짜 세션, 네트워크 없음."""
import json
import sys
from datetime import datetime
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from broadcast_calendar import KST, Airing  # noqa: E402
from broadcast_press import Found, PressError, article_md, body_text, fetch, parse_rss, pick, resolve, search  # noqa: E402
from broadcast_programs import Program  # noqa: E402

HANI = Program("한겨레 인터뷰", ("한겨레",), (), kind="press", sources=("한겨레",), days=14)
AIR = Airing("p", "한겨레 인터뷰", datetime(2026, 11, 10, 14, 0, tzinfo=KST), datetime(2026, 11, 10, 15, 0, tzinfo=KST), HANI)


def f(title, source="한겨레", day=11, link="L"):
    return Found(title, source, datetime(2026, 11, day, 9, 0, tzinfo=KST), link)


RSS = """<?xml version="1.0"?><rss><channel>
<item><title>[인터뷰] 이준석 "개혁은 지금부터" - 한겨레</title><link>https://news.google.com/rss/articles/AAA?oc=5</link>
<pubDate>Wed, 11 Nov 2026 00:00:00 GMT</pubDate><source url="https://www.hani.co.kr">한겨레</source></item>
<item><title>제목만 있는 기사</title><link>https://news.google.com/rss/articles/BBB</link></item>
</channel></rss>"""


def test_parse_rss_reads_title_source_time_and_strips_the_outlet_tail():
    got = parse_rss(RSS)
    assert got[0] == Found('[인터뷰] 이준석 "개혁은 지금부터"', "한겨레", datetime(2026, 11, 11, 9, 0, tzinfo=KST),
                           "https://news.google.com/rss/articles/AAA?oc=5")
    assert len(got) == 1                                        # 발행 시각이 없는 것은 버린다


def test_pick_keeps_that_outlet_after_the_interview_with_the_name():
    found = [f("이준석 단독 인터뷰", day=12, link="b"), f("이준석 “…”", source="조선일보"), f("이준석 “…”", day=9),
             f("다른 사람 인터뷰"), f("이준석 “개혁은 지금부터”", day=11, link="a")]
    assert [x.link for x in pick(found, AIR, "이준석")] == ["b", "a"]        # 제목에 '인터뷰'가 든 것 먼저, 그다음 이른 것


def test_pick_matches_source_loosely():
    assert pick([f("이준석 …", source="한겨레 신문")], AIR, "이준석")           # 매체 이름에 덧붙은 말이 있어도
    assert not pick([f("이준석 …", source="한겨레21")], Airing("p", "", AIR.start, AIR.end, Program(
        "신동아 인터뷰", ("신동아",), (), kind="press", sources=("신동아",), days=45)), "이준석")


def test_body_text_takes_the_biggest_block_of_paragraphs():
    html = """<html><body><nav><p>메뉴 메뉴 메뉴</p></nav>
    <div class="side"><p>많이 본 기사</p></div>
    <div id="article"><p>이준석 의원은 본지와의 인터뷰에서 이렇게 말했다.</p><p>둘째 문단이다.</p><script>x()</script></div>
    <footer><p>저작권 안내</p></footer></body></html>"""
    assert body_text(html) == "이준석 의원은 본지와의 인터뷰에서 이렇게 말했다.\n\n둘째 문단이다."


def test_body_text_reads_text_split_by_line_breaks():
    html = "<div><div id='a'>첫 문단이다.<br><br>둘째 문단이다.<br>셋째.</div><div><p>짧음</p></div></div>"
    assert body_text(html) == "첫 문단이다.\n\n둘째 문단이다.\n\n셋째."


class Res:
    def __init__(self, text="", status=200, url="", encoding="utf-8"):
        self.text, self.status_code, self.url, self.encoding, self.apparent_encoding = text, status, url, encoding, encoding
        self.content = text.encode("utf-8")


class Session:
    """부른 순서대로 기록하고, 준비한 답을 차례로 준다."""

    def __init__(self, *answers):
        self.answers, self.calls = list(answers), []

    def get(self, url, **kw):
        self.calls.append(("GET", url))
        return self.answers.pop(0)

    def post(self, url, **kw):
        self.calls.append(("POST", url, kw.get("data", "")))
        return self.answers.pop(0)


BATCH = ")]}'\n\n" + json.dumps([["wrb.fr", "Fbv4je", json.dumps(["garturlres", "https://www.hani.co.kr/arti/1.html", 1])]])


def test_resolve_turns_a_google_link_into_the_article_address():
    s = Session(Res('<c-wiz><div data-n-a-sg="SIG" data-n-a-ts="1700000000"></div></c-wiz>'), Res(BATCH))
    assert resolve("https://news.google.com/rss/articles/AAA?oc=5", s) == "https://www.hani.co.kr/arti/1.html"
    assert s.calls[0] == ("GET", "https://news.google.com/rss/articles/AAA") and "AAA" in s.calls[1][2] and "SIG" in s.calls[1][2]


def test_resolve_fails_quietly_when_google_changes_the_page():
    with pytest.raises(PressError) as e:
        resolve("https://news.google.com/rss/articles/AAA", Session(Res("<html>동의 화면</html>")))
    assert "AAA" not in str(e.value)


def test_fetch_returns_address_and_body():
    page = "<div><p>" + "이준석 의원 인터뷰 본문. " * 60 + "</p></div>"
    s = Session(Res('<div data-n-a-sg="S" data-n-a-ts="1"></div>'), Res(BATCH), Res(page))
    url, text = fetch("https://news.google.com/rss/articles/AAA", s)
    assert url == "https://www.hani.co.kr/arti/1.html" and text.startswith("이준석 의원 인터뷰 본문.")


def test_search_says_blocked_when_google_does_not_answer_with_a_feed():
    with pytest.raises(PressError):
        search("이준석 한겨레 when:3d", Session(Res("<html>unusual traffic</html>")))
    with pytest.raises(PressError):
        search("이준석 한겨레 when:3d", Session(Res("", status=429)))


def test_article_md_has_source_address_and_body():
    md = article_md(AIR, f('[인터뷰] 이준석 "개혁은 지금부터"'), "https://www.hani.co.kr/arti/1.html", "첫 문단.\n\n둘째 문단.",
                    datetime(2026, 11, 12, 10, 20, tzinfo=KST))
    assert md.startswith('# [인터뷰] 이준석 "개혁은 지금부터"\n')
    assert "- 매체: 한겨레" in md and "- 기사: https://www.hani.co.kr/arti/1.html" in md and "- 인터뷰한 날: 2026-11-10" in md
    assert md.rstrip().endswith("첫 문단.\n\n둘째 문단.")
