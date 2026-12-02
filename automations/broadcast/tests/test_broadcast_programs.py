"""방송 출연 기록 — 캘린더 제목에서 방송 일정을 가려낸다. 실제 캘린더에 적힌 꼴로 시험한다."""
import re
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from broadcast_programs import classify, load_rules, norm  # noqa: E402

RULES = load_rules(HERE.parent / "programs.yaml")


@pytest.mark.parametrize("title,name", [
    ("7:20 도착) mbc 시선집중", "MBC 시선집중"),
    ("[방송] 박성태 뉴스쇼 - 7시50분 목동 CBS", "CBS 뉴스쇼"),
    ("KBS1-R 전격시사", "KBS 전격시사"),
    (" 전화인터뷰) SBS 김태현의 뉴스쇼 ", "SBS 김태현의 정치쇼"),     # 캘린더 오기 — '뉴스쇼'만 보고 CBS 로 갔었다(2026-12-02)
    (" 7:20 도착) KBS1-R <전격시사>", "KBS 전격시사"),
    ("전화인터뷰) KBS1-R <전격시사>", "KBS 전격시사"),
    ("7:20 도착) YTN-R 장성철의 뉴스명당", "YTN 뉴스명당"),
    ("8:15 도착) 채널A-Y <라디오쇼 정치시그널>", "채널A 정치시그널"),
    ("16시 도착) KBS1 사사건건", "KBS 사사건건"),
    ("[TV조선-청년내일] (4시반 조선일보 미술관 로비 도착)", "TV조선 청년내일"),
    ("21:40 도착) 국회방송 <정관용 정책토론> 이재숙 작가 방송", "국회방송 정관용 정책토론"),
    ("9:45 도착) 중앙일보 불편한 여의도 유튜브 출연", "중앙일보 불편한 여의도"),
])
def test_known_program(title, name):
    assert classify(title, RULES).name == name


@pytest.mark.parametrize("title", [
    "KBS 만찬", "CBS 국회반장 오찬", "(오찬) 꾸미 - SBS BIZ 외 2명",
    "월간 중앙 창간 기념식", "제14회 TV CHOSUN 글로벌 리더스 포럼",        # "월간 중앙 신년호 인터뷰"는 3단계부터 지면 인터뷰다
    "뉴스테이 토론회", "재경위 전체회의", "김동현 면담", "",
])
def test_not_broadcast(title):
    assert classify(title, RULES) is None


def test_unknown_broadcast_is_flagged():
    assert classify("9:50 도착) OBS 뉴스 오늘 출연", RULES) == "unknown"


def test_cancelled_is_not_broadcast():                       # Review Focus 1
    assert classify("잠정 연기)9:50도착) 티비조선 강펀치(한 시간 단독 인터뷰)", RULES) is None
    assert classify("[취소] KBS1-R 전격시사", RULES) is None


def test_recorded_flag():
    assert classify("[TV조선-청년내일]", RULES).recorded is True
    assert classify("KBS1-R 전격시사", RULES).recorded is False


def test_every_program_has_channel():
    assert len(RULES.programs) >= 8
    for p in RULES.programs:
        assert p.channels and all(re.fullmatch(r"UC[\w-]{22}", c) for c in p.channels), p.name
        assert len(p.aliases) >= 1


def test_norm_ignores_case_spaces_and_marks():
    assert norm(" 7:20 도착) KBS1-R <전격시사>") == "720도착kbs1r전격시사"


@pytest.mark.parametrize("title,name", [
    ("[방송] 뉴스쇼 출연 - 기사 배차 7시", "CBS 뉴스쇼"),          # "출연 기사" 를 붙여 읽으면 '연기'가 된다
    ("MBC 시선집중 출연 기념", "MBC 시선집중"),
])
def test_cancel_word_is_not_found_across_words(title, name):   # 검토 I3 — 진짜 방송이 알림 없이 빠졌다
    assert classify(title, RULES).name == name


def test_cancel_word_glued_to_other_words_still_counts():
    assert classify("KBS1-R 전격시사 방송취소", RULES) is None


# ───────── 지면 인터뷰 (3단계) ─────────

@pytest.mark.parametrize("title,name", [
    ("한겨레 인터뷰(2차례 일정 조정)", "한겨레 인터뷰"),
    ("한겨례 인터뷰", "한겨레 인터뷰"),
    ("한국경제신문 인터뷰", "한국경제 인터뷰"),
    ("매경닷컴  인터뷰", "매일경제 인터뷰"),
    ("월간중앙 인터뷰 (530호 진행예정)", "월간중앙 인터뷰"),
    ("월간 중앙 신년호 인터뷰", "월간중앙 인터뷰"),
    ("김동민 경기일보 기자 인터뷰", "경기일보 인터뷰"),
])
def test_press_interview(title, name):
    got = classify(title, RULES)
    assert got.name == name and got.kind == "press" and got.channels == ()


@pytest.mark.parametrize("title", ["조선일보 편집국장 만찬", "중앙일보 창간 60주년 기념식", "한국경제 팀 티타임", "취소) 한겨레 인터뷰"])
def test_press_needs_the_word_interview(title):
    assert classify(title, RULES) is None


def test_program_wins_over_press():
    assert classify("9:30도착) 동아일보 <법정모독> 인터뷰", RULES).name == "동아일보 법정모독"
    assert classify("월간중앙 유튜브 영상 인터뷰", RULES).name == "월간중앙 유튜브"


def test_monthly_magazine_waits_longer():
    assert classify("신동아 인터뷰", RULES).days == 45 and classify("한겨레 인터뷰", RULES).days == 14
    assert all(p.days >= 14 and p.sources for p in RULES.press)


def test_pre_meeting_is_not_a_broadcast():
    """제작진과의 사전 미팅은 방송되지 않는다 — 영상을 찾을 일도, '못 받음'으로 셀 일도 없다."""
    assert classify("가보자go! 의원님 사전 미팅", RULES) is None
    assert classify("가보자GO! 녹화(의원님! 아파트에 오후 3시 30분 전 도착 요망)", RULES).name == "MBN 가보자GO"


def test_jeon_ingu_is_also_looked_for_on_the_members_channel():
    """전인구 대담은 의원 본인 채널에 올라왔다(2026-09-11)."""
    p = classify("[컨텐츠 제작] 유튜버 전인구 샌드위치 점심(여의도 공원 등)", RULES)
    assert "UC1BidQrI74hWSIN3EMdvTVQ" in p.channels
