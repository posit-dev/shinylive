import * as React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { Icon } from "./Icons";

describe("Icon", () => {
  test.each([
    "cloud-arrow-down",
    "clone",
    "code",
    "floppy",
    "share-nodes",
    "arrow-rotate-right",
    "play",
    "upload",
    "download",
    "file-arrow-down",
    "arrow-up-from-bracket",
    "pen-to-square",
    "up-right-from-square",
    "skull",
    "window-restore",
  ])("draws %s as an svg path", (name) => {
    const html = renderToStaticMarkup(<Icon icon={name} />);
    expect(html).toMatch(/^<svg class="shinylive-icon"[^>]*><path d="M/);
  });

  test("passes a style through", () => {
    const html = renderToStaticMarkup(
      <Icon icon="play" style={{ color: "red" }} />,
    );
    expect(html).toContain('style="color:red"');
  });

  test("an unknown name throws", () => {
    expect(() => renderToStaticMarkup(<Icon icon="nope" />)).toThrow(
      "Unknown icon: nope",
    );
  });
});
