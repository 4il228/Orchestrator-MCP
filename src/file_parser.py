"""Front Matter parser and validator for PLAN.md, SPEC.md, AGENTS.md files."""

import re
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Optional

import yaml


class ValidationError(Exception):
    """Raised when file structure validation fails."""
    pass


class ParseError(Exception):
    """Raised when YAML/Markdown parsing fails."""
    pass


class PhaseStatus(str, Enum):
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"


VALID_STATUSES = {s.value for s in PhaseStatus}


@dataclass
class PhaseData:
    id: str
    name: str
    depends_on: list[str] = field(default_factory=list)
    status: str = "pending"
    parallel: bool = False
    file_scope: list[str] = field(default_factory=list)


@dataclass
class PlanFileData:
    phases: list[PhaseData] = field(default_factory=list)
    body: str = ""


class FrontMatterParser:
    """Parser for Markdown files with YAML Front Matter."""

    FRONT_MATTER_PATTERN = re.compile(
        r"^---\s*\n(.*?)\n---\s*\n(.*)$", re.DOTALL
    )

    @staticmethod
    def parse(content: str) -> tuple[dict[str, Any], str]:
        """Parse content into (front_matter_dict, body_text)."""
        match = FrontMatterParser.FRONT_MATTER_PATTERN.match(content.strip())
        if not match:
            raise ParseError("No valid YAML Front Matter found (expected --- delimiters)")

        yaml_str, body = match.groups()
        try:
            front_matter = yaml.safe_load(yaml_str)
        except yaml.YAMLError as e:
            raise ParseError(f"Invalid YAML syntax in Front Matter: {e}")

        if not isinstance(front_matter, dict):
            raise ParseError("Front Matter must be a YAML mapping")

        return front_matter, body

    @staticmethod
    def serialize(front_matter: dict[str, Any], body: str) -> str:
        """Serialize front_matter dict and body back to Markdown format."""
        yaml_str = yaml.dump(front_matter, default_flow_style=False, allow_unicode=True)
        return f"---\n{yaml_str}---\n{body}"


class PlanParser:
    """Specialized parser for PLAN.md files."""

    @staticmethod
    def read(file_path: str | Path) -> PlanFileData:
        """Read and parse PLAN.md into PlanFileData."""
        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"File not found: {path}")

        content = path.read_text(encoding="utf-8")
        return PlanParser.parse_content(content)

    @staticmethod
    def parse_content(content: str) -> PlanFileData:
        """Parse PLAN.md content string into PlanFileData."""
        front_matter, body = FrontMatterParser.parse(content)

        phases = []
        if "phases" in front_matter:
            for phase_dict in front_matter["phases"]:
                phase = PlanParser._parse_phase(phase_dict)
                phases.append(phase)

        return PlanFileData(phases=phases, body=body)

    @staticmethod
    def _parse_phase(data: dict[str, Any]) -> PhaseData:
        """Parse a single phase dictionary."""
        required_fields = ["id", "name"]
        for field_name in required_fields:
            if field_name not in data:
                raise ValidationError(f"Phase missing required field: '{field_name}'")

        status = data.get("status", "pending")
        if status not in VALID_STATUSES:
            raise ValidationError(
                f"Invalid status '{status}' for phase '{data['id']}'. "
                f"Must be one of: {VALID_STATUSES}"
            )

        return PhaseData(
            id=str(data["id"]),
            name=str(data["name"]),
            depends_on=data.get("depends_on", []),
            status=status,
            parallel=data.get("parallel", False),
            file_scope=data.get("file_scope", []),
        )

    @staticmethod
    def write(file_path: str | Path, plan_data: PlanFileData) -> None:
        """Write PlanFileData back to PLAN.md file."""
        phases_list = []
        for phase in plan_data.phases:
            phase_dict = {
                "id": phase.id,
                "name": phase.name,
                "depends_on": phase.depends_on,
                "status": phase.status,
                "parallel": phase.parallel,
            }
            if phase.file_scope:
                phase_dict["file_scope"] = phase.file_scope
            phases_list.append(phase_dict)

        front_matter = {"phases": phases_list}
        content = FrontMatterParser.serialize(front_matter, plan_data.body)

        path = Path(file_path)
        path.write_text(content, encoding="utf-8")

    @staticmethod
    def update_phase_status(file_path: str | Path, phase_id: str, new_status: str) -> PlanFileData:
        """Update a specific phase's status in PLAN.md and return updated data."""
        if new_status not in VALID_STATUSES:
            raise ValidationError(
                f"Invalid status '{new_status}'. Must be one of: {VALID_STATUSES}"
            )

        plan_data = PlanParser.read(file_path)
        phase_found = False
        for phase in plan_data.phases:
            if phase.id == phase_id:
                phase.status = new_status
                phase_found = True
                break

        if not phase_found:
            raise ValidationError(f"Phase '{phase_id}' not found in PLAN.md")

        PlanParser.write(file_path, plan_data)
        return plan_data


def validate_plan_file(file_path: str | Path) -> list[str]:
    """Validate PLAN.md structure and return list of errors (empty = valid)."""
    errors = []
    try:
        plan_data = PlanParser.read(file_path)
    except (ParseError, FileNotFoundError) as e:
        return [str(e)]

    phase_ids = set()
    for phase in plan_data.phases:
        if phase.id in phase_ids:
            errors.append(f"Duplicate phase ID: '{phase.id}'")
        phase_ids.add(phase.id)

        if phase.status not in VALID_STATUSES:
            errors.append(f"Phase '{phase.id}': invalid status '{phase.status}'")

        for dep in phase.depends_on:
            if dep not in phase_ids and dep not in {p.id for p in plan_data.phases}:
                errors.append(f"Phase '{phase.id}': depends on unknown phase '{dep}'")

    return errors
