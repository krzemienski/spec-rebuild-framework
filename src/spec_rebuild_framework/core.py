"""Spec Rebuild Framework — Full application rebuild from specification documents.

Parses YAML/JSON specification files, builds a dependency graph of tasks across
phases, validates phase gates, manages agent delegation, and tracks rebuild
progress. Designed for the 52-task, 8-phase rebuild pattern.
"""

from __future__ import annotations

import json
import hashlib
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Optional


class TaskState(Enum):
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETE = "complete"
    FAILED = "failed"
    BLOCKED = "blocked"
    SKIPPED = "skipped"


class GateResult(Enum):
    PASSED = "passed"
    FAILED = "failed"
    PENDING = "pending"


@dataclass(frozen=True)
class SpecTask:
    task_id: str
    title: str
    description: str
    phase: int
    dependencies: tuple[str, ...] = ()
    agent_type: str = "executor"
    estimated_minutes: int = 30
    validation_criteria: tuple[str, ...] = ()
    files_to_create: tuple[str, ...] = ()
    files_to_modify: tuple[str, ...] = ()


@dataclass(frozen=True)
class TaskResult:
    task_id: str
    state: TaskState
    started_at: Optional[str] = None
    finished_at: Optional[str] = None
    duration_minutes: float = 0.0
    evidence: tuple[str, ...] = ()
    error_message: Optional[str] = None


@dataclass(frozen=True)
class PhaseGate:
    phase: int
    name: str
    criteria: tuple[str, ...]
    result: GateResult = GateResult.PENDING
    evidence: tuple[str, ...] = ()
    evaluated_at: Optional[str] = None


@dataclass(frozen=True)
class Phase:
    number: int
    name: str
    description: str
    tasks: tuple[SpecTask, ...] = ()
    gate: Optional[PhaseGate] = None

    @property
    def task_count(self) -> int:
        return len(self.tasks)


@dataclass(frozen=True)
class RebuildSpec:
    name: str
    version: str
    description: str
    phases: tuple[Phase, ...]
    created_at: str = ""

    @property
    def total_tasks(self) -> int:
        return sum(p.task_count for p in self.phases)


def parse_spec(raw: dict[str, Any]) -> RebuildSpec:
    """Parse a raw specification dictionary into a RebuildSpec."""
    phases = []
    for p_data in raw.get("phases", []):
        tasks = []
        for t_data in p_data.get("tasks", []):
            tasks.append(SpecTask(
                task_id=t_data["id"],
                title=t_data["title"],
                description=t_data.get("description", ""),
                phase=p_data["number"],
                dependencies=tuple(t_data.get("dependencies", [])),
                agent_type=t_data.get("agent_type", "executor"),
                estimated_minutes=t_data.get("estimated_minutes", 30),
                validation_criteria=tuple(t_data.get("validation_criteria", [])),
                files_to_create=tuple(t_data.get("files_to_create", [])),
                files_to_modify=tuple(t_data.get("files_to_modify", [])),
            ))
        gate_data = p_data.get("gate", {})
        gate = PhaseGate(
            phase=p_data["number"],
            name=gate_data.get("name", f"Phase {p_data['number']} Gate"),
            criteria=tuple(gate_data.get("criteria", [])),
        ) if gate_data else None
        phases.append(Phase(
            number=p_data["number"],
            name=p_data["name"],
            description=p_data.get("description", ""),
            tasks=tuple(tasks),
            gate=gate,
        ))
    return RebuildSpec(
        name=raw.get("name", "Unnamed"),
        version=raw.get("version", "1.0"),
        description=raw.get("description", ""),
        phases=tuple(sorted(phases, key=lambda p: p.number)),
        created_at=raw.get("created_at", datetime.now(timezone.utc).isoformat()),
    )


def load_spec_file(filepath: str | Path) -> RebuildSpec:
    """Load a rebuild specification from a JSON or YAML file."""
    path = Path(filepath)
    content = path.read_text(encoding="utf-8")
    if path.suffix in (".yaml", ".yml"):
        try:
            import yaml
            raw = yaml.safe_load(content)
        except ImportError:
            raise RuntimeError("PyYAML required for YAML specs: pip install pyyaml")
    else:
        raw = json.loads(content)
    return parse_spec(raw)


