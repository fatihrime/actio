// The models on offer, where the page shows them: the picker in the box's row, by which
// a test chooses the model that answers (ADR 0032), and the line under an answer, whose
// last item names the model that wrote it.
import type { Page } from "@playwright/test";

/** The picker: its button, its menu, and a row of the menu by its model's title. */
export function pickerOf(page: Page) {
  const menu = page.getByRole("menu", { name: "Model" });
  return {
    button: page.getByRole("button", { name: /^Model: / }),
    menu,
    row: (name: string) => menu.getByRole("menuitemradio", { name }),
  };
}

/** The line under the last answer that says what it took. */
export function figuresOf(page: Page) {
  return page
    .getByRole("list", { name: "What this answer took" })
    .last()
    .getByRole("listitem");
}
