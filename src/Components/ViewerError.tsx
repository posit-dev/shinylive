import * as React from "react";
import type { EngineName } from "../load-status";
import { ENGINE_LABEL } from "../load-status";
import skull from "./skull.svg";

// The error screens the Viewer shows in place of the app. They live apart from
// Viewer.tsx so their unit tests don't load the whole Viewer, which depends on
// the engines and is tested by the browser suites in tests/ instead.

// Recovery hint shown above the error log when the engine itself fails to load.
// A stale cache is a common cause, so suggest the user to try a hard refresh
function RecoveryHint() {
  return (
    <div className="error-recovery">
      <p className="error-recovery-lead">
        First, try a hard refresh: <kbd>Cmd+Shift+R</kbd> on macOS, or{" "}
        <kbd>Ctrl+Shift+R</kbd> on Windows and Linux.
      </p>
      <p>
        If that doesn’t help, clear this site’s cookies and cached data, then
        reload. Stale cached files are a common cause of loading failures.
      </p>
    </div>
  );
}

// The failure screen for both engine and app syntax failures. `kind` dictates
// if the recovery hint is shown in the engine-failure case, which isn't
// relevant for an application-level error (it shows the traceback/error instead)
export function ViewerError({
  kind,
  engine,
  message,
}: {
  kind: "engine" | "app";
  engine: EngineName;
  message: string | null;
}) {
  return (
    <div className="loading-wrapper loading-wrapper-error">
      <div className="error-alert">
        <div className="error-icon">
          <img src={skull} alt="" />
        </div>
        <div className="error-message" role="alert">
          {kind === "engine"
            ? `Error loading ${ENGINE_LABEL[engine]}!`
            : "Error starting app!"}
        </div>
        {kind === "engine" ? <RecoveryHint /> : null}
        <div className="error-log">
          <pre>{message}</pre>
        </div>
      </div>
    </div>
  );
}
