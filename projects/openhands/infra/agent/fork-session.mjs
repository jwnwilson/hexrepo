// Copies a Claude session up to one of its messages, and prints the copy's ID.
// Uses the same library as the Claude that OpenHands runs. Asks no model.
import { forkSession } from "/acp-node/lib/node_modules/@agentclientprotocol/claude-agent-acp/node_modules/@anthropic-ai/claude-agent-sdk/sdk.mjs";

const [session, upToMessageId] = process.argv.slice(2);
const { sessionId } = await forkSession(session, { upToMessageId });
console.log(sessionId);
