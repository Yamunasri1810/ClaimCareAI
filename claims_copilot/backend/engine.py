"""Deterministic rule engine. No LLM here: every result is reproducible and cites a real clause."""
import json
import difflib
from datetime import datetime
from pathlib import Path

D = Path(__file__).parent / "data"
POLICY = json.loads((D / "policy.json").read_text())
GUIDE = json.loads((D / "guidelines.json").read_text())
PRICES = json.loads((D / "prices.json").read_text())


def cite(*ids):
    return [{"clause_id": i, "text": POLICY["clauses"][i]} for i in ids]


def _d(s):
    try:
        return datetime.strptime(s, "%Y-%m-%d").date()
    except Exception:
        return None


def val(ex, k):
    return (ex.get(k) or {}).get("value")


def inr(x):
    return f"Rs {x:,.0f}"


def _text(ex):
    return f"{val(ex, 'procedure') or ''} {val(ex, 'diagnosis') or ''}".lower()


# ---------- 1. completeness ----------
def check_completeness(found):
    missing = [d for d in POLICY["required_documents"] if d not in found]
    labels = [POLICY["document_labels"][m] for m in missing]
    return {"check": "Document completeness", "status": "fail" if missing else "pass", "missing": missing, "missing_labels": labels,
            "reason": ("Missing: " + ", ".join(labels)) if missing else "All 6 required documents are present.", "citations": cite("7.1")}


# ---------- 2. coverage ----------
def check_network(ex):
    h = (val(ex, "hospital") or "").split(",")[0].strip().lower()
    ok = h in [n.lower() for n in POLICY["network_hospitals"]]
    return {"check": "Network hospital", "status": "pass" if ok else "fail", "citations": cite("6.1"),
            "reason": f"{val(ex, 'hospital')} is {'a network hospital' if ok else 'NOT in the network list; cashless is not available'}."}


def check_initial_waiting(ex, pr):
    adm, start = _d(val(ex, "admission_date")), _d(pr["start_date"])
    if not adm:
        return {"check": "Initial waiting period", "status": "warn", "citations": cite("3.1"), "reason": "Admission date could not be read."}
    days = (adm - start).days
    accident = any(w in _text(ex) for w in ("accident", "injury", "fracture", "trauma"))
    bad = days < POLICY["initial_waiting_days"] and not accident
    return {"check": "Initial waiting period", "status": "fail" if bad else "pass", "citations": cite("3.1"),
            "reason": f"Policy started {start}, admitted {adm} = day {days}. " + ("Within the 30-day waiting period." if bad else "Waiting period completed (or accident).")}


def check_specific_waiting(ex, pr):
    adm, start = _d(val(ex, "admission_date")), _d(pr["start_date"])
    for key, months in POLICY["specific_waiting_months"].items():
        if key in _text(ex) and adm:
            elapsed = (adm - start).days / 30.44
            bad = elapsed < months
            return {"check": "Specific waiting period", "status": "fail" if bad else "pass", "citations": cite("3.2"),
                    "reason": f"{key.title()} has a {months}-month waiting period; {elapsed:.1f} months have passed."}
    return {"check": "Specific waiting period", "status": "pass", "citations": cite("3.2"), "reason": "Procedure has no specific waiting period."}


def check_exclusions(ex):
    t = _text(ex)
    for rule in POLICY["exclusions"]:
        if any(k in t for k in rule["keywords"]):
            return {"check": "Exclusions", "status": "fail", "citations": cite(rule["clause"]),
                    "reason": f"Treatment appears to be {rule['label']}, which is excluded."}
    return {"check": "Exclusions", "status": "pass", "citations": cite("4.1"), "reason": "No excluded treatment detected."}


def check_room_rent(ex, pr):
    rate, limit = val(ex, "room_rate_per_day"), POLICY["room_rent_pct"] * pr["sum_insured"]
    if rate and rate > limit:
        return {"check": "Room rent limit", "status": "warn", "limit": limit, "rate": rate, "citations": cite("5.1", "8.1"),
                "reason": f"Room rent {inr(rate)}/day exceeds the limit {inr(limit)}/day (1% of sum insured {inr(pr['sum_insured'])}). Proportional deduction applies."}
    return {"check": "Room rent limit", "status": "pass", "citations": cite("5.1"),
            "reason": f"Room rent {inr(rate or 0)}/day is within the limit {inr(limit)}/day."}


