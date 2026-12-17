"""Issue #14: the setup link survives a restart until setup is over, and the operator can print it."""
from __future__ import annotations

import re
import stat
import threading
import time

import pytest

from sksidekick import cli, keys
from sksidekick.setup import link, server, state
from test_setup_server import call


def _start(home, capsys):
    """Run main_setup in a thread; return (thread, result dict, port, token)."""
    done: dict = {}
    t = threading.Thread(target=lambda: done.setdefault("rc", server.main_setup(home, "127.0.0.1", 0)))
    t.start()
    for _ in range(100):
        m = re.search(r"Open http://127\.0\.0\.1:(\d+)/\?t=(\S+)", capsys.readouterr().out)
        if m:
            return t, done, int(m.group(1)), m.group(2)
        time.sleep(0.05)
    raise AssertionError("setup did not print its address")


@pytest.fixture
def servers(monkeypatch):
    """Every setup server made, so a test can stop one without finishing setup (as a restart would)."""
    made: list = []
    real = server.make_server

    def make(*a, **k):
        made.append(real(*a, **k))
        return made[-1]

    monkeypatch.setattr(server, "make_server", make)
    return made


def _stop(servers, t):
    servers.pop().shutdown()
    t.join(5)


def test_token_is_reused_across_two_starts(bare_home, capsys, servers):
    t, done, port, tok1 = _start(bare_home, capsys)
    assert call(port, "GET", f"/?t={tok1}")[0] == 200
    _stop(servers, t)
    assert done["rc"] == 0
    p = link.path(bare_home)
    assert p.read_text().strip() == tok1
    assert stat.S_IMODE(p.stat().st_mode) == 0o600
    assert p.parent == bare_home.root.parent  # outside the home
    t, done, port, tok2 = _start(bare_home, capsys)
    try:
        assert tok2 == tok1
        assert call(port, "GET", f"/?t={tok1}")[0] == 200
    finally:
        _stop(servers, t)


def test_token_file_is_0600_and_the_home_stays_empty(bare_home):
    tok = link.get_or_create(bare_home)
    p = link.path(bare_home)
    assert stat.S_IMODE(p.stat().st_mode) == 0o600 and p.read_text().strip() == tok
    assert bare_home.is_empty()  # init and import still accept it
    assert cli.main(["--home", str(bare_home.root), "init"]) == 0


def test_bad_or_wide_token_file(bare_home):
    p = link.path(bare_home)
    p.write_text("not a token\n")
    tok = link.get_or_create(bare_home)
    assert tok != "not a token" and p.read_text().strip() == tok
    p.chmod(0o644)
    assert link.get_or_create(bare_home) == tok
    assert stat.S_IMODE(p.stat().st_mode) == 0o600


def test_token_file_removed_after_completion(bare_home, capsys):
    t, done, port, tok = _start(bare_home, capsys)
    assert link.path(bare_home).exists()
    for s in state.Steps[:3]:
        state.advance(bare_home, s)
    keys.create_keys(bare_home)
    state.advance(bare_home, "phrase")
    assert call(port, "POST", "/api/backup", {"kind": "later"}, cookie=tok, header=tok)[0] == 200
    t.join(5)
    assert done["rc"] == 0
    assert not link.path(bare_home).exists()


def test_token_file_removed_when_init_makes_the_sidekick(bare_home, capsys, monkeypatch):
    monkeypatch.setattr(server, "WATCH_INTERVAL", 0.05)
    t, done, _, _ = _start(bare_home, capsys)
    assert cli.main(["--home", str(bare_home.root), "init"]) == 0
    t.join(5)
    assert done["rc"] == 0 and not link.path(bare_home).exists()


def test_setup_link_command(bare_home, capsys):
    root = str(bare_home.root)
    assert cli.main(["--home", root, "setup-link"]) == 1
    assert "no setup link" in capsys.readouterr().err
    tok = link.get_or_create(bare_home)
    assert cli.main(["--home", root, "setup-link"]) == 0
    assert capsys.readouterr().out.strip() == f"/?t={tok}"
