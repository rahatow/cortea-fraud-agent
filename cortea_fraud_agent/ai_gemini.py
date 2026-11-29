"""Optional Google Gemini document reader (off by default).

    python3 -m cortea_fraud_agent entities --pbc P --records R --out O --ai gemini

Reads scans and photos (JPG, PNG, image-only PDF) that the core cannot read, through the Gemini Interactions REST API
with `store: false`, so the provider keeps no copy. Standard library only (urllib). The key is the audit firm's or the
client's own and comes only from the environment (GEMINI_API_KEY, fallback GOOGLE_API_KEY); model: GEMINI_MODEL.
Only the documents it reads are sent. The result is a draft reading: it is shown as AI-read evidence, it never names
a beneficiary, and it never passes the review gate on its own.
"""
import base64
import json
import os
import re
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional

from .ai_adapter import Adapter

DEFAULT_MODEL = "gemini-4-hydrogen"
DEFAULT_API_URL = "https://generativelanguage.googleapis.com/v1beta/interactions"
DEFAULT_TIMEOUT = 60

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_MISSING_KEY = 2

PROVIDER_NAME = "gemini"

EXPECTED_KEYS = (
    "amount",
    "currency",
    "date",
    "vendor",
    "receipt_no",
    "names",
    "accounts",
    "quotes",
)

MIME_TYPE_MAP = {
    ".pdf": ("document", "application/pdf"),
    ".jpg": ("image", "image/jpeg"),
    ".jpeg": ("image", "image/jpeg"),
    ".png": ("image", "image/png"),
    ".html": ("document", "text/html"),
    ".htm": ("document", "text/html"),
    ".csv": ("document", "text/csv"),
    ".txt": ("document", "text/plain"),
}

RESPONSE_JSON_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "amount": {"type": ["number", "null"]},
        "currency": {"type": ["string", "null"]},
        "date": {"type": ["string", "null"]},
        "vendor": {"type": ["string", "null"]},
        "receipt_no": {"type": ["string", "null"]},
        "names": {"type": "array", "items": {"type": "string"}},
        "accounts": {"type": "array", "items": {"type": "string"}},
        "quotes": {"type": "array", "items": {"type": "string"}},
    },
    "required": [
        "amount",
        "currency",
        "date",
        "vendor",
        "receipt_no",
        "names",
        "accounts",
        "quotes",
    ],
}

EXTRACTION_PROMPT = """\
Extract structured forensic audit data from this receipt or document and return ONLY a single valid JSON object (no markdown fences, no commentary) with exactly these keys:
- "amount": number or null (final total amount paid/invoiced, as a JSON number without currency symbol)
- "currency": string or null (ISO 4217 code like "USD", "EUR", "GBP" if determinable, else printed symbol/text)
- "date": string or null (transaction/invoice date in YYYY-MM-DD format if determinable, else as printed)
- "vendor": string or null (vendor, merchant, or counterparty name)
- "receipt_no": string or null (receipt, invoice, check, voucher, or order number)
- "names": array of strings (all person names: employee, customer, cardholder, approver, recipient, signer; empty list if none)
- "accounts": array of strings (card last-4, account numbers, IBANs, GL/cost-center codes, authorization/reference IDs; empty list if none)
- "quotes": array of strings (short verbatim quotes from the document evidencing totals, dates, names, account/reference IDs, or anomalies; empty list if none)

Be exact with numbers, dates, and verbatim quotes. Do not invent values not present in the document.
"""


class MissingApiKeyError(RuntimeError):
    """Raised when neither GEMINI_API_KEY nor GOOGLE_API_KEY is configured."""


class AdapterDisabledError(RuntimeError):
    """Raised when analyze_document is called without explicitly enabling it."""


def resolve_api_key(env: Optional[Dict[str, str]] = None) -> str:
    """Read GEMINI_API_KEY (fallback: GOOGLE_API_KEY) from environment.

    Never prints or includes the key value in error messages.
    """
    source = os.environ if env is None else env
    key = (source.get("GEMINI_API_KEY") or source.get("GOOGLE_API_KEY") or "").strip()
    if not key:
        raise MissingApiKeyError(
            "GEMINI_API_KEY is not set. Optional Gemini document reader is "
            "disabled by default; export GEMINI_API_KEY=... to enable --ai gemini."
        )
    return key


def resolve_model(model: Optional[str] = None, env: Optional[Dict[str, str]] = None) -> str:
    """Resolve Gemini model name from explicit flag, GEMINI_MODEL env, or default."""
    if model and model.strip():
        return model.strip()
    source = os.environ if env is None else env
    env_model = (source.get("GEMINI_MODEL") or "").strip()
    return env_model or DEFAULT_MODEL


def build_media_block(file_path: str) -> Dict[str, Any]:
    """Build an Interactions API inline base64 content block for a local file."""
    if not os.path.isfile(file_path):
        raise FileNotFoundError("File not found: {}".format(file_path))

    ext = os.path.splitext(file_path)[1].lower()
    if ext not in MIME_TYPE_MAP:
        supported = ", ".join(sorted(MIME_TYPE_MAP.keys()))
        raise ValueError(
            "Unsupported file extension: {} (supported: {})".format(ext or "<none>", supported)
        )

    block_type, mime_type = MIME_TYPE_MAP[ext]
    with open(file_path, "rb") as fh:
        raw_bytes = fh.read()
    b64_data = base64.b64encode(raw_bytes).decode("ascii")

    return {
        "type": block_type,
        "data": b64_data,
        "mime_type": mime_type,
    }


