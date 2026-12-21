"""The version number goes up with every change on main:  python -m pytest tests/test_version.py"""
import subprocess

from test_autoupdate import commit, git, head, push, pytestmark, repos  # noqa: F401 - fixtures
from dartvision import __version__, update, version

BASE = ".".join(__version__.split(".")[:2])


def test_goes_up_with_each_change(repos):  # noqa: F811
    gh, pi = repos
    assert version.number(str(pi)) == f"{BASE}.2"
    push(gh)
    git(pi, "pull", "-q", "--ff-only")
    assert version.number(str(pi)) == f"{BASE}.3"
    assert version.full(str(pi)).startswith(f"v{BASE}.3 ({head(pi)[:7]}")


def test_merged_branch_counts_once(repos):  # noqa: F811
    gh, _ = repos
    git(gh, "checkout", "-q", "-b", "feature")
    commit(gh, "a.py", "1", "one")
    commit(gh, "a.py", "2", "two")
    git(gh, "checkout", "-q", "main")
    git(gh, "merge", "-q", "--no-ff", "-m", "merge", "feature")
    assert version.number(str(gh)) == f"{BASE}.3"


def test_without_git_or_full_history_uses_the_plain_number(repos, tmp_path):  # noqa: F811
    (tmp_path / "zip").mkdir()
    assert version.full(str(tmp_path / "zip")) == f"v{__version__}"
    subprocess.run(["git", "clone", "-q", "--depth", "1", f"file://{tmp_path / 'origin.git'}",
                    str(tmp_path / "shallow")], check=True)
    assert version.number(str(tmp_path / "shallow")) == __version__


def test_update_check_notices_any_push(repos):  # noqa: F811
    gh, pi = repos
    info = update.check("o/r", root=str(pi))
    assert info["newer"] is False and info["latest"] == f"v{BASE}.2"
    push(gh, msg="better scoring")
    info = update.check("o/r", root=str(pi))
    assert info["newer"] is True and info["latest"] == f"v{BASE}.3" and info["notes"] == "- better scoring"


def test_update_check_offline_or_other_branch_says_so(repos, tmp_path):  # noqa: F811
    _, pi = repos
    (tmp_path / "origin.git").rename(tmp_path / "gone.git")
    assert "reach GitHub" in update.check("o/r", root=str(pi))["error"]
    git(pi, "checkout", "-q", "-b", "mine")
    assert "mine" in update.check("o/r", root=str(pi))["error"]
