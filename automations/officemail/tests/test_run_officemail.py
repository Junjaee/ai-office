"""run_officemail.py — 보고 규칙과 메일 한 묶음의 처리 순서. 지메일·텔레그램·AI 는 전부 가짜로 바꾼다."""
import base64
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import officemail_gmail as og  # noqa: E402
import run_officemail as mod  # noqa: E402
from officemail_rules import OfficeMail  # noqa: E402


@pytest.fixture
def cfg_file(tmp_path):
    p = tmp_path / "config.yaml"
    p.write_text('office_repo: "."\noffice_workspace: "assembly"\nnext_run: "새 메일이 오면"\ntasks: [sort, brief, file]\n',
                 encoding="utf-8")
    return str(p)


@pytest.fixture
def reports(monkeypatch):
    """report_status 를 가짜로 바꿔 호출 인자를 모은다 (git 을 건드리지 않음)."""
    calls = []
    monkeypatch.setattr(mod, "report_status", lambda repo, **kw: calls.append(kw) or True)
    return calls


# ── 뼈대: 보고 규칙 ──────────────────────────────────────────────────────────

def test_success_reports_tasks_and_counts(cfg_file, reports):
    def work(cfg, args, progress):
        return {"counts": {"sent": 2, "ignored": 1, "failed": 0}, "lines": ["새 메일 3통"],
                "tasks": {"sort": (True, "3통 분류"), "brief": (True, "알림 2건"), "file": (True, "라벨 3건")}}

    assert mod.run(["--config", cfg_file], work=work) == 0
    r = reports[0]
    assert r["ok"] is True
    assert [t["id"] for t in r["tasks"]] == ["sort", "brief", "file"]
    assert r["summary"].startswith("알림 2건, 무시 1건")
    assert r["workspace"] == "assembly"


def test_exception_reports_korean_failure(cfg_file, reports):
    def work(cfg, args, progress):
        raise RuntimeError("boom")

    assert mod.run(["--config", cfg_file], work=work) == 1
    assert reports[0]["ok"] is False
    assert reports[0]["summary"] == "실행 중 문제가 생겼어요"


def test_dry_run_never_reports(cfg_file, reports):
    def work(cfg, args, progress):
        assert args.dry_run
        return {"counts": {}, "lines": [], "tasks": {}}

    assert mod.run(["--config", cfg_file, "--dry-run"], work=work) == 0
    assert reports == []


# ── 메일 한 묶음 처리 ────────────────────────────────────────────────────────

def mail(i: int, subject: str = "") -> OfficeMail:
    return OfficeMail(id=f"m{i}", subject=subject or f"비밀제목{i}", sender="홍길동", when="12/1 12:44", body="본문", files=())


class Fake:
    """가짜 창구 — 무엇이 어떤 순서로 불렸는지 적는다."""

    def __init__(self, verdicts: dict, send_fails: bool = False):
        self.verdicts, self.send_fails = verdicts, send_fails
        self.sent: list[str] = []
        self.done: list[tuple[str, str | None]] = []
        self.waiting: list[str] = []

    def classify(self, m):
        v = self.verdicts[m.id]
        if isinstance(v, Exception):
            raise v
        return {"category": v, "title": f"정리 {m.id}", "points": ["요점"]}

    def send(self, text):
        if self.send_fails:
            raise RuntimeError("텔레그램 전송 실패")
        self.sent.append(text)

    def run(self, mails):
        return mod.process(mails, classify=self.classify, send=self.send,
                           mark_done=lambda m, cat: self.done.append((m.id, cat)),
                           mark_waiting=lambda m: self.waiting.append(m.id))


def test_notify_category_sends_then_marks_done():
    f = Fake({"m1": "dongtan"})
    counts = f.run([mail(1)])
    assert f.sent[0].startswith("[동탄 현안] 정리 m1")
    assert f.done == [("m1", "dongtan")] and f.waiting == []
    assert counts == {"sent": 1, "ignored": 0, "etc": 0, "unread": 0, "waiting": 0}


