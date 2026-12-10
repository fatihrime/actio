"""What Actio answers from: the documents an account uploads.

- `models`: the tables, a document's row, apart from it its bytes, and the passages its
  text was cut into;
- `documents`: telling a file's kind by its bytes, cleaning its name, keeping a document
  against its account's number, listing, reading and deleting one, reading its bytes
  back, and the job that reads what it holds;
- `reading`: a file read in a process of its own, and its text cut into passages.

Nothing here knows about HTTP: the routes are in `actio.api.documents`. Of accounts it
knows one thing: a document belongs to one, so its table points at theirs.
"""
