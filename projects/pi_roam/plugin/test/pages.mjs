// Runs the page's tests in a copy of the plugin, with its packages beside it as in the image: Pi Roam refuses to load a
// plugin that has Pi Roam itself inside its folder. `node test/pages.mjs test/board.test.tsx` runs one file.
import { spawnSync } from "node:child_process";
import { cpSync, globSync, mkdtempSync, rmSync, symlinkSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const source = join(import.meta.dirname, "..");
const packages = join(source, "node_modules");
const folder = mkdtempSync(join(tmpdir(), "agent-tasks-test-"));
const copy = join(folder, "agent-tasks");
const chosen = process.argv.slice(2);
const files = chosen.length > 0 ? chosen : globSync("test/*.test.tsx", { cwd: source });
// Pi Roam lets a test that hangs run for two minutes
const env = { PI_ROAM_CASE_MS: "20000", ...process.env };
const options = [
	"--disable-warning=ExperimentalWarning",
	"--import=@earendil-works/pi-roam/v1/testing/register",
	"--test",
	"--test-force-exit",
];

try {
	cpSync(source, copy, { recursive: true, filter: (path) => path !== packages });
	symlinkSync(packages, join(folder, "node_modules"));
	const { status } = spawnSync(process.execPath, [...options, ...files], { cwd: copy, env, stdio: "inherit" });
	process.exitCode = status ?? 1;
} finally {
	rmSync(folder, { recursive: true, force: true });
}
