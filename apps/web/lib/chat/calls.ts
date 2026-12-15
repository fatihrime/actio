// What an answer's tools did, in words: what a call under way does, for the line that
// waits while its tool runs, and, once its turn has ended, one sentence of what its tools
// did and an item a call, with what it looked for and the places it read or found (ADR
// 0071). From the answer's parts alone, each call one, as the API keeps and streams it
// (ADR 0068, decision 6): nothing else on the page makes words of a call. A call's
// `input` is what its model wrote, and its `output` what its tool showed (ADR 0069, ADR
// 0070); to the chat library both are `unknown`, so each member is checked where it is
// read, and one that is missing or of another type is left out of the words. The words
// say what the tool did, never what the model was told of it, which the page never has.
import { WHOLE } from "./figures";
import type { ChatMessage } from "./messages";

/** One part of a message, as the library keeps it. */
type Part = ChatMessage["parts"][number];

/** A call of one of the chat's tools, as the library keeps a call of a tool it wasn't
 * told of beforehand. */
type Call = Extract<Part, { type: "dynamic-tool" }>;

/** The chat's tools, by the names the API gives them (`actio.chat.tools`). */
const SEARCH = "search_web";
const READ = "read_page";
const TIME = "current_time";

/** One place a call read or found: a page read, or a result of a search. */
export interface Source {
  /** Its title, its white space run together, where it has one that isn't blank. */
  title: string | null;
  /** Its address, as the tool showed it. */
  address: string;
  /** Whether the address may be a link: only an `http` or `https` address, written
   * whole, that `URL` reads (`webAddressOf`). Any other is said as text, never a link. */
  link: boolean;
}

/** One call, in the page's words: its sentence, and the places it read or found. */
export interface CallSaid {
  /** The call's id in the answer, Actio's own, unique within it. */
  id: string;
  /** "Searched the web for “velora saddles”", "Read a page, looking for “saddle”",
   * "Couldn't read https://example.com/. The site took too long to answer." */
  said: string;
  /** None, the page a call read, or the results a search found, in their order. */
  sources: Source[];
}

/** What an answer's tools did, in the page's words: the sentence of the folded line, and
 * an item for each call, in the order of the answer's parts. */
export interface CallsSaid {
  /** "1 web search, 2 pages read", "1 look at the time, 1 call that failed". */
  summary: string;
  items: CallSaid[];
}

/** What a call under way does, for the line that waits in an answer that is being
 * written: of the first of the answer's calls whose tool has its input and hasn't ended
 * (`input-available`), and nothing where none is so. A request's calls are all said
 * before the first of them is run, and they are run one after another, in the order made
 * (ADR 0068, decision 5): so the first that hasn't ended is the one whose tool runs, and
 * the ones after it wait for it. Never the name a model wrote for a tool the chat hasn't
 * got. */
export function callUnderWay(parts: readonly Part[]): string | null {
  const running = parts.find(
    (part): part is Call =>
      part.type === "dynamic-tool" && part.state === "input-available",
  );
  if (running === undefined) {
    return null;
  }
  const { input } = running;
  switch (running.toolName) {
    case SEARCH: {
      const query = wordsOf(memberOf(input, "query"));
      return query === null
        ? "Searching the web…"
        : `Searching the web for “${query}”…`;
    }
    case READ: {
      const page = webAddressOf(memberOf(input, "url"));
      if (page === null) {
        return "Reading a page…";
      }
      const find = wordsOf(memberOf(input, "find"));
      return find === null
        ? `Reading ${page.hostname}…`
        : `Reading ${page.hostname}, looking for “${find}”…`;
    }
    case TIME:
      return "Looking at the time…";
    default:
      return "Using a tool…";
  }
}

/** What an answer's tools did, in words: nothing for an answer that called none. Said of
 * an answer whose turn has ended, so that a call that has its input and no end, as in
 * the answer of a turn given up on, is one that didn't finish. */
export function callsOf(parts: readonly Part[]): CallsSaid | null {
  const calls = parts.filter(
    (part): part is Call => part.type === "dynamic-tool",
  );
  if (calls.length === 0) {
    return null;
  }
  return { summary: summaryOf(calls), items: calls.map(itemOf) };
}

/** What the tools did, counted by kind, "1 web search, 2 pages read": the kinds of the
 * calls that ran in the order of each one's first, and the calls that didn't run, of
 * whatever tool, last. */
function summaryOf(calls: readonly Call[]): string {
  // A map keeps its keys in the order they were first set.
  const ran = new Map<Kind, number>();
  let failed = 0;
  for (const call of calls) {
    if (call.state === "output-available") {
      const kind = kindOf(call.toolName);
      ran.set(kind, (ran.get(kind) ?? 0) + 1);
    } else {
      failed += 1;
    }
  }
  const counts = [...ran].map(([kind, count]) => counted(count, COUNTED[kind]));
  if (failed > 0) {
    counts.push(counted(failed, FAILED));
  }
  return counts.join(", ");
}

/** What a call that ran is counted as, by its tool. */
type Kind = "search" | "read" | "time" | "other";

/** How each kind of call that ran is said: one, and more than one. */
const COUNTED: Record<Kind, readonly [string, string]> = {
  search: ["web search", "web searches"],
  read: ["page read", "pages read"],
  time: ["look at the time", "looks at the time"],
  other: ["call of another tool", "calls of other tools"],
};

/** How a call that didn't run is said, whatever its tool. */
const FAILED = ["call that failed", "calls that failed"] as const;

