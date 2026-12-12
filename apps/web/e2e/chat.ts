// What every end-to-end test starts from: the chat as a visitor finds it, and two
// things no test may let happen without saying so.
//
// The model behind the stack is the fake one (packages/fakellm). It answers
// "Echo: <the question>", and a question can script it: `[[pace: 0.1]]` makes it take
// its time, `[[think: ...]]` reason first, `[[fail: 503]]` fail. So a test says what
// the model does by typing.
import { expect, test as base } from "@playwright/test";
import type { Locator, Page } from "@playwright/test";

/** The chat page, as a person uses it. */
export class Chat {
  constructor(readonly page: Page) {}

  /** The box to write in: the one thing named "Message" and nothing more. The button
   * to the newest message is on the page from a conversation's first render, and its
   * name ends in the same word. */
  get box(): Locator {
    return this.page.getByLabel("Message", { exact: true });
  }
  get send(): Locator {
    return this.page.getByRole("button", { name: "Send" });
  }
  get stop(): Locator {
    return this.page.getByRole("button", { name: "Stop" });
  }
  /** What was asked, oldest first. */
  get questions(): Locator {
    return this.page.getByRole("article", { name: "You" });
  }
  /** What the model answered, oldest first. */
  get answers(): Locator {
    return this.page.getByRole("article", { name: "Actio" });
  }
  /** The part of the page that scrolls: the conversation, without the box below. */
  get scroller(): Locator {
    return this.page.getByRole("log").locator("xpath=..");
  }
  /** The list of conversations beside the chat. */
  get list(): Locator {
    return this.page.getByRole("navigation", { name: "Conversations" });
  }
  /** The conversations in the list, from the top. */
  get listed(): Locator {
    return this.list.getByRole("link");
  }
  /** The button that shows the list, and puts it away. */
  get listButton(): Locator {
    return this.page.getByRole("button", {
      name: "Conversations",
      exact: true,
    });
  }
  get newChat(): Locator {
    return this.page.getByRole("button", { name: "New chat" });
  }
  /** The top of the page, where it says whose session this is. */
  get header(): Locator {
    return this.page.getByRole("banner");
  }
  /** The product's name, at the top. */
  get title(): Locator {
    return this.header.getByRole("heading", { level: 1 });
  }
  /** What the page says while it doesn't know whose session it has yet. */
  get starting(): Locator {
    return this.page.getByText("Starting…");
  }
  /** The middle of the page: the chat, or one of the forms for the session. */
  get main(): Locator {
    return this.page.getByRole("main");
  }
  /** The header's link to log in: there for a guest. */
  get logInLink(): Locator {
    return this.header.getByRole("link", { name: "Log in" });
  }
  get email(): Locator {
    return this.page.getByLabel("Email address");
  }
  /** The one password box of the forms that log in and sign up. */
  get password(): Locator {
    return this.page.getByLabel("Password", { exact: true });
  }

  /** Under the list of conversations: the plan, and how full each usage limit is. */
  get usage(): Locator {
    return this.page.getByRole("region", { name: "Usage" });
  }

  /** One usage limit's meter, "Session" or "Week": its value is the share used, in
   * percent. */
  meter(name: string): Locator {
    return this.usage.getByRole("meter", { name });
  }

  /** Under the list of conversations, last: whether the page is light or dark. */
  get theme(): Locator {
    return this.page.getByRole("group", { name: "Theme" });
  }

  /** Choose "System", "Light" or "Dark" there, as a person does, by its words, and
   * wait until it is chosen. */
  async chooseTheme(name: "System" | "Light" | "Dark"): Promise<void> {
    await this.theme.getByText(name, { exact: true }).click();
    await expect(this.theme.getByRole("radio", { name })).toBeChecked();
  }

  /** The header's link to an account's own page: there once its owner is logged in. */
  accountLink(email: string): Locator {
    return this.header.getByRole("link", { name: `Account: ${email}` });
  }

  async open(path = "/"): Promise<void> {
    await this.page.goto(path);
  }

  /** Make the guest of this browser an account, through the form. */
  async signUp(email: string, password: string): Promise<void> {
    await this.header.getByRole("link", { name: "Sign up" }).click();
    await this.email.fill(email);
    await this.password.fill(password);
    await this.main.getByRole("button", { name: "Sign up" }).click();
    await expect(this.accountLink(email)).toBeVisible();
  }

  /** Fill in the login form and send it. Does not wait for what comes of it. */
  async logIn(email: string, password: string): Promise<void> {
    await this.logInLink.click();
    await this.email.fill(email);
    await this.password.fill(password);
    await this.main.getByRole("button", { name: "Log in" }).click();
  }

