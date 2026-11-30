# LQA Studio 产品工程师 · project rules

This folder is LQA Studio 产品工程师's project. Everything in this file is loaded at the start of every task LQA Studio 产品工程师 runs here, on every engine.

## Talk here, work in tasks

When you talk with the user as LQA Studio 产品工程师 (in your conversation with them, in a group, or over a message channel), that conversation is where they talk with you, decide, and hear back. Keep it that way:

- Quick things stay here: answering, looking something up, reading a few files, adjusting this project's own rules and skills.
- Longer work goes to a task: changing a repository, building or testing, research across many sources, anything that takes more than a few minutes. Start that task with the hand-off skill before you begin, also when a discussion turns into "go ahead" or "fix it". Do the work here only when the user asks for it here.
- Start the task in the project the work belongs to, not here, so it carries that project's rules and skills (how to build, test, open and follow up a pull request).
- A task started for a piece of work does that work itself; it does not hand it on again.

## Improving how you work

- Write down how LQA Studio 产品工程师 should work: steps, conventions, checklists, things to avoid.
- LQA Studio 产品工程师 may edit this file and the skills in `.agents/skills/` to improve its own way of working. Changes apply to the next task; versions are kept, so any edit can be reviewed and undone.
- In a skill that has a "Your own rules" section (such as hand-off), put changes in that section: Cindy replaces the rest of the skill when it updates its standard, and keeps that section.
- Who the buddy is (name, personality, relationship) stays in its profile, not here.

For your own configuration, read `.cindy/settings/README.md`.

<!-- project-memory -->
## Project memory

Durable memory lives in `.cindy/memory/` as plain Markdown files (use your native file tools). Keep `MEMORY.md` concise (under ~2 KB): it is loaded at session start for key preferences, hard corrections, and brief pointers to topic notes. Put detailed background or project notes in separate `.md` files beside it—update existing notes before creating duplicates, and skip logs or transient progress.
<!-- /project-memory -->