def test_junk_is_labelled_without_sending():
    f = Fake({"m1": "junk"})
    counts = f.run([mail(1)])
    assert f.sent == [] and f.done == [("m1", "junk")]
    assert counts["ignored"] == 1


def test_etc_marked_done_and_listed():
    f = Fake({"m1": "etc", "m2": "etc"})
    counts = f.run([mail(1, "취재 요청"), mail(2, "보도자료")])
    assert f.sent == ["의원실 메일 — 기타 2건\n취재 요청 / 보도자료"]
    assert f.done == [("m1", "etc"), ("m2", "etc")]
    assert counts["etc"] == 2


def test_llm_failure_sends_raw_notice():
    f = Fake({"m1": RuntimeError("claude 오류")})
    counts = f.run([mail(1, "원래 제목")])
    assert f.sent[0].startswith("[정리 못 함] 원래 제목")       # 묻어 두지 않는다
    assert f.done == [("m1", None)]                              # 다시 깨우지 않게 정리됨으로 끝낸다
    assert counts["unread"] == 1 and counts["sent"] == 0


def test_send_failure_marks_waiting():
    f = Fake({"m1": "tip", "m2": "etc", "m3": "junk"}, send_fails=True)
    counts = f.run([mail(1), mail(2), mail(3)])
    assert sorted(f.waiting) == ["m1", "m2"]                     # 알릴 메일·기타 메일은 다음에 다시
    assert f.done == [("m3", "junk")]                            # 무시는 전송이 없으니 그대로 끝
    assert counts["waiting"] == 2 and counts["sent"] == 0 and counts["etc"] == 0


def test_public_lines_have_no_subject():
    counts = {"sent": 1, "ignored": 1, "etc": 1, "unread": 1, "waiting": 0}
    result = mod.build_result(4, counts)
    text = " ".join(result["lines"] + [t[1] for t in result["tasks"].values()])
    assert "비밀제목" not in text and "홍길동" not in text
    assert result["lines"] == ["새 메일 4통 · 알림 1 · 무시 1 · 기타 1"]
    assert result["counts"]["failed"] == 1                       # 못 읽은 것 + 보류
    assert result["tasks"]["sort"] == (False, "4통 중 1통 못 읽음")
    assert result["tasks"]["brief"] == (True, "알림 1건")
    assert set(result["tasks"]) == {"sort", "brief", "file"}


def test_no_mail_result():
    result = mod.build_result(0, {"sent": 0, "ignored": 0, "etc": 0, "unread": 0, "waiting": 0})
    assert result["lines"] == ["새 메일 없음"] and all(ok for ok, _ in result["tasks"].values())


# ── 메일 읽기 ────────────────────────────────────────────────────────────────

def b64(text: str, charset: str = "utf-8") -> str:
    return base64.urlsafe_b64encode(text.encode(charset)).decode().rstrip("=")


def part(mime: str, text: str, charset: str = "utf-8") -> dict:
    return {"mimeType": mime, "headers": [{"name": "Content-Type", "value": f"{mime}; charset={charset}"}],
            "body": {"data": b64(text, charset)}}


def test_body_text_prefers_plain():
    payload = {"mimeType": "multipart/alternative", "parts": [part("text/plain", "글자 본문"), part("text/html", "<b>꾸민 본문</b>")]}
    assert og.body_text(payload, 100) == "글자 본문"


def test_body_text_from_html_only():
    payload = {"mimeType": "multipart/mixed", "parts": [part("text/html", "<p>안녕하세요</p><style>x{}</style><p>민원입니다</p>")]}
    assert og.body_text(payload, 100) == "안녕하세요 민원입니다"


def test_body_text_reads_euc_kr_and_cuts():
    assert og.body_text(part("text/plain", "가나다라마바사", "euc-kr"), 3) == "가나다"


