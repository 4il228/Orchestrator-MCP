"""Tests for Front Matter Parser and Plan File operations."""

import pytest
import tempfile
from pathlib import Path

from src.file_parser import (
    FrontMatterParser,
    PlanParser,
    PlanFileData,
    PhaseData,
    ValidationError,
    ParseError,
    validate_plan_file,
)


SAMPLE_PLAN_CONTENT = """---
phases:
  - id: "phase_1"
    name: "First Phase"
    depends_on: []
    status: "pending"
    parallel: false
  - id: "phase_2"
    name: "Second Phase"
    depends_on: ["phase_1"]
    status: "pending"
    parallel: true
---

# Plan Description

Phase 1 does something.
Phase 2 does something else.
"""


class TestFrontMatterParser:
    def test_parse_valid_front_matter(self):
        content = """---
key: value
list:
  - item1
  - item2
---
Body text here.
"""
        fm, body = FrontMatterParser.parse(content)
        assert fm["key"] == "value"
        assert fm["list"] == ["item1", "item2"]
        assert "Body text here." in body

    def test_parse_no_front_matter(self):
        content = "Just plain markdown without front matter."
        with pytest.raises(ParseError, match="No valid YAML Front Matter"):
            FrontMatterParser.parse(content)

    def test_parse_invalid_yaml(self):
        content = """---
{invalid yaml: [
---
Body"""
        with pytest.raises(ParseError, match="Invalid YAML syntax"):
            FrontMatterParser.parse(content)

    def test_parse_non_dict_front_matter(self):
        content = """---
- item1
- item2
---
Body"""
        with pytest.raises(ParseError, match="Front Matter must be a YAML mapping"):
            FrontMatterParser.parse(content)

    def test_serialize_roundtrip(self):
        original_fm = {"phases": [{"id": "p1", "status": "pending"}]}
        original_body = "# Test Body"
        serialized = FrontMatterParser.serialize(original_fm, original_body)
        parsed_fm, parsed_body = FrontMatterParser.parse(serialized)
        assert parsed_fm == original_fm
        assert "# Test Body" in parsed_body


class TestPlanParser:
    def test_parse_content_valid(self):
        plan = PlanParser.parse_content(SAMPLE_PLAN_CONTENT)
        assert len(plan.phases) == 2
        assert plan.phases[0].id == "phase_1"
        assert plan.phases[0].name == "First Phase"
        assert plan.phases[0].depends_on == []
        assert plan.phases[0].status == "pending"
        assert plan.phases[0].parallel is False
        assert plan.phases[1].id == "phase_2"
        assert plan.phases[1].parallel is True
        assert "Plan Description" in plan.body

    def test_parse_content_missing_id(self):
        content = """---
phases:
  - name: "No ID Phase"
    status: "pending"
---
Body"""
        with pytest.raises(ValidationError, match="missing required field: 'id'"):
            PlanParser.parse_content(content)

    def test_parse_content_missing_name(self):
        content = """---
phases:
  - id: "phase_1"
    status: "pending"
---
Body"""
        with pytest.raises(ValidationError, match="missing required field: 'name'"):
            PlanParser.parse_content(content)

    def test_parse_content_invalid_status(self):
        content = """---
phases:
  - id: "phase_1"
    name: "Test"
    status: "invalid_status"
---
Body"""
        with pytest.raises(ValidationError, match="Invalid status"):
            PlanParser.parse_content(content)

    def test_parse_content_defaults(self):
        content = """---
phases:
  - id: "phase_1"
    name: "Test"
---
Body"""
        plan = PlanParser.parse_content(content)
        assert plan.phases[0].depends_on == []
        assert plan.phases[0].status == "pending"
        assert plan.phases[0].parallel is False

    def test_write_and_read_back(self):
        with tempfile.NamedTemporaryFile(mode="w", suffix=".md", delete=False) as f:
            tmp_path = f.name

        try:
            original = PlanFileData(
                phases=[
                    PhaseData(id="p1", name="Phase 1", depends_on=[], status="completed"),
                    PhaseData(id="p2", name="Phase 2", depends_on=["p1"], status="pending", parallel=True),
                ],
                body="# Project Plan\n\nSome description.",
            )
            PlanParser.write(tmp_path, original)

            read_back = PlanParser.read(tmp_path)
            assert len(read_back.phases) == 2
            assert read_back.phases[0].id == "p1"
            assert read_back.phases[0].status == "completed"
            assert read_back.phases[1].parallel is True
            assert "# Project Plan" in read_back.body
        finally:
            Path(tmp_path).unlink(missing_ok=True)

    def test_update_phase_status(self):
        with tempfile.NamedTemporaryFile(mode="w", suffix=".md", delete=False) as f:
            tmp_path = f.name

        try:
            Path(tmp_path).write_text(SAMPLE_PLAN_CONTENT, encoding="utf-8")
            updated = PlanParser.update_phase_status(tmp_path, "phase_1", "completed")
            assert updated.phases[0].status == "completed"
            assert updated.phases[1].status == "pending"

            re_read = PlanParser.read(tmp_path)
            assert re_read.phases[0].status == "completed"
        finally:
            Path(tmp_path).unlink(missing_ok=True)

    def test_update_nonexistent_phase(self):
        with tempfile.NamedTemporaryFile(mode="w", suffix=".md", delete=False) as f:
            tmp_path = f.name

        try:
            Path(tmp_path).write_text(SAMPLE_PLAN_CONTENT, encoding="utf-8")
            with pytest.raises(ValidationError, match="not found"):
                PlanParser.update_phase_status(tmp_path, "nonexistent", "completed")
        finally:
            Path(tmp_path).unlink(missing_ok=True)

    def test_update_invalid_status(self):
        with tempfile.NamedTemporaryFile(mode="w", suffix=".md", delete=False) as f:
            tmp_path = f.name

        try:
            Path(tmp_path).write_text(SAMPLE_PLAN_CONTENT, encoding="utf-8")
            with pytest.raises(ValidationError, match="Invalid status"):
                PlanParser.update_phase_status(tmp_path, "phase_1", "bogus")
        finally:
            Path(tmp_path).unlink(missing_ok=True)


class TestPlanValidator:
    def test_validate_valid_plan(self):
        with tempfile.NamedTemporaryFile(mode="w", suffix=".md", delete=False) as f:
            tmp_path = f.name

        try:
            Path(tmp_path).write_text(SAMPLE_PLAN_CONTENT, encoding="utf-8")
            errors = validate_plan_file(tmp_path)
            assert errors == []
        finally:
            Path(tmp_path).unlink(missing_ok=True)

    def test_validate_missing_file(self):
        errors = validate_plan_file("nonexistent.md")
        assert len(errors) == 1
        assert "File not found" in errors[0]

    def test_validate_duplicate_phase_ids(self):
        content = """---
phases:
  - id: "phase_1"
    name: "Phase 1"
    status: "pending"
  - id: "phase_1"
    name: "Phase 1 Duplicate"
    status: "pending"
---
Body"""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".md", delete=False) as f:
            tmp_path = f.name

        try:
            Path(tmp_path).write_text(content, encoding="utf-8")
            errors = validate_plan_file(tmp_path)
            assert any("Duplicate phase ID" in e for e in errors)
        finally:
            Path(tmp_path).unlink(missing_ok=True)