class DependencyGraph:
    """Manages task dependency resolution and execution ordering."""

    def __init__(self, spec: RebuildSpec):
        self._tasks: dict[str, SpecTask] = {}
        self._dependents: dict[str, set[str]] = {}
        for phase in spec.phases:
            for task in phase.tasks:
                self._tasks[task.task_id] = task
                self._dependents[task.task_id] = set()
        for tid, task in self._tasks.items():
            for dep in task.dependencies:
                if dep in self._dependents:
                    self._dependents[dep].add(tid)

    def get_ready_tasks(self, completed: set[str], in_progress: set[str]) -> list[SpecTask]:
        """Return tasks whose dependencies are all satisfied and not yet started."""
        ready = []
        for tid, task in self._tasks.items():
            if tid in completed or tid in in_progress:
                continue
            if all(d in completed for d in task.dependencies):
                ready.append(task)
        return sorted(ready, key=lambda t: (t.phase, t.task_id))

    def detect_cycles(self) -> list[list[str]]:
        """Detect circular dependencies using DFS."""
        visited: set[str] = set()
        rec_stack: set[str] = set()
        cycles: list[list[str]] = []

        def _dfs(node: str, path: list[str]) -> None:
            visited.add(node)
            rec_stack.add(node)
            path.append(node)
            task = self._tasks.get(node)
            if task:
                for dep in task.dependencies:
                    if dep not in visited:
                        _dfs(dep, path)
                    elif dep in rec_stack:
                        cycle_start = path.index(dep)
                        cycles.append(path[cycle_start:] + [dep])
            path.pop()
            rec_stack.discard(node)

        for tid in self._tasks:
            if tid not in visited:
                _dfs(tid, [])
        return cycles

    @property
    def all_task_ids(self) -> set[str]:
        return set(self._tasks.keys())


class RebuildExecutor:
    """Manages phased rebuild execution with gate validation."""

    def __init__(self, spec: RebuildSpec):
        self.spec = spec
        self.graph = DependencyGraph(spec)
        self._results: dict[str, TaskResult] = {}
        self._phase_gates: dict[int, PhaseGate] = {}
        self._current_phase = 1
        self._started_at = datetime.now(timezone.utc).isoformat()

    @property
    def completed(self) -> set[str]:
        return {tid for tid, r in self._results.items() if r.state == TaskState.COMPLETE}

    @property
    def in_progress(self) -> set[str]:
        return {tid for tid, r in self._results.items() if r.state == TaskState.IN_PROGRESS}

    @property
    def failed(self) -> set[str]:
        return {tid for tid, r in self._results.items() if r.state == TaskState.FAILED}

    def get_next_tasks(self, max_parallel: int = 3) -> list[SpecTask]:
        """Get the next batch of tasks ready for execution in the current phase."""
        ready = self.graph.get_ready_tasks(self.completed, self.in_progress)
        phase_ready = [t for t in ready if t.phase == self._current_phase]
        return phase_ready[:max_parallel]

    def start_task(self, task_id: str) -> TaskResult:
        """Mark a task as in-progress."""
        result = TaskResult(
            task_id=task_id,
            state=TaskState.IN_PROGRESS,
            started_at=datetime.now(timezone.utc).isoformat(),
        )
        self._results = {**self._results, task_id: result}
        return result

    def complete_task(self, task_id: str, evidence: tuple[str, ...] = ()) -> TaskResult:
        """Mark a task as complete with evidence."""
        prev = self._results.get(task_id)
        started = prev.started_at if prev else datetime.now(timezone.utc).isoformat()
        now = datetime.now(timezone.utc).isoformat()
        result = TaskResult(
            task_id=task_id,
            state=TaskState.COMPLETE,
            started_at=started,
            finished_at=now,
            evidence=evidence,
        )
        self._results = {**self._results, task_id: result}
        return result

    def fail_task(self, task_id: str, error: str) -> TaskResult:
        """Mark a task as failed."""
        prev = self._results.get(task_id)
        result = TaskResult(
            task_id=task_id,
            state=TaskState.FAILED,
            started_at=prev.started_at if prev else None,
            finished_at=datetime.now(timezone.utc).isoformat(),
            error_message=error,
        )
        self._results = {**self._results, task_id: result}
        return result

    def evaluate_phase_gate(self, phase_num: int, evidence: tuple[str, ...] = ()) -> PhaseGate:
        """Evaluate if a phase gate passes (all phase tasks complete)."""
        phase = next((p for p in self.spec.phases if p.number == phase_num), None)
        if not phase:
            return PhaseGate(phase=phase_num, name="Unknown", criteria=(), result=GateResult.FAILED)

        phase_task_ids = {t.task_id for t in phase.tasks}
        all_complete = phase_task_ids.issubset(self.completed)
        any_failed = bool(phase_task_ids & self.failed)

        if any_failed:
            result = GateResult.FAILED
        elif all_complete:
            result = GateResult.PASSED
        else:
            result = GateResult.PENDING

        gate = PhaseGate(
            phase=phase_num,
            name=phase.gate.name if phase.gate else f"Phase {phase_num} Gate",
            criteria=phase.gate.criteria if phase.gate else (),
            result=result,
            evidence=evidence,
            evaluated_at=datetime.now(timezone.utc).isoformat(),
        )
        self._phase_gates = {**self._phase_gates, phase_num: gate}

        if result == GateResult.PASSED and phase_num == self._current_phase:
            self._current_phase = phase_num + 1

        return gate

    def get_progress(self) -> dict[str, Any]:
        """Return current rebuild progress."""
        total = self.spec.total_tasks
        done = len(self.completed)
        return {
            "spec_name": self.spec.name,
            "started_at": self._started_at,
            "current_phase": self._current_phase,
            "total_phases": len(self.spec.phases),
            "total_tasks": total,
            "completed_tasks": done,
            "failed_tasks": len(self.failed),
            "in_progress_tasks": len(self.in_progress),
            "completion_percentage": round(done / total * 100, 1) if total else 0.0,
            "phase_gates": {
                str(pn): g.result.value for pn, g in self._phase_gates.items()
            },
        }

    def get_phase_summary(self) -> str:
        """Generate a text summary of all phases."""
        lines = []
        for phase in self.spec.phases:
            task_ids = {t.task_id for t in phase.tasks}
            done = len(task_ids & self.completed)
            total = len(task_ids)
            gate = self._phase_gates.get(phase.number)
            gate_str = gate.result.value if gate else "not evaluated"
            indicator = "[x]" if done == total else "[ ]"
            lines.append(f"{indicator} Phase {phase.number}: {phase.name} — {done}/{total} tasks — gate: {gate_str}")
        return "\n".join(lines)


