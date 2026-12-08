import { EditorState } from "@codemirror/state";
import { EditorView } from "@codemirror/view";
import * as React from "react";
import { createRoot, type Root } from "react-dom/client";
import { renderToStaticMarkup } from "react-dom/server";
import { act } from "react-dom/test-utils";
import { getExtensions } from "./codeMirror/extensions";
import { FileTabs } from "./codeMirror/FileTabs";
import { ExampleSelector } from "./ExampleSelector";
import HeaderBar from "./HeaderBar";
import { Icon } from "./Icons";
import { LoadingAnimation } from "./LoadingAnimation";
import { ShareModal } from "./ShareModal";
import { ViewerError } from "./Viewer";

// See HeaderBar.test.tsx: keep React's scheduler off node's MessageChannel.
jest.mock("scheduler", () => {
  const g = globalThis as { setImmediate?: unknown };
  if (typeof g.setImmediate !== "function") {
    g.setImmediate = (fn: () => void) => setTimeout(fn, 0);
  }
  return jest.requireActual("scheduler");
});

// FileTabs imports this stylesheet as a bare package name, which jest's CSS
// mapping does not catch.
jest.mock("balloon-css", () => ({}));

jest.mock("../examples", () => ({
  ...jest.requireActual("../examples"),
  getExampleCategories: async () => [
    {
      category: "Basics",
      apps: [
        { title: "Hello", about: "Says hello.", files: [] },
        { title: "Plain", about: null, files: [] },
      ],
    },
  ],
}));

(
  globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }
).IS_REACT_ACT_ENVIRONMENT = true;

let container: HTMLDivElement;
let root: Root;
beforeEach(() => {
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});
afterEach(() => {
  act(() => root.unmount());
  container.remove();
});

test("icons are hidden from screen readers", () => {
  const html = renderToStaticMarkup(<Icon icon="play" />);
  expect(html).toContain('aria-hidden="true"');
  expect(html).toContain('focusable="false"');
});

test("the loading animation is hidden from screen readers", () => {
  const html = renderToStaticMarkup(<LoadingAnimation />);
  expect(html).toMatch(/^<div class="loading-animation" aria-hidden="true">/);
});

test("the viewer error is announced and its icon is decorative", () => {
  const html = renderToStaticMarkup(
    <ViewerError kind="app" engine="python" message="boom" />,
  );
  expect(html).toContain('alt=""');
  expect(html).toContain(
    '<div class="error-message" role="alert">Error starting app!</div>',
  );
});

test("the code editor has an accessible name", () => {
  const view = new EditorView({
    state: EditorState.create({ doc: "", extensions: getExtensions() }),
    parent: container,
  });
  expect(view.contentDOM.getAttribute("aria-label")).toBe("Code editor");
  view.destroy();
});

describe("ExampleSelector", () => {
  async function render() {
    await act(async () => {
      root.render(
        <ExampleSelector
          setCurrentFiles={() => {}}
          filesHaveChanged={false}
          startWithSelectedExample="Hello"
          appEngine="python"
        />,
      );
    });
  }

  test("is a navigation landmark named Examples", async () => {
    await render();
    const nav = container.querySelector("nav");
    expect(nav?.getAttribute("aria-label")).toBe("Examples");
  });

  test("puts the description in the link's aria-label", async () => {
    await render();
    const links = container.querySelectorAll("a");
    expect(links[0].getAttribute("aria-label")).toBe("Hello: Says hello.");
    expect(links[0].getAttribute("title")).toBe("Says hello.");
    // No description: the link keeps its visible title as its name.
    expect(links[1].hasAttribute("aria-label")).toBe(false);
  });

  test("marks the selected example as the current page", async () => {
    await render();
    const links = container.querySelectorAll("a");
    expect(links[0].getAttribute("aria-current")).toBe("page");
    expect(links[1].hasAttribute("aria-current")).toBe(false);
  });
});

