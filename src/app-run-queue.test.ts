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

describe("makeAppRunQueue", () => {
  test("a start waits for the start before it to finish", async () => {
    const queue = makeAppRunQueue();
    const log: string[] = [];
    const first = deferred();

    const p1 = queue.start(async () => {
      log.push("start 1 begin");
      await first.promise;
      log.push("start 1 end");
    });
    await tick();
    const p2 = queue.stop(async () => {
      log.push("stop");
    });
    const p3 = queue.start(async () => {
      log.push("start 2");
    });

    await tick();
    expect(log).toEqual(["start 1 begin"]);

    first.resolve();
    await Promise.all([p1, p2, p3]);
    expect(log).toEqual(["start 1 begin", "start 1 end", "stop", "start 2"]);
  });

  test("a start that has not begun is skipped when a later start is queued", async () => {
    const queue = makeAppRunQueue();
    const log: string[] = [];
    const first = deferred();

    const p1 = queue.start(async () => {
      log.push("start 1 begin");
      await first.promise;
    });
    await tick();
    // Editor runs do stop + start, so three quick runs queue like this.
    const p2 = queue.stop(async () => void log.push("stop 2"));
    const p3 = queue.stop(async () => void log.push("stop 3"));
    const p4 = queue.start(async () => void log.push("start 2"));
    const p5 = queue.start(async () => void log.push("start 3"));

    first.resolve();
    await Promise.all([p1, p2, p3, p4, p5]);
    // Without the skip, start 2 would run and start 3 would replace its app
    // without a stop in between.
    expect(log).toEqual(["start 1 begin", "stop 2", "stop 3", "start 3"]);
  });

  test("a failed task does not block the tasks after it", async () => {
    const queue = makeAppRunQueue();
    const log: string[] = [];

    const p1 = queue.start(async () => {
      throw new Error("boom");
    });
    const p2 = queue.stop(async () => void log.push("stop"));

    await expect(p1).rejects.toThrow("boom");
    await p2;
    expect(log).toEqual(["stop"]);
  });
});
