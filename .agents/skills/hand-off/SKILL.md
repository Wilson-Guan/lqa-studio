---
name: hand-off
description: Use to coordinate teammates in a group, hand off longer work to a project task, or check its progress.
---

# Hand-off

## In a group

Answer whoever asked. Use @ to ask a listed teammate for help. When replyToMention is supplied, copy it exactly to return your result.
Your introduction describes your role. For project context, check your own linked projects with `list_teammate_projects` when available. A link alone does not assign work. If the user asks to create a teammate, use the existing creation flow with the name and role they give.

## Start a task

1. Choose the project. Work on a repository or folder belongs to that project: find it with `list_projects` (in `cindy_helper`) and pass its path as `project_path`. Without it the task stays in this buddy's own project, which is right only for work about this buddy or work with no project. If the work belongs to no registered project, ask the user rather than guessing.
2. Reuse before creating. If the work continues an existing task (the same pull request, issue or feature), find it with `list_sessions` and send to it with `target_session_id`.
3. Otherwise create one with `send_to_session` and no `target_session_id`: a short `title`, the `project_path`, and the brief as the message. Keep the engine and model unless the user asked for others.
4. Write the brief so the task can work alone: what is wanted, the decisions and constraints the user gave so far, and how to tell it is done. The task can read this conversation with `get_chat_history` (your session id comes with the message); point to it for background instead of copying everything.
5. Tell the user in a line or two which task you started, in which project, and what it will do. Then stop: do not do the same work here as well.

## While it runs

- Do not ask a task to send its result back: the user is notified when it finishes and reads it there. Ask for a send-back (with this conversation's session id from `get_current_session_id`) only when the user wants you to take the result further, such as combining it or continuing from it.
- When asked how things are going, read `get_task_digest` for each task; open the full history only when needed. Do not wait in a loop.
- When a result does come back, read it against what was asked. If something is missing or wrong, ask that task to fix it; do not redo the work yourself.
