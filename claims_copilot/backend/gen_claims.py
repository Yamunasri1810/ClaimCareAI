"""Generates 12 synthetic claim packets. Each packet has raw document text (what OCR would give),
a cached extraction (so the demo works offline) and an expected decision (for self-test)."""
import json
from pathlib import Path

OUT = Path(__file__).parent / "data" / "claims"
OUT.mkdir(parents=True, exist_ok=True)
ALL_DOCS = ["pre_auth_form", "id_proof", "doctor_note", "investigation_reports", "discharge_summary", "itemized_bill"]


def F(v, c=0.95):
    return {"value": v, "confidence": c}


def appx_rows(days, rate, rt):
    return [(f"Room Charges - {rt}", days, rate), ("Surgeon Fee Appendectomy", 1, 25000), ("Anaesthesia Charges", 1, 8000),
            ("OT Charges", 1, 12000), ("Ceftriaxone Injection 1g", 4, 90), ("Paracetamol Injection", 3, 35),
            ("CBC Test", 1, 400), ("Ultrasound Abdomen", 1, 1200)]


def make(i, scenario, expected, adm, dis, diagnosis, procedure, rows, patient="Rahul Sharma", hospital="Apollo Care Hospital, Bengaluru",
         start="2024-01-15", room_type="Semi-private", room_rate=3500, missing=(), conf=None, bill_name=None, bill_adm=None,
         total_override=None, handwritten=False, eyes=1):
    conf = conf or {}
    items = [{"item": n, "qty": q, "unit_price": u, "amount": q * u, "date": adm} for n, q, u in rows]
    total = total_override if total_override is not None else sum(x["amount"] for x in items)
    docs = {
        "pre_auth_form": f"PRE-AUTH REQUEST\nPatient: {patient}\nPolicy: HLT-{i:04d}\nHospital: {hospital}\nPlanned procedure: {procedure}\nEstimated cost: Rs {total}",
        "id_proof": f"AADHAAR (masked)\nName: {patient}\nAge: {34}",
        "doctor_note": f"Dr. Meera Iyer\nPatient {patient} advised admission for {diagnosis}. Procedure: {procedure}.",
        "investigation_reports": f"Lab / imaging report\nPatient: {patient}\nImpression consistent with {diagnosis}.",
        "discharge_summary": f"DISCHARGE SUMMARY\nPatient: {patient}\nHospital: {hospital}\nAdmitted: {adm}\nDischarged: {dis}\nDiagnosis: {diagnosis}\nProcedure: {procedure}\nCondition at discharge: stable",
        "itemized_bill": ("[SCANNED - HANDWRITTEN, LOW LEGIBILITY]\n" if handwritten else "") +
                         f"ITEMIZED BILL\nPatient: {bill_name or patient}\nAdmission: {bill_adm or adm}\n" +
                         "\n".join(f"{x['item']} x{x['qty']} @ {x['unit_price']} = {x['amount']}" for x in items) + f"\nTOTAL: {total}",
    }
    for m in missing:
        docs.pop(m, None)
    d = lambda k, v, dc=0.95: F(v, conf.get(k, dc))
    extracted = {
        "patient_name": d("patient_name", patient, 0.97), "age": d("age", 34, 0.97), "policy_no": d("policy_no", f"HLT-{i:04d}", 0.97),
        "hospital": d("hospital", hospital, 0.96), "admission_date": d("admission_date", adm, 0.96),
        "discharge_date": d("discharge_date", dis, 0.88 if "discharge_summary" in missing else 0.96),
        "diagnosis": d("diagnosis", diagnosis, 0.94), "procedure": d("procedure", procedure, 0.95), "doctor": d("doctor", "Dr. Meera Iyer", 0.95),
        "room_type": d("room_type", room_type, 0.96), "room_rate_per_day": d("room_rate_per_day", room_rate, 0.95),
        "total_amount": d("total_amount", total, 0.96), "bill_items": d("bill_items", items, 0.95),
        "bill_patient_name": d("bill_patient_name", bill_name or patient, 0.95), "bill_admission_date": d("bill_admission_date", bill_adm or adm, 0.95),
        "eyes_treated": d("eyes_treated", eyes, 0.95),
    }
    claim = {"id": f"CLM-{i:03d}", "scenario": scenario, "expected": expected, "hospital": hospital, "patient": patient,
             "policy_record": {"policy_no": f"HLT-{i:04d}", "start_date": start, "sum_insured": 500000},
             "documents": docs, "documents_found": list(docs.keys()), "extracted": extracted}
    (OUT / f"{claim['id']}.json").write_text(json.dumps(claim, indent=1))