function kindOf(tool: string): Kind {
  switch (tool) {
    case SEARCH:
      return "search";
    case READ:
      return "read";
    case TIME:
      return "time";
    default:
      return "other";
  }
}

/** "1 web search", "2 web searches". */
function counted(
  count: number,
  [one, more]: readonly [string, string],
): string {
  return `${WHOLE.format(count)} ${count === 1 ? one : more}`;
}

/** What a call didn't do, in its sentence's place, when it has its input and no end: a
 * turn that ended while its tool ran. */
const NOT_FINISHED = "It didn't finish.";

/** One call in words, by its tool and whether it ran. */
function itemOf(call: Call): CallSaid {
  const { toolCallId: id, input } = call;
  if (call.state !== "output-available") {
    // Its sentence, then why, as the API keeps it for a person: without what its model
    // was told to do next (ADR 0072). Its address is never a link here: it may be one
    // inside the installation.
    const why = call.state === "output-error" ? call.errorText : NOT_FINISHED;
    return { id, said: sentence(couldNot(call), why), sources: [] };
  }
  const { output } = call;
  switch (call.toolName) {
    case SEARCH: {
      const query =
        wordsOf(memberOf(output, "query")) ?? wordsOf(memberOf(input, "query"));
      const searched =
        query === null ? "Searched the web" : `Searched the web for “${query}”`;
      const results = memberOf(output, "results");
      if (isList(results) && results.length === 0) {
        return { id, said: `${searched}, and found nothing`, sources: [] };
      }
      return {
        id,
        said: searched,
        sources: isList(results) ? results.flatMap(sourceOf) : [],
      };
    }
    case READ: {
      const find = wordsOf(memberOf(input, "find"));
      const from = characterOf(memberOf(input, "from"));
      let said = "Read a page";
      if (find !== null) {
        said += `, looking for “${find}”`;
      }
      if (from !== null) {
        said += `, from character ${WHOLE.format(from)}`;
      }
      return { id, said, sources: sourceOf(output) };
    }
    case TIME: {
      const zone = wordsOf(memberOf(output, "timezone"));
      return {
        id,
        said:
          zone === null
            ? "Looked at the time"
            : `Looked at the time in ${zone}`,
        sources: [],
      };
    }
    default:
      return { id, said: `Called ${nameOf(call)}`, sources: [] };
  }
}

/** What a call that didn't run couldn't do, in a sentence of its own. */
function couldNot(call: Call): string {
  switch (call.toolName) {
    case SEARCH: {
      const query = wordsOf(memberOf(call.input, "query"));
      return query === null
        ? "Couldn't search the web."
        : `Couldn't search the web for “${query}”.`;
    }
    case READ: {
      // The address as the model gave it: text, whatever it is.
      const url = memberOf(call.input, "url");
      return typeof url === "string" && url.trim() !== ""
        ? `Couldn't read ${url.trim()}.`
        : "Couldn't read a page.";
    }
    case TIME:
      return "Couldn't look at the time.";
    default:
      return `Couldn't call ${nameOf(call)}.`;
  }
}

/** Sentences one after another, a space between them, a blank one left out. */
function sentence(...said: string[]): string {
  return said.filter((each) => each.trim() !== "").join(" ");
}

/** A tool's name as the model wrote it, or "a tool" where it wrote nothing. */
function nameOf(call: Call): string {
  return call.toolName.trim() === "" ? "a tool" : call.toolName;
}

/** A place a tool showed, `{"url": …, "title": …}`, as a page read is and each result of
 * a search: none where it has no address. */
function sourceOf(shown: unknown): Source[] {
  const address = memberOf(shown, "url");
  if (typeof address !== "string" || address.trim() === "") {
    return [];
  }
  return [
    {
      title: wordsOf(memberOf(shown, "title")),
      address,
      link: webAddressOf(address) !== null,
    },
  ];
}

/** The character a page was read from, a whole number above 0, as a number or as digits
 * in a string, as the model gave it: nothing otherwise, the page's start among it. */
function characterOf(from: unknown): number | null {
  const number =
    typeof from === "number"
      ? from
      : typeof from === "string" && /^[0-9]+$/.test(from)
        ? Number(from)
        : null;
  return number !== null && Number.isInteger(number) && number > 0
    ? number
    : null;
}

/** An address of the web, `http` or `https`, written whole, with `//` after its scheme,
 * as `URL` reads it: nothing for anything else, as `javascript:`, `file:` or words. Nor
 * for `http:page`, which `URL` reads as the site `page`, and a browser, where it stands
 * in a link, as a path of the site the page itself is on: a link's address must lead
 * where its words say. */
function webAddressOf(address: unknown): URL | null {
  if (typeof address !== "string" || !/^https?:\/\//i.test(address)) {
    return null;
  }
  try {
    return new URL(address);
  } catch {
    // It begins as an address of the web, and is none: `http://`, with no site.
    return null;
  }
}

/** A string's words, its white space run together and trimmed: nothing where it is no
 * string, or blank. */
function wordsOf(value: unknown): string | null {
  if (typeof value !== "string") {
    return null;
  }
  const words = value.replace(/\s+/g, " ").trim();
  return words === "" ? null : words;
}

/** A member of what a call holds, its `input` or its `output`, where that is an object:
 * nothing where it isn't one. */
function memberOf(held: unknown, name: string): unknown {
  return isRecord(held) ? held[name] : undefined;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isList(value: unknown): value is readonly unknown[] {
  return Array.isArray(value);
}
