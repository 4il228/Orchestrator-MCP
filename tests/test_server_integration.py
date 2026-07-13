"""Integration tests for MCP server handlers with git and parser."""

import tempfile
from pathlib import Path
from unittest.mock import patch

import pytest

from src.git_operations import GitManager
from src.file_parser import PlanParser, PlanFileData
from src.state_machine import Phase, PhaseStatus

SAMPLE_PLAN = """---
phases:
  - id: "phase_1"
    name: "First Phase"
    depends_on: []
    status: "pending"
    parallel: false
  - id: "phase_2a"
    name: "Parallel A"
    depends_on: ["phase_1"]
    status: "pending"
    parallel: true
    file_scope:
      - "src/"
  - id: "phase_2b"
    name: "Parallel B"
    depends_on: ["phase_1"]
    status: "pending"
    parallel: true
    file_scope:
      - "src/"
  - id: "phase_3"
    name: "Third Phase"
    depends_on: ["phase_2a", "phase_2b"]
    status: "pending"
    parallel: false
---

# Project Plan

Phase 1: Setup.
Phase 2a: Work A.
Phase 2b: Work B.
Phase 3: Finish.
"""

SAMPLE_SPEC = "# SPEC\n\nSample spec for testing."
INITIAL_AGENTS = "# AGENTS.md / Logbook\n\n"


@pytest.fixture(autouse=True)
def setup_test_env():
    """Per-test git repo and patched server globals."""
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)

        plan_file = tmp / "PLAN.md"
        spec_file = tmp / "SPEC.md"
        agents_file = tmp / "AGENTS.md"

        plan_file.write_text(SAMPLE_PLAN, encoding="utf-8")
        spec_file.write_text(SAMPLE_SPEC, encoding="utf-8")
        agents_file.write_text(INITIAL_AGENTS, encoding="utf-8")

        mgr = GitManager(repo_path=str(tmp))
        mgr._run("init")
        mgr._run("config", "user.email", "test@test.com")
        mgr._run("config", "user.name", "Test")

        mgr._run("add", ".")
        mgr._run("commit", "-m", "initial commit")

        import src.server as srv

        state_machine = srv.state_machine
        state_machine._phases.clear()
        state_machine._start_commit.clear()

        with (
            patch.object(srv, "PLAN_PATH", plan_file),
            patch.object(srv, "SPEC_PATH", spec_file),
            patch.object(srv, "AGENTS_PATH", agents_file),
            patch.object(srv, "git_mgr", GitManager(repo_path=str(tmp))),
        ):
            yield tmp


class TestGetProjectState:
    async def test_returns_initial_state(self):
        from src.server import handle_get_project_state
        result = await handle_get_project_state()
        text = result[0].text
        assert "phase_1" in text
        assert "phase_2a" in text
        assert "phase_2b" in text
        assert "phase_3" in text

    async def test_available_phase_initial(self):
        from src.server import handle_get_project_state
        result = await handle_get_project_state()
        text = result[0].text
        assert "phase_1" in text

    async def test_parallel_hint(self, setup_test_env):
        """Update PLAN.md so phase_1 is completed, making phase_2a/2b available."""
        tmp = setup_test_env
        plan_file = tmp / "PLAN.md"

        completed_plan = SAMPLE_PLAN.replace('status: "pending"', 'status: "completed"', 1)
        plan_file.write_text(completed_plan, encoding="utf-8")

        from src.server import git_mgr as gm
        gm._run("add", ".")
        gm._run("commit", "-m", "set phase_1 completed")

        from src.server import handle_get_project_state
        result = await handle_get_project_state()
        text = result[0].text
        assert "параллельные" in text.lower()

    async def test_spec_and_agents_included(self):
        from src.server import handle_get_project_state
        result = await handle_get_project_state()
        text = result[0].text
        assert "Sample spec" in text


