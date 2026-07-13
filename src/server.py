"""MCP Server entry point for Orchestrator."""

from datetime import date
from pathlib import Path
from typing import Any

from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import Tool, TextContent

from .file_parser import PlanParser, PlanFileData
from .git_operations import GitManager, GitError
from .state_machine import StateMachine, Phase, PhaseStatus

HERE = Path(__file__).resolve().parent.parent
PLAN_PATH = HERE / "PLAN.md"
SPEC_PATH = HERE / "SPEC.md"
AGENTS_PATH = HERE / "AGENTS.md"

app = Server("mcp-orchestrator")
state_machine = StateMachine()
git_mgr = GitManager(repo_path=str(HERE))


def _load_plan() -> PlanFileData:
    return PlanParser.read(str(PLAN_PATH))


def _save_plan(data: PlanFileData) -> None:
    PlanParser.write(str(PLAN_PATH), data)


def _sync_state_from_plan() -> None:
    plan = _load_plan()
    for pd in plan.phases:
        phase = state_machine.get_phase(pd.id)
        if phase is None:
            phase = Phase(
                id=pd.id,
                name=pd.name,
                depends_on=list(pd.depends_on),
                status=PhaseStatus(pd.status),
                parallel=pd.parallel,
                file_scope=list(pd.file_scope),
            )
            state_machine.register_phase(phase)
        else:
            phase.status = PhaseStatus(pd.status)
            phase.parallel = pd.parallel
            phase.file_scope = list(pd.file_scope)


def _append_agents_log(
    phase_id: str,
    summary: str,
    commit_hash: str,
    executor_name: str = "Unknown",
    problems: str = "",
) -> None:
    plan = _load_plan()
    phase_name = phase_id
    for p in plan.phases:
        if p.id == phase_id:
            phase_name = p.name
            break

    today = date.today().isoformat()
    problems_text = problems if problems else "Нет."
    entry = f"""## [{today}] {phase_id}: {phase_name} (Успешно)
* **Исполнитель:** {executor_name}
* **Что сделано:** {summary}
* **Git Commit:** `{commit_hash}`
* **Проблемы в процессе:** {problems_text}

"""
    with open(str(AGENTS_PATH), "a", encoding="utf-8") as f:
        f.write(entry)


def _find_parallel_available(plan: PlanFileData) -> list[dict[str, Any]]:
    completed_ids = {p.id for p in plan.phases if p.status == "completed"}
    available = []
    for p in plan.phases:
        if p.status != "pending":
            continue
        deps_ok = all(d in completed_ids for d in p.depends_on)
        if deps_ok:
            info = {
                "id": p.id,
                "name": p.name,
                "parallel": p.parallel,
            }
            available.append(info)
    return available


def _set_plan_status(phase_id: str, status: str) -> None:
    plan = _load_plan()
    for p in plan.phases:
        if p.id == phase_id:
            p.status = status
            break
    _save_plan(plan)


def _create_file_backups() -> None:
    for path in (PLAN_PATH, SPEC_PATH, AGENTS_PATH):
        try:
            content = path.read_text(encoding="utf-8")
            state_machine.backup_file(str(path), content)
        except Exception:
            pass


def _validate_plan_or_restore() -> str | None:
    from .file_parser import ParseError, ValidationError
    try:
        _load_plan()
        return None
    except (ParseError, ValidationError, Exception):
        for path in (PLAN_PATH, SPEC_PATH, AGENTS_PATH):
            backup = state_machine.restore_backup(str(path))
            if backup is not None:
                try:
                    path.write_text(backup, encoding="utf-8")
                except Exception:
                    pass
        return "Error: Структура PLAN.md повреждена. Файлы восстановлены из бэкапа."


# ── Tool declarations ──────────────────────────────────────────────


@app.list_tools()
async def list_tools() -> list[Tool]:
    return [
        Tool(
            name="get_project_state",
            description="Parse PLAN.md and return current project state with available phases",
            inputSchema={"type": "object", "properties": {}, "required": []},
        ),
        Tool(
            name="start_phase",
            description="Transition phase to in_progress, create git branch",
            inputSchema={
                "type": "object",
                "properties": {
                    "phase_id": {"type": "string", "description": "ID of phase to start"},
                },
                "required": ["phase_id"],
            },
        ),
        Tool(
            name="commit_phase",
            description="Git add and commit current phase changes",
            inputSchema={
                "type": "object",
                "properties": {
                    "phase_id": {"type": "string", "description": "ID of phase"},
                    "commit_message": {"type": "string", "description": "Commit message"},
                },
                "required": ["phase_id", "commit_message"],
            },
        ),
        Tool(
            name="complete_phase",
            description="Mark phase as completed, merge branch, update AGENTS.md",
            inputSchema={
                "type": "object",
                "properties": {
                    "phase_id": {"type": "string", "description": "ID of phase"},
                    "summary": {"type": "string", "description": "Phase completion summary"},
                    "executor_name": {"type": "string", "description": "Executor/AI model name"},
                    "problems": {"type": "string", "description": "Problems encountered during phase execution"},
                },
                "required": ["phase_id", "summary"],
            },
        ),
        Tool(
            name="fail_phase",
            description="Mark phase as failed, rollback git changes",
            inputSchema={
                "type": "object",
                "properties": {
                    "phase_id": {"type": "string", "description": "ID of phase"},
                    "error_log": {"type": "string", "description": "Error description"},
                },
                "required": ["phase_id", "error_log"],
            },
        ),
    ]


