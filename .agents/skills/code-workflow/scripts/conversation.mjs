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
    const { id, agent_state: agent } = read(name, "base_state.json");
    return [{ id, session: agent?.acp_session_id, folder: read(name, "meta.json").workspace?.working_dir }];
  } catch (error) {
    console.error(`Skipped ${name}: ${error.message}`);
    return [];
  }
}

const isInside = (folder) => folder && `${process.cwd()}/`.startsWith(`${folder}/`);

if (!process.env.SANDBOX_URLS || !existsSync(FOLDER)) {
  fail("Only OpenHands on the home cluster has these conversations.", NOT_OPENHANDS);
}
const all = readdirSync(FOLDER).flatMap(load);
const session = process.env.CLAUDE_CODE_SESSION_ID;
const mine = all.find((conversation) => session && conversation.session === session);
// A folder can have several conversations, and a wrong link is worse than none
const here = mine ? [mine] : all.filter(({ folder }) => isInside(folder));
if (here.length !== 1) fail(`Found ${here.length} conversations for this folder, so I can't tell which one this is.`);
console.log(`${ADDRESS}/${here[0].id}`);
