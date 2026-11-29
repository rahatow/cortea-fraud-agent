"""Optional AI module: OFF by default.

The core (detectors, benefit rule, PBC request choice, review gate, journal) never calls this module.
An audit firm that wants model help (for example OCR of scanned receipts or a draft narrative) can plug in
its own adapter, running on its own machine or in its own EU infrastructure, with a model it has chosen.
This package ships one optional client, Google Gemini (`--ai gemini`, see ai_gemini.py), and no keys.

Contract for an adapter:
    class MyAdapter(Adapter):
        name = "my-local-ocr"
        def extract_text(self, path): ...        # returns plain text of a document
        def draft_narrative(self, finding): ...  # returns a draft text; the auditor edits and approves it

Enable explicitly, never by default:
    CORTEA_AI_ADAPTER=my_package.my_module:MyAdapter python3 -m cortea_fraud_agent ...
Model output is a draft: it never names a beneficiary and never passes the review gate on its own.
"""
import importlib
import os


class Adapter(object):
    name = "disabled"
    enabled = False

    def extract_text(self, path):
        raise NotImplementedError("AI module is disabled. The core reads HTML, CSV and text PDF without AI.")

    def draft_narrative(self, finding):
        raise NotImplementedError("AI module is disabled. Findings carry their own evidence and checks.")


def load(name=None):
    """Return the adapter given by name ("gemini" or "module:Class") or CORTEA_AI_ADAPTER, else the disabled one."""
    spec = (name or os.environ.get("CORTEA_AI_ADAPTER", "")).strip()
    if not spec or spec == "none":
        return Adapter()
    if spec == "gemini":
        from .ai_gemini import GeminiAdapter
        obj = GeminiAdapter()
        obj.enabled = True
        return obj
    mod, _, cls = spec.partition(":")
    obj = getattr(importlib.import_module(mod), cls or "Adapter")()
    obj.enabled = True
    return obj
