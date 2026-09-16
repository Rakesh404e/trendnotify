"""Defines fine-grained capability identifiers for TrendNotify."""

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


def capability_name(capability: Capability | str) -> str:
    if isinstance(capability, Capability):
        return capability.value
    return str(capability)
