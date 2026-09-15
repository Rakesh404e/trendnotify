# TrendNotify

A modular, capability-gated foundation for an autonomous multi-agent system.

## Foundation

The current implementation establishes only the orchestration contracts:

- agent descriptors and handler interface
- agent registry and FIFO task queue
- default-deny capability policy with explicit approvals
- in-memory event bus, memory store, and tool registry
- orchestrator lifecycle coordination and configuration loading

No specialist agents, external integrations, credentials, deployment logic, dashboard,
payments, or social publishing are implemented.

Configuration files in `config/` deliberately use JSON syntax (valid YAML 1.2) so
the foundation has no YAML parsing dependency. High-risk capabilities require an
approval record before a registered tool can run.

Run the standard-library test suite with:

```sh
python3 -m unittest discover -s tests -v
```
