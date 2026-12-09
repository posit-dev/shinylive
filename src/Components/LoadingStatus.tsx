import * as React from "react";
import { useLoadStatus } from "../hooks/useLoadStatus";
import type { AppStage, EngineName, LoadStatus } from "../load-status";
import { ENGINE_LABEL } from "../load-status";
import { LoadingAnimation } from "./LoadingAnimation";
import "./LoadingStatus.css";

// Apps on one page share one engine and one store, so with more than one
// Viewer the app steps and counts would mix apps together. Then "ready" is a
// single last step, as it is for R.
function showsAppSteps(status: LoadStatus): boolean {
  return status.viewers <= 1;
}

export function stageText(engine: EngineName, status: LoadStatus): string {
  const { stage, appStage } = status;
  const language = ENGINE_LABEL[engine];

  if (stage === "idle" || stage === "engine-download") {
    return `Downloading ${language}…`;
  }
  if (stage === "engine-start") {
    return `Starting ${language}…`;
  }
  if (stage === "ready") {
    // R reports no steps, and its .start_app installs any missing R packages
    // before running the app.
    if (engine === "r") return "Loading packages and starting app…";
    // Once the engine is ready, the remaining wait is the app's own start,
    // reported step by step from _start_app.
    if (!showsAppSteps(status)) return "Starting app…";
    return appStageText(appStage);
  }
  // "failed": Viewer shows an error instead of this component, so this is
  // only a fallback.
  return "Loading…";
}

function appStageText(appStage: AppStage | null): string {
  switch (appStage) {
    case "shiny-import":
      return "Starting Shiny…";
    case "requirements":
      return "Installing requirements…";
    case "packages":
      return "Loading packages…";
    case "app-run":
      return "Running app.py…";
    default:
      // Before _start_app's first report, or a Pyodide on the main thread,
      // which reports no steps.
      return "Starting app…";
  }
}

// Only the two download steps have a count. micropip downloads wheels too, so
// installing requirements counts as well.
function hasCount(status: LoadStatus): boolean {
  return (
    status.stage === "ready" &&
    showsAppSteps(status) &&
    (status.appStage === "requirements" || status.appStage === "packages")
  );
}

// "(3 of 7)" while downloads are in flight, else "". Shown on its own line
// under the stage text, so the stage text stays put as the count changes.
export function countText(status: LoadStatus): string {
  const { done, total } = status.packages;
  return hasCount(status) && done < total ? `(${done} of ${total})` : "";
}

// Python's steps in order, each with a share of the progress bar: the step
// times measured on a cached load in Chromium (about 1.2 s, 0.6 s, 0.9 s, up to
// 0.8 s, up to 0.5 s). The last step (running the app) has no share: reaching
// it fills the bar, and the loading screen goes away once it finishes. R shows
// no bar.
type Step = { weight: number; matches: (status: LoadStatus) => boolean };

const STEPS: Step[] = [
  {
    weight: 1.2,
    matches: ({ stage }) => stage === "idle" || stage === "engine-download",
  },
  { weight: 0.6, matches: ({ stage }) => stage === "engine-start" },
  {
    weight: 0.9,
    // Also the moment before _start_app's first report.
    matches: (s) =>
      s.stage === "ready" &&
      (s.appStage === null || s.appStage === "shiny-import"),
  },
  {
    // Only apps with a requirements.txt reach this step; the others skip
    // past its part.
    weight: 0.8,
    matches: (s) => s.stage === "ready" && s.appStage === "requirements",
  },
  {
    weight: 0.5,
    matches: (s) => s.stage === "ready" && s.appStage === "packages",
  },
  {
    weight: 0,
    matches: (s) => s.stage === "ready" && s.appStage === "app-run",
  },
];

// How far along the load is, from 0 to 1. Steps before the current one count
// in full; the current one counts by its finished downloads, if it has any.
export function progressFraction(status: LoadStatus): number {
  if (status.stage === "ready" && !showsAppSteps(status)) return 1;
  const total = STEPS.reduce((sum, step) => sum + step.weight, 0);
  const index = STEPS.findIndex((step) => step.matches(status));
  // "failed": Viewer shows an error instead, so the value does not matter.
  if (index === -1) return 0;

  const before = STEPS.slice(0, index).reduce(
    (sum, step) => sum + step.weight,
    0,
  );
  // Only the two download steps can say how far along they are.
  const { done, total: count } = status.packages;
  const within = hasCount(status) && count > 0 ? Math.min(done / count, 1) : 0;
  return Math.min((before + STEPS[index].weight * within) / total, 1);
}

// The package total grows as Pyodide finds more imports (7, then 26), which
// would move the bar backwards; hold the furthest point instead. LoadingStatus
// gives this a new `key` for each app start, which starts it over without
// restarting the animation above it. Updating state during render is React's
// pattern for state derived from props, and is safe if the render is thrown
// away.
function ProgressBar({ fraction }: { fraction: number }) {
  const [furthest, setFurthest] = React.useState(fraction);
  if (fraction > furthest) setFurthest(fraction);
  const percent = Math.round(Math.max(furthest, fraction) * 100);
  return (
    <div
      className="loading-progress"
      role="progressbar"
      aria-label="Loading progress"
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={percent}
    >
      <div className="loading-progress-fill" style={{ width: `${percent}%` }} />
    </div>
  );
}

// Shows every stage as soon as it starts, so the user always sees what the
// wait is for. `runId` is the app start this screen is for (0 before the
// first start).
export function LoadingStatus({
  engine,
  runId = 0,
}: {
  engine: EngineName;
  runId?: number;
}) {
  const status = useLoadStatus(engine);

  // The step name without the count, so screen readers announce each step
  // once; the progress bar carries the numbers. Screen readers announce a
  // change to a live region that is already in the page, so the region
  // renders empty and gets its text after mount, as Viewer does for its notice.
  const label = stageText(engine, status);
  const count = countText(status);
  const [announced, setAnnounced] = React.useState("");
  React.useEffect(() => {
    const timer = setTimeout(() => setAnnounced(label), 100);
    return () => clearTimeout(timer);
  }, [label]);

  return (
    <div className="loading-status">
      <div className="loading-content">
        <LoadingAnimation />
        {/* Out of flow, so it cannot shift the animation. */}
        <div className="loading-below">
          {/* R shows no bar. */}
          {engine === "python" && (
            <ProgressBar key={runId} fraction={progressFraction(status)} />
          )}
          {/* Hidden from screen readers: the live region below announces the
              step instead. */}
          <p className="loading-stage" aria-hidden="true">
            {label}
          </p>
          {count && (
            // Hidden too: the count changes many times a second.
            <p className="loading-count" aria-hidden="true">
              {count}
            </p>
          )}
          <p
            className="loading-stage-announce"
            role="status"
            aria-live="polite"
          >
            {announced}
          </p>
        </div>
      </div>
    </div>
  );
}