def check_sublimit(ex, claimed):
    for key, sl in POLICY["sublimits"].items():
        if key in _text(ex):
            eyes = val(ex, "eyes_treated") or 1
            cap = sl["amount"] * eyes
            if claimed > cap:
                return {"check": "Sub-limit", "status": "warn", "cap": cap, "citations": cite(sl["clause"]),
                        "reason": f"Claimed {inr(claimed)} exceeds the {key} sub-limit of {inr(cap)} ({eyes} eye)."}
            return {"check": "Sub-limit", "status": "pass", "citations": cite(sl["clause"]), "reason": "Within sub-limit."}
    return {"check": "Sub-limit", "status": "pass", "citations": [], "reason": "No sub-limit applies to this procedure."}


# ---------- 3. length of stay ----------
def find_guideline(ex):
    t = _text(ex)
    return next((g for g in GUIDE["procedures"] if any(a in t for a in g["aliases"])), None)


def check_los(ex):
    g, adm, dis = find_guideline(ex), _d(val(ex, "admission_date")), _d(val(ex, "discharge_date"))
    if not g or not adm or not dis:
        return {"check": "Length of stay", "status": "info", "reason": "No guideline match or dates unreadable; not validated.", "guideline": None}
    days = (dis - adm).days
    st = "flag" if days > g["max_los"] else "warn" if days > g["expected_los"] else "pass"
    msg = {"flag": f"Stay of {days} days exceeds the maximum justified {g['max_los']} days.",
           "warn": f"Stay of {days} days is above the expected {g['expected_los']} days (max {g['max_los']}).",
           "pass": f"Stay of {days} days is within the guideline ({g['expected_los']} expected, {g['max_los']} max)."}[st]
    return {"check": "Length of stay", "status": st, "days": days, "reason": f"{g['name']}: {msg}",
            "guideline": {"id": g["id"], "name": g["name"], "expected": g["expected_los"], "max": g["max_los"], "source": GUIDE["source"]}}


# ---------- 4. billing audit ----------
def audit_billing(ex):
    items, flags = val(ex, "bill_items") or [], []
    seen = {}
    for it in items:
        seen.setdefault((it["item"].lower(), it.get("date"), it["amount"]), []).append(it)
    for (name, _, amt), v in seen.items():
        if len(v) > 1:
            flags.append({"type": "Duplicate line", "severity": "high", "item": v[0]["item"], "amount": amt * (len(v) - 1),
                          "detail": f"'{v[0]['item']}' appears {len(v)} times with the same date and amount ({inr(amt)})."})
    for it in items:
        low = it["item"].lower()
        for key, (lo, hi) in PRICES["items"].items():
            if key in low:
                if it["unit_price"] > hi * PRICES["tolerance"]:
                    flags.append({"type": "Inflated charge", "severity": "high", "item": it["item"], "amount": (it["unit_price"] - hi) * it["qty"],
                                  "detail": f"'{it['item']}' charged {inr(it['unit_price'])} per unit; reference range is {inr(lo)}-{inr(hi)}."})
                break
    s, tot = sum(i["amount"] for i in items), val(ex, "total_amount")
    if tot is not None and abs(s - tot) > 1:
        flags.append({"type": "Total mismatch", "severity": "medium", "item": "Bill total", "amount": 0,
                      "detail": f"Line items add up to {inr(s)} but the bill total reads {inr(tot)}."})
    pn, bn = val(ex, "patient_name") or "", val(ex, "bill_patient_name") or ""
    if pn and bn and pn.lower() != bn.lower():
        r = difflib.SequenceMatcher(None, pn.lower(), bn.lower()).ratio()
        flags.append({"type": "Name mismatch", "severity": "medium", "item": "Patient name", "amount": 0,
                      "detail": f"Discharge summary says '{pn}', bill says '{bn}' (similarity {r:.0%})."})
    if val(ex, "admission_date") and val(ex, "bill_admission_date") and val(ex, "admission_date") != val(ex, "bill_admission_date"):
        flags.append({"type": "Date mismatch", "severity": "medium", "item": "Admission date", "amount": 0,
                      "detail": f"Discharge summary says {val(ex, 'admission_date')}, bill says {val(ex, 'bill_admission_date')}."})
    g = find_guideline(ex)
    for it in items:
        if g and any(k in it["item"].lower() for k in PRICES["unrelated"].get(g["key"], [])):
            flags.append({"type": "Unrelated item", "severity": "high", "item": it["item"], "amount": it["amount"],
                          "detail": f"'{it['item']}' is unrelated to {g['name']}."})
    return flags


