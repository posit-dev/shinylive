import * as React from "react";
import { createRoot, type Root } from "react-dom/client";
import { act } from "react-dom/test-utils";
import type { LoadStatus } from "../load-status";
import { loadStatusStore, resetLoadStatusStores } from "../load-status";
import { LoadingStatus, stageText } from "./LoadingStatus";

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
  done = 0,
  total = 0,
): LoadStatus => ({ stage, error: null, packages: { done, total } });

describe("stageText", () => {
  test.each([
    [status("idle"), "Downloading Python…"],
    [status("engine-download"), "Downloading Python…"],
    [status("engine-start"), "Starting Python…"],
    [status("ready"), "Loading packages and starting app…"],
    [status("ready", 3, 7), "Loading packages (3 of 7)…"],
    [status("ready", 7, 7), "Loading packages and starting app…"],
  ])("%o -> %s", (s, expected) => {
    expect(stageText("python", s)).toBe(expected);
  });
});

describe("LoadingStatus", () => {
  let container: HTMLDivElement;
  let root: Root;

  beforeEach(() => {
    resetLoadStatusStores();
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
  });

  afterEach(() => {
    act(() => root.unmount());
    container.remove();
  });

  const shownText = () =>
    container.querySelector('[role="status"]')?.textContent ?? null;

  test("shows the stage at once, with no delay", () => {
    loadStatusStore("r").set("engine-download");
    act(() => root.render(<LoadingStatus engine="r" />));
    expect(shownText()).toBe("Downloading R…");
  });

  test("follows stage and package changes as they happen", () => {
    const store = loadStatusStore("python");
    act(() => root.render(<LoadingStatus engine="python" />));
    act(() => store.set("ready"));
    act(() => store.setPackageDownloads({ started: 4, finished: 1 }));
    expect(shownText()).toBe("Loading packages (1 of 4)…");
    act(() => store.setPackageDownloads({ started: 4, finished: 4 }));
    expect(shownText()).toBe("Loading packages and starting app…");
  });
});
