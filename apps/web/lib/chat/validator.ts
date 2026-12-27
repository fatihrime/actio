// The chat library (`ai`) validates what it reads, each piece of an answer's stream among
// it, with Zod, which compiles a parser of its own where it may make code of text, and
// tries once whether it may. The policy the page is sent with refuses that
// (next.config.ts), and the refusal wasn't free: at each load, some 40 ms of a phone's
// first visit, and a line of error in Firefox's console (ADR 0016, revision "the chat
// library's validator is told not to try to compile"). So it is told not to try. Only
// the try is gone: what the library validates, it validates as before, here, under
// `next dev` and in the component tests. It asks Zod through `safeParseAsync`, which
// never takes a compiled parser, refused or not.
//
// The try is made as the library's modules are evaluated. So whatever imports `ai` or
// `@ai-sdk/react`, but for its types, imports this module before anything else
// (validator.test.ts). Zod is imported by the name the library imports it by, so that
// nothing more of it reaches the page's scripts.
import { config } from "zod/v4";

config({ jitless: true });
