"""Turns findings into reviewer text and patient messages. Templates by default; optional LLM polish that is
validated so it can only cite clauses that exist."""
import os
import re
from engine import POLICY, inr


def reviewer_explanation(f):
    L = [f"**AI recommendation: {f['decision_label']}** (confidence {f['confidence']:.0%}, {f['soft_flags']} soft flag(s))", ""]
    c = f["completeness"]
    L.append(f"- Documents: {c['reason']} [Clause 7.1]")
    for x in f["coverage"]:
        if x["status"] != "pass":
            L.append(f"- {x['check']} ({x['status'].upper()}): {x['reason']} [Clause {', '.join(i['clause_id'] for i in x['citations'])}]")
    if f["los"]["status"] in ("warn", "flag"):
        L.append(f"- Length of stay ({f['los']['status'].upper()}): {f['los']['reason']} [Guideline {f['los']['guideline']['id']}]")
    for b in f["billing"]:
        L.append(f"- Billing - {b['type']}: {b['detail']} [Clause 9.1]")
    if f["low_confidence_fields"]:
        L.append("- Low-confidence extraction on: " + ", ".join(f["low_confidence_fields"]) + ". Verify against the original scan.")
    fin = f["financials"]
    L.append(f"- Amount: claimed {inr(fin['claimed'])}, estimated payable {inr(fin['estimated_payable'])}" + (f", queried {inr(fin['queried_amount'])}" if fin["queried_amount"] else "") + ".")
    if f["decision"] == "RECOMMEND_REJECT":
        L.append("- Per Clause 10.1, this claim is not declined until a reviewer confirms.")
    return "\n".join(L)


def patient_message(f, name, lang="en"):
    fin, d, first = f["financials"], f["decision"], name.split()[0]
    ded = "".join(f" {inr(x['amount'])} is not payable ({x['label'].lower()}, Clause {x['clause_id']})." for x in fin["deductions"])
    if lang == "hi":
        t = {"READY": f"आपके सभी दस्तावेज़ मिल गए हैं और इलाज पॉलिसी में कवर दिख रहा है। अनुमानित भुगतान योग्य राशि: {inr(fin['estimated_payable'])}।",
             "QUERY_HOSPITAL": "हम अस्पताल से इन दस्तावेज़ों का इंतज़ार कर रहे हैं: " + ", ".join(f["completeness"]["missing_labels"]) + "। तब तक क्लेम आगे नहीं बढ़ सकता।",
             "RECOMMEND_REJECT": "हमारी जाँच में एक समस्या मिली है जिससे कैशलेस मंज़ूरी में दिक्कत हो सकती है। कोई भी निर्णय लेने से पहले क्लेम अधिकारी स्वयं समीक्षा करेंगे। अभी कुछ भी अस्वीकार नहीं हुआ है।",
             "HUMAN_REVIEW": f"आपके क्लेम की कुछ बातों की क्लेम अधिकारी समीक्षा कर रहे हैं। अनुमानित भुगतान योग्य राशि: {inr(fin['estimated_payable'])}।"}[d]
        return f"नमस्ते {first}, " + t
    t = {"READY": f"your documents are complete and the treatment looks covered. Estimated payable: {inr(fin['estimated_payable'])}." + (f" You may need to pay about {inr(fin['patient_owes'])} yourself.{ded}" if fin["patient_owes"] else ""),
         "QUERY_HOSPITAL": "we are waiting for the hospital to send: " + ", ".join(f["completeness"]["missing_labels"]) + ". Your claim cannot move ahead until they arrive.",
         "RECOMMEND_REJECT": "our checks found an issue that may stop cashless approval: " + next(c["reason"] for c in f["coverage"] if c["status"] == "fail") + " A claims officer will review this personally. Nothing has been rejected yet.",
         "HUMAN_REVIEW": f"a claims officer is reviewing a few items on your {inr(fin['claimed'])} claim. Estimated payable so far: {inr(fin['estimated_payable'])}.{ded} We will update you after the review."}[d]
    return f"Hi {first}, " + t


def llm_polish(msg):
    """Optional: rewrite in simpler words. Rejected if it invents clause numbers or changes any figures."""
    if not os.getenv("ANTHROPIC_API_KEY"):
        return msg
    try:
        import anthropic
        r = anthropic.Anthropic().messages.create(model=os.getenv("CLAIMS_MODEL", "claude-sonnet-5-5"), max_tokens=400,
            messages=[{"role": "user", "content": "Rewrite for a patient in simple, kind language. Keep every number and clause reference exactly. Add nothing new:\n" + msg}])
        out = r.content[0].text.strip()
        ok_clauses = set(POLICY["clauses"]) | {"5.1 / 8.1"}
        if any(c not in ok_clauses for c in re.findall(r"Clause (\d+\.\d+)", out)) or set(re.findall(r"\d[\d,]{3,}", msg)) - set(re.findall(r"\d[\d,]{3,}", out)):
            return msg
        return out
    except Exception:
        return msg
