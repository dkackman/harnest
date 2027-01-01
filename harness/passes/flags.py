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
# No settings file at all, for a session that reads dw's tree: a project or local file's allow rules
# add to the role's list. dw's committed settings.json allows pip, pytest and curl (once its folder is
# trusted), and a settings.local.json, which needs no trust, is read from the main checkout, where a
# build session can write one. What is lost with them is dw's CLAUDE.md: the prompts say to Read it.
NO_SETTINGS = ["--setting-sources="]
# Write and Edit under /tmp, where a session stages its text. The CLI matches a path only in an Edit
# rule, which covers Write too: Write(/tmp/**) is accepted and matches nothing. `//` is an absolute
# path; macOS's /tmp is /private/tmp.
STAGING = ("Edit(//tmp/**)", "Edit(//private/tmp/**)")
# What a curator's ruling changes: a suite file, and the script case beside one. `/` is the session's cwd.
CURATOR_WRITABLE = ("Edit(/regression-suite-*.md)", "Edit(/contract/cases/*.json)")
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
        *NO_SETTINGS,
        "--tools",
        DELEGATE_TOOLS,
        *_dontask(
            "delegate",
            *NO_MCP,
            "--allowedTools",
            *("ToolSearch", "TodoWrite", "Read", "Glob", "Grep"),
            *STAGING,
            *("Bash(gh issue *)", "Bash(date *)", "Bash(wc *)"),
            *("Bash(git log *)", "Bash(git status*)", "Bash(git diff *)", "Bash(git show *)", "Bash(git blame *)"),
            "--disallowedTools",
            *session.RELEASE_KEY_RULES,
            *("Edit", "WebFetch", "WebSearch"),
        ),
    ]


def lead_design(mcp):
    """The feature lead's design and decompose sessions (R11): source and dw discovery read-only.
    Write stages a plan or a stage body in /tmp, and nowhere else. `gh api PATCH` edits the plan
    comment in place: every agent posts as one login, so `gh issue comment --edit-last` would edit
    Don's reply. Agent is the one read-only Explore sweep a design owes; a subagent inherits this
    list. `file` has no rule: the CLI lets it read the tree without one, and a rule would add
    `file -C`, which writes. The guard refuses status:plan-approved."""
    dw = (
        "list_workflows list_guides list_pipelines list_classes list_tasks get_server_info get_schema get_guide "
        "get_class get_task get_pipeline_signature get_workflow list_workspaces list_jobs get_job list_gallery "
        "get_gallery_metadata list_assets"
    )
    return [
        *NO_SETTINGS,
        "--tools",
        LEAD_DESIGN_TOOLS,
        *_dontask(
            "lead",
            "--allowedTools",
            *[f"mcp__{mcp}__{t}" for t in dw.split()],
            *("ToolSearch", "WebFetch", "TodoWrite", "Agent", "Read", "Glob", "Grep"),
            *STAGING,
            *[f"Bash(gh issue {sub} *)" for sub in ("view", "list", "create", "comment", "edit", "close")],
            *("Bash(gh api -X PATCH repos/*/issues/comments/*)", "Bash(date *)"),
            *("Bash(git log *)", "Bash(git status*)", "Bash(git diff *)", "Bash(git show *)", "Bash(git blame *)"),
            "--disallowedTools",
            *session.RELEASE_KEY_RULES,
        ),
    ]


def curator_review(mcp):
    """The curator's ruling on a suite-change request: it applies what it approves, so it gets Edit
    on the suite files and the contract cases (CURATOR_WRITABLE). Write stages the ruling in /tmp, as
    a multi-line command never matches a Bash rule. Read-only dw discovery confirms a renamed tool.
    The guard refuses lifting Don's owner:don and adding status:plan-approved."""
    dw = ("get_schema", "list_tasks", "get_task", "list_workflows", "get_workflow", "get_guide", "list_guides")
    return [
        "--tools",
        CURATOR_REVIEW_TOOLS,
        *_dontask(
            "curator",
            "--allowedTools",
            *[f"mcp__{mcp}__{t}" for t in dw],
            *("ToolSearch", "TodoWrite", "Read", "Glob", "Grep"),
            *CURATOR_WRITABLE,
            *STAGING,
            *("Bash(gh issue *)", "Bash(date *)", "Bash(wc *)"),
            *("Bash(git log *)", "Bash(git diff *)", "Bash(git show *)"),
            "--disallowedTools",
            *session.RELEASE_KEY_RULES,
        ),
    ]