def create_sample_spec() -> dict[str, Any]:
    """Create a sample rebuild specification for demonstration."""
    return {
        "name": "awesome-list-rebuild",
        "version": "2.0",
        "description": "Complete rebuild of awesome-list application",
        "phases": [
            {
                "number": 1,
                "name": "Foundation",
                "description": "Project structure, configs, base dependencies",
                "gate": {"name": "Foundation Gate", "criteria": ["Project builds", "Dependencies resolve"]},
                "tasks": [
                    {"id": "1.1", "title": "Initialize project", "description": "Create project structure", "dependencies": [], "estimated_minutes": 5, "files_to_create": ["package.json", "tsconfig.json"]},
                    {"id": "1.2", "title": "Configure build", "description": "Set up build pipeline", "dependencies": ["1.1"], "estimated_minutes": 10, "files_to_create": ["vite.config.ts"]},
                    {"id": "1.3", "title": "Setup database", "description": "Configure Supabase schema", "dependencies": ["1.1"], "estimated_minutes": 15, "files_to_create": ["supabase/schema.sql"]},
                ],
            },
            {
                "number": 2,
                "name": "Core Models",
                "description": "Data models and repositories",
                "gate": {"name": "Models Gate", "criteria": ["All models compile", "Repository pattern implemented"]},
                "tasks": [
                    {"id": "2.1", "title": "User model", "dependencies": ["1.3"], "description": "User entity and repository", "files_to_create": ["src/models/user.ts"]},
                    {"id": "2.2", "title": "Item model", "dependencies": ["1.3"], "description": "Item entity and repository", "files_to_create": ["src/models/item.ts"]},
                    {"id": "2.3", "title": "Category model", "dependencies": ["1.3"], "description": "Category entity and repository", "files_to_create": ["src/models/category.ts"]},
                ],
            },
            {
                "number": 3,
                "name": "API Layer",
                "description": "REST endpoints and middleware",
                "gate": {"name": "API Gate", "criteria": ["All endpoints respond", "Auth middleware works"]},
                "tasks": [
                    {"id": "3.1", "title": "Auth middleware", "dependencies": ["2.1"], "description": "JWT authentication", "files_to_create": ["src/api/auth.ts"]},
                    {"id": "3.2", "title": "Item endpoints", "dependencies": ["2.2", "3.1"], "description": "CRUD for items", "files_to_create": ["src/api/items.ts"]},
                    {"id": "3.3", "title": "Category endpoints", "dependencies": ["2.3", "3.1"], "description": "CRUD for categories", "files_to_create": ["src/api/categories.ts"]},
                ],
            },
        ],
    }
