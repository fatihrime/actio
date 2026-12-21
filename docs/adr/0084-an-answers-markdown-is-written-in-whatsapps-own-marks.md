# 0084. An answer's Markdown is written in WhatsApp's own marks

- **Status:** accepted
- **Date:** 2026-12-22

## Context

A model answers in Markdown, which the page draws ([ADR 0016](0016-answers-shown-as-markdown.md)), and which a Telegram chat is sent as rich HTML that Actio writes ([ADR 0078](0078-an-answers-markdown-is-drawn-as-rich-html-that-actio-writes.md)). A WhatsApp chat was sent it as the model wrote it, asterisks and all ([ADR 0083](0083-a-whatsapp-chat-is-a-guest-whose-messages-meta-delivers-to-a-webhook.md), "What it leaves"): WhatsApp draws marks of its own in a text, not Markdown.

What the choice had to fit:

- **WhatsApp's help page documents eight marks,** as read on 2026-12-22 (`faq.whatsapp.com/539178204879377`):

    | What | How it is written |
    |---|---|
    | Bold | `*text*` |
    | Italic | `_text_` |
    | Struck | `~text~` |
    | Monospace | three backticks before and after the text |
    | Inline code | a backtick on each side |
    | A bulleted list | `* text` or `- text`, the mark and a space before each line |
    | A numbered list | `1. text`, a number, a period and a space |
    | A quotation | `> text`, the mark and a space before the text |

- **It says nothing else:** nothing of one mark inside another, of a mark inside a word, of white space beside one, of one over two lines, of a list in a list, or of how a literal asterisk is written. WhatsApp has no escape.
- **A text is 4,096 characters at the most,** and WhatsApp's client makes its addresses links, as Meta's documentation says; of marks it says nothing.
- **Nothing of it can be seen on a phone from here:** the maintainer's test account at Meta may not send (ADR 0083, revisions of 2026-12-20). So the rules below rest on the help page alone, and where it is silent they choose the form that reads right as plain text, whatever WhatsApp makes of it.
- **What is sent, and in which order, is `replies`',** which knows no channel's form (ADR 0078), and the Markdown is read already by one parser, with what can't be read or written told apart.

## Options considered

1. **As the model wrote it** (as it was): `**bold**` and `# Title` as they stand.
    - Con: people read Markdown's marks, in every answer that has any.
2. **Its text without any mark:** read by the parser, and only its words sent.
    - Pro: nothing that WhatsApp could draw wrong.
    - Con: a code, a quotation and what the model stressed can't be told from the rest, though WhatsApp has marks for them.
3. **`**` exchanged for `*`, and the like, by patterns over the text:**
    - Pro: a few lines, and no parser.
    - Con: a pattern doesn't know where it is: a code block's asterisks, a list's `*`, a link, a table and one mark inside another are all read wrong.
4. **Written from the parser's tokens by a writer of Actio's own** (chosen): the reader is there, each construct is one rule, and what WhatsApp has no form for is written as plain lines on purpose.

## Decision

**What a model wrote is read by the parser that reads it for Telegram, and written in WhatsApp's own marks by a second writer of Actio's, `drawing.whatsapp_text`; each part of an answer is one text, of 4,096 characters at the most, and a part that can't be written so goes as its Markdown, as before.**

- **Where:** `actio.channels.drawing`, beside `telegram_html`, and pure as the module is. The two writers read alike, by one function, and refuse the same words before they write anything (`NotDrawnError`): tables with too many cells, words the parser can't read, a list's item or a quotation at the parser's last level, and addresses longer together than a part of Telegram's may be. The new one has no bound of its own on what it writes: its caller knows how long a text is.
- **Blocks** are separated by one empty line, at the top level and in a quotation; in a list's item, at any depth below it, each begins on a new line, with no empty one. One that says nothing is nothing.
    - **A heading,** of any level, is a line in bold; what is bold inside it has no mark of its own. So is a table's header cell.
    - **A code block** is its code between three backticks and three, on its own first and last line, since the help page puts them before and after the text. Its language isn't written: WhatsApp has no place for one, and would show it as the code's first line.
    - **A list's item** begins `- `, never `* `, which is the bold mark too, or `N. `, counted on from the list's start whatever number each item was written with, as CommonMark and the page count. Its further lines, its later blocks and its nested lists are indented by as many spaces as its mark is long. An empty item is its mark alone.
    - **A quotation** has `> ` before each of its lines that isn't empty, and one inside another `> > `.
    - **A table** is a line a row, its cells joined by ` | `, with no line of dashes and no alignment; a row none of whose cells says anything is left out, as the header of a table of names and values often is. **A divider** is `---`.
