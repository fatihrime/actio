// Where a model runs, and so where a question to it goes, in words: what the empty
// conversation says of the model that answers, and what a row of the menu of models says
// under its title (`ModelPicker`, ADR 0104). Whether a model's server is outside the
// installation is the list's word (`outside`), by the models file or the server's address:
// the page works nothing out from a server's kind or a model's title.
import type { Model } from "@/lib/api/client";

/** Where the questions to a model go:
 *
 * - `outside`, its own server is outside the installation, whichever model answers now;
 * - `outside at times`, its own isn't, and that of a model asked in its place is, which is
 *   given a question while this one can't answer;
 * - `here`, neither: no question to it leaves the installation. */
export type Where = "here" | "outside" | "outside at times";

/** Where the questions to `model` go, by what the list says of it and of the models asked
 * in its place. Its own `then` alone counts, as the API follows it: a stand-in's isn't
 * followed (ADR 0028). One that `models` doesn't have counts for nothing. */
export function whereItRuns(model: Model, models: readonly Model[]): Where {
  if (model.outside) {
    return "outside";
  }
  return models.some(({ id, outside }) => outside && model.then.includes(id))
    ? "outside at times"
    : "here";
}

/** What a row of the menu says of it, a line of its own, only where a question leaves the
 * installation: nothing of a model whose questions stay here. */
export function whereInShort(
  model: Model,
  models: readonly Model[],
): string | null {
  switch (whereItRuns(model, models)) {
    case "outside":
      return "Runs outside this installation";
    case "outside at times":
      return "A model outside this installation answers when it can't";
    case "here":
      return null;
  }
}

/** What the empty conversation says of the model that answers: its title, and where it
 * runs. Not which model answers right now, which is the menu's to say (`meetsInShort`). */
export function answeredWhere(model: Model, models: readonly Model[]): string {
  switch (whereItRuns(model, models)) {
    case "outside":
      return `Answered by ${model.title}, which runs outside this installation: what you write is sent to its server.`;
    case "outside at times":
      return `Answered by ${model.title}, which runs on this installation, or by a model outside it when this one can't answer.`;
    case "here":
      return `Answered by ${model.title}, which runs on this installation.`;
  }
}
