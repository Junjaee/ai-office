"""방송 출연 기록 — 지면 인터뷰(신문·잡지)의 기사를 찾아 본문을 받는다.

캘린더에 "한겨레 인터뷰"처럼 적힌 일정이 끝나면, 구글 뉴스에서 그 매체가 그 뒤에 낸 의원 기사를 찾아
원문 주소를 풀고 본문을 받는다. 열쇠가 필요 없는 공개 RSS 다(기사 수집 자동화 `news` 와 같은 창구).

**지난 기사는 못 찾는다.** 구글 뉴스는 날짜를 지정한 검색(after:/before:)에 최근 1년 것도 절반 이하만 주고,
열두 번쯤 부르면 막는다(2026-12-01 실측). 그래서 "방금 나온 기사"만 찾는다(when:Nd) — 사용자 결정 2026-12-01.

공개 저장소라 예외 문구에 주소·기사 제목을 싣지 않는다.
설계: docs/superpowers/specs/2026-12-01-방송-출연-기록-design.md (12.2절)
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime
from email.utils import parsedate_to_datetime
from urllib.parse import quote, urlparse
from xml.etree import ElementTree

import requests
from bs4 import BeautifulSoup
from bs4.element import Comment, NavigableString

from broadcast_calendar import KST, Airing
from broadcast_programs import norm

RSS = "https://news.google.com/rss/search"
ARTICLES = "https://news.google.com/rss/articles"
BATCH = "https://news.google.com/_/DotsSplashUi/data/batchexecute"
USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/128.0 Safari/537.36")
WORD = "인터뷰"
ARTICLE = "기사.md"
_INLINE = {"span", "strong", "b", "em", "i", "u", "a", "font", "mark", "sub", "sup"}
_NOISE = ["script", "style", "nav", "header", "footer", "aside", "form", "figure", "iframe", "button", "noscript"]


@dataclass(frozen=True)
class Found:
    title: str            # 기사 제목(끝의 " - 매체"는 뗀다). 드라이브·텔레그램에만 쓴다
    source: str           # 매체 이름
    published: datetime   # KST
    link: str             # 구글 뉴스 주소(원문 주소는 resolve 로 푼다)


class PressError(RuntimeError):
    """구글 뉴스나 기사 누리집 호출 실패. 메시지에는 상태 코드나 오류 종류만 담는다."""


def _get(session, url: str, what: str, **kw):
    try:
        return session.get(url, timeout=25, **kw)
    except requests.RequestException as exc:
        raise PressError(f"{what} 연결 실패 ({type(exc).__name__})") from None


def parse_rss(xml: bytes | str) -> list[Found]:
    """구글 뉴스 RSS → 기사들. 피드가 아니면(동의 화면·차단 안내) PressError."""
    try:
        root = ElementTree.fromstring(xml)
    except ElementTree.ParseError:
        raise PressError("구글 뉴스 막힘") from None
    if root.tag != "rss":
        raise PressError("구글 뉴스 막힘")
    out: list[Found] = []
    for it in root.iter("item"):
        source = (it.findtext("source") or "").strip()
        title = " ".join((it.findtext("title") or "").split())
        tail = f" - {source}"
        while source and title.endswith(tail) and len(title) > len(tail):
            title = title[: -len(tail)].strip()
        try:
            published = parsedate_to_datetime(it.findtext("pubDate") or "").astimezone(KST)
        except (TypeError, ValueError):
            continue
        if title and it.findtext("link"):
            out.append(Found(title, source, published, it.findtext("link").strip()))
    return out


def search(query: str, session) -> list[Found]:
    res = _get(session, f"{RSS}?q={quote(query)}&hl=ko&gl=KR&ceid=KR:ko", "구글 뉴스")
    if res.status_code != 200:
        raise PressError(f"구글 뉴스 HTTP {res.status_code}")
    return parse_rss(res.content)


def pick(found: list[Found], airing: Airing, member: str) -> list[Found]:
    """그 인터뷰의 기사일 수 있는 것: 그 매체가, 인터뷰 뒤에 냈고, 제목에 의원 이름이 있는 것.

    제목에 '인터뷰'가 든 것을 먼저, 그다음 일찍 나온 것부터. 본문까지 보고 가리는 것은 부르는 쪽이 한다.
    """
    names = [norm(s) for s in airing.program.sources]
    kept = [f for f in found if member in f.title and f.published >= airing.start
            and any(n and n in norm(f.source) for n in names)]
    return sorted(kept, key=lambda f: (WORD not in f.title, f.published))


def resolve(link: str, session) -> str:
    """구글 뉴스 주소 → 원문 주소. 구글이 기사 쪽에 심어 둔 서명·시각을 읽어 되묻는다."""
    gid = urlparse(link).path.rsplit("/", 1)[-1]
    page = _get(session, f"{ARTICLES}/{gid}", "구글 뉴스").text
    sig, ts = re.search(r'data-n-a-sg="([^"]+)"', page), re.search(r'data-n-a-ts="(\d+)"', page)
    if not sig or not ts:
        raise PressError("원문 주소 못 풂")
    inner = json.dumps(["garturlreq", [["X", "X", ["X", "X"], None, None, 1, 1, "US:en", None, 1, None, None, None, None,
                                        None, 0, 1], "X", "X", 1, [1, 1, 1], 1, 1, None, 0, 0, None, 0],
                        gid, int(ts.group(1)), sig.group(1)])
    try:
        res = session.post(BATCH, data="f.req=" + quote(json.dumps([[["Fbv4je", inner, None, "generic"]]])),
                           headers={"Content-Type": "application/x-www-form-urlencoded;charset=UTF-8"}, timeout=25)
        url = json.loads(json.loads(res.text.split("\n\n", 1)[1])[0][2])[1]
    except requests.RequestException as exc:
        raise PressError(f"구글 뉴스 연결 실패 ({type(exc).__name__})") from None
    except (ValueError, IndexError, TypeError):
        raise PressError("원문 주소 못 풂") from None
    if not isinstance(url, str) or not url.startswith("http"):
        raise PressError("원문 주소 못 풂")
    return url


def _paragraphs(el) -> list[str]:
    """그 덩어리가 '직접' 품은 글: <p> 자식과, 줄바꿈으로 나뉜 맨글(굵은 글씨·링크는 이어 붙인다)."""
    paras: list[str] = []
    cur: list[str] = []

    def flush() -> None:
        text = " ".join(" ".join(cur).split())
        cur.clear()
        if text:
            paras.append(text)

    for child in el.children:
        if isinstance(child, Comment):
            continue
        if isinstance(child, NavigableString):
            cur.append(str(child))
        elif child.name in _INLINE:
            cur.append(child.get_text(" ", strip=True))
        elif child.name == "p":
            flush()
            cur.append(child.get_text(" ", strip=True))
            flush()
        else:                               # <br>·<div>·<table> … 문단이 끊긴다
            flush()
    flush()
    return paras


def body_text(html: str) -> str:
    """기사 본문. 메뉴·광고·댓글을 걷어내고, 직접 품은 글이 가장 많은 덩어리를 본문으로 본다.

    # ponytail: 매체마다 다른 틀을 따로 외우지 않는 어림셈이다. 본문이 여러 덩어리로 쪼개진 매체에서는 일부만 받는다
    #           (부르는 쪽이 600자 미만은 버린다). 그런 매체가 늘면 trafilatura 를 쓴다.
    """
    soup = BeautifulSoup(html, "lxml")
    for tag in soup(_NOISE):
        tag.decompose()
    best: list[str] = []
    for el in soup.find_all(["article", "div", "section", "td"]):
        paras = _paragraphs(el)
        if sum(map(len, paras)) > sum(map(len, best)):
            best = paras
    return "\n\n".join(best)


def fetch(link: str, session) -> tuple[str, str]:
    """구글 뉴스 주소 → (원문 주소, 본문)."""
    url = resolve(link, session)
    res = _get(session, url, "기사")
    if res.status_code != 200:
        raise PressError(f"기사 HTTP {res.status_code}")
    if (res.encoding or "").lower() in ("", "iso-8859-1"):      # 글자판을 안 알려 주는 누리집 — 내용으로 짐작한다
        res.encoding = res.apparent_encoding
    return url, body_text(res.text)


def article_md(airing: Airing, found: Found, url: str, text: str, saved_at: datetime) -> str:
    """기사.md — 어느 매체의 어느 기사인지와 본문."""
    return "\n".join([
        f"# {found.title}", "",
        f"- 매체: {found.source}",
        f"- 기사: {url}",
        f"- 기사가 나온 때: {found.published:%Y-%m-%d %H:%M}",
        f"- 인터뷰한 날: {airing.start:%Y-%m-%d} (캘린더 일정: {airing.title})",
        f"- 저장한 때: {saved_at:%Y-%m-%d %H:%M}", "",
        "> 기계가 고른 기사입니다. 그 인터뷰의 기사가 아니면 알려 주세요.", "",
        text, "",
    ])
