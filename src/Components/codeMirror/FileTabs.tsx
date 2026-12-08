import "balloon-css";
import * as React from "react";
import { Icon } from "../Icons";
import type { useTabbedCodeMirror } from "./useTabbedCodeMirror";

// =============================================================================
// Utility functions
// =============================================================================
export function FileTabs({
  files,
  activeFile,
  editingFilename,
  addFile,
  uploadFile,
  renameFile,
  closeFile,
  selectFile,
  enterNameEditMode,
  setFocusOnEditor,
}: ReturnType<typeof useTabbedCodeMirror>) {
  const moreThanOneFile = files.length > 1;
  const inNameEditMode = editingFilename !== null;

  return (
    <>
      <div className="editor-files">
        {files.map((f, index) => {
          const isActiveFile = activeFile.name === f.name;

          const editingCurrentFilename = inNameEditMode && isActiveFile;

          // The filename is valid if...
          const validFileName =
            // It's not being edited
            !editingCurrentFilename ||
            // or it has no conflicts with the names of the other files
            files.every(
              (file, i) =>
                i === index || // Can't conflict with its own name
                file.name.toLowerCase() !== editingFilename.toLowerCase(),
            );

          // The tab holds the file name button and the close button side by
          // side. A button inside a button can't be reached with the keyboard,
          // and screen readers skip it.
          return (
            <span
              key={f.name}
              className={"editor-tab" + (isActiveFile ? " selected" : "")}
            >
              <button
                className="editor-filename"
                aria-current={isActiveFile ? "true" : undefined}
                // Clicking the open file's tab renames it, so say so.
                aria-description={isActiveFile ? "Click to rename" : undefined}
                onClick={() => {
                  selectFile(f.name);
                  // A click on the open file renames it. Moving focus to the
                  // editor then would close the rename box at once.
                  if (!isActiveFile) setFocusOnEditor(true);
                }}
              >
                {editingCurrentFilename ? editingFilename : f.name}
              </button>

              {moreThanOneFile ? (
                <button
                  className="editor-closebutton"
                  aria-label={"Close " + f.name}
                  onClick={(e) => {
                    if (!confirm("Close " + f.name + "?")) {
                      e.stopPropagation();
                      return;
                    }
                    closeFile(e, index);
                  }}
                >
                  &times;
                </button>
              ) : null}

              {editingCurrentFilename ? (
                <input
                  autoFocus
                  aria-label="Name current file"
                  className={validFileName ? undefined : "invalid-filename"}
                  value={editingFilename}
                  spellCheck="false"
                  onChange={(e) => enterNameEditMode(e.target.value)}
                  onKeyPress={(e) => {
                    if (e.key === "Enter" && validFileName) {
                      renameFile(activeFile.name, editingFilename);
                    } else if (!/^[a-zA-Z0-9/_.-]$/.test(e.key)) {
                      // Only allow letters, numbers, slash, underscore, period,
                      // and hyphen to go through.
                      e.preventDefault();
                    }
                  }}
                  onKeyDown={(e) => {
                    if (e.key === "Escape") {
                      enterNameEditMode(null);
                    }
                  }}
                  onBlur={() => {
                    if (editingFilename) {
                      if (validFileName) {
                        renameFile(activeFile.name, editingFilename);
                      } else {
                        enterNameEditMode(null);
                      }
                    }
                  }}
                />
              ) : null}
            </span>
          );
        })}

        <span className="editor-addtab">
          <button
            className="editor-addbutton"
            aria-label="Add a file"
            data-balloon-pos="down"
            onClick={() => addFile()}
          >
            +
          </button>
          <button
            className="editor-uploadbutton"
            aria-label="Load a file from disk"
            data-balloon-pos="down"
            onClick={() => uploadFile()}
          >
            <Icon icon="arrow-up-from-bracket"></Icon>
          </button>
        </span>
      </div>
    </>
  );
}
