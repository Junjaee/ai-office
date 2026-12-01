"""방송 출연 기록 — 유튜브 자동 자막을 Cloudflare Worker 경로(/api/caption)로 받는다.

GitHub 서버에서 유튜브를 직접 부르면 막힌다. Worker 에서도 절반쯤은 막혀서(503 blocked) 간격을 두고 다시 부른다.
공개 저장소라 예외 문구에 주소·열쇠·영상 id 를 싣지 않는다.
설계: docs/superpowers/specs/2026-12-01-방송-출연-기록-design.md (3.1절 · 5.3절), Worker 쪽은 worker/caption.ts
"""
from __future__ import annotations

import time
from dataclasses import dataclass

import requests

Segments = tuple[tuple[int, str], ...]      # (시작 ms, 글)


@dataclass(frozen=True)
class Caption:
    video_id: str
    title: str
    author: str
    channel_id: str
    length_sec: int
    segments: Segments

    @property
    def text(self) -> str:
        """조각을 공백으로 이은 글."""
        return " ".join(t for _, t in self.segments)


class CaptionBlocked(RuntimeError):
    """유튜브가 이번에는 막았다 — 다음 실행에서 다시."""


class NoCaptions(RuntimeError):
    """영상은 있는데 자막이 아직 없다 — 다음 실행에서 다시."""


class CaptionError(RuntimeError):
    """그 밖의 실패(열쇠 틀림·잘못된 요청·응답 모양 이상). 메시지는 상태 코드나 오류 종류만."""


def fetch_caption(base: str, token: str, video_id: str, session, tries: int = 5, wait: float = 4.0,
                  sleep=time.sleep) -> Caption:
    """자막을 받는다. 503 이면 wait 초 쉬고 tries 번까지 다시 부른다."""
    for attempt in range(tries):
        try:
            res = session.get(f"{base.rstrip('/')}/api/caption", params={"v": video_id},
                              headers={"X-Caption-Token": token}, timeout=60)
        except requests.RequestException as exc:
            raise CaptionError(f"연결 실패 ({type(exc).__name__})") from None   # 원래 문구에는 주소가 들어 있다
        if res.status_code == 503:
            if attempt < tries - 1:
                sleep(wait)
            continue
        if res.status_code == 404:
            raise NoCaptions("자막 없음")
        if res.status_code != 200:
            raise CaptionError(f"HTTP {res.status_code}")
        try:
            body = res.json()
            segments = tuple((int(ms), str(text)) for ms, text in body.get("segments") or [])
        except (ValueError, TypeError, AttributeError):
            raise CaptionError("응답 모양 이상") from None
        if not segments:
            raise NoCaptions("자막 없음")
        return Caption(video_id=video_id, title=str(body.get("title") or ""), author=str(body.get("author") or ""),
                       channel_id=str(body.get("channelId") or ""), length_sec=int(body.get("lengthSeconds") or 0),
                       segments=segments)
    raise CaptionBlocked("막힘")
