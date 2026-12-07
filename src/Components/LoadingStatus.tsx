import * as React from "react";
import { useLoadStatus } from "../hooks/useLoadStatus";
import type {
  AppStage,
  EngineName,
  LoadStatus,
  PackageProgress,
} from "../load-status";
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
  const { stage, packages, appStage } = status;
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
    return appStageText(appStage, packages);
  }
  // "failed": Viewer shows an error instead of this component, so this is
  // only a fallback.
  return "Loading…";
}

function appStageText(
  appStage: AppStage | null,
  { done, total }: PackageProgress,
): string {
  const count = done < total ? ` (${done} of ${total})` : "";
  switch (appStage) {
    case "shiny-import":
      return "Starting Shiny…";
    case "requirements":
      // micropip downloads wheels too, so the count applies here.
      return `Installing requirements${count}…`;
    case "packages":
      return `Loading packages${count}…`;
    case "app-run":
      return "Running app.py…";
    default:
      // Before _start_app's first report, or a Pyodide on the main thread,
      // which reports no steps.
      return "Starting app…";
  }
}

// Splits the text at its first space, so the first word sits right of the
// centre line and the rest left of it. The space then stays put as the text
// changes ("Loading|packages…", "Running|app.py…") instead of the whole line
// shifting.
export function StageLine({ text }: { text: string }) {
  const space = text.indexOf(" ");
  const lead = space === -1 ? text : text.slice(0, space);
  const rest = space === -1 ? "" : text.slice(space + 1);
  return (
    // Hidden from screen readers: the count changes many times a second. The
    // live region in LoadingStatus announces the step name instead.
    <p className="loading-stage" aria-hidden="true">
      {rest ? (
        <>
          <span className="loading-stage-lead">{lead}</span>{" "}
          <span className="loading-stage-rest">{rest}</span>
        </>
      ) : (
        // One word: nothing to split, so centre it across both columns.
        <span className="loading-stage-only">{lead}</span>
      )}
    </p>
  );
}

// The steps in order, each with a share of the progress bar. Python's shares
// are the step times measured on a cached load in Chromium (about 1.2 s, 0.6 s,
// 0.9 s, up to 0.8 s, up to 0.5 s). R's are not measured yet. The last step
// (running the app) has no share: reaching it fills the bar, and the loading
// screen goes away once it finishes.
type Step = { weight: number; matches: (status: LoadStatus) => boolean };

const isEngineDownload = ({ stage }: LoadStatus) =>
  stage === "idle" || stage === "engine-download";
const isEngineStart = ({ stage }: LoadStatus) => stage === "engine-start";

const STEPS: Record<EngineName, Step[]> = {
  python: [
    { weight: 1.2, matches: isEngineDownload },
    { weight: 0.6, matches: isEngineStart },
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
  ],
  r: [
    { weight: 3, matches: isEngineDownload },
    { weight: 1, matches: isEngineStart },
    { weight: 0, matches: (s) => s.stage === "ready" },
  ],
};

// How far along the load is, from 0 to 1. Steps before the current one count
// in full; the current one counts by its finished downloads, if it has any.
export function progressFraction(
  engine: EngineName,
  status: LoadStatus,
): number {
  if (status.stage === "ready" && !showsAppSteps(status)) return 1;
  const steps = STEPS[engine];
  const total = steps.reduce((sum, step) => sum + step.weight, 0);
  const index = steps.findIndex((step) => step.matches(status));
  // "failed": Viewer shows an error instead, so the value does not matter.
  if (index === -1) return 0;

  const before = steps
    .slice(0, index)
    .reduce((sum, step) => sum + step.weight, 0);
  // Only the two download steps can say how far along they are.
  const { done, total: count } = status.packages;
  const hasCount =
    status.stage === "ready" &&
    (status.appStage === "requirements" || status.appStage === "packages");
  const within = hasCount && count > 0 ? Math.min(done / count, 1) : 0;
  return Math.min((before + steps[index].weight * within) / total, 1);
}

const NO_COUNT = { done: 0, total: 0 };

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
  const label = stageText(engine, { ...status, packages: NO_COUNT });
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
          <ProgressBar
            key={runId}
            fraction={progressFraction(engine, status)}
          />
          <StageLine text={stageText(engine, status)} />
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