# ---------- 5. money ----------
def compute_financials(ex, cov, billing):
    items = val(ex, "bill_items") or []
    claimed = sum(i["amount"] for i in items) or (val(ex, "total_amount") or 0)
    payable, deductions = claimed, []
    room = next(c for c in cov if c["check"] == "Room rent limit")
    if room["status"] == "warn":
        d = round(payable * (1 - room["limit"] / room["rate"]))
        deductions.append({"label": "Room rent above limit (proportional reduction)", "amount": d, "clause_id": "5.1 / 8.1"})
        payable -= d
    sub = next(c for c in cov if c["check"] == "Sub-limit")
    if sub["status"] == "warn" and payable > sub["cap"]:
        d = payable - sub["cap"]
        deductions.append({"label": "Cataract sub-limit", "amount": d, "clause_id": "5.2"})
        payable -= d
    queried = sum(f["amount"] for f in billing if f["type"] in ("Duplicate line", "Inflated charge", "Unrelated item"))
    return {"claimed": claimed, "deductions": deductions, "estimated_payable": payable, "patient_owes": claimed - payable, "queried_amount": queried}


# ---------- 6. confidence + router ----------
LABELS = {"READY": "Ready for auto-submission", "HUMAN_REVIEW": "Needs human review",
          "QUERY_HOSPITAL": "Query hospital for missing documents", "RECOMMEND_REJECT": "Recommend reject - needs human confirmation"}


def analyze(claim):
    ex, pr = claim["extracted"], claim["policy_record"]
    comp = check_completeness(claim["documents_found"])
    claimed = sum(i["amount"] for i in (val(ex, "bill_items") or []))
    cov = [check_network(ex), check_initial_waiting(ex, pr), check_specific_waiting(ex, pr), check_exclusions(ex), check_room_rent(ex, pr), check_sublimit(ex, claimed)]
    los, billing = check_los(ex), audit_billing(ex)
    fin = compute_financials(ex, cov, billing)
    hard = [c for c in cov if c["status"] == "fail"]
    soft = sum(c["status"] == "warn" for c in cov) + len(billing) + (los["status"] in ("warn", "flag"))
    confs = [f["confidence"] for f in ex.values() if f.get("value") is not None and f.get("confidence") is not None]
    confidence = round((min(confs) if confs else 0) * max(0.0, 1 - 0.15 * soft), 2)
    if hard:
        decision = "RECOMMEND_REJECT"
    elif comp["missing"]:
        decision = "QUERY_HOSPITAL"
    elif confidence < 0.8 or soft:
        decision = "HUMAN_REVIEW"
    else:
        decision = "READY"
    return {"completeness": comp, "coverage": cov, "los": los, "billing": billing, "financials": fin, "confidence": confidence,
            "soft_flags": soft, "decision": decision, "decision_label": LABELS[decision], "low_confidence_fields": [k for k, f in ex.items() if f.get("value") is not None and f["confidence"] < 0.8]}


def tracker_state(f):
    d = f["decision"]
    if d == "RECOMMEND_REJECT":
        c = next(c for c in f["coverage"] if c["status"] == "fail")
        return {"stage": "Reviewer Queue", "owner": "Reviewer", "pending_action": f"Confirm or overturn AI recommendation (Clause {c['citations'][0]['clause_id']})", "delay_reason": f"Coverage rule failed: {c['check']}"}
    if d == "QUERY_HOSPITAL":
        return {"stage": "Query Raised", "owner": "Hospital", "pending_action": "Upload: " + ", ".join(f["completeness"]["missing_labels"]), "delay_reason": "Required documents missing"}
    if d == "HUMAN_REVIEW":
        reasons = [c["check"] for c in f["coverage"] if c["status"] == "warn"] + [b["type"] for b in f["billing"]] + (["Length of stay"] if f["los"]["status"] in ("warn", "flag") else [])
        if f["low_confidence_fields"]:
            reasons.append("Low extraction confidence")
        return {"stage": "Reviewer Queue", "owner": "Reviewer", "pending_action": "Review flagged items", "delay_reason": "; ".join(list(dict.fromkeys(reasons))[:3])}
    return {"stage": "Coverage Review", "owner": "Insurer", "pending_action": "Issue pre-authorization", "delay_reason": "None"}
