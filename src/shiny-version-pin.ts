// Writing a shiny version pin into a Python app's requirements.txt. The picker calls
// this; it only ever writes `==`.

import type { FileContent } from "./Components/filecontent";
import {
  PIN_FILE,
  findShinySpec,
  parseRequirementsLine,
  resolveShinyVersion,
  type AvailableVersions,
} from "./shiny-version";

function lineEnding(text: string): string {
  return text.includes("\r\n") ? "\r\n" : "\n";
}

// Split keeping each line's ending out of the line, so joins are exact.
function splitLines(text: string): {
  lines: string[];
  eol: string;
  trailing: boolean;
} {
  const eol = lineEnding(text);
  const trailing = text.endsWith(eol);
  const body = trailing ? text.slice(0, -eol.length) : text;
  return { lines: body === "" ? [] : body.split(eol), eol, trailing };
}

const REQ_SHINY =
  /^(\s*)([A-Za-z0-9][A-Za-z0-9._-]*)(\s*\[[^\]]*\])?(.*?)(\s+#.*)?$/;

function pinRequirementsLine(line: string, exact: string): string {
  // The name and extras come from the line, the version from us, the comment
  // (if any) stays.
  const m = REQ_SHINY.exec(line.replace(/\r$/, ""));
  if (!m) return `shiny==${exact}`;
  const [, indent, name, extras, , comment] = m;
  return `${indent}${name}${(extras ?? "").trim()}==${exact}${comment ?? ""}`;
}

function pinRequirements(text: string, exact: string): string {
  const { lines, eol, trailing } = splitLines(text);
  const idx = lines.findIndex((l) => parseRequirementsLine(l) !== null);
  if (idx === -1) {
    lines.push(`shiny==${exact}`);
    return lines.join(eol) + eol;
  }
  lines[idx] = pinRequirementsLine(lines[idx], exact);
  return lines.join(eol) + (trailing ? eol : "");
}

/** A copy of `files` with shiny pinned to `exact` in requirements.txt. */
export function writeShinyPin(
  files: FileContent[],
  exact: string,
): FileContent[] {
  const existing = files.find((f) => f.name === PIN_FILE);
  if (!existing || existing.type !== "text") {
    const without = files.filter((f) => f.name !== PIN_FILE);
    return [
      ...without,
      { name: PIN_FILE, content: `shiny==${exact}\n`, type: "text" },
    ];
  }
  return files.map((f) =>
    f === existing
      ? {
          name: PIN_FILE,
          type: "text",
          content: pinRequirements(existing.content, exact),
        }
      : f,
  );
}

/**
 * Apply a Quarto `#| shiny-version:` value. The value has to be a YAML string:
 * unquoted, `1.10` parses as the float 1.1, which cannot be told from "1.1".
 *
 * A pin with a version clause, or an unreadable shiny line, wins over the
 * option. An unversioned shiny line counts as no pin and takes the option.
 * A full x.y.z (or x.y.z.w) value is written as given, and the runtime resolver reports it
 * when it differs from the version that runs. A minor value is written as the
 * resolved exact version, and the note for a minor outside the bundled window
 * is returned here.
 */
export function applyShinyVersionOption(
  files: FileContent[],
  value: unknown,
  available: AvailableVersions,
): { files: FileContent[]; note: string | null } {
  if (value === undefined) return { files, note: null };
  if (typeof value !== "string") {
    throw new Error(
      `The shiny-version option must be a quoted string, for example #| shiny-version: "1.10"; got ${JSON.stringify(
        value,
      )}.`,
    );
  }
  const existing = findShinySpec(files);
  const unversioned =
    existing.kind === "clauses" && existing.clauses.length === 0;
  if (existing.kind !== "none" && !unversioned) {
    return {
      files,
      note: `shiny-version "${value}" ignored: ${PIN_FILE} already pins shiny`,
    };
  }
  const probe: FileContent = {
    name: PIN_FILE,
    type: "text",
    content: `shiny==${value}\n`,
  };
  const resolved = resolveShinyVersion([probe], available);
  return {
    files: writeShinyPin(files, resolved.requested ?? resolved.exact),
    note: resolved.requested === null ? resolved.note : null,
  };
}
