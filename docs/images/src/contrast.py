"""Contrast of every text pair in palette.json. Fails under 4.5."""
import json
import sys
from pathlib import Path

PAIRS = (("on", "ground"), ("onSolid", "solid"), ("text", "card"), ("text", "tint"), ("ink", "card"))


def light(colour):
    parts = [int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    parts = [p / 12.92 if p <= .04045 else ((p + .055) / 1.055) ** 2.4 for p in parts]
    return .2126 * parts[0] + .7152 * parts[1] + .0722 * parts[2]


def contrast(one, two):
    low, high = sorted((light(one), light(two)))
    return (high + .05) / (low + .05)


failed = False
for theme, colours in json.loads((Path(__file__).parent / "palette.json").read_text("utf8")).items():
    for front, back in PAIRS:
        value = contrast(colours[front], colours[back])
        failed |= value < 4.5
        print("%-6s %-8s on %-7s %.2f" % (theme, front, back, value))
sys.exit(failed)