describe("ShareModal", () => {
  function render(show: boolean) {
    act(() => {
      root.render(
        show ? (
          <ShareModal
            fileContents={[{ name: "app.py", content: "x", type: "text" }]}
            setShareModalVisible={() => {}}
            appEngine="python"
          />
        ) : null,
      );
    });
  }

  test("is a labeled modal dialog with labeled URL boxes", () => {
    render(true);
    const dialog = container.querySelector('[role="dialog"]');
    expect(dialog?.getAttribute("aria-modal")).toBe("true");
    expect(dialog?.getAttribute("aria-label")).toBe("Share");

    const inputs = container.querySelectorAll<HTMLInputElement>(
      "input.ShareModal--urlinput",
    );
    expect(inputs).toHaveLength(2);
    for (const input of inputs) {
      expect(input.labels?.[0].textContent).toMatch(/URL \(\d+ bytes\)/);
    }
    const buttons = container.querySelectorAll("button");
    for (const button of buttons) {
      const label = document.getElementById(
        button.getAttribute("aria-describedby") ?? "",
      );
      expect(label?.textContent).toMatch(/URL \(\d+ bytes\)/);
    }
  });

  test("the copy button says Copied in words, in a live region", () => {
    Object.defineProperty(navigator, "clipboard", {
      value: { writeText: async () => {} },
      configurable: true,
    });
    render(true);
    const button = container.querySelector("button")!;
    expect(button.getAttribute("aria-live")).toBe("polite");
    act(() => button.click());
    expect(button.textContent).toBe("Copied \u2713");
  });

  test("takes focus on open and gives it back on close", () => {
    const opener = document.createElement("button");
    document.body.appendChild(opener);
    opener.focus();

    render(true);
    expect(document.activeElement).toBe(
      container.querySelector("input.ShareModal--urlinput"),
    );

    render(false);
    expect(document.activeElement).toBe(opener);
    opener.remove();
  });
  test("Tab and Shift+Tab stay inside the dialog", () => {
    render(true);
    const dialog = container.querySelector<HTMLElement>('[role="dialog"]')!;
    const controls = dialog.querySelectorAll<HTMLElement>("input, button");
    const first = controls[0];
    const last = controls[controls.length - 1];

    last.focus();
    act(() => {
      last.dispatchEvent(
        new KeyboardEvent("keydown", { key: "Tab", bubbles: true }),
      );
    });
    expect(document.activeElement).toBe(first);

    act(() => {
      first.dispatchEvent(
        new KeyboardEvent("keydown", {
          key: "Tab",
          shiftKey: true,
          bubbles: true,
        }),
      );
    });
    expect(document.activeElement).toBe(last);
  });

  test("the Hide header checkbox is named by its visible text", () => {
    render(true);
    const checkbox = container.querySelector<HTMLInputElement>(
      'input[type="checkbox"]',
    )!;
    const label = checkbox.labels![0];
    // An aria-label on the <label> would replace "Hide header" as the name.
    expect(label.hasAttribute("aria-label")).toBe(false);
    expect(label.textContent).toBe("Hide header");
    expect(checkbox.getAttribute("aria-description")).toBe(
      "Don't show the Shiny header with Edit button",
    );
    // The tooltip still has its text.
    const tooltip = container.querySelector("[data-balloon-pos]");
    expect(tooltip?.getAttribute("aria-label")).toBe(
      "Don't show the Shiny header with Edit button",
    );
  });
});

test("the Shiny logo link says it opens a new tab", () => {
  const html = renderToStaticMarkup(
    <HeaderBar headerBarCallbacks={{}} appEngine="python" />,
  );
  expect(html).toContain('aria-label="Shiny for Python (opens in a new tab)"');
});

describe("FileTabs", () => {
  const noop = () => {};
  function render() {
    const files = [{ name: "app.py" }, { name: "utils.py" }];
    const props = {
      files,
      activeFile: files[0],
      editingFilename: null,
      addFile: noop,
      uploadFile: noop,
      renameFile: noop,
      closeFile: noop,
      selectFile: noop,
      enterNameEditMode: noop,
      setFocusOnEditor: noop,
    } as unknown as Parameters<typeof FileTabs>[0];
    act(() => root.render(<FileTabs {...props} />));
  }

  test("each close button is its own button, not inside the tab button", () => {
    render();
    const close = container.querySelectorAll("button.editor-closebutton");
    expect(Array.from(close, (b) => b.getAttribute("aria-label"))).toEqual([
      "Close app.py",
      "Close utils.py",
    ]);
    for (const b of close) {
      expect(b.parentElement?.closest("button")).toBeNull();
    }
  });

  test("the open file's tab is marked current", () => {
    render();
    const names = container.querySelectorAll("button.editor-filename");
    expect(names[0].getAttribute("aria-current")).toBe("true");
    expect(names[1].hasAttribute("aria-current")).toBe(false);
  });
});
