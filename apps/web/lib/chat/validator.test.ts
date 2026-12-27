// @vitest-environment node
//
// The chat library's validator is told not to try to compile, and is told so before the
// library is evaluated, whichever of the app's modules is loaded first. That a browser
// then has nothing to refuse: e2e/policy.spec.ts.
//
// In Node and not in the simulated page: this reads the app's own files.
import { readdirSync, readFileSync } from "node:fs";
import path from "node:path";

import ts from "typescript";
import { expect, it } from "vitest";
import { config } from "zod/v4";

import "./validator";

const APP = path.join(import.meta.dirname, "../..");
const VALIDATOR = "lib/chat/validator";

/** The chat library's packages, by any name they are imported by. */
const CHAT_LIBRARY = /^(ai|@ai-sdk\/react)($|\/)/;

/** The app's sources, without their tests, by their paths in the app. */
function sources(): string[] {
  return ["app", "components", "lib"].flatMap((folder) =>
    readdirSync(path.join(APP, folder), { recursive: true, encoding: "utf8" })
      .filter((name) => /\.tsx?$/.test(name) && !/\.test\.tsx?$/.test(name))
      .map((name) => path.posix.join(folder, name)),
  );
}

/** What a source imports: each module it names, in the order it names them, with whether
 * it is there at run time. A module something is exported from is one, and so is one
 * asked for later, with `import(…)`. */
function importsOf(source: string): { names: string; runs: boolean }[] {
  const file = ts.createSourceFile(
    source,
    readFileSync(path.join(APP, source), "utf8"),
    ts.ScriptTarget.Latest,
    true,
  );
  const found: { names: string; runs: boolean }[] = [];
  const look = (node: ts.Node) => {
    if (ts.isImportDeclaration(node) || ts.isExportDeclaration(node)) {
      const from = node.moduleSpecifier;
      if (from !== undefined && ts.isStringLiteral(from)) {
        const typesAlone = ts.isImportDeclaration(node)
          ? node.importClause?.phaseModifier === ts.SyntaxKind.TypeKeyword
          : node.isTypeOnly;
        found.push({ names: from.text, runs: !typesAlone });
      }
    } else if (
      ts.isCallExpression(node) &&
      node.expression.kind === ts.SyntaxKind.ImportKeyword
    ) {
      const [asked] = node.arguments;
      if (asked !== undefined && ts.isStringLiteralLike(asked)) {
        found.push({ names: asked.text, runs: true });
      }
    }
    ts.forEachChild(node, look);
  };
  look(file);
  return found;
}

/** A module of the app that a source names, by its path in the app. */
function moduleOf(source: string, names: string): string {
  return names.startsWith("@/")
    ? names.slice(2)
    : path.posix.join(path.posix.dirname(source), names);
}

it("tells the validator not to try to compile", () => {
  expect(config().jitless).toBe(true);
});

it("is the first thing imported by every module that imports the chat library", () => {
  const importing = sources()
    .map((source) => ({ source, imports: importsOf(source) }))
    .filter(({ imports }) =>
      imports.some(({ names, runs }) => runs && CHAT_LIBRARY.test(names)),
    );

  // The control: the reading finds the two that did when this was written.
  expect(importing.map(({ source }) => source)).toEqual(
    expect.arrayContaining(["components/chat/chat.tsx", "lib/chat/turns.ts"]),
  );
  const late = importing.filter(
    ({ source, imports: [first] }) =>
      first?.runs !== true || moduleOf(source, first.names) !== VALIDATOR,
  );
  expect(
    late.map(({ source }) => source),
    `what doesn't import ${VALIDATOR} before anything else`,
  ).toEqual([]);
});