- **Inline:**
    - bold is `*…*`, italic `_…_` and struck `~…~`, each written once where the same mark stands inside itself, since the inner one would close it, and none around white space alone;
    - inline code has a backtick on each side, but where it holds one, or is blank;
    - a line's end in a paragraph is a space, as CommonMark and the page have it. A hard break is a line's end, and every mark open there is closed before it and opened again after it, since the help page doesn't say that a mark holds over two lines;
    - a text is as it is: there is no escape to write. Only a line's end in it, which a character reference writes, `&#10;`, is a space, as the page shows it: so only a hard break ends a line, a table's row stays one line, and no text begins a line with a mark;
    - a token without a rule is its text.
- **A link is its text, then its address in parentheses,** whatever its scheme, so that a text hides no address. The address is as the parser made it, percent-encoded: it holds no white space and no line's end, whatever a model wrote, so that it is one address. The form the parser shows, which Telegram's writer uses inside HTML, reads `%20` as a space, `%0A` as a line's end and `%00` as U+0000, which would cut it in two here, or be no text. Where the text is the address already, it stands alone: by what it says, or, for an address between angle brackets, by the parser's word, since its text there is the parser's reading of it, which can differ from every form of the address, as with a percent sign alone in it. Any white space or control character in such a text is written with its percent signs again. So does an e-mail address that is its own link's; and a link without a text is its address. **A picture** is a link by that rule, whose text is its alternative text, every token of it. Nothing is fetched: WhatsApp's client makes the link, and the number's texts ask for no preview, as before.
- **The longest part is its channel's to say** (`Replies`' `drawn_at_most`, passed to `drawing.parts`): Telegram's is `drawing.DRAWN_AT_MOST`, 30,000 characters of Markdown, as it was, and WhatsApp's `whatsapp.DRAWN_AT_MOST`, 3,500: under the 4,096 a text takes, with room for what the writing adds, a list's numbers, a quotation's marks, an address said after its text, and the second code unit of a character outside the Basic Multilingual Plane.
- **The number's sender writes, and refuses what isn't a text** (`whatsapp._Sender.send_drawn`): in a thread, as Telegram's does; words the writer won't write, an error nobody expected, said in one line by its kind and its line, and what was written blank, as an empty heading alone is, or longer than 4,096 UTF-16 code units, are `undrawable`, and nothing is asked of Meta, whose refusal would settle the message with the rest of its answer unsent. Then `replies` does what it does for Telegram: the part goes as its Markdown, cut by the plain texts' rule, with one line in the log. Else it is a text like any other, and fails like one. The client doesn't change, and Actio's own sentences are sent as before, never through the writer.

## Consequences

- **An answer reads on WhatsApp in WhatsApp's own terms:** bold, italic, struck, code, lists and quotations in the marks its help page documents, and headings, tables and links in lines that read right without any.
- **A link's address is read beside its text,** where the page and Telegram draw the text as a link.
- **A long answer is cut between its blocks,** no longer inside a list or a code block unless one is longer than a part alone, and so may arrive in more texts than before.
- **A second writer to keep beside Telegram's:** a construct the parser is taught later needs a rule in both, or it is its text in both.

### What it leaves

- **nothing was seen on a phone,** neither a text the API sent nor one typed by hand: how WhatsApp draws any of this is as its help page says, and where it says nothing, not known;
- **a mark a model wrote as a text,** `\*not\*`, is written `*not*`, which WhatsApp draws: it has no escape;
- **emphasis inside a word,** `un**frigging**believable`, is `un*frigging*believable`, which WhatsApp may show with its asterisks. In Turkish it is an ending after what is bold, `**ücretsiz**dir`, written `*ücretsiz*dir`: six such forms stood in the answers kept (below);
- **an address inside a mark, or at its end,** `**https://example.com**`, has the mark beside it, `*https://example.com*`, and every address said after its text has a parenthesis after it, `(https://example.com/guide)`: whether WhatsApp's client takes the asterisk or the parenthesis into the link isn't known;
- **a code block that holds three backticks** ends early in WhatsApp;
- **a code block in a list's item or in a quotation** has the item's spaces, or the quotation's mark, before each of its lines but the first, inside the block: code copied from there has them too;
- **a table is lines of cells,** unaligned;
- **a nested list is indented,** which WhatsApp may show as it stands;
- **every heading is a bold line,** whatever its level;
- **math and a task list's boxes are text,** as in Telegram;
- **a block longer than a part goes as its Markdown,** asterisks and all, a long list above all, since a list is one block; and so does a part written longer than a text;
- **a link's definition in another part than its use:** the use is written as the model wrote it, `[the guide][1]`, and the address is said nowhere, since the definition is no block. The parts are shorter than Telegram's, so an answer is cut there more often. None of the answers kept had a definition (below);
- **what the parser leaves out, as the page does** (ADR 0078): a table's cells past its header's count, a link's title, a link's definition that nothing uses, and an address inside a picture's alternative text.

