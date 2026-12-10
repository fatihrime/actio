"""What Actio answers from: the documents an account uploads.

- `models`: the tables, a document's row and, apart from it, its bytes;
- `documents`: telling a file's kind by its bytes, cleaning its name, keeping a document
  against its account's number, listing, reading and deleting one, and reading its
  bytes back.

Nothing here knows about HTTP: the routes are in `actio.api.documents`. Of accounts it
knows one thing: a document belongs to one, so its table points at theirs. Nothing here
reads a document's content yet.
"""
