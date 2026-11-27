# Cashless Claims Copilot

Rules decide, AI explains, humans approve.

## Run
Backend (terminal 1):
    cd backend
    pip install -r requirements.txt
    python gen_claims.py        # only for the 12 demo claims
    python selftest.py          # all 12 scenarios should print OK
    uvicorn main:app --reload --port 8000

Frontend (terminal 2):
    cd frontend
    npm install
    npm run dev                 # open http://localhost:5173

No API key is required. Demo claims and uploaded text/PDF claims run locally.
Optional live LLM extraction requires ANTHROPIC_API_KEY; if it is absent or fails, the app automatically falls back to local extraction.

## Real uploads
Open "New claim", upload PDFs/photos of the bill, discharge summary etc., enter the policy start date and sum insured, click "Upload and analyze".
Files are saved in backend/uploads/<claim id>/ and the claim in backend/uploaded/. Text files and text-based PDFs are parsed locally; scanned images/PDFs may have low-confidence fields and require human review unless an optional Anthropic key is configured.