# ── Tool handlers ──────────────────────────────────────────────────


@app.call_tool()
async def call_tool(name: str, arguments: dict) -> list[TextContent]:
    if name == "get_project_state":
        return await handle_get_project_state()
    elif name == "start_phase":
        return await handle_start_phase(arguments["phase_id"])
    elif name == "commit_phase":
        return await handle_commit_phase(
            arguments["phase_id"], arguments["commit_message"]
        )
    elif name == "complete_phase":
        return await handle_complete_phase(
            arguments["phase_id"],
            arguments["summary"],
            arguments.get("executor_name", "Unknown"),
            arguments.get("problems", ""),
        )
    elif name == "fail_phase":
        return await handle_fail_phase(arguments["phase_id"], arguments["error_log"])
    else:
        raise ValueError(f"Unknown tool: {name}")


async def handle_get_project_state() -> list[TextContent]:
    _sync_state_from_plan()
    plan = _load_plan()

    phases_out = []
    for p in plan.phases:
        phases_out.append({
            "id": p.id,
            "name": p.name,
            "status": p.status,
            "depends_on": p.depends_on,
            "parallel": p.parallel,
        })

    available = _find_parallel_available(plan)
    available_ids = [a["id"] for a in available]

    parallel_hint = ""
    parallel_available = [a for a in available if a["parallel"]]
    if len(parallel_available) > 1:
        names = ", ".join(f"'{a['name']}'" for a in parallel_available)
        parallel_hint = (
            f"Доступны параллельные фазы: {names}. "
            "Ты можешь выполнять их параллельно или последовательно без остановки сессии."
        )

    spec_preview = ""
    agents_preview = ""
    try:
        spec_preview = SPEC_PATH.read_text(encoding="utf-8")[:500]
    except Exception:
        spec_preview = "(не удалось прочитать)"
    try:
        agents_preview = AGENTS_PATH.read_text(encoding="utf-8")[:500]
    except Exception:
        agents_preview = "(не удалось прочитать)"

    result = {
        "phases": phases_out,
        "available_phase_ids": available_ids,
        "parallel_hint": parallel_hint,
        "spec_preview": spec_preview,
        "agents_preview": agents_preview,
    }

    return [TextContent(type="text", text=str(result))]


async def handle_start_phase(phase_id: str) -> list[TextContent]:
    _create_file_backups()
    _sync_state_from_plan()

    phase = state_machine.get_phase(phase_id)
    if not phase:
        return [TextContent(type="text", text=f"Error: Phase '{phase_id}' not found")]

    if state_machine.check_loop_limit(phase_id):
        return [
            TextContent(
                type="text",
                text="Error: Превышен лимит ошибок. Требуется вмешательство Человека-архитектора",
            )
        ]

    try:
        if not git_mgr.is_repo_clean():
            return [
                TextContent(
                    type="text",
                    text="Error: Репозиторий грязный. Вызови commit_phase для завершения текущих изменений.",
                )
            ]

        if phase.parallel:
            in_progress_parallel = state_machine.get_in_progress_parallel_phases()
            for other in in_progress_parallel:
                if other.id == phase_id:
                    continue
                start_commit = state_machine.get_start_commit(other.id)
                if not start_commit:
                    continue
                other_branch = f"feature/{other.id}"
                if not git_mgr.branch_exists(other_branch):
                    continue
                try:
                    other_files = git_mgr.get_modified_files_between(
                        start_commit, other_branch
                    )
                except GitError:
                    other_files = []
                if phase.file_scope:
                    for scope_pattern in phase.file_scope:
                        match = any(
                            f.startswith(scope_pattern) or f == scope_pattern
                            for f in other_files
                        )
                        if match:
                            return [
                                TextContent(
                                    type="text",
                                    text="Error: Конфликт файлов. Выполняй фазы строго последовательно",
                                )
                            ]

        state_machine.transition(phase_id, PhaseStatus.IN_PROGRESS)

        branch_name = f"feature/{phase_id}"
        divergence = git_mgr.get_current_commit_hash()

        if git_mgr.branch_exists(branch_name):
            git_mgr.switch_branch(branch_name)
        else:
            git_mgr.create_branch(branch_name)

        _set_plan_status(phase_id, "in_progress")
        git_mgr.commit(f"Start phase {phase_id}")

        state_machine.set_start_commit(phase_id, divergence)

        error = _validate_plan_or_restore()
        if error:
            return [TextContent(type="text", text=error)]

        return [
            TextContent(
                type="text",
                text=f"Phase '{phase_id}' started. Branch 'feature/{phase_id}' created.",
            )
        ]
    except (ValueError, GitError) as e:
        return [TextContent(type="text", text=f"Error: {e}")]


