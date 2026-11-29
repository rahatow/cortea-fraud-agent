"""Fake AI backend for protocol tests (ai.mode "api", ai.provider "tests.fake_ai:Backend"). No network."""
import json

from cortea_fraud_agent.roles import _norm

CALLS = []
BLOCK = set()  # person ids the fake defender objects to


class Backend(object):
    def run_role(self, role, prompt, task):
        CALLS.append((role, task["case_id"]))
        m = task["material"]
        if role == "judge":
            ids = task["entry_ids"]
            return {"items": [{"entry_id": x, "verdict": "hold" if i == 0 and len(ids) > 1 else "buy", "reason": "fake"}
                              for i, x in enumerate(ids)]}
        if role == "reader":
            if task["case_id"].startswith("packets-") and not m["documents"]:
                return {"people": [], "next_requests": ["GJ-2025-0000002"]}
            if task["case_id"].startswith("packets-"):
                d = m["documents"][0]
                return {"people": [{"person_id": "p-00105", "verdict": "lead", "entry_ids": m["entries"][:1],
                                    "document_ids": [d["document_id"]], "quote": " ".join(_norm(d["text"]).split()[:4])}],
                        "next_requests": ["GJ-2025-0000002"]}
            return {"people": [], "next_requests": []}
        if role == "defender":
            if task["case_id"] in BLOCK:
                d = m["documents"][0]
                return {"verdict": "objection",
                        "objections": [{"text": "fake objection", "document_id": d["document_id"],
                                        "quote": " ".join(_norm(d["text"]).split()[:4])}]}
            return {"verdict": "no_objection", "objections": []}
        if role == "writer":
            if task["case_id"] == "p-00019":
                return json.dumps({"reasoning": "The person received 999,999.99 that is in no entry. " * 2,
                                   "document_ids": task["document_ids"]})
            keep = task["document_ids"] if task["case_id"] == "p-00105" else task["document_ids"][:1]
            return {"reasoning": "Rewritten by the fake writer. " + m["draft"]["reasoning"][:3000],
                    "document_ids": keep}
        raise ValueError(role)
