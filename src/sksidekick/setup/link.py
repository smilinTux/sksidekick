"""The setup page's token, kept until setup finishes so a link already handed out survives a restart (#14).

It lives next to the sidekick home, never inside it: the home must stay empty until setup's first step, or
`sksidekick init` and `import` would refuse it. In the image (SKSIDEKICK_HOME=/opt/data/sidekick) that is
``/opt/data/.sksidekick-setup-token-sidekick``, on the data volume, so a container restart keeps it.
"""

from __future__ import annotations

import os
import re
import secrets
import sys
from pathlib import Path

from sksidekick.home import Home

_WELL_FORMED = re.compile(r"[A-Za-z0-9_-]{43}")  # secrets.token_urlsafe(32)
_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)


def path(home: Home) -> Path:
    return home.root.parent / f".sksidekick-setup-token-{home.root.name}"


def read(home: Home, mine: bool = False) -> str | None:
    """The saved token, or None when there is none or it is not well formed. ``mine``: also None unless
    this user owns the file (the server only reuses its own; the operator may read it as root)."""
    try:
        fd = os.open(path(home), os.O_RDONLY | _NOFOLLOW)
    except OSError:
        return None
    with os.fdopen(fd) as f:
        if mine and hasattr(os, "getuid") and os.fstat(f.fileno()).st_uid != os.getuid():
            return None
        try:
            text = f.read(100).strip()
        except (OSError, UnicodeDecodeError):
            return None
    return text if _WELL_FORMED.fullmatch(text) else None


def _write(p: Path, token: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f"{p.name}.{os.getpid()}.tmp")
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NOFOLLOW, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(token + "\n")
        os.replace(tmp, p)
    finally:
        tmp.unlink(missing_ok=True)  # gone already after the replace


def get_or_create(home: Home) -> str:
    """Reuse the saved token when it is there and well formed; otherwise make one and save it (mode 0600).
    A token that cannot be saved still works for this run; only a restart then changes the link."""
    p = path(home)
    token = read(home, mine=True)
    if token is not None:
        try:
            os.chmod(p, 0o600)
        except OSError:
            pass
        return token
    token = secrets.token_urlsafe(32)
    try:
        _write(p, token)
    except OSError as e:
        print(f"the setup link could not be saved ({e.strerror}); it changes if setup restarts", file=sys.stderr)
    return token


def remove(home: Home) -> None:
    """Setup is over: the link must stop working for good."""
    try:
        path(home).unlink(missing_ok=True)
    except OSError:
        print(f"setup is over but {path(home)} could not be removed; delete it", file=sys.stderr)