async def handle_commit_phase(phase_id: str, commit_message: str) -> list[TextContent]:
    _create_file_backups()
    _sync_state_from_plan()

    phase = state_machine.get_phase(phase_id)
    if not phase:
        return [TextContent(type="text", text=f"Error: Phase '{phase_id}' not found")]

    if phase.status != PhaseStatus.IN_PROGRESS:
        return [
            TextContent(
                type="text",
                text=f"Error: Phase '{phase_id}' is not in progress (status: {phase.status.value})",
            )
        ]

    try:
        commit_hash = git_mgr.commit(commit_message)
        return [
            TextContent(
                type="text",
                text=f"Phase '{phase_id}': Changes committed with message '{commit_message}' (hash: {commit_hash})",
            )
        ]
    except GitError as e:
        return [TextContent(type="text", text=f"Error: {e}")]


async def handle_complete_phase(
    phase_id: str,
    summary: str,
    executor_name: str = "Unknown",
    problems: str = "",
) -> list[TextContent]:
    _create_file_backups()
    _sync_state_from_plan()

    phase = state_machine.get_phase(phase_id)
    if not phase:
        return [TextContent(type="text", text=f"Error: Phase '{phase_id}' not found")]

    if not summary:
        return [
            TextContent(type="text", text="Error: Summary is required for complete_phase")
        ]

    if phase.status != PhaseStatus.IN_PROGRESS:
        return [
            TextContent(
                type="text",
                text=f"Error: Phase '{phase_id}' is not in progress (status: {phase.status.value})",
            )
        ]

    try:
        state_machine.transition(phase_id, PhaseStatus.COMPLETED)

        branch_name = f"feature/{phase_id}"
        current_branch = git_mgr.get_current_branch()

        if current_branch != branch_name:
            git_mgr.switch_branch(branch_name)

        _set_plan_status(phase_id, "completed")
        git_mgr.commit(f"Complete phase {phase_id}")

        merge_hash = git_mgr.merge_branch(branch_name, "main")
        git_mgr.delete_branch(branch_name)

        _append_agents_log(phase_id, summary, merge_hash, executor_name, problems)

        error = _validate_plan_or_restore()
        if error:
            return [TextContent(type="text", text=error)]

        return [
            TextContent(
                type="text",
                text=f"Phase '{phase_id}' completed. Branch merged to main. Log updated.",
            )
        ]
    except (ValueError, GitError) as e:
        return [TextContent(type="text", text=f"Error: {e}")]


async def handle_fail_phase(phase_id: str, error_log: str) -> list[TextContent]:
    _create_file_backups()
    _sync_state_from_plan()

    phase = state_machine.get_phase(phase_id)
    if not phase:
        return [TextContent(type="text", text=f"Error: Phase '{phase_id}' not found")]

    try:
        state_machine.transition(phase_id, PhaseStatus.FAILED)

        branch_name = f"feature/{phase_id}"
        current_branch = git_mgr.get_current_branch()

        if git_mgr.branch_exists(branch_name):
            divergence = state_machine.get_start_commit(phase_id)

            if current_branch == branch_name:
                if divergence:
                    try:
                        git_mgr.hard_reset(divergence)
                    except GitError:
                        try:
                            git_mgr.stash_changes()
                        except GitError:
                            pass

                git_mgr.switch_branch("main")

            try:
                git_mgr.delete_branch(branch_name)
            except GitError:
                pass

        _set_plan_status(phase_id, "failed")

        if not git_mgr.is_repo_clean():
            git_mgr.commit(f"Fail phase {phase_id}: {error_log[:60]}")

        error = _validate_plan_or_restore()
        if error:
            return [TextContent(type="text", text=error)]

        return [
            TextContent(
                type="text",
                text=f"Phase '{phase_id}' failed. Changes rolled back. Error: {error_log}",
            )
        ]
    except (ValueError, GitError) as e:
        return [TextContent(type="text", text=f"Error: {e}")]


async def main():
    async with stdio_server() as (read_stream, write_stream):
        await app.run(read_stream, write_stream, app.create_initialization_options())


if __name__ == "__main__":
    import asyncio

    asyncio.run(main())
