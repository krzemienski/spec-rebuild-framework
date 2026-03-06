"""CLI for Spec Rebuild Framework."""

from __future__ import annotations

import argparse
import json
import sys

from .core import load_spec_file, parse_spec, create_sample_spec, RebuildExecutor, DependencyGraph


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="spec-rebuild",
        description="Full application rebuild from specification documents",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    # validate
    vp = subparsers.add_parser("validate", help="Validate a spec file")
    vp.add_argument("spec_file", help="Path to spec JSON/YAML file")

    # plan
    pp = subparsers.add_parser("plan", help="Generate execution plan from spec")
    pp.add_argument("spec_file", help="Path to spec JSON/YAML file")
    pp.add_argument("--parallel", type=int, default=3, help="Max parallel tasks per wave")

    # sample
    subparsers.add_parser("sample", help="Generate a sample spec file")

    # simulate
    sp = subparsers.add_parser("simulate", help="Simulate rebuild execution")
    sp.add_argument("spec_file", help="Path to spec JSON/YAML file")

    args = parser.parse_args()

    if args.command == "sample":
        print(json.dumps(create_sample_spec(), indent=2))

    elif args.command == "validate":
        spec = load_spec_file(args.spec_file)
        graph = DependencyGraph(spec)
        cycles = graph.detect_cycles()
        print(f"Spec: {spec.name} v{spec.version}")
        print(f"Phases: {len(spec.phases)}")
        print(f"Tasks: {spec.total_tasks}")
        if cycles:
            print(f"WARNING: {len(cycles)} circular dependency(ies) detected!")
            for c in cycles:
                print(f"  Cycle: {' -> '.join(c)}")
            sys.exit(1)
        else:
            print("No circular dependencies. Spec is valid.")

    elif args.command == "plan":
        spec = load_spec_file(args.spec_file)
        executor = RebuildExecutor(spec)
        for phase in spec.phases:
            print(f"\nPhase {phase.number}: {phase.name}")
            print(f"  Tasks: {phase.task_count}")
            for task in phase.tasks:
                deps = f" (deps: {', '.join(task.dependencies)})" if task.dependencies else ""
                print(f"    [{task.task_id}] {task.title}{deps}")

    elif args.command == "simulate":
        spec = load_spec_file(args.spec_file)
        executor = RebuildExecutor(spec)
        for phase in spec.phases:
            print(f"\n--- Phase {phase.number}: {phase.name} ---")
            for task in phase.tasks:
                executor.start_task(task.task_id)
                executor.complete_task(task.task_id, evidence=(f"{task.title} done",))
                print(f"  [x] {task.task_id}: {task.title}")
            gate = executor.evaluate_phase_gate(phase.number)
            print(f"  Gate: {gate.result.value}")
        print(f"\n{executor.get_phase_summary()}")
        progress = executor.get_progress()
        print(f"\nResult: {progress['completion_percentage']}% complete")


if __name__ == "__main__":
    main()
