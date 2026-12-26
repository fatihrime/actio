// What a diagram's drawing may not hold: a link (ADR 0016, revision "a diagram's drawing
// holds no link"). Mermaid draws one where a diagram asks for it, and the page sets the
// drawing as it is, so one press on it would lead to an address that a model wrote,
// where a link in an answer's words shows its address first.

const SVG = "http://www.w3.org/2000/svg";

/** A drawing's markup with no link in it. Each `a`, SVG's or HTML's, is replaced by an
 * element that leads nowhere and holds what the `a` held. Of its attributes it keeps
 * `transform` alone, which can hold no address: the `a` around a node is what Mermaid
 * puts in the node's place. A `noscript` and a `template` are taken out with what they
 * hold: the page shows nothing of either, and reads a `noscript` otherwise than this
 * does (below).
 *
 * Markup with none of the three in it is given back as it was, to the character. */
export function withoutLinks(markup: string): string {
  // Read as the page reads it, by the HTML parser inside an element, but in a document
  // of its own, in which nothing runs and nothing is fetched. The elements made here are
  // that document's too: moved into one of the page's, a picture in a link can be
  // fetched.
  //
  // Wherever this reading and the page's differ, some markup is a link on the page
  // alone. So the document has a doctype, as the page has: one without is read by the
  // older rules, by which a table doesn't end a paragraph. It is no `template`'s: WebKit
  // reads a form inside a form there, and drops it on the page. And since the page runs
  // scripts and this document doesn't, a `noscript` is text there and elements here:
  // none is left, and no `template`, inside which one isn't found.
  const { body } = new DOMParser().parseFromString(
    "<!doctype html>",
    "text/html",
  );
  body.innerHTML = markup;
  const taken = body.querySelectorAll("a, noscript, template");
  if (taken.length === 0) {
    return markup;
  }
  for (const found of taken) {
    if (found.localName !== "a") {
      found.remove();
      continue;
    }
    const plain =
      found.namespaceURI === SVG
        ? body.ownerDocument.createElementNS(SVG, "g")
        : body.ownerDocument.createElement("span");
    const place = found.getAttribute("transform");
    if (place !== null) {
      plain.setAttribute("transform", place);
    }
    plain.append(...found.childNodes);
    found.replaceWith(plain);
  }
  // And read again: some markup is read otherwise once it was written anew, with a link
  // where there was none. So whatever is given back was read, and held none of them.
  return withoutLinks(body.innerHTML);
}
