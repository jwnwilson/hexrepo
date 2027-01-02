# Agent tasks

Runs tasks from a Notion board as Pi Roam sessions, and shows that board as a page. It also lets people fork a session. It's part of the Pi Roam image: see [the project's README](../README.md#start-tasks-from-notion).

Every 30 seconds it starts the task rules, a Python program that OpenHands also uses, and answers their questions about sessions. The page asks the same program, one request at a time. **The plugin decides nothing about a task.** Statuses, columns, limits, messages, and everything about Notion and GitHub, belong in [`harness_helper`](../../openhands/src/harness_helper). How the board looks belongs in [`apps/task-board`](../../openhands/apps/task-board).

| File | What it does |
|---|---|
| `pass.ts` | Runs the rules, and passes questions and answers |
| `sessions.ts` | Starts, messages, stops and reads sessions. Finds or creates the project for each |
| `sign-in.ts`, `sign-in-page.ts` | Sign in the owner after the Auth0 login, without an owner link |
| `store.ts` | Remembers which session belongs to which task |
| `server.ts` | The timer, our entries in the sidebar, the links from Notion to a session, and who may use the board |
| `contract.ts` | How the page reaches the server |
| `commands.ts` | Asks the rules one thing for the page |
| `web.tsx` | Shows the pages in the coding app, beside its sidebar, and adds the board's tile on Home |
| `usage.tsx` | The Usage page. Those who may not see the breakdown get the Usage plugin's own pane, which it finds by its name |
| `usage-charts.tsx`, `usage-report.ts` | The Usage plugin's own charts, imported from it, and the sums they draw. Check both when you raise that plugin's commit |
| `usage-breakdown.tsx`, `usage-breakdown.module.css`, `usage-groups.ts` | The breakdown's table and filters, and the sums behind them |
| `usage-server.ts`, `usage-breakdown.ts`, `usage-store.ts` | Say which project and person each session's tokens were for. They note that while the session is live, because Pi Roam doesn't tell later |
| `usage-ledger.ts` | Reads the Usage plugin's own database, and never writes to it. Check it when you raise that plugin's commit |
| `guide.tsx`, `guide.module.css` | The guide to the plugins |
| `guide-plugins.tsx` | What the guide says about each plugin. Add yours here |
| `rail-plugins.tsx`, `rail-plugins.module.css` | List the plugins together in the sidebar, above the sessions. Another plugin that adds itself to the sidebar needs a line here to join them |
| `fork.tsx`, `fork.module.css` | Show **Fork from here** under each answer, and the line in a fork that leads back |
| `forks.ts` | Makes the fork: checks who asks, has Pi Roam make a session like the original as that person, and has the history copied |
| `suggestions.tsx`, `suggestions.module.css` | Shows the suggested replies under the composer: the boxes a finished reply ends with, and a click sends one |
| `suggestions-section.ts`, `suggestions-text.ts` | Asks the agent to end a finished reply with them, and reads the line back. The format is OpenHands' (`apps/chat-extras`). The line is stripped from a task's comment in `harness_helper/adaptor/pi_roam.py`, and `adaptor/openhands.py` has its own copy: change all of them together |
| `automation-gate.ts` | Stops agents from using the Automations plugin |
| `goal-gate.ts` | Stops agents from starting or resuming a goal |
| `history.ts`, `worker.ts` | Read and write a session's history, inside that session's own process |
| `styles.ts` | Adds styles in a way that Pi Roam allows |
| `board.tsx`, `board.module.css` | Show the page, in Pi Roam's light and dark theme |
| `board-page.js` | The page itself. Copied from [OpenHands' task board](../../openhands/apps/task-board), so change it there. `npm run page` copies it again |

To test it: `npm ci --ignore-scripts`, `npm test`, `npm run check`. It needs Node 26.15.1 or newer, `uv` and Chrome. Set `CHROMIUM_BIN` if Chrome isn't found.