class TestStartPhase:
    async def test_start_nonexistent_phase(self):
        from src.server import handle_start_phase
        result = await handle_start_phase("nonexistent")
        assert "not found" in result[0].text

    async def test_start_phase_success(self):
        from src.server import handle_start_phase
        result = await handle_start_phase("phase_1")
        assert "started" in result[0].text

    async def test_start_creates_branch(self):
        from src.server import handle_start_phase, git_mgr as gm
        await handle_start_phase("phase_1")
        assert gm.get_current_branch() == "feature/phase_1"

    async def test_start_leaves_repo_clean(self):
        from src.server import handle_start_phase, git_mgr as gm
        await handle_start_phase("phase_1")
        assert gm.is_repo_clean() is True

    async def test_start_loop_limit(self):
        from src.server import handle_start_phase, handle_fail_phase
        await handle_start_phase("phase_1")
        await handle_fail_phase("phase_1", "err1")
        await handle_start_phase("phase_1")
        await handle_fail_phase("phase_1", "err2")
        await handle_start_phase("phase_1")
        await handle_fail_phase("phase_1", "err3")
        result = await handle_start_phase("phase_1")
        assert "лимит ошибок" in result[0].text

    async def test_start_saves_status_to_plan(self):
        from src.server import handle_start_phase, _load_plan
        await handle_start_phase("phase_1")
        plan = _load_plan()
        assert plan.phases[0].status == "in_progress"

    async def test_start_pending_to_in_progress_only(self):
        from src.server import handle_start_phase
        await handle_start_phase("phase_1")
        result = await handle_start_phase("phase_1")
        assert "Error" in result[0].text


class TestCommitPhase:
    async def test_commit_nonexistent_phase(self):
        from src.server import handle_commit_phase
        result = await handle_commit_phase("nonexistent", "msg")
        assert "not found" in result[0].text

    async def test_commit_not_in_progress(self):
        from src.server import handle_commit_phase
        result = await handle_commit_phase("phase_1", "msg")
        assert "not in progress" in result[0].text

    async def test_commit_success(self, setup_test_env):
        tmp = setup_test_env
        from src.server import handle_start_phase, handle_commit_phase
        await handle_start_phase("phase_1")
        (tmp / "work.txt").write_text("agent work")
        result = await handle_commit_phase("phase_1", "my commit message")
        assert "Changes committed" in result[0].text
        assert "my commit message" in result[0].text

    async def test_commit_creates_git_commit(self, setup_test_env):
        tmp = setup_test_env
        from src.server import handle_start_phase, handle_commit_phase, git_mgr as gm
        await handle_start_phase("phase_1")
        (tmp / "work.txt").write_text("agent work")
        await handle_commit_phase("phase_1", "test commit")
        log = gm._run("log", "--oneline", "-1")
        assert "test commit" in log


