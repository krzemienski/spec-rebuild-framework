# Spec Rebuild Framework

Full application rebuild from specification documents with phased execution and gate validation. Parses JSON/YAML specs, builds dependency graphs, manages agent delegation, and enforces phase gates.

## Quick Start

```bash
pip install -e .
spec-rebuild sample > spec.json
spec-rebuild validate spec.json
spec-rebuild plan spec.json --parallel 3
spec-rebuild simulate spec.json
```

## Architecture

```mermaid
graph TD
    A[Spec File] --> B[Parser]
    B --> C[RebuildSpec]
    C --> D[DependencyGraph]
    C --> E[RebuildExecutor]
    D --> E
    E --> F[Phase 1: Foundation]
    F -->|Gate Pass| G[Phase 2: Models]
    G -->|Gate Pass| H[Phase 3: API]
    H -->|Gate Pass| I[Phase N]
    I --> J[Rebuild Complete]
```

## Usage

```python
from spec_rebuild_framework.core import load_spec_file, RebuildExecutor

spec = load_spec_file("spec.json")
executor = RebuildExecutor(spec)

for task in executor.get_next_tasks():
    executor.start_task(task.task_id)
    executor.complete_task(task.task_id, evidence=("Done",))

gate = executor.evaluate_phase_gate(1)
print(f"Gate: {gate.result.value}")
```

## Part of Agentic Development Series

Post 54 of "Agentic Development: 21 Lessons from 8,481 AI Coding Sessions" by Nick Krzemienski.
