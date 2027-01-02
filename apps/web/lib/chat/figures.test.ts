import { describe, expect, it } from "vitest";

import type { Turn } from "@/lib/api/client";
import { chained, model, secondModel, turn } from "@/tests/fake-api";

import { figuresOf, SHORTEST_WRITING_MS, whileWritten } from "./figures";

const ASKED = Date.parse("2026-11-10T12:00:00Z");
const SECOND = 1000;
/** The models on offer, as the page has read them: the one the turns here asked. */
const OFFERED = [model()];

/** The moment `ms` milliseconds after the question, as the API writes one. */
function at(ms: number): string {
  return new Date(ASKED + ms).toISOString();
}

/** A turn that has ended, of which nothing is known but what `changes` says: no
 * tokens, no times, no first word, no credits. It was asked at `ASKED`, and ended ten
 * seconds later. */
function ended(changes: Partial<Turn> = {}): Turn {
  return turn({
    input_tokens: null,
    cached_input_tokens: null,
    output_tokens: null,
    credits: null,
    started_at: at(0),
    first_word_at: null,
    finished_at: at(10 * SECOND),
    ...changes,
  });
}

describe("figuresOf", () => {
  it("says how fast, how soon, and what it cost, in that order", () => {
    const took = ended({
      output_tokens: 34,
      generation_ms: 4 * SECOND,
      first_word_at: at(1.2 * SECOND),
      finished_at: at(3.2 * SECOND),
      credits: 1234,
    });

    expect(figuresOf(took, OFFERED)).toEqual([
      "8.5 tokens a second",
      "first word after 1.2 s",
      "1,234 credits",
    ]);
  });

  it("says nothing of a turn that is still being written", () => {
    const writing = ended({
      status: "running",
      output_tokens: 34,
      generation_ms: 4 * SECOND,
      first_word_at: at(SECOND),
      credits: 50,
    });

    expect(figuresOf(writing, OFFERED)).toEqual([]);
  });

  it("says nothing when the record holds nothing", () => {
    expect(figuresOf(ended(), OFFERED)).toEqual([]);
  });

  describe("how fast the model wrote", () => {
    it("is counted over the time the model's server says it took to write", () => {
      // By the clock, 2 seconds from the first word to the end: 17 tokens a second.
      const took = ended({
        output_tokens: 34,
        generation_ms: 4 * SECOND,
        first_word_at: at(SECOND),
        finished_at: at(3 * SECOND),
      });

      expect(figuresOf(took, OFFERED)[0]).toBe("8.5 tokens a second");
    });

    it.each([
      { told: null, how: "no time" },
      { told: 0, how: "a time of nothing" },
    ])(
      "is counted by the clock, from the first word to the end, when the server gives $how",
      ({ told }) => {
        const took = ended({
          output_tokens: 37,
          generation_ms: told,
          first_word_at: at(SECOND),
          finished_at: at(2 * SECOND),
        });

        expect(figuresOf(took, OFFERED)[0]).toBe("37 tokens a second");
      },
    );

    // A server that counts as it writes, as the Gemini API's layer does, says with its
    // first piece how many tokens it had written by then: most of them, of a model that
    // thought unseen first (ADR 0015, revision "how fast a model wrote is counted from
    // its first piece on").
    describe("by the clock, where the record says what was counted by the first word", () => {
      /** The first such answer measured: 1,678 tokens, 1,444 of them counted by its
       * first word, which came 4.1 s after the question, and its end 0.9 s after that. */
      const unseen = (changes: Partial<Turn> = {}) =>
        ended({
          output_tokens: 1678,
          first_word_tokens: 1444,
          first_word_at: at(4_100),
          finished_at: at(5_000),
          ...changes,
        });

      it("is counted over what was written after the first word", () => {
        // 234 tokens in 0.9 s. All of them over that time would read 1,864.
        expect(figuresOf(unseen(), OFFERED)).toEqual([
          "260 tokens a second",
          "first word after 4.1 s",
        ]);
      });

      it.each([
        { counted: null, how: "no count, as every turn stored before it had" },
        // As an API from before the count answers: its turn has no such member.
        { counted: undefined, how: "no such member" },
        { counted: 0, how: "a count of nothing" },
      ])(
        "is counted over all that was written, as before, where the record has $how",
        ({ counted }) => {
          expect(
            figuresOf(unseen({ first_word_tokens: counted }), OFFERED)[0],
          ).toBe("1,864 tokens a second");
        },
      );

      it("gives way to the time the server says it took to write, over all that was written", () => {
        // 1,678 tokens in the server's own 2 seconds, and not the 234 after the first word.
        expect(
          figuresOf(unseen({ generation_ms: 2 * SECOND }), OFFERED)[0],
        ).toBe("839 tokens a second");
      });

      it.each([
        { counted: 1678, how: "all of it: nothing was written after it" },
        { counted: 1679, how: "more than all of it" },
        { counted: -1, how: "less than none" },
      ])(
        "is not said where the count by the first word is $how",
        ({ counted }) => {
          expect(
            figuresOf(unseen({ first_word_tokens: counted }), OFFERED),
          ).toEqual(["first word after 4.1 s"]);
        },
      );

      it("is not said over less than a quarter of a second after the first word", () => {
        function writtenIn(ms: number): string[] {
          return figuresOf(unseen({ finished_at: at(4_100 + ms) }), OFFERED);
        }

        expect(writtenIn(SHORTEST_WRITING_MS - 1)).toEqual([
          "first word after 4.1 s",
        ]);
        // 234 tokens in a quarter of a second.
        expect(writtenIn(SHORTEST_WRITING_MS)).toEqual([
          "936 tokens a second",
          "first word after 4.1 s",
        ]);
      });
    });

    it("is not said over less than a quarter of a second by the clock", () => {
      // A server that sends a whole answer in one piece.
      expect(SHORTEST_WRITING_MS).toBe(SECOND / 4);
      function writtenIn(ms: number): string[] {
        return figuresOf(
          ended({
            output_tokens: 5,
            first_word_at: at(SECOND),
            finished_at: at(SECOND + ms),
          }),
          OFFERED,
        );
      }

      expect(writtenIn(SHORTEST_WRITING_MS - 1)).toEqual([
        "first word after 1.0 s",
      ]);
      expect(writtenIn(SHORTEST_WRITING_MS)).toEqual([
        "20 tokens a second",
        "first word after 1.0 s",
      ]);
    });

    it("is not said over less than a quarter of a second of the server's own time either", () => {
      // Ollama times two tokens over the one gap between them: "Yes." in 26 ms would
      // read 77 tokens a second, from a model that writes 38. The clock, which had
      // two seconds from the first word to the end, is not asked in its place.
      function writtenIn(ms: number, tokens: number): string[] {
        return figuresOf(
          ended({
            output_tokens: tokens,
            generation_ms: ms,
            first_word_at: at(SECOND),
            finished_at: at(3 * SECOND),
          }),
          OFFERED,
        );
      }

      expect(writtenIn(26, 2)).toEqual(["first word after 1.0 s"]);
      expect(writtenIn(SHORTEST_WRITING_MS - 1, 5)).toEqual([
        "first word after 1.0 s",
      ]);
      expect(writtenIn(SHORTEST_WRITING_MS, 5)).toEqual([
        "20 tokens a second",
        "first word after 1.0 s",
      ]);
    });

    // Of an answer whose model called the chat's tools, the record is its last
    // request's, and the clock's time from the first word to the end is the whole
    // turn's, its tools' runs and its other requests among it (ADR 0071).
    describe("of an answer that called a tool", () => {
      it.each([
        { told: null, how: "no time" },
        { told: 0, how: "a time of nothing" },
      ])(
        "is not said by the clock, where its server gives $how, and the rest is",
        ({ told }) => {
          const took = ended({
            output_tokens: 37,
            generation_ms: told,
            first_word_at: at(SECOND),
            finished_at: at(2 * SECOND),
            credits: 300,
          });

          expect(figuresOf(took, OFFERED, true)).toEqual([
            "first word after 1.0 s",
            "300 credits",
          ]);
          // Without a call, the same record is said by the clock.
          expect(figuresOf(took, OFFERED, false)[0]).toBe("37 tokens a second");
          expect(figuresOf(took, OFFERED)[0]).toBe("37 tokens a second");
        },
      );

      it("is counted over the time the model's server says it took to write", () => {
        const took = ended({
          output_tokens: 34,
          generation_ms: 4 * SECOND,
          first_word_at: at(SECOND),
          finished_at: at(9 * SECOND),
        });

        expect(figuresOf(took, OFFERED, true)).toEqual([
          "8.5 tokens a second",
          "first word after 1.0 s",
        ]);
      });
    });

    it.each([null, 0])("is not said with %s tokens written", (tokens) => {
      const took = ended({
        output_tokens: tokens,
        generation_ms: 4 * SECOND,
        first_word_at: at(SECOND),
        finished_at: at(3 * SECOND),
      });

      expect(figuresOf(took, OFFERED)).toEqual(["first word after 1.0 s"]);
    });

    it("is left out under 0.05 tokens a second, where it would say none of a model that wrote", () => {
      // Over the server's 100 seconds: 4 tokens, and 5.
      const slow = (tokens: number) =>
        figuresOf(
          ended({ output_tokens: tokens, generation_ms: 100 * SECOND }),
          OFFERED,
        );

      expect(slow(4)).toEqual([]);
      expect(slow(5)).toEqual(["0.1 tokens a second"]);
    });

    it.each([
      [700, "7.0 tokens a second"],
      [744, "7.4 tokens a second"],
      [994, "9.9 tokens a second"],
      [996, "10 tokens a second"],
      [1000, "10 tokens a second"],
      [3740, "37 tokens a second"],
      [123_440, "1,234 tokens a second"],
    ])(
      "is said to a tenth, and whole from 10 on: %d tokens in 100 seconds as %s",
      (tokens, words) => {
        const took = ended({
          output_tokens: tokens,
          generation_ms: 100 * SECOND,
        });

        expect(figuresOf(took, OFFERED)).toEqual([words]);
      },
    );
  });

  describe("how long the first word took", () => {
    it("is counted from the question, to the millisecond the API wrote", () => {
      // The API writes moments to the microsecond.
      const took = ended({ first_word_at: "2026-11-10T12:00:00.240567Z" });

      expect(figuresOf(took, OFFERED)).toEqual(["first word after 240 ms"]);
    });

    it("is said when the first word came at the moment of the question", () => {
      expect(figuresOf(ended({ first_word_at: at(0) }), OFFERED)).toEqual([
        "first word after 10 ms",
      ]);
    });

    it.each([
      { when: at(-SECOND), how: "before the question" },
      { when: at(11 * SECOND), how: "after the end" },
      { when: "not a moment", how: "at no moment that can be read" },
    ])("is left out for a first word $how", ({ when }) => {
      // The rate by the clock, which would be counted from it, is left out with it.
      const took = ended({
        output_tokens: 20,
        first_word_at: when,
        credits: 3,
      });

      expect(figuresOf(took, OFFERED)).toEqual(["3 credits"]);
    });
  });

  describe("what it cost", () => {
    it.each([
      [0, "0 credits"],
      [1, "1 credit"],
      [2, "2 credits"],
      [1234, "1,234 credits"],
      [1_234_567, "1,234,567 credits"],
    ])("says %d credits as %s", (credits, words) => {
      expect(figuresOf(ended({ credits }), OFFERED)).toEqual([words]);
    });

    it("is left out when it can't be right", () => {
      expect(figuresOf(ended({ credits: -3 }), OFFERED)).toEqual([]);
    });
  });

  // Since ADR 0028 a model may name others that are asked in its place, and the turn is
  // the asked one's whoever answered: its record names the one that wrote the answer
  // (ADR 0028, revision "a turn says which model answered, and the page says so"). And
  // since ADR 0032 the reader chooses the model that answers, so that two answers of one
  // conversation can be two models' own: the line names the model that wrote each,
  // wherever a reader could take it for another's (ADR 0032, revision "an answer says
  // which model wrote it, where there is a choice"). Where another than the one asked wrote
  // it, the record says why that one didn't, and so does the line (ADR 0028, revision "a
  // turn says why its model didn't answer, and the page says so from the stand-in's first
  // piece on").
  describe("which model wrote it", () => {
    /** The models of an installation whose default one names a second to stand in for
     * it: "Qwen 3.5 4B" and "Second model". */
    const CHAINED = chained().models;
    /** A turn that `asked` was asked, and whose record says `by` wrote its answer, with
     * a credit or two. */
    const answered = (
      asked: string,
      by: string | null,
      changes: Partial<Turn> = {},
    ) => ended({ model: asked, answered_by: by, credits: 2, ...changes });
    /** What it cost, where another model than the one asked wrote the answer. */
    const AT_THE_ASKED_PRICE = "2 credits at the asked model's price";

    it.each([
      {
        asked: "standard",
        by: "standard",
        offered: "it alone",
        models: OFFERED,
        said: ["2 credits"],
      },
      {
        asked: "standard",
        by: "standard",
        offered: "it and another",
        models: CHAINED,
        said: ["2 credits", "answered by Qwen 3.5 4B"],
      },
      {
        asked: "local",
        by: "local",
        offered: "another alone",
        models: OFFERED,
        said: ["2 credits", "answered by local"],
      },
      {
        asked: "standard",
        by: "second",
        offered: "both",
        models: CHAINED,
        said: [
          AT_THE_ASKED_PRICE,
          "answered by Second model in place of Qwen 3.5 4B",
        ],
      },
      {
        asked: "standard",
        by: "second",
        offered: "the one asked alone",
        models: OFFERED,
        said: [
          AT_THE_ASKED_PRICE,
          "answered by second in place of Qwen 3.5 4B",
        ],
      },
      {
        asked: "gone",
        by: "standard",
        offered: "the one that wrote it alone",
        models: OFFERED,
        said: [AT_THE_ASKED_PRICE, "answered by Qwen 3.5 4B in place of gone"],
      },
    ])(
      "asked of $asked and written by $by, with $offered on offer, says $said",
      ({ asked, by, models, said }) => {
        expect(figuresOf(answered(asked, by), models)).toEqual(said);
      },
    );

    describe("and why the one asked didn't", () => {
      const inPlace = "answered by Second model in place of Qwen 3.5 4B";

      it.each([
        ["unreachable", "which couldn't be reached"],
        ["missing", "which its server didn't have"],
        ["room", "which had no room for this conversation"],
        ["limit", "which was at its provider's limit"],
        ["failing", "which kept failing"],
        ["model_unavailable", "which couldn't be reached, or was too busy"],
        ["model_missing", "which its server didn't have"],
        ["model_refused", "whose server refused the request"],
        ["model_too_slow", "which took too long to begin"],
        ["answer_interrupted", "whose answer broke off before its first word"],
        ["context_overflow", "which had no room for this conversation"],
        ["model_error", "whose server failed"],
      ])(
        "where the record says %s, says %s, last in the line",
        (code, clause) => {
          expect(
            figuresOf(
              answered("standard", "second", { passed_over: code }),
              CHAINED,
            ),
          ).toEqual([AT_THE_ASKED_PRICE, `${inPlace}, ${clause}`]);
        },
      );

      it.each([
        // As of every turn recorded before the record said why.
        { record: "says nothing of it", code: null },
        // As an API from before it answers: its turn has no such member.
        { record: "has no such member", code: undefined },
        { record: "says it by a code of a later API", code: "asleep" },
        { record: "says it by an empty one", code: "" },
      ])(
        "where the record $record, says who answered, and no more",
        ({ code }) => {
          expect(
            figuresOf(
              answered("standard", "second", { passed_over: code }),
              CHAINED,
            ),
          ).toEqual([AT_THE_ASKED_PRICE, inPlace]);
        },
      );
    });

    it("is said last, after every other figure, and alone when the record has no other", () => {
      const took = {
        output_tokens: 34,
        generation_ms: 4 * SECOND,
        first_word_at: at(1.2 * SECOND),
        finished_at: at(3.2 * SECOND),
      };
      const figures = ["8.5 tokens a second", "first word after 1.2 s"];

      expect(figuresOf(answered("standard", "second", took), CHAINED)).toEqual([
        ...figures,
        AT_THE_ASKED_PRICE,
        "answered by Second model in place of Qwen 3.5 4B",
      ]);
      expect(
        figuresOf(answered("standard", "standard", took), CHAINED),
      ).toEqual([...figures, "2 credits", "answered by Qwen 3.5 4B"]);
      expect(
        figuresOf(answered("standard", "second", { credits: null }), CHAINED),
      ).toEqual(["answered by Second model in place of Qwen 3.5 4B"]);
      expect(
        figuresOf(answered("standard", "standard", { credits: null }), CHAINED),
      ).toEqual(["answered by Qwen 3.5 4B"]);
    });

    // The API counts a question at the asked model's price, whoever answers it: the line
    // says so beside the credits where another model did, and the turn cost any. Never in
    // the last item, which ends with what kept the model asked from answering.
    it("says whose price it was with what another model's answer cost, and only where it cost credits", () => {
      const inPlace = "answered by Second model in place of Qwen 3.5 4B";

      expect(
        figuresOf(answered("standard", "second", { credits: 1 }), CHAINED),
      ).toEqual(["1 credit at the asked model's price", inPlace]);
      expect(
        figuresOf(
          answered("standard", "second", {
            credits: 1536,
            passed_over: "unreachable",
          }),
          CHAINED,
        ),
      ).toEqual([
        "1,536 credits at the asked model's price",
        `${inPlace}, which couldn't be reached`,
      ]);
      expect(
        figuresOf(answered("standard", "second", { credits: 0 }), CHAINED),
      ).toEqual(["0 credits", inPlace]);
      expect(
        figuresOf(answered("standard", "second", { credits: null }), CHAINED),
      ).toEqual([inPlace]);
      // The asked model's own answer is at its own price, as anyone would take it.
      expect(
        figuresOf(answered("standard", "standard", { credits: 1 }), CHAINED),
      ).toEqual(["1 credit", "answered by Qwen 3.5 4B"]);
    });

    it.each([
      { offered: "one model", models: OFFERED },
      { offered: "two models", models: CHAINED },
      { offered: "no model it names", models: [secondModel()] },
    ])(
      "is not said of a turn whose record names no model that wrote it, with $offered on offer",
      ({ models }) => {
        // Given up on, it may hold a stand-in's draft; or recorded before the record
        // named one. Either way the record doesn't say it was the asked model's.
        expect(figuresOf(answered("standard", null), models)).toEqual([
          "2 credits",
        ]);
      },
    );

    it("is not said before the models are read, and the rest is said as it is with them", () => {
      // Whose price it was needs no model's title: nothing of the line changes when the
      // last item comes.
      expect(figuresOf(answered("standard", "second"), null)).toEqual([
        AT_THE_ASKED_PRICE,
      ]);
      expect(figuresOf(answered("standard", "standard"), null)).toEqual([
        "2 credits",
      ]);
    });

    // The turn's stream names a model that answers in another's place from its first piece
    // on, and why. Every other figure a running turn's record could hold isn't said yet.
    it("is said alone while another model than the one asked is still writing the answer", () => {
      const writing = (by: string | null, why: string | null = null) =>
        answered("standard", by, {
          status: "running",
          passed_over: why,
          output_tokens: 34,
          generation_ms: 4 * SECOND,
          first_word_at: at(SECOND),
        });

      expect(figuresOf(writing("second", "unreachable"), CHAINED)).toEqual([
        "answered by Second model in place of Qwen 3.5 4B, which couldn't be reached",
      ]);
      expect(figuresOf(writing("standard"), CHAINED)).toEqual([]);
      expect(figuresOf(writing(null), CHAINED)).toEqual([]);
      // Not before the page has the models' titles.
      expect(figuresOf(writing("second", "unreachable"), null)).toEqual([]);
    });
  });

  // What the line says of an answer until its turn's end is to be said: also where the
  // record holds that end already, as in the draw in which an answer ends.
  describe("whileWritten", () => {
    const CHAINED = chained().models;
    const ENDED = { credits: 2, passed_over: "room", output_tokens: 34 };

    it("says that another model than the one asked writes it, and why, in the words the line ends with", () => {
      const stoodIn = ended({ ...ENDED, answered_by: "second" });

      expect(whileWritten(stoodIn, CHAINED)).toEqual([
        "answered by Second model in place of Qwen 3.5 4B, which had no room for this conversation",
      ]);
      expect(whileWritten(stoodIn, CHAINED)).toEqual(
        figuresOf(stoodIn, CHAINED).slice(-1),
      );
      expect(whileWritten(stoodIn, null)).toEqual([]);
    });

    it("says nothing of the asked model's own answer, nor of one whose record names no model", () => {
      expect(whileWritten(ended({ answered_by: "standard" }), CHAINED)).toEqual(
        [],
      );
      expect(whileWritten(ended({ answered_by: null }), CHAINED)).toEqual([]);
    });
  });
});
