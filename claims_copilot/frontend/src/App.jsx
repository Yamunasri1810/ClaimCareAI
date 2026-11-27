import { useEffect, useState } from "react";
import "./styles.css";

const api = async (path, opts = {}) => {
  const isForm = opts.body instanceof FormData;
  const r = await fetch("/api" + path, { headers: isForm ? {} : { "Content-Type": "application/json" }, ...opts });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.detail || r.statusText);
  return data;
};
const inr = (n) => "Rs " + Math.round(n ?? 0).toLocaleString("en-IN");
const PIPE = ["Submitted", "Document Check", "Coverage Review", "Reviewer Queue"];
const OUTCOMES = ["Query Raised", "Approved", "Rejected"];

const Badge = ({ s }) => <span className={"badge " + s}>{s}</span>;

function Timeline({ claim }) {
  const outcome = OUTCOMES.includes(claim.stage);
  const idx = PIPE.indexOf(claim.stage);
  return (
    <div>
      <div className="timeline">
        {PIPE.map((p, i) => (
          <div key={p} className={"step " + (outcome || i < idx ? "done" : i === idx ? "now" : "")}>{p}
            {i === idx && <div>Owner: {claim.owner}</div>}</div>
        ))}
        <div className={"step " + (outcome ? "out-" + claim.stage.split(" ")[0] : "")}>
          {outcome ? claim.stage : "Decision"}{outcome && <div>Owner: {claim.owner}</div>}</div>
      </div>
      <div className="facts">
        <div className="fact"><small>Current owner</small><b>{claim.owner}</b></div>
        <div className="fact"><small>Pending action</small><b>{claim.pending_action}</b></div>
        <div className="fact"><small>Reason for delay</small><b>{claim.delay_reason}</b></div>
      </div>
    </div>
  );
}