def build_request_payload(
    file_path: str,
    model: str = DEFAULT_MODEL,
    prompt: str = EXTRACTION_PROMPT,
) -> Dict[str, Any]:
    """Build a Gemini Interactions REST API request body with store=False."""
    media_block = build_media_block(file_path)
    return {
        "model": model,
        "store": False,
        "input": [
            media_block,
            {
                "type": "text",
                "text": prompt,
            },
        ],
        "response_format": {
            "type": "text",
            "mime_type": "application/json",
            "schema": RESPONSE_JSON_SCHEMA,
        },
    }


def extract_text_from_response(response_data: Dict[str, Any]) -> str:
    """Extract model text from a Gemini Interactions REST API response.

    Primary format (current Interactions API):
      response["steps"] -> items with type == "model_output" -> content[] -> type == "text"
    Fallbacks:
      - response["outputs"] (legacy Interactions API)
      - response["candidates"] (classic generateContent API)
    """
    text_parts: List[str] = []

    steps = response_data.get("steps")
    if isinstance(steps, list):
        for step in steps:
            if not isinstance(step, dict):
                continue
            step_type = step.get("type")
            if step_type is not None and step_type != "model_output":
                continue
            content = step.get("content")
            if isinstance(content, list):
                for part in content:
                    if isinstance(part, dict) and isinstance(part.get("text"), str):
                        if part.get("type") in (None, "text"):
                            text_parts.append(part["text"])
            elif isinstance(step.get("text"), str):
                text_parts.append(step["text"])

    if not text_parts:
        outputs = response_data.get("outputs")
        if isinstance(outputs, list):
            for part in outputs:
                if isinstance(part, dict) and isinstance(part.get("text"), str):
                    if part.get("type") in (None, "text"):
                        text_parts.append(part["text"])

    if not text_parts:
        candidates = response_data.get("candidates")
        if isinstance(candidates, list):
            for cand in candidates:
                if not isinstance(cand, dict):
                    continue
                parts = cand.get("content", {}).get("parts", [])
                if isinstance(parts, list):
                    for part in parts:
                        if isinstance(part, dict) and isinstance(part.get("text"), str):
                            text_parts.append(part["text"])

    return "\n".join(text_parts).strip()


def _normalize_string_list(value: Any) -> List[str]:
    if isinstance(value, list):
        return [str(item) for item in value if item is not None]
    if isinstance(value, str) and value.strip():
        return [value.strip()]
    return []


def extract_json_object(
    text: str,
    source_file: str,
    model: str,
) -> Dict[str, Any]:
    """Parse structured JSON from model text (stripping optional ```json fences)."""
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\s*```$", "", cleaned)

    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
        if not match:
            raise ValueError(
                "Model response did not contain valid JSON: {}".format(text[:500])
            )
        parsed = json.loads(match.group(0))

    if not isinstance(parsed, dict):
        raise ValueError("Expected JSON object, got {}".format(type(parsed).__name__))

    vendor_val = parsed.get("vendor")
    if vendor_val is None and "merchant" in parsed:
        vendor_val = parsed.get("merchant")

    result: Dict[str, Any] = {
        "amount": parsed.get("amount"),
        "currency": parsed.get("currency"),
        "date": parsed.get("date"),
        "vendor": vendor_val,
        "receipt_no": parsed.get("receipt_no"),
        "names": _normalize_string_list(parsed.get("names")),
        "accounts": _normalize_string_list(parsed.get("accounts")),
        "quotes": _normalize_string_list(parsed.get("quotes")),
        "source_file": source_file,
        "model": model,
        "provider": PROVIDER_NAME,
    }
    return result


def analyze_document(
    file_path: str,
    enabled: bool = False,
    model: Optional[str] = None,
    timeout: int = DEFAULT_TIMEOUT,
    api_url: Optional[str] = None,
    env: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """Analyze a receipt/document via Gemini Interactions REST API.

    Disabled by default: callers MUST pass `enabled=True` explicitly.
    """
    if not enabled:
        raise AdapterDisabledError(
            "Optional Gemini document reader is disabled by default; "
            "pass enabled=True or invoke via CLI / --ai gemini to enable."
        )

    api_key = resolve_api_key(env=env)
    resolved_model = resolve_model(model=model, env=env)
    from .netguard import http_url
    target_url = http_url(
        api_url
        or (os.environ if env is None else env).get("GEMINI_API_URL")
        or DEFAULT_API_URL
    )

    payload = build_request_payload(
        file_path=file_path,
        model=resolved_model,
    )
    body_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    req = urllib.request.Request(
        url=target_url,
        data=body_bytes,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": api_key,
        },
    )

    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            resp_bytes = resp.read()
    except urllib.error.HTTPError as exc:
        err_body = ""
        try:
            err_body = exc.read().decode("utf-8", errors="replace").strip()
        except Exception:
            err_body = ""
        raise RuntimeError(
            "Gemini API HTTP {} error: {}".format(exc.code, err_body[:500] or exc.reason)
        )
    except urllib.error.URLError as exc:
        raise RuntimeError("Gemini API connection error: {}".format(exc.reason))

    try:
        response_data = json.loads(resp_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeError("Invalid JSON response from Gemini API: {}".format(exc))

    raw_text = extract_text_from_response(response_data)
    if not raw_text:
        raise RuntimeError("Empty text response from Gemini Interactions API")

    return extract_json_object(
        text=raw_text,
        source_file=file_path,
        model=resolved_model,
    )


class GeminiAdapter(Adapter):
    name = PROVIDER_NAME

    def __init__(self, model=None, env=None):
        resolve_api_key(env)  # fail early, without printing the key
        self.model = resolve_model(model, env)
        self.env = env

    def read_document(self, path):
        return analyze_document(path, enabled=True, model=self.model, env=self.env)

    def extract_text(self, path):
        return "\n".join(self.read_document(path).get("quotes") or [])
