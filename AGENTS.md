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

Durable preferences and decisions are ordinary Markdown files in `.cindy/memory/`. When a question depends on past preferences, decisions or ongoing work, search that directory and read only the relevant records. Its `MEMORY.md` is an optional on-demand index, not startup context. Before saving or maintaining memories, read `.cindy/memory/README.md`. Use your native file/search tools; no application-specific memory tool is required.
<!-- /project-memory -->
