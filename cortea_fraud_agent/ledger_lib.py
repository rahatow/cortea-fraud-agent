"""Shared loading of the ledger and records for the fraud detectors.

Standard library only (no pandas). 1,000,000 rows load in ~20-40 s.
"""
import csv
import datetime as _dt
import os
import re
from collections import defaultdict

csv.field_size_limit(10_000_000)


class Entry:
    __slots__ = ("id", "date", "source", "doc", "memo", "preparer", "approver",
                 "pid", "aid", "lines", "status")

    def __init__(self, eid, date, source, doc, memo, preparer, approver, pid, aid, status):
        self.id = eid
        self.date = date
        self.source = source
        self.doc = doc
        self.memo = memo
        self.preparer = preparer
        self.approver = approver
        self.pid = pid
        self.aid = aid
        self.status = status
        self.lines = []  # (account, debit, credit, line_id, parent_line_id)

    @property
    def amount(self):
        return round(sum(l[1] for l in self.lines), 2)

    def dr(self, acct_sub):
        return round(sum(l[1] for l in self.lines if acct_sub in l[0]), 2)

    def cr(self, acct_sub):
        return round(sum(l[2] for l in self.lines if acct_sub in l[0]), 2)

    def accounts(self):
        return {l[0] for l in self.lines}

    def __repr__(self):
        return f"{self.id} {self.date} {self.source} {self.doc} {self.amount} | {self.memo}"


def _num(s):
    return float(s) if s else 0.0


def parse_date(s):
    s = s.strip()
    if not s:
        return None
    if "/" in s:
        m, d, y = s.split("/")
        return _dt.date(int(y), int(m), int(d))
    return _dt.date.fromisoformat(s[:10])


def clean_account(a):
    return a.replace("Source account ", "").strip()


def load_ledger(path):
    """Return a dict of Entry number -> Entry (insertion order = file order)."""
    entries = {}
    with open(path, newline="", encoding="utf-8-sig") as f:
        rd = csv.reader(f)
        hdr = next(rd)
        ix = {h: i for i, h in enumerate(hdr)}
        iE, iD, iS, iDoc, iM = ix["Entry number"], ix["Posting date"], ix["Source"], ix["Document number"], ix["Memo"]
        iA, iDr, iCr = ix["Account"], ix["Debit"], ix["Credit"]
        iP, iAp, iPid, iAid = ix["Preparer"], ix["Approver"], ix["Preparer ID"], ix["Approver ID"]
        iSt = ix.get("Status")
        iL, iPL = ix.get("Line ID"), ix.get("Parent line ID")
        date_cache = {}
        for r in rd:
            eid = r[iE]
            e = entries.get(eid)
            if e is None:
                ds = r[iD]
                d = date_cache.get(ds)
                if d is None:
                    d = date_cache[ds] = parse_date(ds)
                e = Entry(eid, d, r[iS], r[iDoc], r[iM], r[iP], r[iAp], r[iPid], r[iAid],
                          r[iSt] if iSt is not None else "")
                entries[eid] = e
            e.lines.append((clean_account(r[iA]), _num(r[iDr]), _num(r[iCr]),
                            r[iL] if iL is not None else "", r[iPL] if iPL is not None else ""))
    return entries


def read_table(path):
    """CSV from records: several header lines (Record, Source...), a blank line, then the table."""
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.reader(f))
    start = 0
    for i, r in enumerate(rows):
        if not r or all(not c.strip() for c in r):
            start = i + 1
            break
    body = [r for r in rows[start:] if r and any(c.strip() for c in r)]
    if not body:
        return []
    hdr = [h.strip() for h in body[0]]
    return [dict(zip(hdr, r)) for r in body[1:]]


def find_record(records_dir, *candidates):
    for c in candidates:
        p = os.path.join(records_dir, c)
        if os.path.exists(p):
            return p
    return None


PERSON_REF = re.compile(r"^(.*?)\s*\((p-\d+)\)\s*$")


def split_person(s):
    """'Jordan G. Thornbrook (p-00209)' -> ('Jordan G. Thornbrook', 'p-00209')."""
    m = PERSON_REF.match(s.strip())
    return (m.group(1), m.group(2)) if m else (s.strip(), "")


TITLE_TO_ROLE = {}


