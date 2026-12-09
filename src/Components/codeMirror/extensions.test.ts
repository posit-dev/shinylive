import { undo } from "@codemirror/commands";
import type { Extension, Transaction } from "@codemirror/state";
import { EditorState } from "@codemirror/state";
import { EditorView } from "@codemirror/view";
import {
  getBinaryFileExtensions,
  getLanguageExtension,
  getMinimalExtensions,
} from "./extensions";

function stateWith(extensions: Extension) {
  return EditorState.create({ doc: "x", extensions });
}

test("binary files can't be edited", () => {
  expect(stateWith([]).facet(EditorView.editable)).toBe(true);
  expect(stateWith(getBinaryFileExtensions()).facet(EditorView.editable)).toBe(
    false,
  );
});

test("the minimal set keeps undo history", () => {
  let state = stateWith(getMinimalExtensions());
  state = state.update({ changes: { from: 0, insert: "y" } }).state;
  expect(state.doc.toString()).toBe("yx");
  const undone = undo({
    state,
    dispatch: (tr: Transaction) => {
      state = tr.state;
    },
  });
  expect(undone).toBe(true);
  expect(state.doc.toString()).toBe("x");
});

test("each known file type gets a language, others get none", () => {
  const types = ["python", "javascript", "html", "css", "sql", "sass", "yaml"];
  for (const type of [...types, "r"]) {
    const ext = getLanguageExtension(type);
    expect(stateWith(ext).facet(EditorState.languageData)).not.toHaveLength(0);
  }
  expect(getLanguageExtension(null)).toEqual([]);
  expect(getLanguageExtension("cobol")).toEqual([]);
});