function Findings({ a }) {
  const fin = a.financials;
  return (
    <div>
      <div className={"banner " + a.decision}>
        <div><b>{a.decision_label}</b><div className="muted">Extraction: {a.extraction_mode}. The AI only recommends; a person decides.</div></div>
        <div className="conf"><strong>{Math.round(a.confidence * 100)}%</strong><div className="muted">confidence</div></div>
      </div>
      <h3>Checks</h3>
      <table>
        <thead><tr><th>Check</th><th>Result</th><th>Why, with source</th></tr></thead>
        <tbody>
          {[a.completeness, ...a.coverage, a.los].map((c) => (
            <tr key={c.check}>
              <td>{c.check}</td><td><Badge s={c.status} /></td>
              <td>{c.reason}
                {(c.citations || []).map((x) => (
                  <details key={x.clause_id}><summary>Clause {x.clause_id}</summary><div className="clause">{x.text}</div></details>
                ))}
                {c.guideline && <details><summary>Guideline {c.guideline.id}</summary>
                  <div className="clause">{c.guideline.name}: expected {c.guideline.expected} day(s), max {c.guideline.max}. Source: {c.guideline.source}</div></details>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <h3>Billing audit</h3>
      {a.billing.length === 0 ? <div className="muted">No billing anomalies found.</div> : (
        <table><tbody>{a.billing.map((b, i) => (
          <tr key={i}><td><Badge s={b.severity} /></td><td><b>{b.type}</b></td><td>{b.detail}</td></tr>
        ))}</tbody></table>
      )}
      {a.low_confidence_fields.length > 0 && <div className="err">Low-confidence fields to verify on the original scan: {a.low_confidence_fields.join(", ")}</div>}
      <h3>Amounts</h3>
      <div className="facts">
        <div className="fact"><small>Claimed</small><b>{inr(fin.claimed)}</b></div>
        <div className="fact"><small>Estimated payable</small><b>{inr(fin.estimated_payable)}</b></div>
        <div className="fact"><small>Patient pays</small><b>{inr(fin.patient_owes)}</b></div>
        <div className="fact"><small>Queried (held for review)</small><b>{inr(fin.queried_amount)}</b></div>
      </div>
      {fin.deductions.map((d) => <div key={d.label} className="muted">- {d.label}: {inr(d.amount)} (Clause {d.clause_id})</div>)}
    </div>
  );
}

function Audit({ rows }) {
  return (
    <div className="audit">
      <h3>Audit trail</h3>
      <table>
        <thead><tr><th>Time</th><th>Actor</th><th>Action</th><th>Comment</th><th>AI said</th></tr></thead>
        <tbody>{rows.map((r) => (
          <tr key={r.id}><td>{r.ts}</td><td>{r.actor}</td><td>{r.action}</td><td>{r.comment}</td><td>{r.ai_recommendation}</td></tr>
        ))}</tbody>
      </table>
    </div>
  );
}

function NewClaim({ onDone }) {
  const [files, setFiles] = useState([]);
  const [policyNo, setPolicyNo] = useState("");
  const [start, setStart] = useState("2024-01-15");
  const [si, setSi] = useState(500000);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const submit = async () => {
    setBusy(true); setErr("");
    try {
      const fd = new FormData();
      files.forEach((f) => fd.append("files", f));
      fd.append("policy_no", policyNo); fd.append("policy_start_date", start); fd.append("sum_insured", si);
      onDone(await api("/claims/upload", { method: "POST", body: fd }));
    } catch (e) { setErr(e.message); }
    setBusy(false);
  };
  return (
    <div>
      <h2>Submit a cashless claim</h2>
      <p className="muted">Upload the real documents: itemized bill, discharge summary, doctor's note, reports, ID proof, pre-auth form. PDF, photo or scan. Local text extraction works without an API key; optional live extraction is available only when configured.</p>
      <h3>Documents</h3>
      <input type="file" multiple accept=".pdf,.png,.jpg,.jpeg,.webp,.txt" onChange={(e) => setFiles([...e.target.files])} />
      {files.map((f) => <div key={f.name} className="muted">{f.name} ({Math.round(f.size / 1024)} KB)</div>)}
      <h3>Policy record (from the insurer's system)</h3>
      <div className="facts">
        <label>Policy number<input value={policyNo} onChange={(e) => setPolicyNo(e.target.value)} placeholder="optional" style={{ width: "100%", padding: 8 }} /></label>
        <label>Policy start date<input type="date" value={start} onChange={(e) => setStart(e.target.value)} style={{ width: "100%", padding: 8 }} /></label>
        <label>Sum insured (Rs)<input type="number" value={si} onChange={(e) => setSi(e.target.value)} style={{ width: "100%", padding: 8 }} /></label>
      </div>
      <div className="row"><button className="act run" disabled={busy || files.length === 0} onClick={submit}>{busy ? "Reading documents..." : "Upload and analyze"}</button></div>
      {busy && <div className="muted">This takes 10 to 40 seconds while the AI reads every page.</div>}
      {err && <div className="err">{err}</div>}
    </div>
  );
}

export default function App() {
  const [tab, setTab] = useState("new");
  const [claims, setClaims] = useState([]);
  const [sel, setSel] = useState(null);
  const [claim, setClaim] = useState(null);
  const [live, setLive] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [comment, setComment] = useState("");
  const [lang, setLang] = useState("en");
  const [answer, setAnswer] = useState("");

  const loadList = () => api("/claims").then(setClaims).catch((e) => setErr(e.message));
  const open = (id) => { if (tab === "new") setTab("intake"); setSel(id); setAnswer(""); setErr(""); api("/claims/" + id).then(setClaim).catch((e) => setErr(e.message)); };
  useEffect(() => { loadList(); }, []);

  const guard = async (fn) => {
    setBusy(true); setErr("");
    try { const c = await fn(); setClaim(c); await loadList(); } catch (e) { setErr(e.message); }
    setBusy(false);
  };
  const analyze = () => guard(() => api(`/claims/${sel}/analyze?live=${live}`, { method: "POST" }));
  const act = (action) => guard(async () => { const c = await api(`/claims/${sel}/action`, { method: "POST", body: JSON.stringify({ action, comment }) }); setComment(""); return c; });
  const ask = async () => { try { setAnswer((await api("/ask", { method: "POST", body: JSON.stringify({ claim_id: sel, lang }) })).answer); } catch (e) { setErr(e.message); } };

  const shown = tab === "reviewer" ? claims.filter((c) => c.stage === "Reviewer Queue") : claims;
  const a = claim?.analysis;

  return (
    <>
      <header>
        <h1>Cashless Claims Copilot</h1>
        <nav>
          {[["new", "New claim"], ["intake", "Claim analysis"], ["tracker", "Claim tracker"], ["reviewer", "Reviewer console"]].map(([k, l]) => (
            <button key={k} className={tab === k ? "on" : ""} onClick={() => setTab(k)}>{l}</button>
          ))}
        </nav>
      </header>
      <div className="layout">
        <aside className="panel">
          <h2>{tab === "reviewer" ? `Reviewer queue (${shown.length})` : "Claims"}</h2>
          <div className="list">
            {shown.length === 0 && <div className="muted">Nothing waiting. Analyze claims in Hospital intake.</div>}
            {shown.map((c) => (
              <button key={c.id} className={"item " + (sel === c.id ? "sel" : "")} onClick={() => open(c.id)}>
                <b>{c.id}</b> {c.patient}<small>{c.scenario}</small><small>{c.stage} - {c.owner}</small>
              </button>
            ))}
          </div>
          <div className="row"><button className="act query" onClick={() => api("/reset", { method: "POST" }).then(() => { setClaim(null); setSel(null); loadList(); })}>Reset demo data</button></div>
        </aside>

        <main className="panel">
          {err && <div className="err">{err}</div>}
          {tab === "new" && <NewClaim onDone={(c) => { setClaim(c); setSel(c.id); setTab("intake"); loadList(); }} />}
          {tab !== "new" && !claim && <div className="muted">Pick a claim on the left.</div>}
          {tab !== "new" && claim && (
            <>
              <h2>{claim.id} - {claim.patient} <span className="muted">({claim.hospital})</span></h2>

              {tab === "intake" && (
                <>
                  <div className="row">
                    <button className="act run" disabled={busy} onClick={analyze}>{a ? "Re-run analysis" : "Run AI analysis"}</button>
                    <label><input type="checkbox" checked={live} onChange={(e) => setLive(e.target.checked)} /> Optional live LLM extraction (uses an API key; falls back to cached data)</label>
                  </div>
                  <h3>Documents received</h3>
                  {(claim.files || []).map((f) => (
                    <div key={f.name}><a href={`/api/files/${claim.id}/${encodeURIComponent(f.name)}`} target="_blank" rel="noreferrer">{f.name}</a> <span className="badge info">{f.doc_type.replaceAll("_", " ")}</span></div>
                  ))}
                  {Object.entries(claim.documents).map(([k, v]) => (
                    <details key={k}><summary>{k.replaceAll("_", " ")}</summary><pre>{v}</pre></details>
                  ))}
                  {a && <Findings a={a} />}
                </>
              )}

              {tab === "tracker" && (
                <>
                  <Timeline claim={claim} />
                  {a ? (
                    <>
                      <h3>Message to patient</h3>
                      <div className="row"><select value={lang} onChange={(e) => setLang(e.target.value)} style={{ width: 160 }}>
                        <option value="en">English</option><option value="hi">हिन्दी</option></select>
                        <button className="act run" onClick={ask}>Where is my claim?</button></div>
                      <div className="msg">{a.patient_message[lang]}</div>
                      {answer && <div className="msg" style={{ marginTop: 8 }}>{answer}</div>}
                    </>
                  ) : <div className="muted" style={{ marginTop: 12 }}>This claim has not been analyzed yet. Run the analysis in Hospital intake.</div>}
                  <Audit rows={claim.audit} />
                </>
              )}

              {tab === "reviewer" && (
                <>
                  <Timeline claim={claim} />
                  {a ? (
                    <>
                      <h3>AI explanation</h3>
                      <div className="msg">{a.reviewer_explanation.replaceAll("**", "")}</div>
                      <Findings a={a} />
                      <h3>Your decision</h3>
                      <textarea rows={3} placeholder="Comment (required to query or reject)" value={comment} onChange={(e) => setComment(e.target.value)} />
                      <div className="row">
                        <button className="act approve" disabled={busy} onClick={() => act("approve")}>Approve</button>
                        <button className="act query" disabled={busy} onClick={() => act("query")}>Query hospital</button>
                        <button className="act reject" disabled={busy} onClick={() => act("reject")}>Reject</button>
                      </div>
                    </>
                  ) : <div className="muted">Run the analysis first in Hospital intake.</div>}
                  <Audit rows={claim.audit} />
                </>
              )}
            </>
          )}
        </main>
      </div>
    </>
  );
}
