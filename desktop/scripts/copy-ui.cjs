const fs = require("fs");
const path = require("path");

const repoRoot = path.resolve(__dirname, "..", "..");
const srcDir = path.join(repoRoot, "frontend", ".output", "public");
const dstDir = path.join(repoRoot, "desktop", "resources", "ui");

if (!fs.existsSync(path.join(srcDir, "index.html"))) {
  // eslint-disable-next-line no-console
  console.error(
    `Nuxt static output not found at ${srcDir}. Run: npm --prefix frontend run generate`
  );
  process.exit(1);
}

fs.mkdirSync(dstDir, { recursive: true });
for (const ent of fs.readdirSync(dstDir, { withFileTypes: true })) {
  if (ent.name === ".gitkeep") continue;
  fs.rmSync(path.join(dstDir, ent.name), { recursive: true, force: true });
}
// README-only showcase images/GIFs that are never referenced by the runtime UI.
const README_ONLY_ASSETS = new Set([
  "AnnualSummary1.gif",
  "AnnualSummary2.gif",
  "AnnualSummary3.gif",
  "AnnualSummary4.gif",
  "AnnualSummary5.gif",
  "AnnualSummary6.png",
  "AnnualSummary7.png",
  "AnnualSummary8.png",
  "RealTimeMessages.gif",
  "style1.png",
  "message.png",
  "setting.png",
  "sns.png",
  "search.png",
  "export.png",
  "readme-favorites.png",
  "readme-mini-programs.png",
  "readme-finder.png",
]);

fs.cpSync(srcDir, dstDir, {
  recursive: true,
  filter: (src) => {
    const rel = path.relative(srcDir, src);
    if (!rel) return true;
    const topName = rel.split(path.sep)[0];
    return !README_ONLY_ASSETS.has(topName);
  },
});

// eslint-disable-next-line no-console
console.log(`Copied UI: ${srcDir} -> ${dstDir}`);