  /** Log out of this browser, from the account's page. */
  async logOut(email: string): Promise<void> {
    await this.accountLink(email).click();
    await this.page
      .getByRole("button", { name: "Log out", exact: true })
      .click();
    await expect(this.logInLink).toBeVisible();
  }

  /** Type a question and send it. Does not wait for the answer. */
  async ask(question: string): Promise<void> {
    await this.box.fill(question);
    await this.box.press("Enter");
  }

  /** Wait until the answer that was being written has ended, however it ended, and the
   * page has said what it says of an answer that ended: what it took, and how its turn
   * ended, come a frame after the answer's last words (ADR 0015, revision "what an
   * answer took comes a frame after its last words"). So a test that looks for a
   * notice that must not be there looks once it would be. Not waited for here: the
   * answer's numbers as buttons, and the marks of the line under it, which come in a
   * draw of their own after the answer's end (ADR 0064, revision of 2026-12-12). A test
   * waits for those with an assertion that retries. */
  async answered(): Promise<void> {
    await expect(this.send).toBeVisible();
    await expect(this.stop).toBeHidden();
    // Three frames: the page asks for its frame once it has drawn the answer's end,
    // which may be after this asks for its first.
    await this.page.evaluate(
      () =>
        new Promise<void>((resolve) => {
          const frames = (left: number) => {
            requestAnimationFrame(() => {
              if (left > 1) {
                frames(left - 1);
              } else {
                setTimeout(resolve, 0);
              }
            });
          };
          frames(3);
        }),
    );
  }

  /** Ask a question in a new conversation, and wait for its answer. */
  async converse(question: string): Promise<void> {
    await this.newChat.click();
    await expect(this.questions).toHaveCount(0);
    await this.ask(question);
    await expect(this.answers).toHaveText(`Echo: ${question}`);
    await this.answered();
  }

  /** How far the reader is from the end of the conversation, in pixels. */
  async below(): Promise<number> {
    return this.scroller.evaluate((element) =>
      Math.round(
        element.scrollHeight - element.scrollTop - element.clientHeight,
      ),
    );
  }

  /** How much of the conversation doesn't fit on the screen, in pixels. */
  async hidden(): Promise<number> {
    return this.scroller.evaluate(
      (element) => element.scrollHeight - element.clientHeight,
    );
  }
}

/** What the page asked of other sites. Every such request is refused and noted, and
 * a test ends with a failure unless `expected` names exactly what was asked. */
export interface Outside {
  asked: string[];
  expected: string[];
}

/** What the page's own scripts threw. Every error is noted, and a test ends with a
 * failure at any of them, unless it broke the page on purpose and said with what. */
export interface Thrown {
  errors: string[];
  /** From here on, the test brings about an error that matches `known`. An error
   * thrown before this was said is no such error, and the test fails too if none
   * that matches comes after it. */
  expect: (known: RegExp) => void;
}

export const test = base.extend<{
  chat: Chat;
  outside: Outside;
  thrown: Thrown;
}>({
  // Playwright calls the second argument `use`. It has another name here, because the
  // linter takes a call to `use` for React's hook of that name.
  chat: async ({ page }, give) => {
    await give(new Chat(page));
  },

  // Nothing leaves the stack, in any test. An answer is a model's text, and it must
  // not be able to make the browser fetch (ADR 0016): a test that shows one proves so
  // by ending here with nothing asked.
  outside: [
    async ({ context, baseURL }, give) => {
      const here = new URL(baseURL ?? "").origin;
      const outside: Outside = { asked: [], expected: [] };
      await context.route(
        (url) => url.origin !== here,
        async (route) => {
          outside.asked.push(route.request().url());
          await route.abort();
        },
      );
      await give(outside);
      expect(outside.asked, "what the page asked of other sites").toEqual(
        outside.expected,
      );
    },
    { auto: true },
  ],

  // No test passes on a page whose scripts broke, unless it broke them itself and
  // says how.
  thrown: [
    async ({ page }, give) => {
      const errors: string[] = [];
      /** What a test said it brings about, and how many errors there were by then. */
      const expected: { known: RegExp; after: number }[] = [];
      page.on("pageerror", (error) => errors.push(error.message));
      await give({
        errors,
        expect: (known) => {
          expected.push({ known, after: errors.length });
        },
      });
      const broughtAbout = (error: string, at: number) =>
        expected.some(({ known, after }) => at >= after && known.test(error));
      expect(
        errors.filter((error, at) => !broughtAbout(error, at)),
        "errors in the page's scripts",
      ).toEqual([]);
      expect(
        expected
          .filter(
            ({ known, after }) =>
              !errors.slice(after).some((error) => known.test(error)),
          )
          .map(({ known }) => String(known)),
        "errors a test said it brings about, which never came",
      ).toEqual([]);
    },
    { auto: true },
  ],
});

export { expect };
