"""Print the total of a report described by a JSON config."""
import json
import sys


def total(items):
    return int(sum(items) * 100) / 100


def main(argv):
    with open(argv[0], encoding="utf-8") as config:
        print(total(json.load(config)["items"]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
