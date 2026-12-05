import fs from "node:fs";
import path from "node:path";

const EMOJI_RE = /[\u{1F300}-\u{1FAFF}\u{2600}-\u{27BF}\u{FE0F}]/u;
const ROOT = path.resolve(import.meta.dirname, "..", "src");

function walk(dir) {
  const hits = [];
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      hits.push(...walk(full));
    } else if (/\.(ts|tsx|css|html)$/.test(entry.name)) {
      const text = fs.readFileSync(full, "utf8");
      const lines = text.split(/\r?\n/);
      lines.forEach((line, idx) => {
        if (EMOJI_RE.test(line)) {
          hits.push(`${full}:${idx + 1}: ${line.trim()}`);
        }
      });
    }
  }
  return hits;
}

const findings = walk(ROOT);
if (findings.length > 0) {
  console.error("Zero-emoji policy violated:\n" + findings.join("\n"));
  process.exit(1);
}
console.log("Zero-emoji check passed across frontend/src.");
