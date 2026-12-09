// Counts package downloads (wheels and shared-library zips) made through
// fetch, so the loading screen can show "(3 of 7)" under "Loading packages…".
//
// Pyodide reports only "Loading a, b, c" before and "Loaded a, b, c" after a
// batch, nothing per package, so the count comes from fetch instead. It also
// covers micropip installs, which download wheels through fetch too.

export type PackageDownloadCounts = { started: number; finished: number };

// A plain fetch shape. `typeof fetch` differs between the DOM and node types.
export type Fetch = (
  input: RequestInfo | URL,
  init?: RequestInit,
) => Promise<Response>;

const PACKAGE_FILE_RE = /\.(whl|zip)$/i;

function requestPath(input: RequestInfo | URL): string {
  const url =
    typeof input === "string"
      ? input
      : input instanceof URL
        ? input.href
        : input.url;
  // Drop any query or hash; only the file name matters.
  return url.split(/[?#]/)[0];
}

export function isPackageFile(input: RequestInfo | URL): boolean {
  return PACKAGE_FILE_RE.test(requestPath(input));
}

async function drain(response: Response): Promise<void> {
  const reader = response.body?.getReader();
  if (!reader) return;
  while (!(await reader.read()).done) {
    // Drop the chunk.
  }
}

// Returns a fetch that calls `onChange` with running totals each time a
// package download starts or finishes (finished includes failures). Only
// fetches made while `isCounting()` is true are counted (and their copies
// read); others, such as a .zip the running app fetches, pass through.
export function countPackageDownloads(
  baseFetch: Fetch,
  onChange: (counts: PackageDownloadCounts) => void,
  isCounting: () => boolean = () => true,
): Fetch {
  const counts: PackageDownloadCounts = { started: 0, finished: 0 };
  const report = () => onChange({ ...counts });
  const finish = () => {
    counts.finished++;
    report();
  };

  return async (input, init) => {
    if (!isCounting() || !isPackageFile(input)) return baseFetch(input, init);

    counts.started++;
    report();

    let response: Response;
    try {
      response = await baseFetch(input, init);
    } catch (e) {
      finish();
      throw e;
    }
    // Read a copy to learn when the body has arrived, and hand back the
    // original untouched, so the caller sees the same url, status, and body.
    // Chunks are dropped as they arrive, so the copy never holds the whole
    // file.
    drain(response.clone()).then(finish, finish);
    return response;
  };
}

// Decides when the worker counts downloads: from load until the newest app
// start reaches "app-run" or ends (also by failing), then again from that
// start's next step. Reports from an older start, which can still be running
// after a re-run, are ignored. A null run id (no id given) counts as newest.
export function createCountingSwitch() {
  let counting = true;
  let latest: number | null = null;
  const isOlder = (runId: number | null) =>
    runId !== null && latest !== null && runId < latest;

  return {
    isCounting: () => counting,
    onStage(stage: string, runId: number | null) {
      if (isOlder(runId)) return;
      if (runId !== null) latest = runId;
      counting = stage !== "app-run";
    },
    onStartEnded(runId: number | null) {
      if (isOlder(runId)) return;
      counting = false;
    },
  };
}
