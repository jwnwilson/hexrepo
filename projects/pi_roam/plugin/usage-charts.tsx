// The Usage plugin's own charts, drawn from the rows that the page's filters leave. That plugin offers no filters, so this
// imports its charts. The build copies them into our page, at the commit that the image has of the plugin.
import { useMessages } from "@earendil-works/pi-roam/v1/web";
import {
	CacheRebillDiagnosticsCard,
	UsageCachingChart,
	UsageTokenChart,
} from "rcarmo-plugins/plugins/usage/charts.tsx";
import { useMemo } from "react";
import type { Breakdown } from "./contract.ts";
import { messages } from "./messages.ts";
import styles from "./usage-breakdown.module.css";
import { chosen, type Filter } from "./usage-groups.ts";
import { reportOf } from "./usage-report.ts";

type UsageChartsProps = { readonly filter: Filter; readonly found: Breakdown };

export function UsageCharts({ filter, found }: UsageChartsProps) {
	const { t } = useMessages(messages);
	// The charts index their bars anew for each new report
	const report = useMemo(() => reportOf(found, chosen(found.rows, filter)), [filter, found]);
	return (
		<>
			<UsageTokenChart report={report} />
			<UsageCachingChart report={report} />
			<CacheRebillDiagnosticsCard rebills={report.cacheRebills} />
			<p className={styles.about}>{t("unfinishedDay")}</p>
		</>
	);
}