class TestCompletePhase:
    async def test_complete_nonexistent_phase(self):
        from src.server import handle_complete_phase
        result = await handle_complete_phase("nonexistent", "summary")
        assert "not found" in result[0].text

    async def test_complete_no_summary(self):
        from src.server import handle_complete_phase
        result = await handle_complete_phase("phase_1", "")
        assert "Summary is required" in result[0].text

    async def test_complete_not_in_progress(self):
        from src.server import handle_complete_phase
        result = await handle_complete_phase("phase_1", "done")
        assert "not in progress" in result[0].text

    async def test_complete_success(self):
        from src.server import handle_start_phase, handle_complete_phase
        await handle_start_phase("phase_1")
        result = await handle_complete_phase("phase_1", "Finished all tasks")
        assert "completed" in result[0].text

    async def test_complete_updates_plan_status(self):
        from src.server import handle_start_phase, handle_complete_phase, _load_plan
        await handle_start_phase("phase_1")
        await handle_complete_phase("phase_1", "done")
        plan = _load_plan()
        assert plan.phases[0].status == "completed"

    async def test_complete_switches_to_main(self):
        from src.server import handle_start_phase, handle_complete_phase, git_mgr as gm
        await handle_start_phase("phase_1")
        await handle_complete_phase("phase_1", "done")
        assert gm.get_current_branch() == "main"

    async def test_complete_deletes_feature_branch(self):
        from src.server import handle_start_phase, handle_complete_phase, git_mgr as gm
        await handle_start_phase("phase_1")
        await handle_complete_phase("phase_1", "done")
        assert gm.branch_exists("feature/phase_1") is False

    async def test_complete_appends_to_agents(self):
        from src.server import (
            handle_start_phase,
            handle_complete_phase,
            AGENTS_PATH,
        )
        await handle_start_phase("phase_1")
        await handle_complete_phase("phase_1", "Finished all tasks")
        log = AGENTS_PATH.read_text(encoding="utf-8")
        assert "First Phase" in log
        assert "Finished all tasks" in log

    async def test_complete_log_format_includes_status(self):
        from src.server import handle_start_phase, handle_complete_phase, AGENTS_PATH
        await handle_start_phase("phase_1")
        await handle_complete_phase("phase_1", "done")
        log = AGENTS_PATH.read_text(encoding="utf-8")
        assert "(Успешно)" in log

    async def test_complete_with_executor_name(self):
        from src.server import handle_start_phase, handle_complete_phase, AGENTS_PATH
        await handle_start_phase("phase_1")
        await handle_complete_phase("phase_1", "done", executor_name="Агент-Тестер (GPT-6)")
        log = AGENTS_PATH.read_text(encoding="utf-8")
        assert "Агент-Тестер (GPT-6)" in log

    async def test_complete_with_problems(self):
        from src.server import handle_start_phase, handle_complete_phase, AGENTS_PATH
        await handle_start_phase("phase_1")
        await handle_complete_phase(
            "phase_1",
            "done",
            executor_name="TestAgent",
            problems="Была ошибка с кодировкой, исправлена добавлением utf-8",
        )
        log = AGENTS_PATH.read_text(encoding="utf-8")
        assert "Была ошибка с кодировкой" in log

    async def test_complete_default_problems_is_net(self):
        from src.server import handle_start_phase, handle_complete_phase, AGENTS_PATH
        await handle_start_phase("phase_1")
        await handle_complete_phase("phase_1", "done", executor_name="Agent")
        log = AGENTS_PATH.read_text(encoding="utf-8")
        assert "**Проблемы в процессе:**" in log
        assert "Нет." in log

    async def test_complete_stores_commit_hash_in_log(self, setup_test_env):
        tmp = setup_test_env
        from src.server import (
            handle_start_phase,
            handle_commit_phase,
            handle_complete_phase,
            AGENTS_PATH,
        )
        await handle_start_phase("phase_1")
        (tmp / "work.txt").write_text("agent work")
        await handle_commit_phase("phase_1", "work")
        await handle_complete_phase("phase_1", "done")
        log = AGENTS_PATH.read_text(encoding="utf-8")
        assert "Git Commit" in log


class TestFailPhase:
    async def test_fail_nonexistent_phase(self):
        from src.server import handle_fail_phase
        result = await handle_fail_phase("nonexistent", "error")
        assert "not found" in result[0].text

    async def test_fail_success(self):
        from src.server import handle_start_phase, handle_fail_phase
        await handle_start_phase("phase_1")
        result = await handle_fail_phase("phase_1", "something broke")
        assert "failed" in result[0].text

    async def test_fail_updates_plan_status(self):
        from src.server import handle_start_phase, handle_fail_phase, _load_plan
        await handle_start_phase("phase_1")
        await handle_fail_phase("phase_1", "error")
        plan = _load_plan()
        assert plan.phases[0].status == "failed"

    async def test_fail_rolls_back_changes(self):
        from src.server import handle_start_phase, handle_fail_phase, git_mgr as gm
        await handle_start_phase("phase_1")
        await handle_fail_phase("phase_1", "revert")
        assert gm.is_repo_clean() is True

    async def test_fail_switches_to_main(self):
        from src.server import handle_start_phase, handle_fail_phase, git_mgr as gm
        await handle_start_phase("phase_1")
        await handle_fail_phase("phase_1", "error")
        assert gm.get_current_branch() == "main"

    async def test_fail_deletes_feature_branch(self):
        from src.server import handle_start_phase, handle_fail_phase, git_mgr as gm
        await handle_start_phase("phase_1")
        await handle_fail_phase("phase_1", "error")
        assert gm.branch_exists("feature/phase_1") is False

    async def test_fail_does_not_require_in_progress(self):
        from src.server import handle_fail_phase
        result = await handle_fail_phase("phase_1", "skip")
        assert "failed" in result[0].text


