import { makeAppRunQueue } from "./app-run-queue";

// A promise plus the function that resolves it, so a test decides when a task
// finishes.
function deferred(): { promise: Promise<void>; resolve: () => void } {
  let resolve!: () => void;
  const promise = new Promise<void>((r) => (resolve = r));
  return { promise, resolve };
}

// Lets every task that is not blocked run.
const tick = () => new Promise((r) => setTimeout(r, 0));

// A queue wrapping start and stop functions that log their calls, the way the
// Viewer wraps its runApp and stopApp. A start named in `blockers` waits on
// that promise before it ends.
function loggingQueue(blockers: Partial<Record<string, Promise<void>>> = {}) {
  const queue = makeAppRunQueue();
  const log: string[] = [];
  const runApp = queue.start(async (name: string) => {
    log.push(`start ${name}`);
    if (blockers[name]) {
      await blockers[name];
      log.push(`start ${name} end`);
    }
  });
  const stopApp = queue.stop(async () => void log.push("stop"));
  return { log, runApp, stopApp };
}

describe("makeAppRunQueue", () => {
  test("wrapping a function does not call it", async () => {
    const queue = makeAppRunQueue();
    const fn = jest.fn(async () => undefined);
    queue.start(fn);
    queue.stop(fn);
    await tick();
    expect(fn).not.toHaveBeenCalled();
  });

  test("a start waits for the start before it to finish", async () => {
    const first = deferred();
    const { log, runApp, stopApp } = loggingQueue({ "1": first.promise });

    const p1 = runApp("1");
    await tick();
    const p2 = stopApp();
    const p3 = runApp("2");

    await tick();
    expect(log).toEqual(["start 1"]);

    first.resolve();
    await Promise.all([p1, p2, p3]);
    expect(log).toEqual(["start 1", "start 1 end", "stop", "start 2"]);
  });

  test("a start that has not begun is skipped when a later start is queued", async () => {
    const first = deferred();
    const { log, runApp, stopApp } = loggingQueue({ "1": first.promise });

    const p1 = runApp("1");
    await tick();
    // Editor runs do stop + start, so three quick runs queue like this.
    const p2 = stopApp();
    const p3 = stopApp();
    const p4 = runApp("2");
    const p5 = runApp("3");

    first.resolve();
    await Promise.all([p1, p2, p3, p4, p5]);
    // Without the skip, start 2 would run and start 3 would replace its app
    // without a stop in between.
    expect(log).toEqual(["start 1", "start 1 end", "stop", "stop", "start 3"]);
  });

  test("a failed task does not block the tasks after it", async () => {
    const queue = makeAppRunQueue();
    const log: string[] = [];
    const runApp = queue.start(async () => {
      throw new Error("boom");
    });
    const stopApp = queue.stop(async () => void log.push("stop"));

    const p1 = runApp();
    const p2 = stopApp();

    await expect(p1).rejects.toThrow("boom");
    await p2;
    expect(log).toEqual(["stop"]);
  });
});
