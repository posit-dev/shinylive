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

// Shows every stage as soon as it starts, so the user always sees what the
// wait is for.
export function LoadingStatus({ engine }: { engine: EngineName }) {
  const status = useLoadStatus(engine);

  return (
    <div className="loading-status">
      <div className="loading-content">
        <LoadingAnimation />
        <StageLine text={stageText(engine, status)} />
      </div>
    </div>
  );
}
