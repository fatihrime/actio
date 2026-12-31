// A limit the page holds a person to must be the API's own. Were the page's smaller,
// it would refuse what the API takes; were it larger, the API would refuse what the
// page let through.
import { readFileSync } from "node:fs";

import { expect, it } from "vitest";

import { TITLE_MAX } from "@/components/sidebar/row";
import {
  EMAIL_MAX,
  INSTRUCTIONS_MAX,
  KEY_NAME_MAX,
  KEY_NAME_MIN,
  PASSWORD_MAX,
  PASSWORD_MIN,
} from "@/lib/account";
import { ATTACHED_AT_MOST } from "@/lib/chat/attached";
import { MODEL_ID_MAX } from "@/lib/chat/chosen";
import { QUERY_MAX } from "@/lib/chat/search";
import { ANSWER_MAX } from "@/lib/inbox";
import { STYLE_CHOICES } from "@/lib/instructions";

import { API_DESCRIPTION } from "../recorded";

/** A field of a request body, as far as these tests read it. One that may also be left
 * empty lists its kinds (`anyOf`). */
interface Field {
  type?: string;
  description?: string;
  minLength?: number;
  maxLength?: number;
  maxItems?: number;
  enum?: string[];
  anyOf?: Field[];
}

interface Description {
  components: {
    schemas: Record<string, { properties: Record<string, Field> }>;
  };
}

/** What the API's description says about a field of one of its request bodies. */
function field(schema: string, name: string): Field {
  const description = JSON.parse(
    readFileSync(API_DESCRIPTION, "utf8"),
  ) as Description;
  const found = description.components.schemas[schema]?.properties[name];
  expect(found, `${schema}.${name} in the API's description`).toBeDefined();
  return found ?? {};
}

it("lets a title be as long as the API does", () => {
  expect(TITLE_MAX).toBe(field("Rename", "title").maxLength);
});

it("lets a search be as long as the API does", () => {
  const query = field("ConversationSearch", "query");
  expect(QUERY_MAX).toBe(query.maxLength);
  // One of no words is never asked for: the API takes none.
  expect(query.minLength).toBe(1);
});

it("asks of a new password what the API asks", () => {
  expect(field("SignUp", "password")).toMatchObject({
    minLength: PASSWORD_MIN,
    maxLength: PASSWORD_MAX,
  });
  // A changed password is held to the same.
  expect(field("PasswordChange", "new_password")).toMatchObject({
    minLength: PASSWORD_MIN,
    maxLength: PASSWORD_MAX,
  });
});

it("asks of an API key's name what the API asks", () => {
  expect(field("MakeKey", "name")).toMatchObject({
    minLength: KEY_NAME_MIN,
    maxLength: KEY_NAME_MAX,
  });
});

it("lets the password a key is made with be as long as the API does, and asks no least length of it", () => {
  const password = field("MakeKey", "password");
  expect(password.maxLength).toBe(PASSWORD_MAX);
  // A wrong password is simply wrong, as at a login: the page asks only that there is
  // one.
  expect(password.minLength).toBeUndefined();
});

it("lets an email address be as long as the API does", () => {
  expect(EMAIL_MAX).toBe(field("SignUp", "email").maxLength);
  expect(EMAIL_MAX).toBe(field("LogIn", "email").maxLength);
});

it("lets instructions be as long as the API does, and as short: none takes them away", () => {
  const text = field("InstructionsChange", "text");
  expect(INSTRUCTIONS_MAX).toBe(text.maxLength);
  expect(text.minLength).toBeUndefined();
});

it("offers the styles the API has, and none, and no other", () => {
  // Whether each has words the compiler asks, by the API's types: this asks the names
  // themselves, as the API takes them and as it answers them.
  for (const schema of ["InstructionsChange", "Instructions"]) {
    const kinds = field(schema, "style").anyOf;
    const named = kinds?.find((kind) => kind.type === "string")?.enum;
    expect(kinds?.some((kind) => kind.type === "null")).toBe(true);
    expect(STYLE_CHOICES.map(({ style }) => style)).toEqual([
      null,
      ...(named ?? []),
    ]);
  }
});

it("lets a question bring as many files as the API does", () => {
  const documents = field("NewMessage", "documents");
  expect(documents.type).toBe("array");
  expect(ATTACHED_AT_MOST).toBe(documents.maxItems);
});

it("lets an answer in the inbox be as long as the API does", () => {
  const text = field("InboxAnswer", "text");
  // Its length is no `maxLength`, which counts characters: the API counts UTF-16 code
  // units, as a string's `length` does, and says how many in words alone.
  expect(text.maxLength).toBeUndefined();
  const said = /of ([\d,]+) UTF-16 code units at the most/.exec(
    text.description ?? "",
  );
  expect(said).not.toBeNull();
  expect(ANSWER_MAX).toBe(Number(said?.[1]?.replaceAll(",", "")));
});

it("believes no kept choice of a model longer than a question may name", () => {
  const named = field("TurnRequest", "model").anyOf?.find(
    (kind) => kind.type === "string",
  );
  expect(MODEL_ID_MAX).toBe(named?.maxLength);
});
