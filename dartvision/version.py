"""The version number, worked out from git so it goes up by itself with every change merged to main.

'0.1.56' is the major.minor from __init__.py plus the number of changes on the branch so far
(first-parent commits, so a merged pull request counts once however many commits it had).
Without git (installed from a ZIP) or a full history it's just the number in __init__.py.
Standard library only.
"""
import os
import subprocess

from . import __version__

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def git(root, *args, timeout=5):
    """Output of a git command in `root`, or None if it isn't a git checkout or the command failed."""
    if not os.path.exists(os.path.join(root, ".git")):
        return None
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_ASKPASS="echo", LC_ALL="C")
    try:
        r = subprocess.run(["git", "-C", root, *args], capture_output=True, text=True, timeout=timeout, env=env)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.strip() if r.returncode == 0 else None


def number(root=ROOT, ref="HEAD"):
    """'0.1.56' for the code at `ref`."""
    if git(root, "rev-parse", "--is-shallow-repository") != "false":   # part of the history: can't count
        return __version__
    n = git(root, "rev-list", "--count", "--first-parent", ref)
    return ".".join(__version__.split(".")[:2] + [n]) if n else __version__


def full(root=ROOT):
    """'v0.1.56 (abc1234, 24 Nov 2026)': what Settings and the shared report show."""
    commit = git(root, "log", "-1", "--date=format:%d %b %Y", "--format=%h, %ad")
    return f"v{number(root)}" + (f" ({commit})" if commit else "")
