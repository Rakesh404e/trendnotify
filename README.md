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

## Security Architecture

Capabilities are centrally named and are evaluated by a default-deny policy:
an agent must declare a capability, its role must be allowed (and not denied),
and any configured scope constraints must match. High-risk capabilities require
an approval request with requester, reason, context, expiry, and an explicit
approve or reject decision.

Agents request an opaque, scoped credential reference from the credential broker
only after authorization. The current broker intentionally does not retrieve
secrets; future implementations can use short-lived credentials without
changing agent-facing interfaces. Redaction is applied to task payloads, normal
outputs, events, and audit metadata. Audit records cover authorization,
approval, credential, and tool-execution decisions without secret values.

AWS integration will use EC2 IAM roles, least-privilege policies, SSM, and
short-lived credentials. No long-lived access keys belong on the instance. See
[AWS security design](docs/aws-security.md) for the intended integration model.
