import * as React from "react";
import { useOnEscOrClickOutside } from "../hooks/useOnEscOrClickOutside";
import type { AppEngine } from "./App";
import "./ShareModal.css";
import type { FileContent } from "./filecontent";
import {
  appUrlPrefix,
  editorUrlPrefix,
  fileContentsToUrlString,
} from "./share";

const hideHeaderHint = "Don't show the Shiny header with Edit button";

// =============================================================================
// ShareModal component
// =============================================================================

export function ShareModal({
  fileContents = [],
  setShareModalVisible,
  appEngine,
}: {
  fileContents: FileContent[];
  setShareModalVisible: React.Dispatch<React.SetStateAction<boolean>>;
  appEngine: AppEngine;
}) {
  const showModalRef = React.useRef<HTMLDivElement>(null);

  const encodedCode = fileContentsToUrlString(fileContents);

  const [hideHeaderChecked, setHideHeaderChecked] = React.useState(false);

  const editorUrl = editorUrlPrefix(appEngine) + "#code=" + encodedCode;

  const appUrl =
    appUrlPrefix(appEngine) +
    "#" +
    (hideHeaderChecked ? "h=0&" : "") +
    "code=" +
    encodedCode;

  const editorUrlInputRef = React.useRef<HTMLInputElement>(null);
  const appUrlInputRef = React.useRef<HTMLInputElement>(null);

  const [editorButtonText, setEditorButtonText] = React.useState("Copy URL");
  const [appButtonText, setAppButtonText] = React.useState("Copy URL");

  useOnEscOrClickOutside(showModalRef, () => setShareModalVisible(false));

  // Ids that tie each label to its URL box and copy button.
  const id = React.useId();
  const editorLabelId = `${id}-editor-label`;
  const appLabelId = `${id}-app-label`;

  // Move keyboard focus into the dialog when it opens, and give it back to
  // whatever had it (the Share button) when it closes.
  React.useEffect(() => {
    const previous = document.activeElement as HTMLElement | null;
    editorUrlInputRef.current?.focus();
    return () => previous?.focus();
  }, []);

  // Tab from the last control goes to the first, and Shift+Tab from the first
  // goes to the last, so keyboard focus can't move behind the dialog.
  const keepTabInside = (e: React.KeyboardEvent<HTMLDivElement>) => {
    if (e.key !== "Tab") return;
    const controls =
      e.currentTarget.querySelectorAll<HTMLElement>("input, button");
    const first = controls[0];
    const last = controls[controls.length - 1];
    if (e.shiftKey && document.activeElement === first) {
      e.preventDefault();
      last.focus();
    } else if (!e.shiftKey && document.activeElement === last) {
      e.preventDefault();
      first.focus();
    }
  };

  return (
    <>
      <div className="ShareModal-overlay"></div>
      <div
        className="ShareModal"
        ref={showModalRef}
        role="dialog"
        aria-modal="true"
        aria-label="Share"
        onKeyDown={keepTabInside}
      >
        <div className="ShareModal--item">
          <label id={editorLabelId} htmlFor={`${id}-editor-url`}>
            Editor URL ({editorUrl.length} bytes)
          </label>
          <div className="ShareModal--row">
            <span className="ShareModal--url">
              <input
                id={`${id}-editor-url`}
                value={editorUrl}
                ref={editorUrlInputRef}
                className="ShareModal--urlinput"
                onFocus={(e) => e.target.select()}
                readOnly
              ></input>
            </span>
            <button
              style={{ whiteSpace: "nowrap", width: "8em" }}
              // Announce "Copied" to screen readers after a click.
              aria-live="polite"
              aria-describedby={editorLabelId}
              onClick={() => {
                // Defensive only: the box is always mounted with this button.
                /* v8 ignore next */
                if (!editorUrlInputRef.current) return;
                editorUrlInputRef.current.select();
                // eslint-disable-next-line @typescript-eslint/no-floating-promises
                navigator.clipboard.writeText(editorUrlInputRef.current.value);

                setEditorButtonText("Copied \u2713");
                setTimeout(() => setEditorButtonText("Copy URL"), 800);
              }}
            >
              {editorButtonText}
            </button>
          </div>
        </div>
        <div className="ShareModal--item">
          <div className="ShareModal--row">
            <label id={appLabelId} htmlFor={`${id}-app-url`}>
              Application URL ({appUrl.length} bytes)
            </label>
            {/* The tooltip sits on a wrapper span: balloon-css reads its text
                from aria-label, and an aria-label on the <label> would replace
                the checkbox's visible name "Hide header". */}
            <span
              className="ShareModal--checkbox"
              aria-label={hideHeaderHint}
              data-balloon-pos="up"
            >
              <label>
                <input
                  type="checkbox"
                  aria-description={hideHeaderHint}
                  checked={hideHeaderChecked}
                  onChange={() => setHideHeaderChecked(!hideHeaderChecked)}
                />
                <span>Hide header</span>
              </label>
            </span>
          </div>
          <div className="ShareModal--row">
            <span className="ShareModal--url">
              <input
                id={`${id}-app-url`}
                value={appUrl}
                ref={appUrlInputRef}
                className="ShareModal--urlinput"
                onFocus={(e) => e.target.select()}
                readOnly
              ></input>
            </span>
            <button
              style={{ whiteSpace: "nowrap", width: "8em" }}
              // Announce "Copied" to screen readers after a click.
              aria-live="polite"
              aria-describedby={appLabelId}
              onClick={() => {
                // Defensive only: the box is always mounted with this button.
                /* v8 ignore next */
                if (!appUrlInputRef.current) return;
                appUrlInputRef.current.select();
                // eslint-disable-next-line @typescript-eslint/no-floating-promises
                navigator.clipboard.writeText(appUrlInputRef.current.value);

                setAppButtonText("Copied \u2713");
                setTimeout(() => setAppButtonText("Copy URL"), 800);
              }}
            >
              {appButtonText}
            </button>
          </div>
        </div>
      </div>
    </>
  );
}
