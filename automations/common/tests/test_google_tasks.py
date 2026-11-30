from datetime import date

from automations.common import google_tasks as gt


def test_due_is_date_only_midnight():
    assert gt.due_rfc3339(date(2026, 11, 30)) == "2026-11-30T00:00:00.000Z"


class _Tasks:
    def __init__(self):
        self.body = None

    def insert(self, tasklist, body):
        self.tasklist, self.body = tasklist, body
        return self

    def list(self, **kw):
        self.kw = kw
        return self

    def execute(self):
        return self.body or {"items": [{"title": "가"}, {"title": "나"}]}


class _Svc:
    def __init__(self):
        self._t = _Tasks()

    def tasks(self):
        return self._t


def test_add_puts_title_and_today_into_default_list():
    svc = _Svc()
    out = gt.add("트램 법안 만들기", day=date(2026, 11, 30), service=svc)
    assert svc._t.tasklist == "@default"
    assert out["title"] == "트램 법안 만들기"
    assert out["due"].startswith("2026-11-30")


def test_pending_hides_completed():
    svc = _Svc()
    assert len(gt.pending(service=svc)) == 2
    assert svc._t.kw["showCompleted"] is False
