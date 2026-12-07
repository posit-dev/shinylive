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

// Package downloads in the current step: `done` of `total`
// have finished.
export type PackageProgress = { done: number; total: number };

// Steps of a Python app start, reported from _start_app once the engine is
// ready. null until the first report.
export type AppStage = "shiny-import" | "requirements" | "packages" | "app-run";

export type LoadStatus = {
  stage: LoadStage;
  error: string | null;
  packages: PackageProgress;
  appStage: AppStage | null;
  // Viewers on the page that run on this engine. Apps on one page share one
  // engine and this one store, so with more than one, the app steps and
  // counts mix apps together and the loading screen does not show them.
  viewers: number;
};

export type LoadStatusStore = {
  get: () => LoadStatus;
  set: (stage: LoadStage, error?: string) => void;
  // Takes the running totals from countPackageDownloads().
  setPackageDownloads: (counts: PackageDownloadCounts) => void;
  // Also starts the package count over. Ignored when `runId` is not the one
  // given to the last resetAppProgress(): an older start can still be running
  // in the worker after a re-run, and its steps are not this start's.
  setAppStage: (appStage: AppStage, runId: number | null) => void;
  // Clears the app stage and starts the package count over. Called before
  // each app (re)start, with a new id for that start.
  resetAppProgress: (runId: number) => void;
  // Called when a Viewer mounts; returns the matching unregister.
  registerViewer: () => () => void;
  subscribe: (onChange: () => void) => () => void;
  reset: () => void;
};

// Shared so LoadingStatus and Viewer cannot drift apart.
export const ENGINE_LABEL: Record<EngineName, string> = {
  python: "Python",
  r: "R",
};

const NO_PACKAGES: PackageProgress = { done: 0, total: 0 };
const IDLE: LoadStatus = {
  stage: "idle",
  error: null,
  packages: NO_PACKAGES,
  appStage: null,
  viewers: 0,
};
const NO_COUNTS: PackageDownloadCounts = { started: 0, finished: 0 };

function createLoadStatusStore(): LoadStatusStore {
  let status: LoadStatus = IDLE;
  const listeners = new Set<() => void>();
  // countPackageDownloads() totals never go down, so the count shown is
  // measured from the totals when the current step began.
  let counts = NO_COUNTS;
  let baseline = NO_COUNTS;
  let currentRunId: number | null = null;

  const update = (next: LoadStatus) => {
    status = next;
    listeners.forEach((listener) => listener());
  };

  const updatePackages = () => {
    const total = counts.started - baseline.started;
    // A download that started before the baseline moved can finish after it,
    // which would count a finish with no matching start.
    const done = Math.min(counts.finished - baseline.finished, total);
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

    // Each step counts only its own downloads, so "Loading packages" does not
    // start at "(7 of 8)" after requirements.txt installed 7.
    setAppStage: (appStage: AppStage, runId: number | null) => {
      if (runId !== currentRunId) return;
      if (status.appStage === appStage) return;
      baseline = counts;
      update({ ...status, appStage, packages: NO_PACKAGES });
    },

    resetAppProgress: (runId: number) => {
      currentRunId = runId;
      baseline = counts;
      if (status.appStage !== null) update({ ...status, appStage: null });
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
    // The Viewers are still mounted, so their count stays.
    reset: () => {
      counts = NO_COUNTS;
      baseline = NO_COUNTS;
      update({ ...IDLE, viewers: status.viewers });
    },

    registerViewer: () => {
      update({ ...status, viewers: status.viewers + 1 });
      let registered = true;
      return () => {
        if (!registered) return;
        registered = false;
        update({ ...status, viewers: status.viewers - 1 });
      };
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
