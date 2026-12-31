// Prints the address of the OpenHands conversation that runs this.
//
//   node conversation.mjs
//
// Only works in OpenHands on the home cluster, which sets SANDBOX_URLS. The
// address needs the owner's login.
import { existsSync, readFileSync, readdirSync } from "node:fs";
import path from "node:path";

const ADDRESS = "https://agents.jwnwilson.co.uk/conversations"; // The host in projects/openhands/infra/k3s/app/ingress.yaml
const FOLDER = process.env.CONVERSATIONS ?? "/home/openhands/.openhands/agent-canvas/conversations";
const NOT_OPENHANDS = 3;

const fail = (message, code = 1) => {
  console.error(message);
  process.exit(code);
};
const read = (...parts) => JSON.parse(readFileSync(path.join(FOLDER, ...parts), "utf8"));

function load(name) {
  try {
    const { id, execution_status: status, agent_state: agent } = read(name, "base_state.json");
    const folder = read(name, "meta.json").workspace?.working_dir;
    return { id, isRunning: status === "running", session: agent?.acp_session_id, folder };
  } catch (error) {
    console.error(`Can't read ${name}: ${error.message}`);
    return undefined;
  }
}

const isInside = (folder) => folder && `${process.cwd()}/`.startsWith(`${path.resolve(folder)}/`);

// A wrong link is worse than none, so this returns every one that it may be
function candidates(records) {
  const readable = records.filter(Boolean);
  const session = process.env.CLAUDE_CODE_SESSION_ID;
  const mine = readable.filter((record) => session && record.session === session);
  // "Branch from here" copies the session's ID to the new conversation
  const active = mine.filter(({ isRunning }) => isRunning);
  if (mine.length) return active.length === 1 ? active : mine;
  // Ours may be the one that can't be read, and another could use this folder
  if (readable.length < records.length) return [];
  return readable.filter(({ folder }) => isInside(folder));
}

if (!process.env.SANDBOX_URLS || !existsSync(FOLDER)) {
  fail("Only OpenHands on the home cluster has these conversations.", NOT_OPENHANDS);
}
const found = candidates(readdirSync(FOLDER).map(load));
if (found.length !== 1) fail(`${found.length} conversations match, so I can't tell which one this is.`);
console.log(`${ADDRESS}/${found[0].id}`);