NON_CONFLICT_PLAN = """---
phases:
  - id: "phase_1"
    name: "First Phase"
    depends_on: []
    status: "pending"
    parallel: false
  - id: "phase_2a"
    name: "Parallel A"
    depends_on: ["phase_1"]
    status: "pending"
    parallel: true
    file_scope:
      - "area_a/"
  - id: "phase_2b"
    name: "Parallel B"
    depends_on: ["phase_1"]
    status: "pending"
    parallel: true
    file_scope:
      - "area_b/"
  - id: "phase_3"
    name: "Third Phase"
    depends_on: ["phase_2a", "phase_2b"]
    status: "pending"
    parallel: false
---

# Project Plan

Phase 1: Setup.
Phase 2a: Work A.
Phase 2b: Work B.
Phase 3: Finish.
"""


@pytest.fixture
def non_conflict_env():
    """Like setup_test_env but with non-overlapping file_scope on parallel phases."""
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)

        plan_file = tmp / "PLAN.md"
        spec_file = tmp / "SPEC.md"
        agents_file = tmp / "AGENTS.md"

        plan_file.write_text(NON_CONFLICT_PLAN, encoding="utf-8")
        spec_file.write_text(SAMPLE_SPEC, encoding="utf-8")
        agents_file.write_text(INITIAL_AGENTS, encoding="utf-8")

        mgr = GitManager(repo_path=str(tmp))
        mgr._run("init")
        mgr._run("config", "user.email", "test@test.com")
        mgr._run("config", "user.name", "Test")

        mgr._run("add", ".")
        mgr._run("commit", "-m", "initial commit")

        import src.server as srv

        state_machine = srv.state_machine
        state_machine._phases.clear()
        state_machine._start_commit.clear()

        with (
            patch.object(srv, "PLAN_PATH", plan_file),
            patch.object(srv, "SPEC_PATH", spec_file),
            patch.object(srv, "AGENTS_PATH", agents_file),
            patch.object(srv, "git_mgr", GitManager(repo_path=str(tmp))),
        ):
            yield tmp


def _make_phase1_completed(tmp: Path) -> None:
    """Helper: mark phase_1 as completed in PLAN.md and commit."""
    plan_file = tmp / "PLAN.md"
    completed = plan_file.read_text(encoding="utf-8").replace(
        'status: "pending"', 'status: "completed"', 1
    )
    plan_file.write_text(completed, encoding="utf-8")
    from src.server import git_mgr as gm
    gm._run("add", ".")
    gm._run("commit", "-m", "complete phase_1")


