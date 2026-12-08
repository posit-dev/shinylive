import { loadStatusStore, resetLoadStatusStores } from "./load-status";

beforeEach(() => {
  resetLoadStatusStores();
  // App steps count only for the current start.
  loadStatusStore("python").resetAppProgress(1);
});

describe("initial state", () => {
  test("starts idle with no error", () => {
    const store = loadStatusStore("python");
    expect(store.get()).toMatchObject({ stage: "idle", error: null });
  });
});

describe("set()", () => {
  test("set() advances the stage", () => {
    const store = loadStatusStore("python");
    store.set("engine-download");
    expect(store.get().stage).toBe("engine-download");
  });

  test("set() records an error message", () => {
    const store = loadStatusStore("python");
    store.set("failed", "boom");
    expect(store.get()).toMatchObject({ stage: "failed", error: "boom" });
  });

  test("set() without an error clears any previous error", () => {
    const store = loadStatusStore("python");
    // "failed" is terminal (see below), so use a non-terminal stage here to
    // exercise the unrelated error-clearing behavior of set().
    store.set("engine-download", "transient message");
    store.set("engine-start");
    expect(store.get().error).toBeNull();
  });

  test("set('failed') with no message records a null error, not undefined", () => {
    // Viewer renders this straight into a <pre>; undefined would print nothing
    // while null at least keeps the element empty and predictable.
    const store = loadStatusStore("python");
    store.set("failed");
    expect(store.get()).toMatchObject({ stage: "failed", error: null });
  });
});

describe("subscription", () => {
  test("subscribers are notified on change", () => {
    const store = loadStatusStore("python");
    const seen = jest.fn();
    store.subscribe(seen);
    store.set("engine-download");
    expect(seen).toHaveBeenCalledTimes(1);
  });

  test("unsubscribe stops notifications", () => {
    const store = loadStatusStore("python");
    const seen = jest.fn();
    const unsubscribe = store.subscribe(seen);
    unsubscribe();
    store.set("engine-download");
    expect(seen).not.toHaveBeenCalled();
  });

  test("setting the same state does not notify (useSyncExternalStore safety)", () => {
    // useSyncExternalStore re-renders on every notification, so an unchanged
    // state must not notify at all.
    const store = loadStatusStore("python");
    store.set("engine-download");
    const seen = jest.fn();
    store.subscribe(seen);
    store.set("engine-download");
    expect(seen).not.toHaveBeenCalled();
  });

  test("get() returns a stable reference until state changes (useSyncExternalStore safety)", () => {
    // Stable reference: useSyncExternalStore loops forever if get() returns a
    // fresh object on every call while the state is unchanged.
    const store = loadStatusStore("python");
    const first = store.get();
    expect(store.get()).toBe(first);
    store.set("engine-start");
    expect(store.get()).not.toBe(first);
  });
});

describe("per-engine stores", () => {
  test("the same engine returns the same store instance", () => {
    expect(loadStatusStore("python")).toBe(loadStatusStore("python"));
  });

  test("engines are isolated: python updates do not notify r", () => {
    const python = loadStatusStore("python");
    const r = loadStatusStore("r");
    const rSeen = jest.fn();
    r.subscribe(rSeen);
    python.set("engine-download");
    expect(rSeen).not.toHaveBeenCalled();
    expect(r.get().stage).toBe("idle");
  });

  test("engines fail independently, each keeping its own error", () => {
    const python = loadStatusStore("python");
    const r = loadStatusStore("r");
    python.set("failed", "pyodide is gone");
    r.set("failed", "webR is gone");
    expect(python.get().error).toBe("pyodide is gone");
    expect(r.get().error).toBe("webR is gone");
  });

  test("one engine failing leaves the other free to reach ready", () => {
    const python = loadStatusStore("python");
    const r = loadStatusStore("r");
    python.set("failed", "boom");
    r.set("ready");
    expect(python.get().stage).toBe("failed");
    expect(r.get().stage).toBe("ready");
  });
});

