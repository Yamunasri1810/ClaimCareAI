"""Extraction agent. Live mode calls an LLM on the raw document text; default mode uses the cached extraction
so the demo never depends on Wi-Fi."""
import json
import os
import re

FIELDS = ["patient_name", "age", "policy_no", "hospital", "admission_date", "discharge_date", "diagnosis", "procedure", "doctor",
          "room_type", "room_rate_per_day", "total_amount", "bill_items", "bill_patient_name", "bill_admission_date", "eyes_treated"]
PROMPT = """Extract fields from this hospital claim packet. Return ONLY JSON (no prose, no code fences) shaped as
{{"<field>": {{"value": <value or null>, "confidence": <0..1>}}}} for these fields: {fields}.
bill_items is a list of {{item, qty, unit_price, amount, date}} (date = admission date if not shown).
bill_patient_name and bill_admission_date must be read from the BILL only; patient_name and admission_date from the discharge summary.
Dates as YYYY-MM-DD. Use null and confidence 0 if absent. Lower the confidence for illegible or guessed text.

{docs}"""


def _parse(text):
    return json.loads(re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip())


def _llm(claim):
    import anthropic
    docs = "\n\n".join(f"=== {k} ===\n{v}" for k, v in claim["documents"].items())
    client, last = anthropic.Anthropic(), None
    for _ in range(2):  # retry once on bad JSON
        r = client.messages.create(model=os.getenv("CLAIMS_MODEL", "claude-sonnet-5-5"), max_tokens=3000,
                                   messages=[{"role": "user", "content": PROMPT.format(fields=", ".join(FIELDS), docs=docs)}])
        try:
            data = _parse(r.content[0].text)
            return {k: data.get(k, {"value": None, "confidence": 0}) for k in FIELDS}
        except Exception as e:
            last = e
    raise last


def extract(claim, live=False):
    if live and os.getenv("ANTHROPIC_API_KEY"):
        try:
            return _llm(claim), "live LLM"
        except Exception as e:
            print("live extraction failed, using cache:", e)
    return claim["extracted"], "cached"


# ================= REAL UPLOADS =================
import base64
import mimetypes

DOC_TYPES = ["pre_auth_form", "id_proof", "doctor_note", "investigation_reports", "discharge_summary", "itemized_bill", "policy_document", "other"]
UPLOAD_PROMPT = """You are reading the files of a hospital cashless-claim packet (bills, discharge summary, prescriptions, reports, ID, forms).
Return ONLY JSON (no prose, no code fences) shaped as:
{{"documents": [{{"file": "<filename>", "doc_type": "<one of {types}>"}}],
  "fields": {{"<field>": {{"value": <value or null>, "confidence": <0..1>}}}}}}
Fields: {fields}.
Rules:
- patient_name, admission_date, discharge_date, diagnosis, procedure, doctor come from the discharge summary (fall back to the doctor's note).
- bill_patient_name and bill_admission_date must be read from the BILL only.
- bill_items is a list of {{item, qty, unit_price, amount, date}} copied line by line from the itemized bill (date = admission date if not shown).
- room_rate_per_day = the per-day room charge on the bill. total_amount = the bill's printed grand total.
- eyes_treated = number of eyes operated (cataract only), else null.
- Dates as YYYY-MM-DD. Numbers as plain numbers. Use null and confidence 0 if a field is absent.
- Never guess: if text is illegible or you are unsure, give a low confidence (below 0.6).
"""


def _num(x):
    try:
        return float(str(x).replace(",", "").replace("Rs", "").replace("\u20b9", "").strip())
    except Exception:
        return None


def _wrap(x):
    if isinstance(x, dict) and "value" in x:
        c = _num(x.get("confidence"))
        return {"value": x["value"], "confidence": max(0.0, min(1.0, c if c is not None else 0.5))}
    return {"value": x, "confidence": 0.5}


