import * as React from "react";
import { createRoot, type Root } from "react-dom/client";
import { act } from "react-dom/test-utils";
import { loadStatusStore, resetLoadStatusStores } from "../load-status";
import { LoadingStatus } from "./LoadingStatus";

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

describe("LoadingStatus", () => {
  let container: HTMLDivElement;
  let root: Root;

  beforeEach(() => {
    jest.useFakeTimers();
    resetLoadStatusStores();
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
  });

  afterEach(() => {
    act(() => root.unmount());
    container.remove();
    jest.useRealTimers();
  });

  const statusText = () =>
    container.querySelector('[role="status"]')?.textContent ?? null;

  test("shows a placeholder at once, then the stage after the delay", () => {
    loadStatusStore("python").set("engine-download");
    act(() => root.render(<LoadingStatus engine="python" />));
    expect(statusText()).toBe("Loading…");

    act(() => jest.advanceTimersByTime(2999));
    expect(statusText()).toBe("Loading…");

    act(() => jest.advanceTimersByTime(1));
    expect(statusText()).toBe("Downloading Python…");
  });

  test("the placeholder hides stage changes during a fast load", () => {
    act(() => root.render(<LoadingStatus engine="r" />));
    act(() => loadStatusStore("r").set("engine-start"));
    expect(statusText()).toBe("Loading…");
    act(() => loadStatusStore("r").set("ready"));
    expect(statusText()).toBe("Loading…");
  });
});
