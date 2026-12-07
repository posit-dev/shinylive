// Observable store for Wasm engine (Pyodide / webR) load progress.
//
// Module-level rather than React state because engine initialization starts
// before any component mounts, so no prop or context can carry the early stages.
//
// One store per engine rather than one global store, because a page can mix
// Python and R blocks and run both engines at once.

import type { PackageDownloadCounts } from "./package-downloads";

// Declared here rather than imported from ./Components/App, to avoid a circular
// import.
export type EngineName = "python" | "r";

export type LoadStage =
  | "idle"
  | "engine-download" // fetching and compiling the wasm runtime
  | "engine-start" // interpreter boot and base packages
  | "ready"
  | "failed";

// Package downloads since the last resetPackageDownloads(): `done` of `total`
// have finished.
export type PackageProgress = { done: number; total: number };

export type LoadStatus = {
  stage: LoadStage;
  error: string | null;
  packages: PackageProgress;
};

export type LoadStatusStore = {
  get: () => LoadStatus;
  set: (stage: LoadStage, error?: string) => void;
  // Takes the running totals from countPackageDownloads().
  setPackageDownloads: (counts: PackageDownloadCounts) => void;
  // Starts the package count over, e.g. before an app (re)start.
  resetPackageDownloads: () => void;
  subscribe: (onChange: () => void) => () => void;
  reset: () => void;
};

// Shared so LoadingStatus and Viewer cannot drift apart.
export const ENGINE_LABEL: Record<EngineName, string> = {
  python: "Python",
  r: "R",
};

const NO_PACKAGES: PackageProgress = { done: 0, total: 0 };
const IDLE: LoadStatus = { stage: "idle", error: null, packages: NO_PACKAGES };
const NO_COUNTS: PackageDownloadCounts = { started: 0, finished: 0 };

function createLoadStatusStore(): LoadStatusStore {
  let status: LoadStatus = IDLE;
  const listeners = new Set<() => void>();
  // countPackageDownloads() totals never go down, so the count shown is
  // measured from the totals at the last resetPackageDownloads().
  let counts = NO_COUNTS;
  let baseline = NO_COUNTS;

  const update = (next: LoadStatus) => {
    status = next;
    listeners.forEach((listener) => listener());
  };

  const updatePackages = () => {
    const done = counts.finished - baseline.finished;
    const total = counts.started - baseline.started;
    if (status.packages.done === done && status.packages.total === total) {
      return;
    }
    update({ ...status, packages: { done, total } });
  };

  return {
    // Stable reference: useSyncExternalStore loops forever if this returns a
    // fresh object on every call.
    get: () => status,

    set: (stage: LoadStage, error?: string) => {
      // Terminal, so a later failure cannot overwrite the original cause.
      if (status.stage === "failed") return;
      const nextError = error ?? null;
      if (status.stage === stage && status.error === nextError) return;
      update({ ...status, stage, error: nextError });
    },

    setPackageDownloads: (next: PackageDownloadCounts) => {
      counts = next;
      updatePackages();
    },

    resetPackageDownloads: () => {
      baseline = counts;
      updatePackages();
    },

    subscribe: (onChange: () => void) => {
      listeners.add(onChange);
      return () => {
        listeners.delete(onChange);
      };
    },

    // The only way out of "failed": a restart starts the stages over.
    // A restarted engine has a new worker, whose totals start from zero.
    reset: () => {
      counts = NO_COUNTS;
      baseline = NO_COUNTS;
      update(IDLE);
    },
  };
}

const stores = new Map<EngineName, LoadStatusStore>();

export function loadStatusStore(engine: EngineName): LoadStatusStore {
  let store = stores.get(engine);
  if (!store) {
    store = createLoadStatusStore();
    stores.set(engine, store);
  }
  return store;
}

// Test seam; nothing in the app calls this.
export function resetLoadStatusStores(): void {
  stores.clear();
}
