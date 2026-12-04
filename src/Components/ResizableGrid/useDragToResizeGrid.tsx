import React from "react";
import type { DragState } from "./DragToResizeHelpers";
import { initDragState, updateDragState } from "./DragToResizeHelpers";

export function useDragToResizeGrid({
  containerRef,
  onDragEnd,
}: {
  containerRef: React.RefObject<HTMLDivElement>;
  onDragEnd?: (newSizes: { dir: "rows" | "columns"; sizes: string[] }) => void;
}) {
  const dragStateRef = React.useRef<DragState | null>(null);

  // Read through a ref so a drag that is under way calls the latest callback,
  // and so `startDrag` does not change each time the caller passes a new one.
  const onDragEndRef = React.useRef(onDragEnd);
  React.useEffect(() => {
    onDragEndRef.current = onDragEnd;
  }, [onDragEnd]);

  const startDrag = React.useCallback(
    ({
      e,
      dir,
      index,
    }: {
      e: React.MouseEvent;
      dir: "rows" | "columns";
      index: number;
    }) => {
      const container = containerRef.current;
      if (!container) {
        console.error(
          "How are you dragging on an element without a container?",
        );
        return;
      }

      // If we're already dragging, don't try to start another drag.
      if (dragStateRef.current) {
        return;
      }

      // This prevents the mouse down from triggering un-desired things like text-selection etc.
      e.preventDefault();

      const dragState = initDragState({
        mousePosition: e,
        dir,
        index,
        container,
      });
      dragStateRef.current = dragState;

      // Make a big div that covers the screen to listen for the rest of the
      // mouse commands. Its handlers are made for this drag only, so the ones
      // removed at the end are the ones added here.
      const dragWatcherDiv = document.createElement("div");
      dragWatcherDiv.style.position = "fixed";
      dragWatcherDiv.style.inset = "0px";
      dragWatcherDiv.style.opacity = "0";
      dragWatcherDiv.style.zIndex = "9999";
      // Keep the cursor consistant with the appropriate direction resizer to let
      // the user know they're in "drag mode"
      dragWatcherDiv.style.cursor = dir === "rows" ? "ns-resize" : "ew-resize";

      const onMouseMove = (e: MouseEvent) => {
        updateDragState({ mousePosition: e, drag: dragState, container });
      };

      const finishDrag = () => {
        // TODO: Update the javascript arrays containing the sizes to remove
        // reliance on node state for sizing
        dragWatcherDiv.removeEventListener("mousemove", onMouseMove);
        dragWatcherDiv.removeEventListener("mouseup", finishDrag);
        dragWatcherDiv.removeEventListener("mouseleave", finishDrag);
        dragWatcherDiv.remove();

        // Get the final sizes after dragging
        const onDragEnd = onDragEndRef.current;
        if (onDragEnd) {
          const finalSizes =
            dir === "columns"
              ? container.style.gridTemplateColumns
              : container.style.gridTemplateRows;

          onDragEnd({ dir, sizes: finalSizes.split(" ") });
        }
        dragStateRef.current = null;
      };

      container.appendChild(dragWatcherDiv);
      dragWatcherDiv.addEventListener("mousemove", onMouseMove);
      // Lifting mouse click up or dragging off the window will finish the
      // resize event
      dragWatcherDiv.addEventListener("mouseup", finishDrag);
      dragWatcherDiv.addEventListener("mouseleave", finishDrag);
    },
    [containerRef],
  );

  return {
    startDrag,
  };
}
