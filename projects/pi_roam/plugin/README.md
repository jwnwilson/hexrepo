# Agent tasks

Runs tasks from a Notion board as Pi Roam sessions, and shows that board as a page. It's part of the Pi Roam image: see [the project's README](../README.md#start-tasks-from-notion).

Every 30 seconds it starts the task rules, a Python program that OpenHands also uses, and answers their questions about sessions. The page asks the same program, one request at a time. **The plugin decides nothing about a task.** Statuses, columns, limits, messages, and everything about Notion and GitHub, belong in [`notion_station`](../../openhands/src/notion_station).

| File | What it does |
|---|---|
| `pass.ts` | Runs the rules, and passes questions and answers |
| `sessions.ts` | Starts, messages, stops and reads sessions |
| `sign-in.ts`, `sign-in-page.ts` | Sign in the owner after the Auth0 login, without an owner link |
| `store.ts` | Remembers which session belongs to which task |
| `server.ts` | The timer, the links from Notion to a session, and who may use the board |
| `contract.ts` | What the page may ask the server, and the answers |
| `commands.ts` | Asks the rules one thing for the page |
| `web.tsx` | Adds the page and its tile on Home |
| `board-app.tsx`, `board-view.tsx`, `task-view.tsx` | The page: the board, and one task |
| `polling.ts` | Refreshes the page |
| `drafts.ts` | Keeps what you typed until it's saved |

To test it: `npm ci --ignore-scripts`, `npm test`, `npm run check`. It needs Node 26.15.1 or newer, `uv`, and Chrome for the page's tests. Set `CHROMIUM_BIN` if Chrome isn't found.
