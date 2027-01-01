// Stands in for Whisper: a server that hears everything as the same words.
import { createServer, type Socket } from "node:net";

export type WhisperStandIn = {
	readonly port: number;
	/** How many bytes of sound it got. */
	received(): number;
	close(): Promise<void>;
};

export async function whisperStandIn(text: string): Promise<WhisperStandIn> {
	let received = 0;
	const open = new Set<Socket>();
	const server = createServer((socket) => {
		let waiting = Buffer.alloc(0);
		open.add(socket);
		socket.on("error", () => undefined);
		socket.on("close", () => open.delete(socket));
		socket.on("data", (bytes) => {
			waiting = Buffer.concat([waiting, bytes]);
			// Each event is a line of JSON, then as many bytes as that line says
			for (let end = waiting.indexOf("\n"); end >= 0; end = waiting.indexOf("\n")) {
				const header = JSON.parse(waiting.subarray(0, end).toString());
				const sound = header.payload_length ?? 0;
				const next = end + 1 + (header.data_length ?? 0) + sound;
				if (waiting.length < next) return;
				waiting = waiting.subarray(next);
				received += sound;
				if (header.type === "audio-stop") {
					socket.write(`${JSON.stringify({ type: "transcript", data: { text } })}\n`);
				}
			}
		});
	});
	await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
	const address = server.address();
	if (address === null || typeof address === "string") throw new Error("The stand-in has no port");
	return {
		port: address.port,
		received: () => received,
		async close() {
			for (const socket of open) socket.destroy();
			await new Promise<void>((resolve) => server.close(() => resolve()));
		},
	};
}
