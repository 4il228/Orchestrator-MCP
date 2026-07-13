"""Tests for GitOperations module."""

import tempfile
from pathlib import Path

import pytest

from src.git_operations import GitManager, GitError


@pytest.fixture
def git_repo():
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        GitManager(repo_path=str(tmp))._run("init")
        GitManager(repo_path=str(tmp))._run("config", "user.email", "test@test.com")
        GitManager(repo_path=str(tmp))._run("config", "user.name", "Test")
        readme = tmp / "README.md"
        readme.write_text("# Test")
        mgr = GitManager(repo_path=str(tmp))
        mgr.commit("initial")
        yield mgr, tmp


class TestGitManager:
    def test_is_repo_clean(self, git_repo):
        mgr, _ = git_repo
        assert mgr.is_repo_clean() is True

    def test_is_repo_dirty(self, git_repo):
        mgr, tmp = git_repo
        (tmp / "dirty.txt").write_text("dirty")
        assert mgr.is_repo_clean() is False

    def test_get_current_branch_initial(self, git_repo):
        mgr, _ = git_repo
        branch = mgr.get_current_branch()
        assert branch == "main"

    def test_get_current_commit_hash(self, git_repo):
        mgr, _ = git_repo
        h = mgr.get_current_commit_hash()
        assert len(h) == 40
        assert all(c in "0123456789abcdef" for c in h)

    def test_create_and_switch_branch(self, git_repo):
        mgr, _ = git_repo
        mgr.create_branch("feature/test-phase")
        assert mgr.get_current_branch() == "feature/test-phase"
        assert mgr.is_repo_clean() is True

    def test_commit(self, git_repo):
        mgr, tmp = git_repo
        mgr.create_branch("feature/test-phase")
        (tmp / "new_file.txt").write_text("content")
        commit_hash = mgr.commit("add new file")
        assert len(commit_hash) == 40

    def test_merge_branch(self, git_repo):
        mgr, tmp = git_repo
        mgr.create_branch("feature/test-phase")
        (tmp / "feature_file.txt").write_text("feature content")
        mgr.commit("feature work")
        mgr.merge_branch("feature/test-phase", "main")
        assert mgr.get_current_branch() == "main"

    def test_delete_branch(self, git_repo):
        mgr, _ = git_repo
        mgr.create_branch("feature/to-delete")
        mgr.switch_branch("main")
        mgr.delete_branch("feature/to-delete")
        assert mgr.branch_exists("feature/to-delete") is False

    def test_branch_exists(self, git_repo):
        mgr, _ = git_repo
        assert mgr.branch_exists("main") is True
        assert mgr.branch_exists("nonexistent") is False

    def test_hard_reset(self, git_repo):
        mgr, tmp = git_repo
        mgr.create_branch("feature/test-reset")
        (tmp / "to_reset.txt").write_text("will be removed")
        mgr.commit("commit to reset")
        orig = mgr.get_current_commit_hash()
        (tmp / "after_reset.txt").write_text("after")
        mgr.stage_all()
        mgr.hard_reset(orig)
        assert mgr.is_repo_clean() is True
        assert not (tmp / "after_reset.txt").exists()

    def test_stash_changes(self, git_repo):
        mgr, tmp = git_repo
        (tmp / "stash_test.txt").write_text("to stash")
        mgr.stash_changes()
        assert mgr.is_repo_clean() is True
        assert not (tmp / "stash_test.txt").exists()

    def test_get_modified_files_since(self, git_repo):
        mgr, tmp = git_repo
        mgr.create_branch("feature/test-mod")
        start = mgr.get_current_commit_hash()
        (tmp / "mod1.txt").write_text("1")
        (tmp / "mod2.txt").write_text("2")
        mgr.commit("two files")
        modified = mgr.get_modified_files_since(start)
        assert "mod1.txt" in modified
        assert "mod2.txt" in modified

    def test_switch_branch(self, git_repo):
        mgr, _ = git_repo
        mgr.create_branch("feature/branch-a")
        mgr.switch_branch("main")
        assert mgr.get_current_branch() == "main"

    def test_stage_all(self, git_repo):
        mgr, tmp = git_repo
        mgr.create_branch("feature/test-stage")
        (tmp / "stage_me.txt").write_text("staged")
        mgr.stage_all()
        staged = mgr.get_staged_files()
        assert "stage_me.txt" in staged
