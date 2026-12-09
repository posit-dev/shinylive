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
import { ViewerError } from "./ViewerError";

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
  expect(html).not.toContain("hard refresh");
});

test("an engine error names the engine and suggests a hard refresh", () => {
  const html = renderToStaticMarkup(
    <ViewerError kind="engine" engine="python" message={null} />,
  );
  expect(html).toContain('role="alert">Error loading Python!</div>');
  expect(html).toContain("hard refresh");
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
  async function render({
    start = "Hello" as string | null,
    filesHaveChanged = false,
  } = {}) {
    const setCurrentFiles = jest.fn();
    await act(async () => {
      root.render(
        <ExampleSelector
          setCurrentFiles={setCurrentFiles}
          filesHaveChanged={filesHaveChanged}
          startWithSelectedExample={start ?? undefined}
          appEngine="python"
        />,
      );
    });
    return setCurrentFiles;
  }

  function link(i: number) {
    return container.querySelectorAll("a")[i];
  }

  function click(el: Element, init: MouseEventInit = {}) {
    const event = new MouseEvent("click", {
      bubbles: true,
      cancelable: true,
      ...init,
    });
    act(() => {
      el.dispatchEvent(event);
    });
    return event;
  }

  afterEach(() => {
    window.location.hash = "";
  });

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

  test("an unknown start example falls back to the first one", async () => {
    const setCurrentFiles = await render({ start: "Nope" });
    expect(link(0).getAttribute("aria-current")).toBe("page");
    expect(setCurrentFiles).toHaveBeenCalledTimes(1);
  });

  test("with no start example, nothing is selected", async () => {
    const setCurrentFiles = await render({ start: null });
    expect(container.querySelector('[aria-current="page"]')).toBeNull();
    expect(setCurrentFiles).not.toHaveBeenCalled();
  });

  test("clicking another example selects it and sets the URL hash", async () => {
    await render();
    const event = click(link(1));
    expect(event.defaultPrevented).toBe(true);
    expect(link(1).getAttribute("aria-current")).toBe("page");
    expect(window.location.hash).toBe("#plain");
  });

  test("clicking the selected example does nothing", async () => {
    const setCurrentFiles = await render();
    click(link(0));
    expect(setCurrentFiles).toHaveBeenCalledTimes(1);
    expect(window.location.hash).toBe("");
  });

  test("a Cmd+click is left to the browser", async () => {
    await render();
    const event = click(link(1), { metaKey: true });
    expect(event.defaultPrevented).toBe(false);
    expect(link(0).getAttribute("aria-current")).toBe("page");
  });

  test("with changed files, asks before switching", async () => {
    await render({ filesHaveChanged: true });
    const confirmSpy = jest.spyOn(window, "confirm").mockReturnValue(false);
    click(link(1));
    expect(confirmSpy).toHaveBeenLastCalledWith(
      "Discard all changes to files?",
    );
    expect(link(0).getAttribute("aria-current")).toBe("page");

    confirmSpy.mockReturnValue(true);
    click(link(1));
    expect(link(1).getAttribute("aria-current")).toBe("page");
    confirmSpy.mockRestore();
  });
});

