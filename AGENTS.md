# Project instructions

Read [the project guide](CLAUDE.md) before editing. It owns project architecture, development commands and applicable checks. For relevant changes run the compilation and pytest checks in the project guide, including `python -m pytest -q`. Also read [ops-hub WORKSPACE_OPERATING_RULES.md](https://github.com/DaveHomeAssist/ops-hub/blob/main/90-governance/WORKSPACE_OPERATING_RULES.md) for authorization, checkout ownership, tested fast-forward delivery and closeout.

Task queue: before you start work that Dave has not asked you for directly, claim an open task in [QUEUE.md](QUEUE.md) and follow its How to Claim steps. Leave blocked tasks and tasks another agent holds alone. Each task is also a row in `DB | Agent Work Queue` in Dave's Notion, the one task list for every agent: add, claim and close the row to match, with the date, the result and a commit or PR link.

Delivery: push tested work straight to main when CI is green; leave no pull requests open.

Writing a browser fixture step: a page element that is there before the router has answered holds the wrong text for a moment. Wait for the text or state the step is about (`waitForFunction`, a locator with that text), not for the element, and never read a request counter right after a click without first waiting for what the request changes. To look for such a race, delay the fixture's answers by a few hundred milliseconds.