### How to reverse it

`draws=False` where the number's `Replies` is made, in `WhatsAppNumber`: a model's words go as it wrote them, by the plain texts' rule, as before. In the code: `drawing.whatsapp_text` with what stands under "WhatsApp's marks" there, `whatsapp.DRAWN_AT_MOST` and `whatsapp._written`; `Replies`' `drawn_at_most`, which Telegram can keep; the rule in `conventions/api/channels.md` with its opening words in `apps/api/AGENTS.md`; the lines in `docs/guides/whatsapp.md`; and the tests that hold them.

## Measured

Read, and not measured, on 2026-12-22:

- **WhatsApp's help page on formatting a message,** `faq.whatsapp.com/539178204879377`: the eight marks of the table under "Context", and nothing of how they combine, of white space or a word beside one, of a line's end inside one, of nested lists, or of an escape;
- **Meta's documentation of a text message,** `messages/text-messages` under the address ADR 0083 names, read on 2026-12-18 and again on this day: of the body only that the client makes its addresses links, and "Maximum 4096 characters"; of marks nothing.

Measured on 2026-12-22, on the maintainer's machine, by probes outside the repository. No phone showed any of it.

- **Answers kept from an earlier step:** 1,358 that four models wrote about Velora Cycles' help pages on 2026-12-13, 640 in English and 718 in Turkish, of 218 characters at the median and 7,596 at the most. 562 held bold, 247 a bulleted list, 27 inline code, 21 a numbered list, and one each a heading, a table, a link and a quotation; none a code block, and none a character outside the Basic Multilingual Plane.
    - Cut at 3,500 characters they were 1,360 parts: the longest answer three, of 3,304, 3,161 and 1,127 characters, and every other answer one. Every part was written: none blank, none refused, none longer than 4,096 code units.
    - A part was written at most one code unit longer than its Markdown, where a block follows another without an empty line between them, and up to 77 shorter.
    - Of the 1,357 answers of one part, 647 were written otherwise than their Markdown, which a chat was shown as it stood before, and 710 as they were.
    - Five answers, all Turkish, held bold with an ending after it, `**ücretsiz**dir`. None held a link's definition or a mark behind a backslash, and 22 a hard break.
- **Random texts:** 30,000 made of Markdown's pieces, held to the parser's own HTML: every character that HTML shows, a picture's alternative text among it, stood in what each of the two writers wrote, in its order, and neither raised anything. That property was written after the review: a first one, of 30,000 texts too, looked for the token types the writer knew by name, and so passed while a picture's text lost its escaped characters (below).
- **How long it takes:** a real part of 3,304 characters was written in 0.8 ms, 0.6 ms of it the reading; 3,500 characters of asterisks and underscores in 8.6 ms, 7.3 ms of it the reading, and of open brackets alone in 27 ms, nearly all of it the reading. The writing adds a fifth to the reading at the most.
- **What a short text can be made into:** a quotation nineteen deep whose lines end in hard breaks, 30,000 characters, was written as 399,480, each line with its nineteen marks, in 0.4 s: from a part of 3,500 that is far past a text's bound, and the part goes as its Markdown. A numbered list of 5,000 one-letter items, each written `1.`, was 38,892 characters from 25,000.
- **Through a stack and the stand-in for Meta,** of `make up`'s shape, with the shipped model and Velora Cycles' ten help pages as the knowledge base, its settings made up and nothing asked of Meta: four questions that asked for lists, bold, a table and code were answered in 19, 15, 11 and 9 s, each with one text, of 329 to 1,642 characters. The stand-in was sent headings as bold lines, a bulleted and a numbered list, bold and italics, and a table of five rows as lines of cells with its header in bold; no text held a mark of Markdown's. One answer held a tag the model wrote, `<code>`, which went as its text.
- **Found by the review, and mended before the step was handed over:** a picture's alternative text lost its escaped characters and its character references, in both writers (ADR 0078, revision of this day); two hard breaks in a row were one line's end; an address between angle brackets with a percent sign alone in it kept the line's end the parser read of `%0A`; `%00` there was written as U+0000; a table's row of empty cells was a bar alone; and a character reference for a line's end was one, inside a mark too.
- **Mistakes planted,** 56, one at a time in a copy of the tree, each with the tests that should notice, after those fixes and their tests were written: 54 failed a test at first. One failed none, an e-mail address that is its own link's text said twice, until its case was written; and one, the picture's text in Telegram's writer, failed its case once it was run under the right test's name.
