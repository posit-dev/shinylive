/** @jest-environment node */
// node, not jsdom: jsdom has no Response.
import type { Fetch, PackageDownloadCounts } from "./package-downloads";
import { countPackageDownloads, isPackageFile } from "./package-downloads";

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

  test("counts a failed download as finished and rethrows", async () => {
    const { fakeFetch, failures } = deferredFetch();
    const seen: PackageDownloadCounts[] = [];
    const counted = countPackageDownloads(fakeFetch, (c) => seen.push(c));

    const a = counted("https://x/a.whl");
    failures[0](new Error("offline"));
    await expect(a).rejects.toThrow("offline");
    expect(seen.at(-1)).toEqual({ started: 1, finished: 1 });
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
