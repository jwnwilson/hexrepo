# Agent tasks

Runs tasks from a Notion board as Pi Roam sessions. It's part of the Pi Roam image: see [the project's README](../README.md#start-tasks-from-notion).

Every 30 seconds it starts the task rules, a Python program that OpenHands also uses, and answers their questions about sessions. **It decides nothing about a task.** Statuses, limits, messages, and everything about Notion and GitHub, belong in [`notion_station`](../../openhands/src/notion_station).

| File | What it does |
|---|---|
| `pass.ts` | Runs the rules, and passes questions and answers |
| `sessions.ts` | Starts, messages, stops and reads sessions |
| `store.ts` | Remembers which session belongs to which task |
| `server.ts` | The timer, and the links from Notion to a session |

To test it: `npm ci --ignore-scripts`, `npm test`, `npm run check`. It needs Node 26.15.1 or newer, and `uv`.
