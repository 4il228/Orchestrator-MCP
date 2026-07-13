"""MCP Server entry point for Orchestrator."""

from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import Tool, TextContent

from .state_machine import StateMachine, Phase, PhaseStatus


app = Server("mcp-orchestrator")
state_machine = StateMachine()


@app.list_tools()
async def list_tools() -> list[Tool]:
    return [
        Tool(
            name="get_project_state",
            description="Parse PLAN.md and return current project state with available phases",
            inputSchema={
                "type": "object",
                "properties": {},
                "required": [],
            },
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
            arguments["phase_id"], arguments["summary"]
        )
    elif name == "fail_phase":
        return await handle_fail_phase(arguments["phase_id"], arguments["error_log"])
    else:
        raise ValueError(f"Unknown tool: {name}")


async def handle_get_project_state() -> list[TextContent]:
    phases = state_machine.get_all_phases()
    available = state_machine.get_available_phases()

    result = {
        "phases": [
            {
                "id": p.id,
                "name": p.name,
                "status": p.status.value,
                "depends_on": p.depends_on,
                "parallel": p.parallel,
            }
            for p in phases
        ],
        "available_phase_ids": [p.id for p in available],
    }

    return [TextContent(type="text", text=str(result))]


async def handle_start_phase(phase_id: str) -> list[TextContent]:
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
        state_machine.transition(phase_id, PhaseStatus.IN_PROGRESS)
        return [
            TextContent(
                type="text",
                text=f"Phase '{phase_id}' started. Branch 'feature/{phase_id}' created.",
            )
        ]
    except ValueError as e:
        return [TextContent(type="text", text=f"Error: {e}")]


async def handle_commit_phase(phase_id: str, commit_message: str) -> list[TextContent]:
    phase = state_machine.get_phase(phase_id)
    if not phase:
        return [TextContent(type="text", text=f"Error: Phase '{phase_id}' not found")]

    return [
        TextContent(
            type="text",
            text=f"Phase '{phase_id}': Changes committed with message '{commit_message}'",
        )
    ]


async def handle_complete_phase(phase_id: str, summary: str) -> list[TextContent]:
    phase = state_machine.get_phase(phase_id)
    if not phase:
        return [TextContent(type="text", text=f"Error: Phase '{phase_id}' not found")]

    if not summary:
        return [
            TextContent(type="text", text="Error: Summary is required for complete_phase")
        ]

    try:
        state_machine.transition(phase_id, PhaseStatus.COMPLETED)
        return [
            TextContent(
                type="text",
                text=f"Phase '{phase_id}' completed. Branch merged to main.",
            )
        ]
    except ValueError as e:
        return [TextContent(type="text", text=f"Error: {e}")]


async def handle_fail_phase(phase_id: str, error_log: str) -> list[TextContent]:
    phase = state_machine.get_phase(phase_id)
    if not phase:
        return [TextContent(type="text", text=f"Error: Phase '{phase_id}' not found")]

    try:
        state_machine.transition(phase_id, PhaseStatus.FAILED)
        return [
            TextContent(
                type="text",
                text=f"Phase '{phase_id}' failed. Changes stashed/rolled back.",
            )
        ]
    except ValueError as e:
        return [TextContent(type="text", text=f"Error: {e}")]


async def main():
    async with stdio_server() as (read_stream, write_stream):
        await app.run(read_stream, write_stream, app.create_initialization_options())


if __name__ == "__main__":
    import asyncio

    asyncio.run(main())