class Company:
    """Company reference data from the records folder."""

    def __init__(self, records_dir):
        self.dir = records_dir
        rp = lambda *c: find_record(records_dir, *c)
        self.staff = read_table(rp("company/staff-directory.csv"))
        self.suppliers = read_table(rp("company/supplier-list.csv")) if rp("company/supplier-list.csv") else []
        self.customers = read_table(rp("company/customer-list.csv")) if rp("company/customer-list.csv") else []
        am = rp("authority_matrix/all.csv", "company/authority-matrix.csv")
        self.authority = read_table(am) if am else []
        dl = rp("delegations/all.csv")
        self.delegations = read_table(dl) if dl else []
        ds = rp("disclosures/all.csv")
        self.disclosures = read_table(ds) if ds else []
        ar = rp("access_rights/all.csv", "company/access-rights.csv")
        self.access = read_table(ar) if ar else []
        im = rp("item_master/list.csv")
        self.items = read_table(im) if im else []

        self.by_pid = {s["Person ID"]: s for s in self.staff}
        self.by_empno = {s["Employee no"]: s for s in self.staff}
        self.by_name = defaultdict(list)
        for s in self.staff:
            self.by_name[s["Name"]].append(s)
        # approval limits by job title
        self.limit_by_title = {}
        self.role_by_title = {}
        for a in self.authority:
            lim = a.get("Approval limit", "")
            self.limit_by_title[a["Title"]] = float("inf") if lim.lower().startswith("unlim") else float(lim or 0)
            self.role_by_title[a["Title"]] = a["Role"]
        self.rights_by_title = defaultdict(set)
        for a in self.access:
            self.rights_by_title[a.get("Title", "")].add(a.get("Right", ""))
        self.supplier_by_name = {s["Name"]: s for s in self.suppliers}
        self.customer_by_name = {c["Name"]: c for c in self.customers}
        # disclosed interests
        self.disclosed = defaultdict(list)  # pid -> rows
        self.disclosed_supplier = defaultdict(list)  # supplier id -> pids
        for d in self.disclosures:
            nm, pid = split_person(d.get("Employee", ""))
            d["_pid"] = pid
            self.disclosed[pid].append(d)
            sid = d.get("Supplier ID", "-")
            if sid and sid != "-":
                self.disclosed_supplier[sid].append(pid)
        # delegations: to_pid -> [(from_pid, start, end, scope)]
        self.deleg_to = defaultdict(list)
        for d in self.delegations:
            _, fp = split_person(d.get("From", ""))
            _, tp = split_person(d.get("To", ""))
            self.deleg_to[tp].append((fp, parse_date(d.get("Valid from", "")),
                                      parse_date(d.get("Valid to", "")), d.get("Scope", "")))

    def title(self, pid):
        s = self.by_pid.get(pid)
        return s["Title"] if s else ""

    def name(self, pid):
        s = self.by_pid.get(pid)
        return s["Name"] if s else ""

    def limit(self, pid):
        return self.limit_by_title.get(self.title(pid), 0.0)

    def delegated(self, pid, date, scope_sub=""):
        for fp, a, b, sc in self.deleg_to.get(pid, []):
            if a and b and a <= date <= b and scope_sub in sc:
                return fp, sc
        return None

    def label(self, pid):
        s = self.by_pid.get(pid)
        if not s:
            return pid
        return f"{s['Name']} ({pid}, {s['Employee no']}, {s['Title']}, {s['Department']})"


SUPPLIER_INV = re.compile(r"^(?:AP pymt - |Void duplicate entry - |Correction of keying error - )?(.+?) inv (\S+)(?:\s.*)?$")


def ap_key(e):
    """(supplier, invoice) parsed from an AP/CD memo, or None."""
    m = SUPPLIER_INV.match(e.memo)
    return (m.group(1), m.group(2)) if m else None


def write_csv(path, rows, fields=None):
    if not rows:
        with open(path, "w", newline="", encoding="utf-8") as f:
            f.write("")
        return
    fields = fields or list(rows[0].keys())
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow(r)


def backfill_ids(E, C):
    """Fill empty Preparer ID / Approver ID from an unambiguous name in the staff directory (ledger formats differ)."""
    n = 0
    for e in E.values():
        for nm_attr, id_attr in (("preparer", "pid"), ("approver", "aid")):
            nm = getattr(e, nm_attr)
            if not getattr(e, id_attr) and nm and nm != "SYSTEM":
                cands = C.by_name.get(nm) or []
                if len(cands) == 1:
                    setattr(e, id_attr, cands[0]["Person ID"] if isinstance(cands[0], dict) else cands[0])
                    n += 1
    return n
