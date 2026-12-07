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

export function stageText(
  engine: EngineName,
  { stage, packages, appStage }: LoadStatus,
): string {
  const language = ENGINE_LABEL[engine];

  if (stage === "idle" || stage === "engine-download") {
    return `Downloading ${language}…`;
  }
  if (stage === "engine-start") {
    return `Starting ${language}…`;
  }
  if (stage === "ready") {
    // Once the engine is ready, the remaining wait is the app's own start,
    // reported step by step from _start_app.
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
// shifting. The text content is still the full sentence, for screen readers.
export function StageLine({ text }: { text: string }) {
  const space = text.indexOf(" ");
  const lead = space === -1 ? text : text.slice(0, space);
  const rest = space === -1 ? "" : text.slice(space + 1);
  return (
    <p className="loading-stage" role="status" aria-live="polite">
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
  const within = hasCount && count > 0 ? done / count : 0;
  return (before + steps[index].weight * within) / total;
}

// Shows every stage as soon as it starts, so the user always sees what the
// wait is for.
export function LoadingStatus({ engine }: { engine: EngineName }) {
  const status = useLoadStatus(engine);

  // The package total grows as Pyodide finds more imports (7, then 26), which
  // would move the bar backwards; hold the furthest point instead. A new app
  // start mounts a new LoadingStatus, which starts over.
  const furthest = React.useRef(0);
  furthest.current = Math.max(
    furthest.current,
    progressFraction(engine, status),
  );
  const percent = Math.round(furthest.current * 100);

  return (
    <div className="loading-status">
      <div className="loading-content">
        <LoadingAnimation />
        {/* Out of flow, so it cannot shift the animation. */}
        <div className="loading-below">
          <div
            className="loading-progress"
            role="progressbar"
            aria-label="Loading progress"
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={percent}
          >
            <div
              className="loading-progress-fill"
              style={{ width: `${percent}%` }}
            />
          </div>
          <StageLine text={stageText(engine, status)} />
        </div>
      </div>
    </div>
  );
}
