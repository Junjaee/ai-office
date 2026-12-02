"""구글 드라이브 도구 — 끊긴 연결에서 다시 부르는지. 가짜 서비스, 네트워크 없음."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from google_drive import DriveClient  # noqa: E402


class Call:
    def __init__(self, log, name, result):
        self.log, self.name, self.result = log, name, result

    def execute(self, **kw):
        self.log.append((self.name, kw.get("num_retries", 0)))
        return self.result


class Files:
    def __init__(self, log):
        self.log = log

    def list(self, **kw):
        return Call(self.log, "list", {"files": [{"id": "F"}]})

    def update(self, **kw):
        return Call(self.log, "update", {"id": "F"})

    def create(self, **kw):
        return Call(self.log, "create", {"id": "N"})

    def get_media(self, **kw):
        return Call(self.log, "get_media", b"x")


class Service:
    def __init__(self):
        self.log = []

    def files(self):
        return Files(self.log)


def test_calls_that_are_safe_to_repeat_are_retried():
    """몇 시간 도는 실행에서는 쉬는 사이 연결이 끊긴다 — 5시간 소급이 맨 끝의 기록 저장에서 BrokenPipeError 로 죽었다(2026-12-01).
    다시 불러도 결과가 같은 호출(찾기·덮어쓰기·내려받기)은 다시 부른다. 새로 만드는 호출은 두 번 만들 수 있어 그대로 둔다."""
    svc = Service()
    d = DriveClient(svc)
    d.find("P", "이름")
    d.upload("P", "이름", b"x", "text/plain", file_id="F")
    d.download("F")
    d.create_folder("P", "새 폴더")
    d.upload("P", "새 파일", b"x", "text/plain")
    assert svc.log == [("list", 3), ("update", 3), ("get_media", 3), ("create", 0), ("create", 0)]
