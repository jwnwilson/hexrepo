// A message about a task, in its owner's inbox.
import { Button, Stack, Text } from "@earendil-works/elanor-react";
import type { FacetSelf, Static } from "@earendil-works/pi-roam/v1";
import { BuildIcon, type RequestFormProps, requestForm, useLinks, useMessages } from "@earendil-works/pi-roam/v1/web";
import { TaskNotice } from "./contract.ts";
import { messages } from "./messages.ts";

type Props = RequestFormProps<Static<typeof TaskNotice.input>, Static<typeof TaskNotice.answer>>;

export function notices(self: FacetSelf): void {
	requestForm(self, TaskNotice, NoticeForm, { title: messages.message("aboutTask"), icon: BuildIcon });
}

/** Notion's text can hold any address, so only these are ever links. */
const isSafe = (address: string) => address.startsWith("https://");

export function NoticeForm({ input, canAnswer, pending, answer }: Props) {
	const { t } = useMessages(messages);
	const links = useLinks();
	const { task, pull, session, missed } = input;
	return (
		<Stack align="stretch" gap="medium" data-task-notice="">
			{missed && <Text>{t("missed", missed)}</Text>}
			<Stack direction="row" gap="medium" wrap="wrap">
				{isSafe(pull) && <Away to={pull} text={t("openPull")} />}
				{isSafe(task) && <Away to={task} text={t("openTask")} />}
				{session && <a href={links.href({ kind: "workspace", workspace: session })}>{t("openSession")}</a>}
			</Stack>
			{canAnswer && (
				<Stack direction="row">
					<Button disabled={pending} onClick={() => void answer({})}>
						{t("done")}
					</Button>
				</Stack>
			)}
		</Stack>
	);
}

function Away({ to, text }: { readonly to: string; readonly text: string }) {
	return (
		<a href={to} target="_blank" rel="noreferrer">
			{text}
		</a>
	);
}
