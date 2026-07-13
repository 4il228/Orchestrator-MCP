"""Tests for State Machine initialization and basic operations."""

import pytest
from src.state_machine import StateMachine, Phase, PhaseStatus


class TestStateMachine:
    def test_init_empty(self):
        sm = StateMachine()
        assert sm.get_all_phases() == []

    def test_register_phase(self):
        sm = StateMachine()
        phase = Phase(id="phase_1", name="Test Phase")
        sm.register_phase(phase)
        assert sm.get_phase("phase_1") is phase

    def test_get_nonexistent_phase(self):
        sm = StateMachine()
        assert sm.get_phase("nonexistent") is None

    def test_initial_status_pending(self):
        sm = StateMachine()
        phase = Phase(id="phase_1", name="Test")
        sm.register_phase(phase)
        assert phase.status == PhaseStatus.PENDING

    def test_transition_pending_to_in_progress(self):
        sm = StateMachine()
        phase = Phase(id="phase_1", name="Test")
        sm.register_phase(phase)
        result = sm.transition("phase_1", PhaseStatus.IN_PROGRESS)
        assert result.status == PhaseStatus.IN_PROGRESS
        assert phase.attempt_count == 1

    def test_transition_in_progress_to_completed(self):
        sm = StateMachine()
        phase = Phase(id="phase_1", name="Test")
        sm.register_phase(phase)
        sm.transition("phase_1", PhaseStatus.IN_PROGRESS)
        result = sm.transition("phase_1", PhaseStatus.COMPLETED)
        assert result.status == PhaseStatus.COMPLETED

    def test_transition_in_progress_to_failed(self):
        sm = StateMachine()
        phase = Phase(id="phase_1", name="Test")
        sm.register_phase(phase)
        sm.transition("phase_1", PhaseStatus.IN_PROGRESS)
        result = sm.transition("phase_1", PhaseStatus.FAILED)
        assert result.status == PhaseStatus.FAILED

    def test_invalid_transition_pending_to_completed(self):
        sm = StateMachine()
        phase = Phase(id="phase_1", name="Test")
        sm.register_phase(phase)
        with pytest.raises(ValueError):
            sm.transition("phase_1", PhaseStatus.COMPLETED)

    def test_invalid_transition_nonexistent_phase(self):
        sm = StateMachine()
        with pytest.raises(ValueError):
            sm.transition("nonexistent", PhaseStatus.IN_PROGRESS)

    def test_get_available_phases_no_deps(self):
        sm = StateMachine()
        phase = Phase(id="phase_1", name="Test", depends_on=[])
        sm.register_phase(phase)
        available = sm.get_available_phases()
        assert len(available) == 1
        assert available[0].id == "phase_1"

    def test_get_available_phases_with_unmet_deps(self):
        sm = StateMachine()
        phase1 = Phase(id="phase_1", name="P1")
        phase2 = Phase(id="phase_2", name="P2", depends_on=["phase_1"])
        sm.register_phase(phase1)
        sm.register_phase(phase2)
        available = sm.get_available_phases()
        assert len(available) == 1
        assert available[0].id == "phase_1"

    def test_get_available_phases_with_met_deps(self):
        sm = StateMachine()
        phase1 = Phase(id="phase_1", name="P1")
        phase2 = Phase(id="phase_2", name="P2", depends_on=["phase_1"])
        sm.register_phase(phase1)
        sm.register_phase(phase2)
        sm.transition("phase_1", PhaseStatus.IN_PROGRESS)
        sm.transition("phase_1", PhaseStatus.COMPLETED)
        available = sm.get_available_phases()
        assert len(available) == 1
        assert available[0].id == "phase_2"

    def test_check_loop_limit(self):
        sm = StateMachine()
        phase = Phase(id="phase_1", name="Test")
        sm.register_phase(phase)
        for _ in range(3):
            sm.transition("phase_1", PhaseStatus.IN_PROGRESS)
            sm.transition("phase_1", PhaseStatus.FAILED)
        assert sm.check_loop_limit("phase_1") is True

    def test_check_loop_limit_not_exceeded(self):
        sm = StateMachine()
        phase = Phase(id="phase_1", name="Test")
        sm.register_phase(phase)
        sm.transition("phase_1", PhaseStatus.IN_PROGRESS)
        assert sm.check_loop_limit("phase_1") is False

    def test_start_commit_tracking(self):
        sm = StateMachine()
        sm.set_start_commit("phase_1", "abc123")
        assert sm.get_start_commit("phase_1") == "abc123"

    def test_start_commit_nonexistent(self):
        sm = StateMachine()
        assert sm.get_start_commit("nonexistent") is None
