import type { FileContent } from "./Components/filecontent";
import { writeShinyPin } from "./shiny-version-pin";

const text = (name: string, content: string): FileContent => ({
  name,
  content,
  type: "text",
});
const contentOf = (files: FileContent[], name: string) => {
  const f = files.find((x) => x.name === name);
  if (!f || f.type !== "text") throw new Error(`${name} missing or binary`);
  return f.content;
};

describe("writeShinyPin()", () => {
  test("creates requirements.txt when there is none", () => {
    const out = writeShinyPin([text("app.py", "x = 1")], "1.6.4");
    expect(out.map((f) => f.name)).toEqual(["app.py", "requirements.txt"]);
    expect(contentOf(out, "requirements.txt")).toBe("shiny==1.6.4\n");
  });

  test("replaces only the shiny line, keeping comments, other packages and extras", () => {
    const before = "# deps\nnumpy>=1.0\nshiny[theme]>=1.5  # keep me\npandas\n";
    const out = writeShinyPin([text("requirements.txt", before)], "1.6.4");
    expect(contentOf(out, "requirements.txt")).toBe(
      "# deps\nnumpy>=1.0\nshiny[theme]==1.6.4  # keep me\npandas\n",
    );
  });

  test("appends a shiny line when the file has none", () => {
    const out = writeShinyPin([text("requirements.txt", "numpy\n")], "1.6.4");
    expect(contentOf(out, "requirements.txt")).toBe("numpy\nshiny==1.6.4\n");
  });

  test("appends with a newline when the file does not end in one", () => {
    const out = writeShinyPin([text("requirements.txt", "numpy")], "1.6.4");
    expect(contentOf(out, "requirements.txt")).toBe("numpy\nshiny==1.6.4\n");
  });

  test("rewrites only the first of two shiny lines", () => {
    const out = writeShinyPin(
      [text("requirements.txt", "shiny==1.5.0\nshiny==1.7.0\n")],
      "1.6.4",
    );
    expect(contentOf(out, "requirements.txt")).toBe(
      "shiny==1.6.4\nshiny==1.7.0\n",
    );
  });

  test("keeps CRLF line endings", () => {
    const out = writeShinyPin(
      [text("requirements.txt", "numpy\r\nshiny>=1.5\r\n")],
      "1.6.4",
    );
    expect(contentOf(out, "requirements.txt")).toBe(
      "numpy\r\nshiny==1.6.4\r\n",
    );
  });

  test("replaces an unreadable shiny line", () => {
    const out = writeShinyPin(
      [text("requirements.txt", "shiny @ git+https://x/y\n")],
      "1.6.4",
    );
    expect(contentOf(out, "requirements.txt")).toBe("shiny==1.6.4\n");
  });

  test("does not mutate its input", () => {
    const input = [text("requirements.txt", "shiny\n")];
    writeShinyPin(input, "1.6.4");
    expect(input[0]).toEqual(text("requirements.txt", "shiny\n"));
  });
});

import { applyShinyVersionOption } from "./shiny-version-pin";

describe("applyShinyVersionOption()", () => {
  const available = { "1.8": "1.8.0", "1.6": "1.6.4" };
  const app = [text("app.py", "")];

  test("undefined leaves the files alone", () => {
    expect(applyShinyVersionOption(app, undefined, available)).toEqual({
      files: app,
      note: null,
    });
  });

  test("writes a pin for the exact version of the named minor", () => {
    const { files, note } = applyShinyVersionOption(app, "1.6", available);
    expect(contentOf(files, "requirements.txt")).toBe("shiny==1.6.4\n");
    expect(note).toBeNull();
  });

  test("the app's own pin wins, with a note", () => {
    const pinned = [
      text("app.py", ""),
      text("requirements.txt", "shiny==1.8.0\n"),
    ];
    const { files, note } = applyShinyVersionOption(pinned, "1.6", available);
    expect(files).toBe(pinned);
    expect(note).toBe(
      'shiny-version "1.6" ignored: requirements.txt already pins shiny',
    );
  });

  test("a minor outside the window pins the closest, and passes the resolver's note on", () => {
    const { files, note } = applyShinyVersionOption(app, "1.2", available);
    expect(contentOf(files, "requirements.txt")).toBe("shiny==1.6.4\n");
    expect(note).toBe(
      "shiny 1.2 is outside the bundled versions (1.6.4 to 1.8.0); running 1.6.4",
    );
  });

  test("an unversioned shiny line in requirements.txt takes the option", () => {
    const bare = [text("app.py", ""), text("requirements.txt", "shiny\n")];
    const { files, note } = applyShinyVersionOption(bare, "1.6", available);
    expect(contentOf(files, "requirements.txt")).toBe("shiny==1.6.4\n");
    expect(note).toBeNull();
  });

  test("a full version is written as given, for the runtime to report", () => {
    const { files, note } = applyShinyVersionOption(app, "1.6.3", available);
    expect(contentOf(files, "requirements.txt")).toBe("shiny==1.6.3\n");
    expect(note).toBeNull();
  });

  test("a full version outside the window is written as given", () => {
    const { files, note } = applyShinyVersionOption(app, "1.2.0", available);
    expect(contentOf(files, "requirements.txt")).toBe("shiny==1.2.0\n");
    expect(note).toBeNull();
  });

  test.each([1.1, 1.6, true, ["1.6"], { v: "1.6" }, null])(
    "rejects %p",
    (value) => {
      expect(() => applyShinyVersionOption(app, value, available)).toThrow(
        /shiny-version option must be a quoted string/,
      );
    },
  );

  test("the error shows the quoted form", () => {
    expect(() => applyShinyVersionOption(app, 1.1, available)).toThrow(
      'for example #| shiny-version: "1.10"',
    );
  });
});

describe("writeShinyPin() edge cases", () => {
  const pin = (before: string) =>
    contentOf(
      writeShinyPin([text("requirements.txt", before)], "1.6.4"),
      "requirements.txt",
    );

  test("an empty requirements.txt gets a shiny line", () => {
    expect(pin("")).toBe("shiny==1.6.4\n");
  });

  test("keeps a requirements.txt without a final newline that way", () => {
    expect(pin("numpy\nshiny>=1.5")).toBe("numpy\nshiny==1.6.4");
  });

  test("a shiny line the rewrite cannot split is replaced whole", () => {
    // U+2028 is whitespace to the reader but ends `.` in the rewrite pattern.
    expect(pin("shiny\u2028==1.8.0\n")).toBe("shiny==1.6.4\n");
  });
});
