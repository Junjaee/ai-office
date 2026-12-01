"""방송 출연 기록 — 프로그램 목록(programs.yaml)과, 캘린더 일정 제목이 방송인지 가리는 규칙.

순수 함수만 있다(네트워크 없음). 자료형 Program·Rules 는 이 자동화의 다른 모듈이 함께 쓴다.
설계: docs/superpowers/specs/2026-12-01-방송-출연-기록-design.md (5.2절 ①)
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import yaml


@dataclass(frozen=True)
class Program:
    name: str                    # 폴더·알림에 쓰는 이름. 예 "KBS 전격시사"
    aliases: tuple[str, ...]     # 제목에서 찾을 낱말
    channels: tuple[str, ...]    # 공식 유튜브 채널 id (UC…)
    recorded: bool = False       # 녹화 프로그램
    kind: str = "broadcast"      # "press" = 지면 인터뷰(신문·잡지) — 영상이 아니라 기사를 찾는다
    sources: tuple[str, ...] = ()  # press: 구글 뉴스에 나오는 매체 이름
    days: int = 0                # press: 기사를 며칠 기다리나


@dataclass(frozen=True)
class Rules:
    programs: tuple[Program, ...]
    media_words: tuple[str, ...]      # 방송사·방송을 뜻하는 낱말
    not_media_words: tuple[str, ...]  # 방송이 아닌 일정의 낱말
    cancel_words: tuple[str, ...]     # 취소·연기
    press: tuple[Program, ...] = ()   # 신문·잡지 — 제목에 매체 이름과 press_word 가 함께 있으면 지면 인터뷰
    press_word: str = "인터뷰"


def norm(text: str) -> str:
    """소문자로, 한글·영문·숫자만 남긴다. 캘린더 제목은 띄어쓰기·기호·대소문자가 제각각이다."""
    return re.sub(r"[^0-9a-z가-힣]", "", (text or "").lower())


def load_rules(path: str | Path) -> Rules:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    programs = tuple(
        Program(name=p["name"], aliases=tuple(p.get("aliases") or ()), channels=tuple(p.get("channels") or ()),
                recorded=bool(p.get("recorded", False)))
        for p in data.get("programs") or []
    )
    press = tuple(
        Program(name=f'{p["name"]} 인터뷰', aliases=tuple(p.get("aliases") or (p["name"],)), channels=(), kind="press",
                sources=tuple(p.get("sources") or (p["name"],)), days=int(p.get("days", 14)))
        for p in data.get("press") or []
    )
    return Rules(programs=programs, media_words=tuple(data.get("media_words") or ()),
                 not_media_words=tuple(data.get("not_media_words") or ()),
                 cancel_words=tuple(data.get("cancel_words") or ()), press=press)


def _has(title: str, words: tuple[str, ...]) -> bool:
    return any(norm(w) and norm(w) in title for w in words)


def _cancelled(title: str, words: tuple[str, ...]) -> bool:
    """취소·연기 낱말이 한 낱말의 머리나 꼬리에 있나("잠정 연기)", "방송취소").

    제목을 붙여 놓고 찾으면 "출연 기사 배차"가 '연기'로 읽혀, 진짜 방송이 알림도 없이 빠진다(검토 2026-12-01).
    """
    tokens = re.sub(r"[^0-9a-z가-힣]+", " ", (title or "").lower()).split()
    return any(tok.startswith(w) or tok.endswith(w) for tok in tokens for w in words if w)


def classify(title: str, rules: Rules) -> Program | Literal["unknown"] | None:
    """일정 제목 → 그 프로그램 / "unknown"(방송 같은데 목록에 없음) / None(방송 아님)."""
    t = norm(title)
    if not t or _cancelled(title, rules.cancel_words):
        return None
    # 방송 프로그램이 먼저다("동아일보 <법정모독> 인터뷰"는 유튜브 방송). 그다음 지면 인터뷰 — 매체 이름만으로는
    # 식사·행사 일정까지 걸리므로 '인터뷰'가 함께 적힌 것만.
    groups = [rules.programs] + ([rules.press] if norm(rules.press_word) in t else [])
    for group in groups:
        best: tuple[int, Program] | None = None
        for p in group:
            for alias in p.aliases:
                a = norm(alias)
                if a and a in t and (best is None or len(a) > best[0]):
                    best = (len(a), p)                 # 여럿이 맞으면 가장 긴 별칭이 맞은 것
        if best:
            return best[1]
    if _has(t, rules.media_words) and not _has(t, rules.not_media_words):
        return "unknown"
    return None
