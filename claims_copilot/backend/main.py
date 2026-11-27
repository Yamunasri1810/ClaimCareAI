import json
from pathlib import Path
from typing import Literal, Optional

import re
import uuid
from datetime import datetime
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

import db
from engine import analyze, tracker_state
from explain import llm_polish, patient_message, reviewer_explanation
from extract import extract, extract_uploaded

app = FastAPI(title="Cashless Claims Copilot")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
db.init()
ROOT = Path(__file__).parent
CLAIMS, UPLOADED, UPLOADS = ROOT / "data" / "claims", ROOT / "uploaded", ROOT / "uploads"


def packet(cid):
    for folder in (CLAIMS, UPLOADED):
        p = folder / f"{re.sub(r'[^A-Za-z0-9_-]', '', cid)}.json"
        if p.exists():
            return json.loads(p.read_text())
    raise HTTPException(404, "Unknown claim")


@app.get("/api/claims")
def claims():
    return db.list_claims()


@app.get("/api/claims/{cid}")
def claim(cid: str):
    c = db.get_claim(cid)
    if not c:
        raise HTTPException(404, "Unknown claim")
    pk = packet(cid)
    c["documents"], c["policy_record"], c["files"] = pk["documents"], pk["policy_record"], pk.get("files", [])
    return c


def process(cid, pk, ex, mode, live=False):
    pk["extracted"] = ex
    f = analyze(pk)
    st = tracker_state(f)
    en = patient_message(f, pk["patient"], "en")
    result = {**f, "extraction_mode": mode, "extracted": ex, "reviewer_explanation": reviewer_explanation(f),
              "patient_message": {"en": llm_polish(en) if live else en, "hi": patient_message(f, pk["patient"], "hi")}}
    for step in ("Document Check", "Coverage Review"):
        db.audit(cid, "AI Copilot", f"STAGE: {step}", f"extraction={mode}")
    db.audit(cid, "AI Copilot", "ANALYZED", f"{f['decision_label']} (confidence {f['confidence']:.0%})", f["decision"])
    db.set_state(cid, st, result)


@app.post("/api/claims/{cid}/analyze")
def run_analysis(cid: str, live: bool = False):
    pk = packet(cid)
    if pk.get("files"):  # uploaded claim: re-run rules on the extraction already read from the real files
        ex, mode = pk["extracted"], "uploaded documents (LLM)"
    else:
        ex, mode = extract(pk, live)
    process(cid, pk, ex, mode, live)
    return db.get_claim(cid)


ALLOWED = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".txt": "text/plain"}


@app.post("/api/claims/upload")
def upload(files: list[UploadFile] = File(...), policy_no: str = Form(""), policy_start_date: str = Form(...), sum_insured: float = Form(500000)):
    try:
        datetime.strptime(policy_start_date, "%Y-%m-%d")
    except ValueError:
        raise HTTPException(400, "Policy start date must be YYYY-MM-DD")
    if not files or len(files) > 10:
        raise HTTPException(400, "Upload between 1 and 10 files")
    cid = "CLM-U" + uuid.uuid4().hex[:5].upper()
    folder = UPLOADS / cid
    folder.mkdir(parents=True, exist_ok=True)
    raw = []
    for f in files:
        name = re.sub(r"[^A-Za-z0-9._-]", "_", Path(f.filename or "file").name)
        ext = Path(name).suffix.lower()
        if ext not in ALLOWED:
            raise HTTPException(400, f"{name}: unsupported type. Use PDF, PNG, JPG, WEBP or TXT")
        data = f.file.read()
        if len(data) > 10 * 1024 * 1024:
            raise HTTPException(400, f"{name} is larger than 10 MB")
        (folder / name).write_bytes(data)
        raw.append((name, ALLOWED[ext], data))
    try:
        docs, ex = extract_uploaded(raw)
    except Exception as e:
        raise HTTPException(502, str(e))
    types = {d["file"]: d["doc_type"] for d in docs}
    pk = {"id": cid, "scenario": "Uploaded by hospital", "patient": ex["patient_name"]["value"] or "Unknown patient",
          "hospital": ex["hospital"]["value"] or "Unknown hospital",
          "policy_record": {"policy_no": policy_no or ex["policy_no"]["value"] or "", "start_date": policy_start_date, "sum_insured": sum_insured},
          "files": [{"name": n, "doc_type": types.get(n, "other")} for n, _, _ in raw],
          "documents": {f"{types.get(n, 'other')}: {n}": f"[uploaded file] {n}" for n, _, _ in raw},
          "documents_found": sorted({t for t in types.values() if t not in ("other", "policy_document")}), "extracted": ex}
    (UPLOADED / f"{cid}.json").write_text(json.dumps(pk, indent=1))
    db.register(pk)
    db.audit(cid, "Hospital", "UPLOADED", f"{len(raw)} file(s)")
    process(cid, pk, ex, "uploaded documents (LLM)")
    return claim(cid)


@app.get("/api/files/{cid}/{name}")
def get_file(cid: str, name: str):
    p = UPLOADS / re.sub(r"[^A-Za-z0-9_-]", "", cid) / Path(name).name
    if not p.exists():
        raise HTTPException(404, "File not found")
    return FileResponse(p)


class Action(BaseModel):
    action: Literal["approve", "query", "reject"]
    comment: str = ""
    reviewer: str = "Reviewer A"


@app.post("/api/claims/{cid}/action")
def act(cid: str, a: Action):
    c = db.get_claim(cid)
    if not c or not c["analysis"]:
        raise HTTPException(400, "Run the AI analysis first")
    if a.action in ("query", "reject") and not a.comment.strip():
        raise HTTPException(400, "A comment is required to query or reject a claim")
    new = {"approve": {"stage": "Approved", "owner": "Insurer", "pending_action": "Process settlement payout", "delay_reason": "None"},
           "query": {"stage": "Query Raised", "owner": "Hospital", "pending_action": a.comment, "delay_reason": "Reviewer query"},
           "reject": {"stage": "Rejected", "owner": "Insurer", "pending_action": "Closed - notify patient and hospital", "delay_reason": a.comment}}[a.action]
    db.audit(cid, a.reviewer, a.action.upper(), a.comment, c["analysis"]["decision"])
    db.set_state(cid, new)
    return db.get_claim(cid)


class Ask(BaseModel):
    claim_id: str
    question: str = ""
    lang: Literal["en", "hi"] = "en"


@app.post("/api/ask")
def ask(q: Ask):
    c = db.get_claim(q.claim_id)
    if not c:
        raise HTTPException(404, "Unknown claim")
    if q.lang == "hi":
        return {"answer": f"आपका क्लेम अभी {c['owner']} के पास है (चरण: {c['stage']})। लंबित कार्य: {c['pending_action']}। देरी का कारण: {c['delay_reason']}।"}
    return {"answer": f"Your claim is with the {c['owner']} (stage: {c['stage']}). Pending: {c['pending_action']}. Reason for delay: {c['delay_reason']}."}


@app.post("/api/reset")
def reset():
    db.init(reset=True)
    return {"ok": True}
