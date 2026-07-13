"""Git operations for branch isolation and repository state control."""

import subprocess
from pathlib import Path
from typing import Optional


class GitError(Exception):
    pass


class GitManager:
    """Manages Git operations for phase isolation."""

    def __init__(self, repo_path: str | Path | None = None) -> None:
        self.repo_path = Path(repo_path).resolve() if repo_path else Path.cwd().resolve()

    def _run(self, *args: str) -> str:
        cmd = ["git"] + list(args)
        result = subprocess.run(
            cmd,
            cwd=str(self.repo_path),
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            raise GitError(result.stderr.strip())
        return result.stdout.strip()

    def is_repo_clean(self) -> bool:
        try:
            status = self._run("status", "--porcelain")
            return len(status) == 0
        except GitError:
            return False

    def get_current_branch(self) -> str:
        return self._run("rev-parse", "--abbrev-ref", "HEAD")

    def get_current_commit_hash(self) -> str:
        return self._run("rev-parse", "HEAD")

    def create_branch(self, branch_name: str) -> str:
        self._run("checkout", "-b", branch_name)
        return branch_name

    def switch_branch(self, branch_name: str) -> str:
        self._run("checkout", branch_name)
        return branch_name

    def stage_all(self) -> None:
        self._run("add", ".")

    def commit(self, message: str) -> str:
        self.stage_all()
        self._run("commit", "-m", message)
        return self.get_current_commit_hash()

    def get_branch_commit(self, branch_name: str) -> str:
        """Get the commit at which branch_name diverged from main."""
        try:
            return self._run("merge-base", branch_name, "main")
        except GitError:
            return self._run("rev-parse", branch_name)

    def merge_branch(self, branch_name: str, target_branch: str = "main") -> str:
        current = self.get_current_branch()
        self._run("checkout", target_branch)
        try:
            self._run("merge", "--no-ff", "--no-edit", branch_name)
            return self.get_current_commit_hash()
        except GitError as e:
            self._run("checkout", current)
            raise GitError(f"Merge conflict: {e}") from e

    def delete_branch(self, branch_name: str) -> None:
        self._run("branch", "-d", branch_name)

    def hard_reset(self, target_commit: str) -> None:
        self._run("reset", "--hard", target_commit)

    def stash_changes(self) -> None:
        self._run("stash", "--include-untracked")

    def branch_exists(self, branch_name: str) -> bool:
        try:
            self._run("rev-parse", "--verify", branch_name)
            return True
        except GitError:
            return False

    def get_modified_files_since(self, commit_hash: str) -> list[str]:
        output = self._run("diff", "--name-only", commit_hash, "HEAD")
        return [f.strip() for f in output.split("\n") if f.strip()]

    def get_staged_files(self) -> list[str]:
        output = self._run("diff", "--cached", "--name-only")
        return [f.strip() for f in output.split("\n") if f.strip()]

    def get_modified_files_between(self, ref1: str, ref2: str) -> list[str]:
        output = self._run("diff", "--name-only", ref1, ref2)
        return [f.strip() for f in output.split("\n") if f.strip()]
