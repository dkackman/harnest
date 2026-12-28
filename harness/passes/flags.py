"""The permission fence of each read-only role the loop runs (ported from providers.sh with the
passes that use them; the consumer's is session.consumer_permission_flags). Widen one here on
purpose, never with --dangerously-skip-permissions.

Every list is an allowlist under dontAsk, so what is not named is denied. guard_settings installs
guard.py, which holds each role to its label rules.
"""

import json

from .. import session

REVIEWER_TOOLS = "Bash,Read,Glob,Grep,ToolSearch,TodoWrite"
LEAD_DESIGN_TOOLS = "Bash,Read,Write,Glob,Grep,ToolSearch,Agent,WebFetch,TodoWrite"
CURATOR_REVIEW_TOOLS = "Bash,Read,Edit,Write,Glob,Grep,ToolSearch,TodoWrite"
DELEGATE_TOOLS = "Bash,Read,Write,Glob,Grep,ToolSearch,TodoWrite"
NO_MCP = ["--strict-mcp-config", "--mcp-config", json.dumps({"mcpServers": {}}, separators=(",", ":"))]


def _dontask(guard, *flags):
    return ["--settings", session.guard_settings(guard), "--permission-mode", "dontAsk", *flags]


def reviewer(mcp):
    """The docs and architecture reviewer: it verifies what the tester cannot observe over MCP
    and must not read (the tester's isolation from source is the point of the loop). The merged
    tree is its cwd: read-only git, gh issue, and read-only dw discovery to check a claim against
    what the server says. The guard lets it close as completed with no MCP call and refuses
    status:verified. Setting sources are local only: the dw repo's checked-in project settings
    allow pip, pytest and curl, and under dontAsk a project allow rule would widen this list."""
    dw = ("get_server_info", "list_guides", "get_guide", "get_schema", "list_tasks", "get_task")
    return [
        "--setting-sources",
        "local",
        "--tools",
        REVIEWER_TOOLS,
        *_dontask(
            "reviewer",
            "--allowedTools",
            *[f"mcp__{mcp}__{t}" for t in (*dw, "list_workflows", "get_workflow")],
            *("ToolSearch", "TodoWrite", "Read", "Glob", "Grep"),
            *("Bash(gh issue *)", "Bash(date *)"),
            *("Bash(git log *)", "Bash(git status*)", "Bash(git diff *)", "Bash(git show *)"),
            "--disallowedTools",
            *session.RELEASE_KEY_RULES,
        ),
    ]


def delegate():
    """The escalation delegate (R19): it reads one ask's thread and the tree, posts one ruling
    comment (staged with Write in /tmp, as a multi-line command never matches a Bash rule) and
    swaps the labels the ruling names. No MCP, no edits. The guard lets it act on a ruling only
    after its own comment on that issue."""
    return [
        *session.ISOLATION_FLAGS,
        "--tools",
        DELEGATE_TOOLS,
        *_dontask(
            "delegate",
            *NO_MCP,
            "--allowedTools",
            *("ToolSearch", "TodoWrite", "Read", "Glob", "Grep"),
            # /tmp three ways: the prompt's form, the absolute rule form, and where macOS puts it
            *("Write(/tmp/**)", "Write(//tmp/**)", "Write(//private/tmp/**)"),
            *("Bash(gh issue *)", "Bash(date *)", "Bash(wc *)"),
            *("Bash(git log *)", "Bash(git status*)", "Bash(git diff *)", "Bash(git show *)", "Bash(git blame *)"),
            "--disallowedTools",
            *session.RELEASE_KEY_RULES,
            *("Edit", "WebFetch", "WebSearch"),
        ),
    ]


def lead_design(mcp):
    """The feature lead's design and decompose sessions (R11): source and dw discovery read-only.
    Write stages a plan or a stage body in /tmp; staying out of the checkout is on the prompt. `gh
    api PATCH` edits the plan comment in place: every agent posts as one login, so `gh issue comment
    --edit-last` would edit Don's reply. Agent is the one read-only Explore sweep a design owes; a
    subagent inherits this list. The guard refuses status:plan-approved."""
    dw = (
        "list_workflows list_guides list_pipelines list_classes list_tasks get_server_info get_schema get_guide "
        "get_class get_task get_pipeline_signature get_workflow list_workspaces list_jobs get_job list_gallery "
        "get_gallery_metadata list_assets"
    )
    return [
        "--tools",
        LEAD_DESIGN_TOOLS,
        *_dontask(
            "lead",
            "--allowedTools",
            *[f"mcp__{mcp}__{t}" for t in dw.split()],
            *("ToolSearch", "WebFetch", "TodoWrite", "Agent", "Read", "Glob", "Grep", "Write"),
            *("Bash(gh issue *)", "Bash(gh api -X PATCH repos/*/issues/comments/*)", "Bash(date *)", "Bash(file *)"),
            *("Bash(git log *)", "Bash(git status*)", "Bash(git diff *)", "Bash(git show *)", "Bash(git blame *)"),
            "--disallowedTools",
            *session.RELEASE_KEY_RULES,
        ),
    ]


def curator_review(mcp):
    """The curator's ruling on a suite-change request: it applies what it approves, so it gets Edit
    (unscoped by path, as the tester's; the prompt limits it to the suite files). Write stages the
    ruling in /tmp, as a multi-line command never matches a Bash rule. Read-only dw discovery confirms
    a renamed tool. The guard refuses lifting Don's owner:don and adding status:plan-approved."""
    dw = ("get_schema", "list_tasks", "get_task", "list_workflows", "get_workflow", "get_guide", "list_guides")
    return [
        "--tools",
        CURATOR_REVIEW_TOOLS,
        *_dontask(
            "curator",
            "--allowedTools",
            *[f"mcp__{mcp}__{t}" for t in dw],
            *("ToolSearch", "TodoWrite", "Read", "Glob", "Grep", "Edit", "Write"),
            *("Bash(gh issue *)", "Bash(date *)", "Bash(wc *)"),
            *("Bash(git log *)", "Bash(git diff *)", "Bash(git show *)"),
            "--disallowedTools",
            *session.RELEASE_KEY_RULES,
        ),
    ]
