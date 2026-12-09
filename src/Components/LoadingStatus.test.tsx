import * as React from "react";
import { createRoot, type Root } from "react-dom/client";
import { act } from "react-dom/test-utils";
import type { AppStage, LoadStatus } from "../load-status";
import { loadStatusStore, resetLoadStatusStores } from "../load-status";
import {
  countText,
  LoadingStatus,
  progressFraction,
  stageText,
} from "./LoadingStatus";

// See HeaderBar.test.tsx: keeps React's scheduler off node's MessageChannel.
jest.mock("scheduler", () => {
  const g = globalThis as { setImmediate?: unknown };
  if (typeof g.setImmediate !== "function") {
    g.setImmediate = (fn: () => void) => setTimeout(fn, 0);
  }
  return jest.requireActual("scheduler");
});

(
  globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }
).IS_REACT_ACT_ENVIRONMENT = true;

const status = (
  stage: LoadStatus["stage"],
  appStage: AppStage | null = null,
  done = 0,
  total = 0,
): LoadStatus => ({
  stage,
  error: null,
  packages: { done, total },
  appStage,
  viewers: 1,
});

describe("stageText", () => {
  test.each([
    [status("idle"), "Downloading Python…"],
    [status("engine-download"), "Downloading Python…"],
    [status("engine-start"), "Starting Python…"],
    [status("ready"), "Starting app…"],
    [status("ready", "shiny-import"), "Starting Shiny…"],
    [status("ready", "requirements"), "Installing requirements…"],
    // The count is not part of the stage text; see countText.
    [status("ready", "requirements", 1, 3), "Installing requirements…"],
    [status("ready", "packages"), "Loading packages…"],
    [status("ready", "packages", 3, 7), "Loading packages…"],
    [status("ready", "app-run"), "Running app.py…"],
    [status("failed"), "Loading…"],
  ])("%o -> %s", (s, expected) => {
    expect(stageText("python", s)).toBe(expected);
  });

  // R reports no app steps, and its app start also installs packages, so
  // "ready" is a single step.
  test.each([
    [status("idle"), "Downloading R…"],
    [status("engine-download"), "Downloading R…"],
    [status("engine-start"), "Starting R…"],
    [status("ready"), "Loading packages and starting app…"],
    [status("failed"), "Loading…"],
  ])("R: %o -> %s", (s, expected) => {
    expect(stageText("r", s)).toBe(expected);
  });
});

describe("countText", () => {
  test.each([
    [status("ready", "requirements", 1, 3), "(1 of 3)"],
    [status("ready", "packages", 3, 7), "(3 of 7)"],
    // All done, or nothing started: no count.
    [status("ready", "packages", 7, 7), ""],
    [status("ready", "packages"), ""],
    // Steps without downloads show no count, even with leftover numbers.
    [status("ready", "shiny-import", 3, 7), ""],
    [status("ready", "app-run", 3, 7), ""],
    [status("engine-start", null, 3, 7), ""],
  ])("%o -> %s", (s, expected) => {
    expect(countText(s)).toBe(expected);
  });
});

describe("LoadingStatus", () => {
  let container: HTMLDivElement;
  let root: Root;

  beforeEach(() => {
    resetLoadStatusStores();
    loadStatusStore("python").resetAppProgress(1);
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
  });

  afterEach(() => {
    act(() => root.unmount());
    container.remove();
  });

  const shownText = () =>
    container.querySelector(".loading-stage")?.textContent ?? null;
  const shownCount = () =>
    container.querySelector(".loading-count")?.textContent ?? null;

  test("shows the stage at once, with no delay", () => {
    loadStatusStore("r").set("engine-download");
    act(() => root.render(<LoadingStatus engine="r" />));
    expect(shownText()).toBe("Downloading R…");
  });

  test("announces each step once, without the changing count", () => {
    jest.useFakeTimers();
    const store = loadStatusStore("python");
    const announced = () =>
      container.querySelector('[role="status"]')?.textContent;
    act(() => root.render(<LoadingStatus engine="python" />));
    // Empty at mount, then filled, so screen readers read the first step too.
    expect(announced()).toBe("");
    act(() => jest.advanceTimersByTime(100));
    expect(announced()).toBe("Downloading Python…");
    act(() => store.set("ready"));
    act(() => store.setAppStage("packages", 1));
    act(() => store.setPackageDownloads({ started: 4, finished: 1 }));
    act(() => jest.advanceTimersByTime(100));
    expect(announced()).toBe("Loading packages…");
    act(() => store.setPackageDownloads({ started: 4, finished: 3 }));
    act(() => jest.advanceTimersByTime(100));
    expect(announced()).toBe("Loading packages…");
    jest.useRealTimers();
    // The count shows on its own line under the step, and screen readers
    // skip both.
    const line = container.querySelector(".loading-stage");
    expect(line?.textContent).toBe("Loading packages…");
    expect(line?.getAttribute("aria-hidden")).toBe("true");
    const count = container.querySelector(".loading-count");
    expect(count?.textContent).toBe("(3 of 4)");
    expect(count?.getAttribute("aria-hidden")).toBe("true");
    expect(line?.nextElementSibling).toBe(count);
  });

  test("R shows one line and no progress bar", () => {
    loadStatusStore("r").set("ready");
    act(() => root.render(<LoadingStatus engine="r" />));
    expect(container.querySelector('[role="progressbar"]')).toBeNull();
    expect(shownText()).toBe("Loading packages and starting app…");
    expect(shownCount()).toBeNull();
  });

  test("Python shows the bar and the whole step text as one line", () => {
    act(() => root.render(<LoadingStatus engine="python" />));
    expect(container.querySelector('[role="progressbar"]')).not.toBeNull();
    const line = container.querySelector(".loading-stage");
    expect(line?.textContent).toBe("Downloading Python…");
    // No inner parts: the line is plain text.
    expect(line?.children.length).toBe(0);
  });

  test("follows stage and package changes as they happen", () => {
    const store = loadStatusStore("python");
    act(() => root.render(<LoadingStatus engine="python" />));
    act(() => store.set("ready"));
    act(() => store.setAppStage("shiny-import", 1));
    expect(shownText()).toBe("Starting Shiny…");
    act(() => store.setAppStage("packages", 1));
    act(() => store.setPackageDownloads({ started: 4, finished: 1 }));
    expect(shownText()).toBe("Loading packages…");
    expect(shownCount()).toBe("(1 of 4)");
    act(() => store.setPackageDownloads({ started: 4, finished: 4 }));
    expect(shownCount()).toBeNull();
    act(() => store.setAppStage("app-run", 1));
    expect(shownText()).toBe("Running app.py…");
  });
});

