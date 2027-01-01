/** Equal for names that the board shows as one project: see `domain/projects.py`. Also for people's names. */
export function keyOf(name: string): string {
	return name.trim().replace(/\s+/g, " ").toUpperCase().toLowerCase(); // Upper case first, so that ß is ss
}
