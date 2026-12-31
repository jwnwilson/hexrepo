// The Sandboxes item's page: each sandbox, what it is doing, and where to see its previews.
import { type ThingViewProps, useMessages } from "@earendil-works/pi-roam/v1/web";
import type { CSSProperties } from "react";
import type { Sandbox, SandboxesKind } from "./contract.ts";
import { messages } from "./messages.ts";

export const SANDBOXES_READ = ["sandboxes"] as const;
const WORDS = { free: "free", in_use: "inUse", cleaning: "cleaning", unreachable: "unreachable" } as const;
const PAGE: CSSProperties = { padding: 20, overflowWrap: "anywhere" };
const ROW: CSSProperties = { marginBlockEnd: 16 };

export function SandboxesPage({ held }: ThingViewProps<typeof SandboxesKind, typeof SANDBOXES_READ>) {
	return <SandboxList sandboxes={held.data.sandboxes} />;
}

export function SandboxList({ sandboxes }: { readonly sandboxes: readonly Sandbox[] }) {
	const { t } = useMessages(messages);
	if (sandboxes.length === 0) return <p style={PAGE}>{t("noSandboxes")}</p>;
	return (
		<ul style={PAGE}>
			{sandboxes.map(({ name, state, address, sessions }) => (
				<li key={name} style={ROW}>
					<strong>{name}</strong>
					<div>{t(WORDS[state])}</div>
					{sessions.map(({ id, name: session }) => (
						<div key={id}>{session}</div>
					))}
					<a href={address} rel="noreferrer" target="_blank">
						{t("previewOf", name)}
					</a>
				</li>
			))}
		</ul>
	);
}
