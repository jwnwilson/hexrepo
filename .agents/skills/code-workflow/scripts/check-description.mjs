// Checks that a pull request's description links its conversation and gives
// something to try. The rules are in step 5 of the code-workflow skill.
//
//   node check-description.mjs < description.md
import { readFileSync } from "node:fs";

const LINK = /https?:\/\/\w/;
const COMMANDS = /^ *(`{3,}|~{3,}).*\n(?=[^]*?\S[^]*?^ *\1)(?!\s*\1)/m;
// Quotes, bold or a bullet may surround it. The reason can't be the template's own <placeholder>
const reasonAfter = (words) => new RegExp(`^[\\s>*_"'\`-]*${words}:[\\s*_]*[^\\s<*_"'\`]`, "im");
const RULES = [
  {
    title: "Conversation",
    accepts: [LINK, /claude:\/\/\w/, /claude --resume \w/, reasonAfter("No link")],
    needs: 'the link to the conversation that made this, or "No link: <what you tried>"',
  },
  {
    title: "Try it",
    accepts: [LINK, COMMANDS, reasonAfter("Nothing to open")],
    needs: 'an address, a code block with the commands that start it, or "Nothing to open: <what kind of change it is>"',
  },
];

// The text under each heading, without hidden comments
function sectionsOf(description) {
  const lines = description.replaceAll("\r\n", "\n").replace(/<!--[^]*?-->/g, "").split("\n");
  const { sections } = lines.reduce(
    ({ sections, title, fence }, line) => {
      const mark = line.match(/^ {0,3}(`{3,}(?!.*`)|~{3,})/)?.[1];
      const heading = !fence && line.match(/^## +(.+?)\s*$/)?.[1].toLowerCase();
      if (heading) return { sections: { ...sections, [heading]: "" }, title: heading };
      const isEnd = fence && mark?.startsWith(fence);
      const text = title ? { [title]: `${sections[title]}${line}\n` } : {};
      return { sections: { ...sections, ...text }, title, fence: isEnd ? undefined : (fence ?? mark) };
    },
    { sections: {} },
  );
  return sections;
}

const sections = sectionsOf(readFileSync(0, "utf8"));
const wrong = RULES.filter(({ title, accepts }) => {
  const text = (sections[title.toLowerCase()] ?? "").trim();
  return !accepts.some((pattern) => pattern.test(text));
});
wrong.forEach(({ title, needs }) => console.error(`"## ${title}" needs ${needs}.`));
if (wrong.length) process.exit(1);
console.log("The description links its conversation and says how to try the change.");
