import os
import sys

PRODUCT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PRODUCT not in sys.path:
    sys.path.insert(0, PRODUCT)
SAMPLE = os.path.join(PRODUCT, "sample")
LEDGER = os.path.join(SAMPLE, "ledger.csv")
RECORDS = os.path.join(SAMPLE, "records")


def write(path, text, mode="w"):
    with open(path, mode) as f:
        f.write(text)


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()