A, D = "2026-09-10", "2026-09-12"
APP = ("Acute appendicitis", "Laparoscopic Appendectomy")
make(1, "Perfect claim", "READY", A, D, *APP, appx_rows(2, 3500, "Semi-private"))
make(2, "Missing discharge summary", "QUERY_HOSPITAL", A, D, *APP, appx_rows(2, 3500, "Semi-private"), patient="Anita Verma",
     missing=["discharge_summary"])
make(3, "Admission inside 30-day waiting period", "RECOMMEND_REJECT", A, "2026-09-13", "Dengue fever (non-severe)", "Conservative management",
     [("Room Charges - Semi-private", 3, 3500), ("IV Fluids", 6, 200), ("Platelet Count Test", 3, 350), ("Doctor Visit Charges", 3, 800)],
     patient="Karan Mehta", start="2026-08-25")
make(4, "Cosmetic procedure (exclusion)", "RECOMMEND_REJECT", A, "2026-09-11", "Cosmetic nasal correction", "Rhinoplasty (cosmetic)",
     [("Room Charges - Semi-private", 1, 3500), ("Surgeon Fee Rhinoplasty", 1, 60000), ("Anaesthesia Charges", 1, 8000), ("OT Charges", 1, 12000)],
     patient="Neha Kapoor")
make(5, "Non-network hospital", "RECOMMEND_REJECT", A, D, *APP, appx_rows(2, 3500, "Semi-private"), patient="Imran Qureshi",
     hospital="Sunrise Nursing Home, Pune")
make(6, "Room rent above limit", "HUMAN_REVIEW", A, D, *APP, appx_rows(2, 8000, "Deluxe"), patient="Suresh Nair", room_type="Deluxe", room_rate=8000)
make(7, "Duplicate bill line", "HUMAN_REVIEW", A, D, *APP, appx_rows(2, 3500, "Semi-private") + [("Ceftriaxone Injection 1g", 4, 90)], patient="Pooja Singh")
make(8, "Inflated charge", "HUMAN_REVIEW", A, D, *APP,
     [r if r[0] != "Paracetamol Injection" else ("Paracetamol Injection", 3, 600) for r in appx_rows(2, 3500, "Semi-private")], patient="Vikram Rao")
make(9, "Length of stay 8 days (max 4)", "HUMAN_REVIEW", "2026-09-01", "2026-09-09", *APP, appx_rows(8, 3500, "Semi-private"), patient="Deepa Joshi")
make(10, "Name and date mismatch across documents", "HUMAN_REVIEW", A, D, *APP, appx_rows(2, 3500, "Semi-private"), patient="Rahul Sharma",
     bill_name="Rahul Sarma", bill_adm="2026-09-11")
make(11, "Cataract sub-limit exceeded", "HUMAN_REVIEW", A, "2026-09-11", "Senile cataract, right eye", "Phacoemulsification cataract surgery",
     [("Room Charges - Semi-private", 1, 3500), ("Phaco Surgery Charges", 1, 40000), ("IOL Lens", 1, 18000), ("Eye Drops", 4, 250), ("CBC Test", 1, 400)],
     patient="Lakshmi Iyer")
make(12, "Ambiguous scan (low OCR confidence)", "HUMAN_REVIEW", A, D, "Appendicitis (illegible)", "Lap. Appendicectomy",
     appx_rows(2, 3500, "Semi-private"), patient="Mohan Das", handwritten=True, total_override=61200,
     conf={"diagnosis": 0.7, "procedure": 0.58, "total_amount": 0.52, "bill_items": 0.6})
print("generated", len(list(OUT.glob('*.json'))), "claims")
