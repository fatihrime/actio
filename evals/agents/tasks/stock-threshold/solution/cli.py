"""Says which parts are low in stock: python3 cli.py tube=3 bell=1 chain=12"""

import argparse
import sys

import inventory


def main(argv):
    """The names of the items low in stock, a line each, of the items in argv, each
    written name=count."""
    parser = argparse.ArgumentParser(description="Say which parts are low in stock.")
    parser.add_argument("items", nargs="*", metavar="NAME=COUNT")
    parser.add_argument("--threshold", type=int, default=5, metavar="N")
    arguments = parser.parse_args(argv)
    items = []
    for written in arguments.items:
        name, _, count = written.partition("=")
        items.append({"name": name, "count": int(count)})
    return inventory.low_stock(items, arguments.threshold)


if __name__ == "__main__":
    for line in main(sys.argv[1:]):
        print(line)
