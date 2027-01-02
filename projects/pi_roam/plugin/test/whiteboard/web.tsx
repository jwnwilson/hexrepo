// The Whiteboard plugin's entry in the sidebar, for `sidebar.test.ts`. Its repository needs too many packages to install
// the real one here. `scripts/check-image.sh` loads that.
import { Button } from "@earendil-works/elanor-react";
import { defineFacet, plugin } from "@earendil-works/pi-roam/v1";
import { DrawIcon } from "@earendil-works/pi-roam/v1/web";
import { CodingRailSections } from "@earendil-works/pi-roam/v1/web/coding";
import styles from "./entry.module.css";

const whiteboard = plugin("yassimba.whiteboard");

const Boards = () => (
	<Button className={styles.opener} hierarchy="tertiary" iconStart={<DrawIcon />} title="Whiteboards">
		Whiteboards
	</Button>
);

export default defineFacet((_host, self) => {
	self.contribute(CodingRailSections, [
		{ slot: "header", part: whiteboard.id("boards"), order: 20, component: Boards },
	]);
});