describe("progressFraction", () => {
  const py = progressFraction;

  test("starts at 0 and only grows through the Python steps", () => {
    const order = [
      status("idle"),
      status("engine-download"),
      status("engine-start"),
      status("ready"),
      status("ready", "shiny-import"),
      status("ready", "requirements"),
      status("ready", "packages", 0, 4),
      status("ready", "packages", 2, 4),
      status("ready", "packages", 4, 4),
      status("ready", "app-run"),
    ];
    const values = order.map(py);
    expect(values[0]).toBe(0);
    for (let i = 1; i < values.length; i++) {
      expect(values[i]).toBeGreaterThanOrEqual(values[i - 1]);
    }
    // Running app.py is the last step, so reaching it fills the bar.
    expect(values.at(-1)).toBe(1);
  });

  test("download counts fill the packages part smoothly", () => {
    const start = py(status("ready", "packages", 0, 4));
    const half = py(status("ready", "packages", 2, 4));
    const end = py(status("ready", "packages", 4, 4));
    expect(half - start).toBeCloseTo((end - start) / 2);
    expect(end).toBeCloseTo(py(status("ready", "app-run")));
  });

  test("a count does not move the bar past a step without downloads", () => {
    expect(py(status("ready", "shiny-import", 26, 26))).toBeCloseTo(
      py(status("ready", "shiny-import")),
    );
  });
});

describe("progressFraction when loading failed", () => {
  // Viewer shows the error screen instead, so 0 only has to be harmless.
  test("-> 0", () => {
    expect(progressFraction(status("failed"))).toBe(0);
  });
});

describe("LoadingStatus progress bar", () => {
  let container: HTMLDivElement;
  let root: Root;

  beforeEach(() => {
    resetLoadStatusStores();
    loadStatusStore("python").resetAppProgress(1);
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
  });

  afterEach(() => {
    act(() => root.unmount());
    container.remove();
  });

  const shownPercent = () =>
    Number(
      container
        .querySelector('[role="progressbar"]')
        ?.getAttribute("aria-valuenow"),
    );

  test("never moves backwards when the package total grows", () => {
    const store = loadStatusStore("python");
    act(() => root.render(<LoadingStatus engine="python" />));
    act(() => store.set("ready"));
    act(() => store.setAppStage("packages", 1));
    act(() => store.setPackageDownloads({ started: 7, finished: 6 }));
    const before = shownPercent();
    // Pyodide finds more imports: 6 of 7 becomes 7 of 26.
    act(() => store.setPackageDownloads({ started: 26, finished: 7 }));
    expect(shownPercent()).toBe(before);
    act(() => store.setPackageDownloads({ started: 26, finished: 26 }));
    expect(shownPercent()).toBeGreaterThan(before);
  });
});

describe("several apps on one page", () => {
  const many = (s: LoadStatus): LoadStatus => ({ ...s, viewers: 2 });

  test("hides the app steps once the engine is ready", () => {
    expect(stageText("python", many(status("ready", "packages", 3, 7)))).toBe(
      "Starting app…",
    );
    expect(countText(many(status("ready", "packages", 3, 7)))).toBe("");
    expect(progressFraction(many(status("ready", "packages")))).toBe(1);
  });

  test("still shows the engine steps", () => {
    expect(stageText("python", many(status("engine-start")))).toBe(
      "Starting Python…",
    );
    expect(progressFraction(many(status("engine-start")))).toBe(
      progressFraction(status("engine-start")),
    );
  });
});

describe("progressFraction never passes 1", () => {
  test("even if done exceeds total", () => {
    expect(
      progressFraction(status("ready", "packages", 5, 1)),
    ).toBeLessThanOrEqual(1);
  });
});

describe("LoadingStatus on a new app start", () => {
  let container: HTMLDivElement;
  let root: Root;

  beforeEach(() => {
    resetLoadStatusStores();
    loadStatusStore("python").resetAppProgress(1);
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
  });

  afterEach(() => {
    act(() => root.unmount());
    container.remove();
  });

  test("starts the bar over but keeps the animation", () => {
    const store = loadStatusStore("python");
    act(() => store.set("ready"));
    act(() => store.setAppStage("app-run", 1));
    act(() => root.render(<LoadingStatus engine="python" runId={1} />));
    const animation = container.querySelector(".loading-animation");
    const percent = () =>
      container
        .querySelector('[role="progressbar"]')
        ?.getAttribute("aria-valuenow");
    expect(percent()).toBe("100");

    act(() => store.resetAppProgress(2));
    act(() => root.render(<LoadingStatus engine="python" runId={2} />));
    // Same element, so its fade-in and pulse do not restart.
    expect(container.querySelector(".loading-animation")).toBe(animation);
    expect(Number(percent())).toBeLessThan(100);
  });
});
