// The Images entry in the sidebar. That plugin only gives agents tools and shows nothing, so this says what to ask for.
import { Button } from "@earendil-works/elanor-react";
import { useMessages } from "@earendil-works/pi-roam/v1/web";
import { useState } from "react";
import { messages } from "./messages.ts";
import styles from "./plugin-page.module.css";

const EXAMPLES = ["askResize", "askCrop", "askConvert", "askSvg", "askGif", "askInspect"] as const;
type Example = (typeof EXAMPLES)[number];
type Copied = { readonly example: Example; readonly isCopied: boolean };

export function ImagesGuide() {
	const { t } = useMessages(messages);
	const [last, setLast] = useState<Copied>();
	const copy = async (example: Example) => {
		try {
			await navigator.clipboard.writeText(t(example));
			setLast({ example, isCopied: true });
		} catch {
			// The browser refused
			setLast({ example, isCopied: false });
		}
	};
	return (
		<div className={styles.page}>
			<p className={styles.lead}>{t("imagesLead")}</p>
			<ul className={styles.list} data-image-examples="">
				{EXAMPLES.map((example) => (
					<li className={styles.example} key={example}>
						<span>{t(example)}</span>
						<Button
							aria-label={t("copyExample", t(example))}
							hierarchy="secondary"
							onClick={() => void copy(example)}
						>
							{last?.example === example && last.isCopied ? t("copied") : t("copy")}
						</Button>
					</li>
				))}
			</ul>
			<output className={styles.problem}>{last?.isCopied === false ? t("notCopied") : null}</output>
			<p className={styles.about}>{t("imagesFormats")}</p>
		</div>
	);
}
