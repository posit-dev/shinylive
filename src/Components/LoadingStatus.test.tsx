import * as React from "react";
import { createRoot, type Root } from "react-dom/client";
import { renderToStaticMarkup } from "react-dom/server";
import { act } from "react-dom/test-utils";
import type { AppStage, LoadStatus } from "../load-status";
import { loadStatusStore, resetLoadStatusStores } from "../load-status";
import {
  LoadingStatus,
  progressFraction,
  StageLine,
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
    [
      status("ready", "requirements", 1, 3),
      "Installing requirements (1 of 3)…",
    ],
    [status("ready", "packages"), "Loading packages…"],
    [status("ready", "packages", 3, 7), "Loading packages (3 of 7)…"],
    [status("ready", "packages", 7, 7), "Loading packages…"],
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
    // The visible line has the count, but screen readers skip it.
    const line = container.querySelector(".loading-stage");
    expect(line?.textContent).toBe("Loading packages (3 of 4)…");
    expect(line?.getAttribute("aria-hidden")).toBe("true");
  });

  test("R shows one plain line and no progress bar", () => {
    loadStatusStore("r").set("ready");
    act(() => root.render(<LoadingStatus engine="r" />));
    expect(container.querySelector('[role="progressbar"]')).toBeNull();
    expect(container.querySelector(".loading-stage-lead")).toBeNull();
    const line = container.querySelector(".loading-stage");
    expect(line?.classList.contains("loading-stage-plain")).toBe(true);
    expect(line?.textContent).toBe("Loading packages and starting app…");
  });

  test("Python shows the bar and the split line", () => {
    act(() => root.render(<LoadingStatus engine="python" />));
    expect(container.querySelector('[role="progressbar"]')).not.toBeNull();
    expect(container.querySelector(".loading-stage-lead")?.textContent).toBe(
      "Downloading",
    );
  });

  test("follows stage and package changes as they happen", () => {
    const store = loadStatusStore("python");
    act(() => root.render(<LoadingStatus engine="python" />));
    act(() => store.set("ready"));
    act(() => store.setAppStage("shiny-import", 1));
    expect(shownText()).toBe("Starting Shiny…");
    act(() => store.setAppStage("packages", 1));
    act(() => store.setPackageDownloads({ started: 4, finished: 1 }));
    expect(shownText()).toBe("Loading packages (1 of 4)…");
    act(() => store.setPackageDownloads({ started: 4, finished: 4 }));
    act(() => store.setAppStage("app-run", 1));
    expect(shownText()).toBe("Running app.py…");
  });
});

describe("StageLine", () => {
  const parts = (text: string) => {
    const div = document.createElement("div");
    div.innerHTML = renderToStaticMarkup(<StageLine text={text} />);
    return {
      lead: div.querySelector(".loading-stage-lead")?.textContent,
      rest: div.querySelector(".loading-stage-rest")?.textContent,
      whole: div.querySelector(".loading-stage")?.textContent,
    };
  };

  test("splits at the first space and keeps the full sentence", () => {
    expect(parts("Loading packages (3 of 7)…")).toEqual({
      lead: "Loading",
      rest: "packages (3 of 7)…",
      whole: "Loading packages (3 of 7)…",
    });
  });

  test("centres a single word instead of splitting it", () => {
    expect(parts("Loading…")).toEqual({
      lead: undefined,
      rest: undefined,
      whole: "Loading…",
    });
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
