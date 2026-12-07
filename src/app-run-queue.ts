// Runs a viewer's app starts and stops one at a time, in the order they were
// asked for.
//
// Starting an app takes several awaited steps in one engine: save the files,
// install packages, then import the app. If a second run began during the
// first one's steps, it would overwrite the files the first run is about to
// import, and the first run would import code whose packages are not loaded
// yet (posit-dev/shinylive#298).
//
// `start(fn)` and `stop(fn)` do not call `fn`; they return a function that
// takes the same arguments and, when called, waits its turn before calling
// `fn`. All functions wrapped by one queue share its turn order.
//
// A start that has not begun yet is skipped when a later start is queued
// behind it: the later one replaces it anyway, and running both would start
// the later app on top of the earlier one with no stop in between.
export function makeAppRunQueue(): {
  start: <A extends unknown[]>(
    fn: (...args: A) => Promise<void>,
  ) => (...args: A) => Promise<void>;
  stop: <A extends unknown[]>(
    fn: (...args: A) => Promise<void>,
  ) => (...args: A) => Promise<void>;
} {
  let tail: Promise<unknown> = Promise.resolve();
  let latestStart = 0;

  function enqueue(task: () => Promise<void>): Promise<void> {
    const result = tail.then(task);
    // A failed task must not block the tasks after it.
    tail = result.catch(() => undefined);
    return result;
  }

  return {
    start:
      (fn) =>
      (...args) => {
        const id = ++latestStart;
        return enqueue(async () => {
          if (id !== latestStart) return;
          await fn(...args);
        });
      },
    stop:
      (fn) =>
      (...args) =>
        enqueue(() => fn(...args)),
  };
}
