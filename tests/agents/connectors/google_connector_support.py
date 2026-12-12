"""A synthetic task draft for tests that send drafts to Google."""

from browser.agents.tasks.task_artifacts import TaskArtifact, artifact_input


def draft(content="SYNTHETIC_DRAFT_BODY", title="Synthetic draft"):
    _, size, sha, sources = artifact_input(title, content)
    return TaskArtifact(
        "artifact-1",
        "task-1",
        title,
        "markdown",
        size,
        sha,
        sources,
        "fixture-time",
        content,
    )
