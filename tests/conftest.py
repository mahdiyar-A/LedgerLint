import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("LEDGERLINT_STATE_SECRET", "test-secret")
for k in ("ANTHROPIC_API_KEY", "OPENROUTER_API_KEY", "OPENAI_COMPAT_API_KEY"):
    os.environ.pop(k, None)  # tests never call a real model

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from api.index import app  # noqa: E402
from engine.agents import provider as P  # noqa: E402

DEMO = os.path.join(ROOT, "fixtures", "demo")
UNSEEN = os.path.join(ROOT, "fixtures", "unseen")


class Session:
    """Drives the real HTTP API the way the browser does: token in, token + view out."""

    def __init__(self, client):
        self.c = client
        self.token = None
        self.view = None

    def _take(self, r):
        j = r.json()
        if isinstance(j, dict):
            self.token = j.get("token", self.token)
            self.view = j.get("view", self.view)
        return r.status_code, j

    def post(self, path, **body):
        if self.token is not None:
            body = {"token": self.token, **body}
        return self._take(self.c.post(path, json=body))

    def demo(self):
        st, j = self._take(self.c.post("/api/session/demo"))
        assert st == 200, j
        return self

    def new(self):
        st, j = self._take(self.c.post("/api/session/new"))
        assert st == 200, j
        return self

    def upload(self, paths):
        files = [("files", (os.path.basename(p), open(p, "rb").read())) for p in paths]
        return self._take(self.c.post("/api/files", data={"token": self.token}, files=files))

    # --- view helpers
    def sheets(self):
        return {sh["name"]: sh for f in self.view["files"] for sh in f["sheets"]}

    def findings(self, rule=None, contains="", live_only=True):
        out = [f for f in self.view["findings"] if (rule is None or f["rule_id"] == rule) and contains in f["message"]]
        if live_only:
            out = [f for f in out if f["status"] not in ("resolved", "auto_fixed")]
        return out

    def finding(self, rule, contains=""):
        fs = self.findings(rule, contains)
        assert fs, f"no open {rule} finding containing {contains!r}"
        return fs[0]

    def proposal(self, pid):
        return next(p for p in self.view["proposals"] if p["id"] == pid)

    def confirm(self, sheet_name, **changes):
        sh = self.sheets()[sheet_name]
        r = dict(sh["recipe"])
        r.update(changes)
        r["confirmed"] = True
        st, j = self.post("/api/mapping/update", sheet_id=sh["sheet_id"], recipe=r)
        assert st == 200, j
        return self

    def committed_demo(self):
        """Demo session after the person confirms the TB sign convention and commits."""
        self.demo().confirm("03_trial_balance.csv", sign_convention="positive_is_debit")
        st, j = self.post("/api/mapping/commit")
        assert st == 200, j
        return self

    def investigated_demo(self):
        self.committed_demo()
        st, j = self.post("/api/investigate")
        assert st == 200, j
        return self

    def propose(self, rule, option_id, contains="", params=None):
        f = self.finding(rule, contains)
        body = {"finding_id": f["id"], "option_id": option_id}
        if params is not None:
            body["params"] = params
        return self.post("/api/proposals/create", **body)

    def approve(self, pid, **kw):
        return self.post("/api/proposals/approve", proposal_id=pid, **kw)

    def apply(self, rule, option_id, contains="", params=None, **kw):
        st, j = self.propose(rule, option_id, contains, params)
        assert st == 200, j
        st, j = self.approve(j["proposal_id"], **kw)
        assert st == 200, j
        return j["change_id"]


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def s(client):
    return Session(client)


@pytest.fixture(autouse=True)
def _reset_providers():
    yield
    for r in P.ROLES:
        P.set_test_provider(r, None)
