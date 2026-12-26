import { readFile } from "node:fs/promises";

// Contract tests inspect each linked phase, including the planner's mode-specific instructions.
export async function readContract(path) {
  const url = new URL(`../${path}`, import.meta.url);
  const source = await readFile(url, "utf8");
  if (path.endsWith("epic-planner.yaml")) {
    const link = source.match(/\.ai\/framework\/skills\/[\w-]+\/references\/planner-detail\.md/);
    if (link) return source + "\n" + await readContract(link[0]);
  }
  if (!path.endsWith("SKILL.md")) return source;
  const refs = [...source.matchAll(/\]\((references\/[\w-]+\.md)\)/g)];
  const bodies = await Promise.all(refs.map(m => readFile(new URL(m[1], url), "utf8")));
  let i = 0;
  return source.replace(/\]\(references\/[\w-]+\.md\)/g, match => match + "\n" + bodies[i++]);
}