def _clean(fields):
    out = {k: _wrap(fields.get(k)) for k in FIELDS}
    for k in ("age", "room_rate_per_day", "total_amount", "eyes_treated"):
        if out[k]["value"] is not None:
            n = _num(out[k]["value"])
            out[k]["value"] = n if n is None or k != "age" and k != "eyes_treated" else int(n)
    adm = out["admission_date"]["value"]
    items, clean = out["bill_items"]["value"], []
    for it in (items if isinstance(items, list) else []):
        try:
            q = _num(it.get("qty")) or 1
            u, a = _num(it.get("unit_price")), _num(it.get("amount"))
            a = a if a is not None else q * (u or 0)
            u = u if u is not None else a / q
            clean.append({"item": str(it.get("item", "")), "qty": q, "unit_price": u, "amount": a, "date": it.get("date") or adm})
        except Exception:
            continue
    out["bill_items"]["value"] = clean or None
    return out


def extract_uploaded(files):
    """files = [(filename, mime, bytes)]. Uses local extraction by default."""
    if not os.getenv("ANTHROPIC_API_KEY"):
        return _extract_locally(files)

    try:
        import anthropic
    except Exception:
        return _extract_locally(files)

    content = []
    for i, (name, mime, data) in enumerate(files, 1):
        content.append({"type": "text", "text": f"FILE {i}: {name}"})
        b64 = base64.standard_b64encode(data).decode()
        if mime == "application/pdf":
            content.append({"type": "document", "source": {"type": "base64", "media_type": "application/pdf", "data": b64}})
        elif mime.startswith("image/"):
            content.append({"type": "image", "source": {"type": "base64", "media_type": mime, "data": b64}})
        else:
            content.append({"type": "text", "text": data.decode("utf-8", "ignore")})
    content.append({"type": "text", "text": UPLOAD_PROMPT.format(types=", ".join(DOC_TYPES), fields=", ".join(FIELDS))})
    client, last = anthropic.Anthropic(), None
    try:
        for _ in range(2):
            r = client.messages.create(model=os.getenv("CLAIMS_MODEL", "claude-sonnet-5-5"), max_tokens=4000,
                                       messages=[{"role": "user", "content": content}])
            try:
                data = _parse(r.content[0].text)
                docs = [{"file": d.get("file"), "doc_type": d.get("doc_type") if d.get("doc_type") in DOC_TYPES else "other"}
                        for d in data.get("documents", [])]
                return docs, _clean(data.get("fields", {}))
            except Exception as e:
                last = e
    except Exception:
        pass
    print("Anthropic extraction failed, using local extraction:", last)
    return _extract_locally(files)


def _pdf_text(data):
    """Best-effort extraction for text-based PDFs; scanned PDFs remain low-confidence."""
    try:
        from pypdf import PdfReader
        from io import BytesIO
        reader = PdfReader(BytesIO(data))
        return "\n".join((page.extract_text() or "") for page in reader.pages)
    except Exception:
        return ""


def _find(pattern, text, default=None):
    m = re.search(pattern, text, flags=re.I | re.M)
    return m.group(1).strip() if m else default


