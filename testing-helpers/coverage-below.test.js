/** @jest-environment node */
const path = require("node:path");
const {
  findBelow,
  formatReport,
  perFileThreshold,
} = require("./coverage-below");

const ROOT = "/repo";
const metric = (covered, total) => ({
  covered,
  total,
  skipped: 0,
  pct: total === 0 ? 100 : Math.round((covered / total) * 10000) / 100,
});
const file = (statements, branches, functions, lines) => ({
  statements,
  branches,
  functions,
  lines,
});
const THRESHOLD = { statements: 85, branches: 85, functions: 85, lines: 85 };

describe("perFileThreshold", () => {
  test("reads the threshold from jest.config.js", () => {
    expect(perFileThreshold(require("../jest.config.js"))).toEqual(THRESHOLD);
  });

  test("throws when there is no single entry", () => {
    expect(() => perFileThreshold({})).toThrow("found 0");
    expect(() =>
      perFileThreshold({ coverageThreshold: { a: {}, b: {} } }),
    ).toThrow("found 2");
  });
});

describe("findBelow", () => {
  const full = file(metric(10, 10), metric(4, 4), metric(2, 2), metric(10, 10));

  test("returns nothing when every file meets the threshold", () => {
    const summary = {
      total: file(
        metric(1, 100),
        metric(1, 100),
        metric(1, 100),
        metric(1, 100),
      ),
      "/repo/src/a.ts": full,
      // Exactly at the threshold passes.
      "/repo/src/b.ts": file(
        metric(17, 20),
        metric(17, 20),
        metric(17, 20),
        metric(17, 20),
      ),
    };
    expect(findBelow(summary, THRESHOLD, ROOT)).toEqual([]);
  });

  test("lists each metric below the threshold, by file", () => {
    const summary = {
      "/repo/src/z.ts": file(
        metric(8, 10),
        metric(4, 4),
        metric(2, 2),
        metric(8, 10),
      ),
      "/repo/src/a.ts": file(
        metric(10, 10),
        metric(3, 4),
        metric(2, 2),
        metric(10, 10),
      ),
    };
    expect(findBelow(summary, THRESHOLD, ROOT)).toEqual([
      {
        file: "src/a.ts",
        metric: "branches",
        covered: 3,
        total: 4,
        pct: 75,
        min: 85,
      },
      {
        file: "src/z.ts",
        metric: "statements",
        covered: 8,
        total: 10,
        pct: 80,
        min: 85,
      },
      {
        file: "src/z.ts",
        metric: "lines",
        covered: 8,
        total: 10,
        pct: 80,
        min: 85,
      },
    ]);
  });

  test("skips metrics the threshold leaves out", () => {
    const summary = {
      "/repo/src/a.ts": file(
        metric(1, 10),
        metric(1, 10),
        metric(1, 10),
        metric(1, 10),
      ),
    };
    expect(
      findBelow(summary, { branches: 85 }, ROOT).map((r) => r.metric),
    ).toEqual(["branches"]);
  });

  test("defaults to paths relative to the repo root", () => {
    const repo = path.join(__dirname, "..");
    const summary = {
      [path.join(repo, "src", "a.ts")]: file(
        metric(1, 10),
        metric(4, 4),
        metric(2, 2),
        metric(10, 10),
      ),
    };
    expect(findBelow(summary, THRESHOLD)[0].file).toBe(
      path.join("src", "a.ts"),
    );
  });
});

describe("formatReport", () => {
  test("is empty when nothing is below the threshold", () => {
    expect(formatReport([])).toBe("");
  });

  test("is a table with one row per file and metric", () => {
    const report = formatReport([
      {
        file: "src/a.ts",
        metric: "branches",
        covered: 3,
        total: 4,
        pct: 75,
        min: 85,
      },
      {
        file: "src/a.ts",
        metric: "lines",
        covered: 8,
        total: 10,
        pct: 80,
        min: 85,
      },
    ]);
    expect(report).toContain("1 file is below");
    expect(report).toContain("| `src/a.ts` | branches | 3 | 4 | 75% | 85% |");
    expect(report).toContain("| `src/a.ts` | lines | 8 | 10 | 80% | 85% |");
  });

  test("counts distinct files", () => {
    const row = { metric: "lines", covered: 1, total: 2, pct: 50, min: 85 };
    expect(
      formatReport([
        { ...row, file: "src/a.ts" },
        { ...row, file: "src/b.ts" },
      ]),
    ).toContain("2 files are below");
  });
});