describe("failed is terminal", () => {
  test("a later set() does not change stage or error", () => {
    const store = loadStatusStore("python");
    store.set("failed", "root cause");
    store.set("failed", "secondary failure");
    expect(store.get()).toMatchObject({ stage: "failed", error: "root cause" });
  });

  test("even a set() to a non-failed stage is ignored", () => {
    const store = loadStatusStore("python");
    store.set("failed", "root cause");
    store.set("ready");
    expect(store.get()).toMatchObject({ stage: "failed", error: "root cause" });
  });

  test("a non-failed set() followed by a second failed() both leave the first error in place", () => {
    // The general form of the two above: nothing reopens a failed store. That
    // matters on the R path, where initWebR records the root cause but returns
    // `ready: true` anyway, so App.tsx goes on to initRShiny and `library(shiny)`
    // fails downstream — an error that would otherwise replace the real one.
    const store = loadStatusStore("python");
    store.set("failed", "first");
    store.set("ready");
    expect(store.get()).toMatchObject({ stage: "failed", error: "first" });
    store.set("failed", "second");
    expect(store.get()).toMatchObject({ stage: "failed", error: "first" });
  });
});

describe("realistic sequences", () => {
  test("a realistic engine-load failure: idle -> engine-download -> failed", () => {
    const store = loadStatusStore("python");
    const seen: string[] = [];
    store.subscribe(() => seen.push(store.get().stage));
    store.set("engine-download");
    store.set("failed", "Failed to fetch pyodide.asm.wasm");
    expect(seen).toEqual(["engine-download", "failed"]);
    expect(store.get()).toMatchObject({
      stage: "failed",
      error: "Failed to fetch pyodide.asm.wasm",
    });
  });

  test("failing after ready is still recorded (app-start failures come later)", () => {
    // The engine reaching "ready" does not mean the app will start: requirements
    // installation and app import both happen afterwards, but at the engine
    // level -- an app-start failure travels through Viewer's own
    // lastErrorMessage/appRunningState instead, not this store. Nothing here
    // special-cases "ready", so a late engine-level failure is recorded rather
    // than silently dropped.
    const store = loadStatusStore("python");
    store.set("engine-download");
    store.set("engine-start");
    store.set("ready");
    store.set("failed", "ModuleNotFoundError");
    expect(store.get()).toMatchObject({
      stage: "failed",
      error: "ModuleNotFoundError",
    });
  });

  test("a multi-line traceback is preserved verbatim", () => {
    // Viewer renders store.error inside a <pre>, so newlines and indentation are
    // load-bearing and must not be normalized on the way through.
    const traceback =
      'Traceback (most recent call last):\n  File "app.py", line 4\n    ui.p("x")\n    ^^\nSyntaxError: invalid syntax';
    const store = loadStatusStore("python");
    store.set("failed", traceback);
    expect(store.get().error).toBe(traceback);
  });
});

describe("resetLoadStatusStores()", () => {
  test("discards existing stores", () => {
    const before = loadStatusStore("python");
    before.set("ready");
    resetLoadStatusStores();
    const after = loadStatusStore("python");
    expect(after).not.toBe(before);
    expect(after.get().stage).toBe("idle");
  });
});

describe("reset()", () => {
  test("returns a failed store to idle and notifies", () => {
    const store = loadStatusStore("python");
    store.set("failed", "boom");
    const onChange = jest.fn();
    store.subscribe(onChange);
    store.reset();
    expect(store.get()).toMatchObject({ stage: "idle", error: null });
    expect(onChange).toHaveBeenCalledTimes(1);
  });

  test("after reset, set() works again", () => {
    const store = loadStatusStore("python");
    store.set("failed", "boom");
    store.reset();
    store.set("engine-download");
    expect(store.get().stage).toBe("engine-download");
  });
});

