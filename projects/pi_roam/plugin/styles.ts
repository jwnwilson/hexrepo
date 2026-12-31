import { useLayoutEffect } from "react";

/** Pi Roam blocks style elements, but not a sheet that is made here. */
export function useStyles(css: string): void {
	useLayoutEffect(() => {
		const sheet = new CSSStyleSheet();
		sheet.replaceSync(css);
		document.adoptedStyleSheets = [...document.adoptedStyleSheets, sheet];
		return () => {
			document.adoptedStyleSheets = document.adoptedStyleSheets.filter((other) => other !== sheet);
		};
	}, [css]);
}