describe("ShareModal", () => {
  function render(show: boolean) {
    const setShareModalVisible = jest.fn();
    act(() => {
      root.render(
        show ? (
          <ShareModal
            fileContents={[{ name: "app.py", content: "x", type: "text" }]}
            setShareModalVisible={setShareModalVisible}
            appEngine="python"
          />
        ) : null,
      );
    });
    return setShareModalVisible;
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
    jest.useFakeTimers();
    const writeText = jest.fn(async () => {});
    Object.defineProperty(navigator, "clipboard", {
      value: { writeText },
      configurable: true,
    });
    render(true);
    const buttons = container.querySelectorAll("button");
    const inputs = container.querySelectorAll<HTMLInputElement>(
      "input.ShareModal--urlinput",
    );
    expect(buttons).toHaveLength(2);
    buttons.forEach((button, i) => {
      expect(button.getAttribute("aria-live")).toBe("polite");
      act(() => button.click());
      expect(writeText).toHaveBeenLastCalledWith(inputs[i].value);
      expect(button.textContent).toBe("Copied \u2713");
    });
    act(() => jest.advanceTimersByTime(800));
    for (const button of buttons) {
      expect(button.textContent).toBe("Copy URL");
    }
    jest.useRealTimers();
  });

  test("focusing a URL box selects the whole URL", () => {
    render(true);
    for (const input of container.querySelectorAll<HTMLInputElement>(
      "input.ShareModal--urlinput",
    )) {
      act(() => input.focus());
      expect(input.selectionStart).toBe(0);
      expect(input.selectionEnd).toBe(input.value.length);
    }
  });

  test("Hide header adds h=0 to the app URL", () => {
    render(true);
    const appUrl = () =>
      container.querySelectorAll<HTMLInputElement>(
        "input.ShareModal--urlinput",
      )[1].value;
    expect(appUrl()).not.toContain("h=0&");
    act(() =>
      container
        .querySelector<HTMLInputElement>('input[type="checkbox"]')!
        .click(),
    );
    expect(appUrl()).toContain("#h=0&code=");
  });

  test("Escape closes the dialog", () => {
    const setShareModalVisible = render(true);
    act(() => {
      document.dispatchEvent(
        new KeyboardEvent("keydown", { key: "Escape", bubbles: true }),
      );
    });
    expect(setShareModalVisible).toHaveBeenCalledWith(false);
  });

  test("other keys and clicks inside leave it open; a click outside closes it", () => {
    // jsdom has no PointerEvent.
    const g = globalThis as { PointerEvent?: unknown };
    const hadPointerEvent = "PointerEvent" in g;
    g.PointerEvent ??= class PointerEvent extends MouseEvent {};
    const PE = g.PointerEvent as typeof MouseEvent;

    const setShareModalVisible = render(true);
    const dialog = container.querySelector('[role="dialog"]')!;
    act(() => {
      document.dispatchEvent(new KeyboardEvent("keydown", { key: "a" }));
      dialog.dispatchEvent(new PE("pointerdown", { bubbles: true }));
    });
    expect(setShareModalVisible).not.toHaveBeenCalled();

    act(() => {
      document.body.dispatchEvent(new PE("pointerdown", { bubbles: true }));
    });
    expect(setShareModalVisible).toHaveBeenCalledWith(false);

    if (!hadPointerEvent) delete g.PointerEvent;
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

  test("keys other than Tab are left to the browser", () => {
    render(true);
    const input = container.querySelector<HTMLElement>("input")!;
    input.focus();
    const event = new KeyboardEvent("keydown", {
      key: "a",
      bubbles: true,
      cancelable: true,
    });
    act(() => {
      input.dispatchEvent(event);
    });
    expect(event.defaultPrevented).toBe(false);
  });

  test("Tab between middle controls is left to the browser", () => {
    render(true);
    const dialog = container.querySelector<HTMLElement>('[role="dialog"]')!;
    const controls = dialog.querySelectorAll<HTMLElement>("input, button");
    const middle = controls[1];
    middle.focus();
    const event = new KeyboardEvent("keydown", {
      key: "Tab",
      bubbles: true,
      cancelable: true,
    });
    act(() => {
      middle.dispatchEvent(event);
    });
    expect(event.defaultPrevented).toBe(false);
    expect(document.activeElement).toBe(middle);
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
  function render(
    editingFilename: string | null = null,
    files = [{ name: "app.py" }, { name: "utils.py" }],
  ) {
    const props = {
      files,
      activeFile: files[0],
      editingFilename,
      addFile: jest.fn(),
      uploadFile: jest.fn(),
      renameFile: jest.fn(),
      closeFile: jest.fn(),
      selectFile: jest.fn(),
      enterNameEditMode: jest.fn(),
      setFocusOnEditor: jest.fn(),
    };
    act(() =>
      root.render(
        <FileTabs {...(props as unknown as Parameters<typeof FileTabs>[0])} />,
      ),
    );
    return props;
  }

  function nameButton(name: string) {
    return Array.from(
      container.querySelectorAll<HTMLButtonElement>("button.editor-filename"),
    ).find((b) => b.textContent === name)!;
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

  test("a single file has no close button", () => {
    render(null, [{ name: "app.py" }]);
    expect(container.querySelector("button.editor-closebutton")).toBeNull();
  });

  test("the open file's tab is marked current", () => {
    render();
    const names = container.querySelectorAll("button.editor-filename");
    expect(names[0].getAttribute("aria-current")).toBe("true");
    expect(names[1].hasAttribute("aria-current")).toBe(false);
  });

  test("clicking a file name selects it and focuses the editor", () => {
    const props = render();
    act(() => nameButton("utils.py").click());
    expect(props.selectFile).toHaveBeenCalledWith("utils.py");
    expect(props.setFocusOnEditor).toHaveBeenCalledWith(true);
  });

  test("clicking the open file's name does not move focus to the editor", () => {
    // Focus moving to the editor would close the rename box the click opens.
    const props = render();
    act(() => nameButton("app.py").click());
    expect(props.selectFile).toHaveBeenCalledWith("app.py");
    expect(props.setFocusOnEditor).not.toHaveBeenCalled();
  });

  test("the open file's name says a click renames it", () => {
    render();
    expect(nameButton("app.py").getAttribute("aria-description")).toBe(
      "Click to rename",
    );
    expect(nameButton("utils.py").hasAttribute("aria-description")).toBe(false);
  });

  test("the close button asks first, then closes only that file", () => {
    const props = render();
    const close = container.querySelector<HTMLButtonElement>(
      'button[aria-label="Close utils.py"]',
    )!;

    const confirmSpy = jest.spyOn(window, "confirm").mockReturnValue(false);
    act(() => close.click());
    expect(confirmSpy).toHaveBeenLastCalledWith("Close utils.py?");
    expect(props.closeFile).not.toHaveBeenCalled();

    confirmSpy.mockReturnValue(true);
    act(() => close.click());
    expect(props.closeFile).toHaveBeenCalledWith(expect.anything(), 1);
    // The close button is not inside the name button, so the click does not
    // also select the file.
    expect(props.selectFile).not.toHaveBeenCalled();
    confirmSpy.mockRestore();
  });

  test("the rename box renames on Enter and cancels on Escape", () => {
    const props = render("main.py");
    const input = container.querySelector<HTMLInputElement>(
      'input[aria-label="Name current file"]',
    )!;
    // It sits next to the name button, not inside it.
    expect(input.closest("button")).toBeNull();

    act(() => {
      input.dispatchEvent(
        new KeyboardEvent("keypress", {
          key: "Enter",
          charCode: 13,
          bubbles: true,
        }),
      );
    });
    expect(props.renameFile).toHaveBeenCalledWith("app.py", "main.py");

    act(() => {
      input.dispatchEvent(
        new KeyboardEvent("keydown", { key: "Escape", bubbles: true }),
      );
    });
    expect(props.enterNameEditMode).toHaveBeenCalledWith(null);
  });

  test("leaving the rename box renames, or cancels a name in use", () => {
    let props = render("main.py");
    let input = container.querySelector<HTMLInputElement>(
      'input[aria-label="Name current file"]',
    )!;
    act(() => input.blur());
    expect(props.renameFile).toHaveBeenCalledWith("app.py", "main.py");

    props = render("utils.py");
    input = container.querySelector<HTMLInputElement>(
      'input[aria-label="Name current file"]',
    )!;
    expect(input.className).toBe("invalid-filename");
    input.focus();
    act(() => input.blur());
    expect(props.renameFile).not.toHaveBeenCalled();
    expect(props.enterNameEditMode).toHaveBeenCalledWith(null);
  });

  test("Enter on a name in use does not rename", () => {
    const props = render("utils.py");
    const input = container.querySelector<HTMLInputElement>(
      'input[aria-label="Name current file"]',
    )!;
    act(() => {
      input.dispatchEvent(
        new KeyboardEvent("keypress", {
          key: "Enter",
          charCode: 13,
          bubbles: true,
        }),
      );
    });
    expect(props.renameFile).not.toHaveBeenCalled();
  });

  test("typing in the rename box updates the name", () => {
    const props = render("main.py");
    const input = container.querySelector<HTMLInputElement>(
      'input[aria-label="Name current file"]',
    )!;
    const setValue = Object.getOwnPropertyDescriptor(
      HTMLInputElement.prototype,
      "value",
    )!.set!;
    act(() => {
      setValue.call(input, "main2.py");
      input.dispatchEvent(new Event("input", { bubbles: true }));
    });
    expect(props.enterNameEditMode).toHaveBeenCalledWith("main2.py");
  });

  test("the add and upload buttons are named and call their actions", () => {
    const props = render();
    const add = container.querySelector<HTMLButtonElement>(
      'button[aria-label="Add a file"]',
    )!;
    const upload = container.querySelector<HTMLButtonElement>(
      'button[aria-label="Load a file from disk"]',
    )!;
    act(() => add.click());
    act(() => upload.click());
    expect(props.addFile).toHaveBeenCalledTimes(1);
    expect(props.uploadFile).toHaveBeenCalledTimes(1);
  });

  test("leaving an empty rename box does nothing", () => {
    const props = render("");
    const input = container.querySelector<HTMLInputElement>(
      'input[aria-label="Name current file"]',
    )!;
    act(() => input.blur());
    expect(props.renameFile).not.toHaveBeenCalled();
    expect(props.enterNameEditMode).not.toHaveBeenCalled();
  });

  test("a space typed in the rename box is blocked and selects nothing", () => {
    const props = render("main.py");
    const input = container.querySelector<HTMLInputElement>(
      'input[aria-label="Name current file"]',
    )!;
    const event = new KeyboardEvent("keypress", {
      key: " ",
      charCode: 32,
      bubbles: true,
      cancelable: true,
    });
    act(() => {
      input.dispatchEvent(event);
    });
    expect(event.defaultPrevented).toBe(true);
    expect(props.selectFile).not.toHaveBeenCalled();
  });
});