class TestStaticConflictAnalysis:
    async def test_non_parallel_phase_skips_conflict_check(self):
        from src.server import handle_start_phase
        result = await handle_start_phase("phase_1")
        assert "started" in result[0].text

    async def test_single_parallel_start_no_conflict(self, setup_test_env):
        _make_phase1_completed(setup_test_env)
        from src.server import handle_start_phase
        result = await handle_start_phase("phase_2a")
        assert "started" in result[0].text

    async def test_block_parallel_with_overlapping_scope(self, setup_test_env):
        tmp = setup_test_env
        _make_phase1_completed(tmp)

        from src.server import handle_start_phase, handle_commit_phase, git_mgr as gm

        result_a = await handle_start_phase("phase_2a")
        assert "started" in result_a[0].text

        (tmp / "src").mkdir(parents=True, exist_ok=True)
        (tmp / "src" / "shared.py").write_text("overlapping file")
        await handle_commit_phase("phase_2a", "added shared.py")

        result_b = await handle_start_phase("phase_2b")
        assert "Конфликт файлов" in result_b[0].text

    async def test_blocked_phase_remains_pending(self, setup_test_env):
        tmp = setup_test_env
        _make_phase1_completed(tmp)

        from src.server import (
            handle_start_phase,
            handle_commit_phase,
            _load_plan,
        )

        await handle_start_phase("phase_2a")
        (tmp / "src").mkdir(parents=True, exist_ok=True)
        (tmp / "src" / "shared.py").write_text("overlapping file")
        await handle_commit_phase("phase_2a", "added shared.py")

        await handle_start_phase("phase_2b")
        plan = _load_plan()
        phase_2b = [p for p in plan.phases if p.id == "phase_2b"][0]
        assert phase_2b.status == "pending"

    async def test_no_false_positive_different_scope(self, non_conflict_env):
        tmp = non_conflict_env
        _make_phase1_completed(tmp)

        from src.server import handle_start_phase, handle_commit_phase

        result_a = await handle_start_phase("phase_2a")
        assert "started" in result_a[0].text

        (tmp / "area_a").mkdir(parents=True, exist_ok=True)
        (tmp / "area_a" / "work.txt").write_text("phase 2a work")
        await handle_commit_phase("phase_2a", "area_a work")

        result_b = await handle_start_phase("phase_2b")
        assert "started" in result_b[0].text

    async def test_no_file_scope_allows_start(self, setup_test_env):
        tmp = setup_test_env
        plan_file = tmp / "PLAN.md"
        plan_content = plan_file.read_text(encoding="utf-8")
        plan_content = plan_content.replace("    file_scope:\n      - \"src/\"\n", "", 2)
        plan_file.write_text(plan_content, encoding="utf-8")

        from src.server import git_mgr as gm, handle_start_phase, handle_commit_phase
        gm._run("add", ".")
        gm._run("commit", "-m", "removed file_scope")

        _make_phase1_completed(tmp)

        await handle_start_phase("phase_2a")
        (tmp / "src").mkdir(parents=True, exist_ok=True)
        (tmp / "src" / "file.txt").write_text("content")
        await handle_commit_phase("phase_2a", "added file")

        result = await handle_start_phase("phase_2b")
        assert "started" in result[0].text

    async def test_error_message_exact_text(self, setup_test_env):
        tmp = setup_test_env
        _make_phase1_completed(tmp)

        from src.server import handle_start_phase, handle_commit_phase

        await handle_start_phase("phase_2a")
        (tmp / "src").mkdir(parents=True, exist_ok=True)
        (tmp / "src" / "shared.py").write_text("conflict")
        await handle_commit_phase("phase_2a", "shared work")

        result = await handle_start_phase("phase_2b")
        assert "Конфликт файлов. Выполняй фазы строго последовательно" in result[0].text

    async def test_parallel_start_no_conflict_no_changes(self, setup_test_env):
        tmp = setup_test_env
        _make_phase1_completed(tmp)

        from src.server import handle_start_phase

        result_a = await handle_start_phase("phase_2a")
        assert "started" in result_a[0].text

        result_b = await handle_start_phase("phase_2b")
        assert "started" in result_b[0].text


class TestGuardrailsBackups:
    async def test_backups_created_before_tool_call(self, setup_test_env):
        from src.server import handle_start_phase, state_machine, PLAN_PATH, SPEC_PATH, AGENTS_PATH
        await handle_start_phase("phase_1")
        assert state_machine.get_backup(str(PLAN_PATH)) is not None
        assert state_machine.get_backup(str(SPEC_PATH)) is not None
        assert state_machine.get_backup(str(AGENTS_PATH)) is not None
        state_machine.clear_backups()

    async def test_plan_corruption_restores_from_backup(self, setup_test_env):
        tmp = setup_test_env
        from src.server import handle_start_phase, PLAN_PATH, SPEC_PATH, AGENTS_PATH

        original_plan = PLAN_PATH.read_text(encoding="utf-8")
        original_spec = SPEC_PATH.read_text(encoding="utf-8")
        original_agents = AGENTS_PATH.read_text(encoding="utf-8")

        def bad_write(file_path, plan_data):
            Path(str(file_path)).write_text(
                "---\ngarbage: [unclosed\n---\nbody", encoding="utf-8"
            )

        with patch("src.server.PlanParser.write", bad_write):
            result = await handle_start_phase("phase_1")

        assert "восстановлены" in result[0].text
        assert PLAN_PATH.read_text(encoding="utf-8") == original_plan
        assert SPEC_PATH.read_text(encoding="utf-8") == original_spec
        assert AGENTS_PATH.read_text(encoding="utf-8") == original_agents

    async def test_restore_message_on_broken_plan(self, setup_test_env):
        tmp = setup_test_env
        from src.server import handle_start_phase

        def bad_write(file_path, plan_data):
            Path(str(file_path)).write_text("x: [\n", encoding="utf-8")

        with patch("src.server.PlanParser.write", bad_write):
            result = await handle_start_phase("phase_1")

        assert "Структура PLAN.md повреждена" in result[0].text
