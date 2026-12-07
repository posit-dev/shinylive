import * as React from "react";
import { useLoadStatus } from "../hooks/useLoadStatus";
import type { EngineName, LoadStatus } from "../load-status";
import { ENGINE_LABEL } from "../load-status";
import { LoadingAnimation } from "./LoadingAnimation";
import "./LoadingStatus.css";

export function stageText(
  engine: EngineName,
  { stage, packages }: LoadStatus,
): string {
  const language = ENGINE_LABEL[engine];

  if (stage === "idle" || stage === "engine-download") {
    return `Downloading ${language}…`;
  }
  if (stage === "engine-start") {
    return `Starting ${language}…`;
  }
  if (stage === "ready") {
    // Once the engine is ready, the remaining wait belongs to the app:
    // packages pulled in by its imports, then startup.
    if (packages.done < packages.total) {
      return `Loading packages (${packages.done} of ${packages.total})…`;
    }
    return "Loading packages and starting app…";
  }
  // "failed": Viewer shows an error instead of this component, so this is
  // only a fallback.
  return "Loading…";
}

// Shows every stage as soon as it starts, so the user always sees what the
// wait is for.
export function LoadingStatus({ engine }: { engine: EngineName }) {
  const status = useLoadStatus(engine);

  return (
    <div className="loading-status">
      <div className="loading-content">
        <LoadingAnimation />
        <p className="loading-stage" role="status" aria-live="polite">
          {stageText(engine, status)}
        </p>
      </div>
    </div>
  );
}
