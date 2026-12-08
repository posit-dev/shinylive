// Lists the files whose unit test coverage is below the per-file threshold in
// jest.config.js, as markdown, from jest's coverage-summary.json. Prints
// nothing when every file meets it.
//
// jest itself fails the run when a file is below the threshold. This script
// only writes the report that CI posts as a PR comment in that case.
//
// Usage: node testing-helpers/coverage-below.js [coverage/coverage-summary.json]

const fs = require("node:fs");
const path = require("node:path");

const METRICS = ["statements", "branches", "functions", "lines"];
const ROOT = path.join(__dirname, "..");

// The single per-file entry of `coverageThreshold`, e.g. { branches: 85, ... }.
function perFileThreshold(config) {
  const entries = Object.values(config.coverageThreshold ?? {});
  if (entries.length !== 1) {
    throw new Error(
      `Expected one coverageThreshold entry in jest.config.js, found ${entries.length}`,
    );
  }
  return entries[0];
}

// One row per file and metric below the threshold, sorted by file.
function findBelow(summary, threshold, rootDir = ROOT) {
  const rows = [];
  for (const [file, metrics] of Object.entries(summary)) {
    if (file === "total") continue;
    for (const metric of METRICS) {
      const min = threshold[metric];
      if (min === undefined) continue;
      const { covered, total, pct } = metrics[metric];
      if (pct < min) {
        rows.push({
          file: path.relative(rootDir, file),
          metric,
          covered,
          total,
          pct,
          min,
        });
      }
    }
  }
  return rows.sort((a, b) => a.file.localeCompare(b.file));
}

function formatReport(rows) {
  if (rows.length === 0) return "";
  const files = new Set(rows.map((r) => r.file)).size;
  return [
    "## Unit test coverage below the threshold",
    "",
    `${
      files === 1 ? "1 file is" : `${files} files are`
    } below the per-file coverage threshold in \`jest.config.js\`. Add unit tests, then check with \`make test-unit-coverage\`.`,
    "",
    "| File | Metric | Covered | Total | Percent | Threshold |",
    "| :- | :- | -: | -: | -: | -: |",
    ...rows.map(
      (r) =>
        `| \`${r.file}\` | ${r.metric} | ${r.covered} | ${r.total} | ${r.pct}% | ${r.min}% |`,
    ),
    "",
  ].join("\n");
}

function main(summaryPath) {
  const summary = JSON.parse(fs.readFileSync(summaryPath, "utf8"));
  const threshold = perFileThreshold(require("../jest.config.js"));
  process.stdout.write(formatReport(findBelow(summary, threshold)));
}

if (require.main === module) {
  main(process.argv[2] ?? path.join(ROOT, "coverage", "coverage-summary.json"));
}

module.exports = { findBelow, formatReport, perFileThreshold };