def test_body_text_empty():
    assert og.body_text({"mimeType": "multipart/mixed", "parts": []}, 100) == ""


def test_bad_attachment_is_name_only():
    assert og.file_text("a.pdf", b"not a pdf", 100) == ""
    assert og.file_text("a.hwp", b"broken", 100) == ""
    assert og.file_text("a.zip", b"PK\x03\x04", 100) == ""


def test_txt_attachment_is_read():
    assert og.file_text("메모.txt", "제보  내용\n입니다".encode(), 100) == "제보 내용 입니다"


# ── 검토에서 나온 것: 메일 하나가 실행을 죽여도 끝없이 깨우지 않는다 ─────────

def test_each_mail_is_claimed_before_it_is_read():
    log = []
    mails = list(mod.claimed(["a", "b"], claim=lambda i: log.append(("claim", i)),
                             read=lambda i: log.append(("read", i)) or mail(1)))
    assert log == [("claim", "a"), ("read", "a"), ("claim", "b"), ("read", "b")]     # 읽다 죽어도 대기 라벨은 이미 붙어 있다
    assert len(mails) == 2


def test_unreadable_mail_becomes_placeholder():
    def read(i):
        raise ValueError("깨진 메일")

    (m,) = mod.claimed(["x1"], claim=lambda i: None, read=read)
    assert m.broken and m.id == "x1"


def test_broken_mail_is_notified_not_classified():
    f = Fake({})                                                  # classify 가 불리면 KeyError 로 드러난다
    broken = OfficeMail(id="x1", subject="(메일을 읽지 못함)", sender="", when="", body="", files=(), broken=True)
    counts = f.run([broken])
    assert f.sent[0].startswith("[정리 못 함]") and "#all/x1" in f.sent[0]
    assert f.done == [("x1", None)] and counts["unread"] == 1


def test_no_mail_run_does_not_report(cfg_file, reports):
    """빈 실행이 직전 실행의 오류 표시를 '새 메일 없음'으로 덮지 않는다."""
    assert mod.run(["--config", cfg_file], work=lambda c, a, p: mod.build_result(0, {})) == 0
    assert reports == []


def test_decode_survives_unknown_charset():
    odd = {"mimeType": "text/plain", "headers": [{"name": "Content-Type", "value": "text/plain; charset=undefined"}],
           "body": {"data": b64("안녕")}}
    assert og.body_text(odd, 100) == "안녕"                        # 엉뚱한 charset 이 실행을 죽이지 않는다


def test_hwpx_bomb_is_skipped():
    import io
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("Contents/section0.xml", "<p>" + "가" * 12_000_000 + "</p>")     # 36MB 로 풀린다
    assert len(buf.getvalue()) < 200_000
    assert og.file_text("폭탄.hwpx", buf.getvalue(), 100) == ""


def test_only_readable_files_count_toward_limit():
    """서명 그림이 앞에 여러 개 있어도 뒤의 문서를 읽는다."""
    names = ["a.png", "b.png", "c.png", "민원.txt"]
    payload = {"mimeType": "multipart/mixed", "headers": [{"name": "Subject", "value": "s"}], "parts": [
        {"mimeType": "application/octet-stream", "filename": n, "body": {"attachmentId": n, "size": 10}} for n in names]}

    class Svc:                                                    # service.users().messages().get(...).execute() 흉내
        def __getattr__(self, name):
            return lambda **kw: self

        def execute(self):
            return {"payload": payload}

    import officemail_gmail
    orig = officemail_gmail.download_attachment
    officemail_gmail.download_attachment = lambda svc, mid, aid: "제보 내용".encode()
    try:
        m = og.read_mail(Svc(), "m1", max_files=3)
    finally:
        officemail_gmail.download_attachment = orig
    assert dict(m.files)["민원.txt"] == "제보 내용"
