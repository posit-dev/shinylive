/** @jest-environment node */
// node, not jsdom: jsdom has no Response.
import type { Fetch, PackageDownloadCounts } from "./package-downloads";
import {
  countPackageDownloads,
  createCountingSwitch,
  isPackageFile,
} from "./package-downloads";

describe("isPackageFile", () => {
  test.each([
    ["https://x/pyodide/numpy-2.0-cp314-wasm32.whl", true],
    ["https://x/pyodide/libopenblas-0.3.zip", true],
    ["https://x/a.whl?v=1#frag", true],
    ["https://x/pyodide/pyodide-lock.json", false],
    ["https://x/pyodide/pyodide.asm.wasm", false],
    ["https://pypi.org/pypi/shiny/json", false],
  ])("%s -> %s", (url, expected) => {
    expect(isPackageFile(url)).toBe(expected);
    expect(isPackageFile(new URL(url))).toBe(expected);
    expect(isPackageFile(new Request(url))).toBe(expected);
  });
});

// A fetch whose responses resolve when the test says so.
function deferredFetch() {
  const pending: Array<(r: Response) => void> = [];
  const failures: Array<(e: Error) => void> = [];
  const fakeFetch = jest.fn(
    () =>
      new Promise<Response>((resolve, reject) => {
        pending.push(resolve);
        failures.push(reject);
      }),
  ) as unknown as Fetch;
  return { fakeFetch, pending, failures };
}

const flush = () => new Promise((r) => setTimeout(r, 0));

describe("countPackageDownloads", () => {
  test("counts starts at once and finishes when each body arrives", async () => {
    const { fakeFetch, pending } = deferredFetch();
    const seen: PackageDownloadCounts[] = [];
    const counted = countPackageDownloads(fakeFetch, (c) => seen.push(c));

    const a = counted("https://x/a.whl");
    const b = counted("https://x/b.whl");
    expect(seen.at(-1)).toEqual({ started: 2, finished: 0 });

    pending[0](new Response("aaa"));
    const response = await a;
    await flush();
    expect(seen.at(-1)).toEqual({ started: 2, finished: 1 });
    // The caller still gets a readable body.
    expect(await response.text()).toBe("aaa");

    pending[1](new Response("bbb"));
    await b;
    await flush();
    expect(seen.at(-1)).toEqual({ started: 2, finished: 2 });
  });

  test("finishes when the body arrives in several chunks", async () => {
    const { fakeFetch, pending } = deferredFetch();
    const seen: PackageDownloadCounts[] = [];
    const counted = countPackageDownloads(fakeFetch, (c) => seen.push(c));
    let push!: (chunk: Uint8Array | null) => void;
    const body = new ReadableStream<Uint8Array>({
      start(controller) {
        push = (chunk) =>
          chunk ? controller.enqueue(chunk) : controller.close();
      },
    });
    const a = counted("https://x/a.whl");
    pending[0](new Response(body));
    const response = await a;
    push(new Uint8Array([1, 2]));
    await flush();
    expect(seen.at(-1)).toEqual({ started: 1, finished: 0 });
    push(new Uint8Array([3]));
    push(null);
    await flush();
    expect(seen.at(-1)).toEqual({ started: 1, finished: 1 });
    expect(new Uint8Array(await response.arrayBuffer())).toEqual(
      new Uint8Array([1, 2, 3]),
    );
  });

  test("finishes a response that has no body", async () => {
    const { fakeFetch, pending } = deferredFetch();
    const seen: PackageDownloadCounts[] = [];
    const counted = countPackageDownloads(fakeFetch, (c) => seen.push(c));

    const a = counted("https://x/a.whl");
    pending[0](new Response(null, { status: 204 }));
    await a;
    await flush();
    expect(seen.at(-1)).toEqual({ started: 1, finished: 1 });
  });

  test("counts a failed download as finished and rethrows", async () => {
    const { fakeFetch, failures } = deferredFetch();
    const seen: PackageDownloadCounts[] = [];
    const counted = countPackageDownloads(fakeFetch, (c) => seen.push(c));

    const a = counted("https://x/a.whl");
    failures[0](new Error("offline"));
    await expect(a).rejects.toThrow("offline");
    expect(seen.at(-1)).toEqual({ started: 1, finished: 1 });
  });

  test("leaves package files alone while counting is off", async () => {
    const response = new Response("zip");
    const baseFetch = jest.fn(async () => response) as unknown as Fetch;
    const onChange = jest.fn();
    let counting = false;
    const counted = countPackageDownloads(baseFetch, onChange, () => counting);

    expect(await counted("https://x/data.zip")).toBe(response);
    expect(onChange).not.toHaveBeenCalled();
    // The body was not read by the counter.
    expect(response.bodyUsed).toBe(false);

    counting = true;
    await counted("https://x/a.whl");
    expect(onChange).toHaveBeenCalled();
  });

  test("passes other requests through without counting", async () => {
    const response = new Response("{}");
    const baseFetch = jest.fn(async () => response) as unknown as Fetch;
    const onChange = jest.fn();
    const counted = countPackageDownloads(baseFetch, onChange);

    expect(await counted("https://x/pyodide-lock.json")).toBe(response);
    expect(onChange).not.toHaveBeenCalled();
  });
});

describe("createCountingSwitch", () => {
  test("counts from load until app-run, then from the next start", () => {
    const sw = createCountingSwitch();
    expect(sw.isCounting()).toBe(true);
    sw.onStage("packages", 1);
    expect(sw.isCounting()).toBe(true);
    sw.onStage("app-run", 1);
    expect(sw.isCounting()).toBe(false);
    sw.onStage("shiny-import", 2);
    expect(sw.isCounting()).toBe(true);
  });

  test("an older start's app-run does not stop the newer start", () => {
    const sw = createCountingSwitch();
    sw.onStage("packages", 1);
    sw.onStage("shiny-import", 2);
    sw.onStage("app-run", 1);
    sw.onStartEnded(1);
    expect(sw.isCounting()).toBe(true);
  });

  test("a start that fails stops counting", () => {
    const sw = createCountingSwitch();
    sw.onStage("packages", 1);
    sw.onStartEnded(1);
    expect(sw.isCounting()).toBe(false);
  });
});
