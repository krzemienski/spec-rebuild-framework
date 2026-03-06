"""Basic usage of the Spec Rebuild Framework."""

import json
from spec_rebuild_framework.core import parse_spec, create_sample_spec, RebuildExecutor, DependencyGraph

# Create and parse a sample spec
raw_spec = create_sample_spec()
spec = parse_spec(raw_spec)

print(f"Spec: {spec.name} v{spec.version}")
print(f"Phases: {len(spec.phases)}, Tasks: {spec.total_tasks}")

# Check dependency graph
graph = DependencyGraph(spec)
cycles = graph.detect_cycles()
print(f"Circular dependencies: {len(cycles)}")

# Simulate execution
executor = RebuildExecutor(spec)

for phase in spec.phases:
    print(f"\n--- Phase {phase.number}: {phase.name} ---")

    while True:
        ready = executor.get_next_tasks(max_parallel=3)
        if not ready:
            break
        for task in ready:
            executor.start_task(task.task_id)
            executor.complete_task(task.task_id, evidence=(f"Built {task.title}",))
            print(f"  [x] {task.task_id}: {task.title}")

    gate = executor.evaluate_phase_gate(phase.number, evidence=("Phase complete",))
    print(f"  Gate: {gate.result.value}")

# Final progress
progress = executor.get_progress()
print(f"\nFinal: {progress['completion_percentage']}% complete")
print(executor.get_phase_summary())
