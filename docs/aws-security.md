# AWS Security Design

TrendNotify will use an EC2 instance profile rather than long-lived AWS access
keys. The instance profile and each future workload role will follow least
privilege: permissions map to a named capability and a constrained resource
scope.

AWS Systems Manager is the administrative access path. Future tools request a
capability from the orchestrator; policy and approval checks occur before a
credential broker issues an opaque, short-lived reference. The future broker may
exchange that reference for STS role credentials or a narrowly scoped
Secrets Manager retrieval, but agents will never receive raw values or broad
AWS credentials.

Production deployment and destructive infrastructure operations remain
approval-gated. This phase creates no IAM roles, policies, SSM documents, or
AWS resources.
