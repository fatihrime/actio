"""The rows of the workshop's parts list, a line of text each."""


def split_row(line):
    """The fields of one row: the text between its commas.

    "tube,28 inch,4" is ["tube", "28 inch", "4"].
    An empty line is one empty field: [""].
    """
    fields = []
    field = ""
    quoted = False
    for char in line:
        if char == '"':
            quoted = not quoted
        elif char == "," and not quoted:
            fields.append(field)
            field = ""
        else:
            field += char
    fields.append(field)
    return fields


def read_rows(text):
    """Every row of a list, a line each, as its fields. Empty lines are left out."""
    return [split_row(line) for line in text.splitlines() if line]