describe("package downloads", () => {
  test("starts with no packages", () => {
    expect(loadStatusStore("python").get().packages).toEqual({
      done: 0,
      total: 0,
    });
  });

  test("setPackageDownloads() reports done of total", () => {
    const store = loadStatusStore("python");
    store.setPackageDownloads({ started: 7, finished: 3 });
    expect(store.get().packages).toEqual({ done: 3, total: 7 });
  });

  test("resetAppProgress() counts only later downloads", () => {
    const store = loadStatusStore("python");
    store.setPackageDownloads({ started: 5, finished: 5 });
    store.resetAppProgress(1);
    expect(store.get().packages).toEqual({ done: 0, total: 0 });
    store.setPackageDownloads({ started: 8, finished: 6 });
    expect(store.get().packages).toEqual({ done: 1, total: 3 });
  });

  test("reset() starts the totals over for a new worker", () => {
    const store = loadStatusStore("python");
    store.setPackageDownloads({ started: 5, finished: 5 });
    store.resetAppProgress(1);
    store.reset();
    store.setPackageDownloads({ started: 2, finished: 1 });
    expect(store.get().packages).toEqual({ done: 1, total: 2 });
  });

  test("keeps the stage, and notifies only on a change", () => {
    const store = loadStatusStore("python");
    store.set("ready");
    let calls = 0;
    store.subscribe(() => calls++);
    store.setPackageDownloads({ started: 1, finished: 0 });
    store.setPackageDownloads({ started: 1, finished: 0 });
    expect(calls).toBe(1);
    expect(store.get().stage).toBe("ready");
  });
});

describe("app stage", () => {
  test("starts with no app stage", () => {
    expect(loadStatusStore("python").get().appStage).toBeNull();
  });

  test("setAppStage() records the step and keeps the stage", () => {
    const store = loadStatusStore("python");
    store.set("ready");
    store.setAppStage("app-run", 1);
    expect(store.get()).toMatchObject({ stage: "ready", appStage: "app-run" });
  });

  test("setAppStage() with the same step does not notify or reset the count", () => {
    const store = loadStatusStore("python");
    store.setAppStage("packages", 1);
    store.setPackageDownloads({ started: 3, finished: 1 });
    const onChange = jest.fn();
    store.subscribe(onChange);
    store.setAppStage("packages", 1);
    expect(onChange).not.toHaveBeenCalled();
    expect(store.get().packages).toEqual({ done: 1, total: 3 });
  });

  test("resetAppProgress() clears the step for the next app start", () => {
    const store = loadStatusStore("python");
    store.setAppStage("app-run", 1);
    store.resetAppProgress(1);
    expect(store.get().appStage).toBeNull();
  });

  test("setAppStage() starts the package count over", () => {
    const store = loadStatusStore("python");
    store.setAppStage("requirements", 1);
    store.setPackageDownloads({ started: 7, finished: 7 });
    store.setAppStage("packages", 1);
    expect(store.get().packages).toEqual({ done: 0, total: 0 });
    store.setPackageDownloads({ started: 8, finished: 7 });
    expect(store.get().packages).toEqual({ done: 0, total: 1 });
  });

  test("reset() clears the step", () => {
    const store = loadStatusStore("python");
    store.setAppStage("packages", 1);
    store.reset();
    expect(store.get().appStage).toBeNull();
  });
});

describe("registerViewer()", () => {
  test("counts mounted viewers, and unregister runs once", () => {
    const store = loadStatusStore("python");
    const a = store.registerViewer();
    const b = store.registerViewer();
    expect(store.get().viewers).toBe(2);
    a();
    a();
    expect(store.get().viewers).toBe(1);
    b();
    expect(store.get().viewers).toBe(0);
  });

  test("reset() keeps the viewer count", () => {
    const store = loadStatusStore("python");
    store.registerViewer();
    store.reset();
    expect(store.get().viewers).toBe(1);
  });
});

describe("download finished after the step changed", () => {
  test("done never exceeds total", () => {
    const store = loadStatusStore("python");
    store.setAppStage("requirements", 1);
    // One download in flight when the step changes.
    store.setPackageDownloads({ started: 1, finished: 0 });
    store.setAppStage("packages", 1);
    // It finishes in the new step, before any new download starts.
    store.setPackageDownloads({ started: 1, finished: 1 });
    expect(store.get().packages).toEqual({ done: 0, total: 0 });
  });
});

describe("steps from an older start", () => {
  test("are ignored after a re-run", () => {
    const store = loadStatusStore("python");
    store.resetAppProgress(2);
    // The first start is still running in the worker.
    store.setAppStage("app-run", 1);
    expect(store.get().appStage).toBeNull();
    store.setAppStage("shiny-import", 2);
    expect(store.get().appStage).toBe("shiny-import");
  });
});
