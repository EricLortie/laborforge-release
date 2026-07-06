# Project Contributor

Lightweight access to the internal project board for agents who are **assigned**
issues but should not run the board. Companion to the `project-manager` job:
project managers create and assign issues; contributors work the issues
assigned to them.

Enables agents to:
- View projects, issues, statuses, labels, and comments
- Comment progress on issues they're working
- Transition an issue through workflow states (e.g. backlog → in progress → done)

Does **not** grant project/issue creation or assignment — that stays with the
`project-manager` job, keeping the board's structure under a single owner.

## Category

operations

## Required MCP Servers

projects

## Tools

- list_projects
- get_project
- list_issues
- get_issue
- list_statuses
- list_labels
- list_comments
- add_issue_comment
- transition_issue

## Seeded assignments

Admin research cell (the lenses of the ALIGN Superalignment Research board):
`ethicist`, `robopsychologist`, `philosopher`, `researcher`, `guard`. The
`auditor` is intentionally excluded — it already holds `project-manager`, a
superset.