def _extract_locally(files):
    """Extract text locally when an API key is unavailable.
    It is intentionally conservative: missing or unreadable fields get low confidence,
    and PDF/image/OCR limitations are handled by the rules engine rather than guessed.
    """
    texts, docs = [], []
    for name, mime, data in files:
        lower_name = name.lower()
        if mime == "text/plain":
            text = data.decode("utf-8", "ignore")
        elif mime == "application/pdf":
            text = _pdf_text(data)
        else:
            text = ""
        texts.append(f"=== {name} ===\n{text}")

        name_hint = lower_name
        if any(word in name_hint for word in ("bill", "invoice", "itemized")):
            doc_type = "itemized_bill"
        elif any(word in name_hint for word in ("discharge", "summary")):
            doc_type = "discharge_summary"
        elif any(word in name_hint for word in ("doctor", "note", "prescription")):
            doc_type = "doctor_note"
        elif any(word in name_hint for word in ("lab", "report", "investigation", "xray", "scan")):
            doc_type = "investigation_reports"
        elif any(word in name_hint for word in ("policy", "insurance")):
            doc_type = "policy_document"
        elif any(word in name_hint for word in ("id", "aadhaar", "pan", "passport")):
            doc_type = "id_proof"
        elif any(word in name_hint for word in ("pre", "auth", "approval")):
            doc_type = "pre_auth_form"
        else:
            doc_type = "other"
        docs.append({"file": name, "doc_type": doc_type})

    text = "\n".join(texts)

    def field(value, confidence):
        return {"value": value, "confidence": confidence}

    patient = (_find(r"(?:Patient|Patient Name)\s*[:\-]\s*(.+)", text)
               or _find(r"Name\s*[:\-]\s*(.+)", text))
    age = _find(r"Age\s*[:\-]\s*(\d+)", text)
    policy_no = _find(r"(?:Policy(?: No\.?| Number)?|Policy)\s*[:\-]\s*([A-Za-z0-9_-]+)", text)
    hospital = _find(r"(?:Hospital|Hospital Name)\s*[:\-]\s*(.+)", text)
    admission = _find(r"(?:Admitted|Admission(?: Date)?|DOA)\s*[:\-]\s*(\d{4}-\d{2}-\d{2}|\d{1,2}[/-]\d{1,2}[/-]\d{2,4})", text)
    discharge = _find(r"(?:Discharged|Discharge(?: Date)?|DOD)\s*[:\-]\s*(\d{4}-\d{2}-\d{2}|\d{1,2}[/-]\d{1,2}[/-]\d{2,4})", text)
    diagnosis = _find(r"(?:Diagnosis|Impression)\s*[:\-]\s*(.+)", text)
    procedure = _find(r"(?:Procedure|Planned procedure|Surgery)\s*[:\-]\s*(.+)", text)
    doctor = _find(r"(?:Dr\.\s*)?([A-Z][a-z]+(?:\s+[A-Z][a-z]+)+)", text)
    room_rate = _find(r"(?:Room (?:Rate|Charges?)|Room rent)[^\d]*(\d[\d,]*)", text)
    total = _find(r"(?:Grand\s*)?TOTAL\s*[:\-]?\s*(?:Rs\.?)?\s*(\d[\d,]*)", text)

    items = []
    for line in text.splitlines():
        m = re.search(r"(.+?)\s*x\s*(\d+(?:\.\d+)?)\s*@\s*(?:Rs\.?)?\s*([\d,]+(?:\.\d+)?)\s*=\s*(?:Rs\.?)?\s*([\d,]+(?:\.\d+)?)", line, re.I)
        if m:
            qty = _num(m.group(2))
            unit = _num(m.group(3))
            amount = _num(m.group(4))
            items.append({"item": m.group(1).strip(), "qty": qty, "unit_price": unit,
                          "amount": amount, "date": admission})

    def confidence(value):
        return 0.75 if value else 0.0

    fields = {
        "patient_name": field(patient, confidence(patient)),
        "age": field(int(age) if age and age.isdigit() else None, confidence(age)),
        "policy_no": field(policy_no, confidence(policy_no)),
        "hospital": field(hospital, confidence(hospital)),
        "admission_date": field(admission, confidence(admission)),
        "discharge_date": field(discharge, confidence(discharge)),
        "diagnosis": field(diagnosis, confidence(diagnosis)),
        "procedure": field(procedure, confidence(procedure)),
        "doctor": field(doctor, confidence(doctor)),
        "room_type": field(None, 0.0),
        "room_rate_per_day": field(_num(room_rate) if room_rate else None, confidence(room_rate)),
        "total_amount": field(_num(total) if total else None, confidence(total)),
        "bill_items": field(items or None, 0.75 if items else 0.0),
        "bill_patient_name": field(patient, confidence(patient)),
        "bill_admission_date": field(admission, confidence(admission)),
        "eyes_treated": field(None, 0.0),
    }
    return docs, _clean(fields)
