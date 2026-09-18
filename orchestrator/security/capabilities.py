"""Capabilities representing least-privilege actions across TrendNotify."""

from __future__ import annotations

from enum import StrEnum


class Capability(StrEnum):
    GITHUB_READ = "github.read"
    GITHUB_CREATE_BRANCH = "github.create_branch"
    GITHUB_COMMIT = "github.commit"
    GITHUB_CREATE_PR = "github.create_pr"
    GITHUB_MERGE_PR = "github.merge_pr"
    AWS_READ = "aws.read"
    AWS_DEPLOY = "aws.deploy"
    DOCKER_MANAGE = "docker.manage"
    PAYMENTS_MANAGE = "payments.manage"
    SOCIAL_DRAFT = "social.draft"
    SOCIAL_PUBLISH = "social.publish"
    SECRETS_READ = "secrets.read"
    SECRETS_ROTATE = "secrets.rotate"
    LLM_ROUTE = "llm.route"
    DEPLOYMENT_EXECUTE = "deployment.execute"
    DEPLOYMENT_ROLLBACK = "deployment.rollback"
    SOURCE_READ = "source.read"
    RSS_READ = "rss.read"
    REDDIT_READ = "reddit.read"
    HACKERNEWS_READ = "hackernews.read"
    NOTIFICATION_SEND = "notification.send"

    # Phase 11: Control Plane Capabilities
    RUNTIME_READ = "runtime.read"
    RUNTIME_PAUSE = "runtime.pause"
    RUNTIME_RESUME = "runtime.resume"
    SOURCE_CONFIGURE = "source.configure"
    SOURCE_PAUSE = "source.pause"
    SOURCE_RESUME = "source.resume"
    INGESTION_TRIGGER = "ingestion.trigger"
    TREND_READ = "trend.read"
    NOTIFICATION_READ = "notification.read"
    TASK_READ = "task.read"
    TOPIC_FILTER_CONFIGURE = "topic.filter.configure"
    NOTIFICATION_RULE_CONFIGURE = "notification.rule.configure"
    RESEARCH_TRIGGER = "research.trigger"

    # Platform & Multi-Product / Multi-Tenant Abstractions
    PRODUCT_READ = "product.read"
    PRODUCT_CONFIGURE = "product.configure"
    PRODUCT_MANAGE = "product.manage"
    WORKSPACE_READ = "workspace.read"
    WORKSPACE_CREATE = "workspace.create"
    WORKFLOW_READ = "workflow.read"
    WORKFLOW_EXECUTE = "workflow.execute"

    # Phase 13: Autonomous Product Operator
    OPERATOR_READ = "operator.read"
    OPERATOR_TRIGGER = "operator.trigger"
    OPPORTUNITY_READ = "opportunity.read"
    OPPORTUNITY_MANAGE = "opportunity.manage"

    # Phase 14: Autonomous Skill + MCP + Knowledge Acquisition
    SKILL_READ = "skill.read"
    SKILL_DISCOVER = "skill.discover"
    SKILL_REGISTER = "skill.register"
    SKILL_MANAGE = "skill.manage"
    MCP_READ = "mcp.read"
    MCP_DISCOVER = "mcp.discover"
    MCP_REGISTER = "mcp.register"
    MCP_MANAGE = "mcp.manage"
    KNOWLEDGE_READ = "knowledge.read"
    KNOWLEDGE_DISCOVER = "knowledge.discover"
    KNOWLEDGE_MANAGE = "knowledge.manage"

    # Phase 17: Production-Style Web Runtime & Cloudflare Preview
    RUNTIME_CREATE = "runtime.create"
    RUNTIME_EXEC = "runtime.exec"
    RUNTIME_INSTALL = "runtime.install"
    RUNTIME_BUILD = "runtime.build"
    RUNTIME_TEST = "runtime.test"
    RUNTIME_LOGS = "runtime.logs"
    RUNTIME_HEALTH = "runtime.health"
    DEPLOYMENT_CLOUDFLARE_PREVIEW = "deployment.cloudflare.preview"

    # Phase 18: Controlled Browser Automation & Post-Deployment QA
    BROWSER_OPEN = "browser.open"
    BROWSER_NAVIGATE = "browser.navigate"
    BROWSER_CLICK = "browser.click"
    BROWSER_TYPE = "browser.type"
    BROWSER_SELECT = "browser.select"
    BROWSER_SCROLL = "browser.scroll"
    BROWSER_SCREENSHOT = "browser.screenshot"
    BROWSER_CONSOLE = "browser.console"
    BROWSER_NETWORK = "browser.network"
    BROWSER_INSPECT = "browser.inspect"
    BROWSER_CLOSE = "browser.close"

    # Phase 20: Universal Full-Stack Product Synthesis & Design Intelligence
    FIGMA_READ = "figma.read"
    FIGMA_INSPECT = "figma.inspect"
    PLAYWRIGHT_EXEC = "playwright.exec"
    D1_READ = "d1.read"
    D1_MIGRATE = "d1.migrate"
    API_QA = "api.qa"

    # Phase 21: End-to-End Authentication, Authorization & Multi-Tenant Isolation
    AUTH_IDENTITY = "auth.identity"
    AUTH_SESSION = "auth.session"
    AUTH_AUTHORIZE = "auth.authorize"
    TENANT_RESOLVE = "tenant.resolve"
    TENANT_READ = "tenant.read"
    TENANT_MANAGE = "tenant.manage"
    RBAC_ENFORCE = "rbac.enforce"


class CapabilityRegistry:
    """Registers and validates all capabilities across the platform."""

    def __init__(self) -> None:
        self._registered: dict[str, Capability] = {}
        for cap in Capability:
            self._registered[cap.value] = cap

    def register(self, capability: Capability) -> None:
        self._registered[capability.value] = capability

    def is_registered(self, capability: Capability | str) -> bool:
        name = capability.value if isinstance(capability, Capability) else str(capability)
        return name in self._registered

    def get(self, capability: Capability | str) -> Capability | None:
        name = capability.value if isinstance(capability, Capability) else str(capability)
        return self._registered.get(name)

    @property
    def all_capabilities(self) -> tuple[Capability, ...]:
        return tuple(self._registered.values())


class DefaultCapabilityResolver:
    """Resolves effective capabilities for an agent based on role and context."""

    def __init__(self, registry: CapabilityRegistry | None = None) -> None:
        self._registry = registry or CapabilityRegistry()

    def resolve(self, agent_id: str, role: str = "member") -> tuple[str, ...]:
        base: set[str] = set()
        for cap in self._registry.all_capabilities:
            if cap.value.startswith("runtime.") and role == "owner":
                base.add(cap.value)
            elif cap.value.startswith("product.") or cap.value.startswith("workspace."):
                base.add(cap.value)
        return tuple(sorted(base))


def capability_name(capability: Capability | str) -> str:
    if isinstance(capability, Capability):
        return capability.value
    return str(capability)
