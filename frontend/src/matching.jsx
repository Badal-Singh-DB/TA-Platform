import { useEffect, useState } from "react";
import { api } from "./workspace";
import "./matching.css";

const root = "/matching";
const modes = { evidence: "Evidence ranking", hybrid: "Hybrid retrieval", bm25: "Keyword", dense: "Vector", nvidia: "NVIDIA reranking" };
const tabs = ["Job matches", "Search assistant", "Document parsing", "Duplicate review"];

async function post(path, body) {
  return api(root + path, { method: "POST", body: JSON.stringify(body) });
}

function useLoad(path, revision = 0) {
  const [state, setState] = useState({});
  useEffect(() => {
    let current = true;
    if (!path) return;
    setState({});
    api(root + path).then(data => { if (current) setState({ data }); })
      .catch(error => { if (current) setState({ error: error.message }); });
    return () => { current = false; };
  }, [path, revision]);
  return state;
}

export function Matching({ access }) {
  const [tab, setTab] = useState(tabs[0]);
  const [id, setId] = useState("");
  const { data: jobs, error } = useLoad("/jobs");
  const { data: health } = useLoad("/health");
  const job = jobs?.find(row => row.id === id) || jobs?.[0];
  return <>
    <div className="page-heading"><div><h1>Talent matching</h1>
      <p>Compare candidate evidence, refine searches, and record score corrections</p></div></div>
    {health && <div className="match-meta"><span>{health.resumes} fictional resumes</span><span>{health.jobs} job descriptions</span></div>}
    {error && <p className="error" role="alert">{error}</p>}
    <div className="tabs" aria-label="Matching tools">{tabs.map(name =>
      <button key={name} className={tab === name ? "tab active" : "tab"} onClick={() => setTab(name)}>{name}</button>)}</div>
    {tab === "Job matches" && <Matches jobs={jobs || []} job={job} onChange={setId} access={access} />}
    {tab === "Search assistant" && <Assistant key={job?.id} job={job} access={access} />}
    {tab === "Document parsing" && <Parsing job={job} access={access} />}
    {tab === "Duplicate review" && <Duplicates />}
  </>;
}

function Matches({ job, jobs, onChange, access }) {
  const [method, setMethod] = useState("evidence");
  const [revision, setRevision] = useState(0);
  const request = method === "nvidia" ? "?rerank=true" : "?method=" + method;
  const { data, error } = useLoad(job && "/match/" + job.id + request, revision);
  return <div className="matches-layout">
    <section className="panel match-controls"><div className="panel-heading"><h2>Job description</h2></div>
      <label>Role<select value={job?.id || ""} onChange={event => onChange(event.target.value)}>
        {jobs.map(row => <option key={row.id} value={row.id}>{row.profile.title} · {row.profile.location}</option>)}</select></label>
      <label>Rank by<select value={method} onChange={event => setMethod(event.target.value)}>
        {Object.entries(modes).filter(([key]) => key !== "nvidia" || access.nvidia).map(([key, name]) =>
          <option key={key} value={key}>{name}</option>)}</select></label>
      {job && <div className="job-requirements"><h3>Required skills</h3><Chips values={job.profile.required_skills} />
        <p>{job.profile.minimum_years} years minimum experience</p></div>}
    </section>
    <section className="panel match-results"><div className="panel-heading"><div><h2>Candidate matches</h2>
      <p>{data ? modes[data.method] : "Review skills, gaps, and documented experience."}</p></div></div>
      {error && <p className="error" role="alert">{error}</p>}
      {data?.notice && <p className="callout">{data.notice} Evidence ranking is available below.</p>}
      {!data && !error && <p className="empty" role="status">Loading matches…</p>}
      {data?.results.map(row => <Candidate key={job.id + row.candidate.id} row={row} jobId={job.id}
        canReview={access.matching_review} onSaved={() => setRevision(value => value + 1)} />)}
    </section>
  </div>;
}

function Chips({ values }) {
  return <div className="match-chips">{values.map(value => <span key={value}>{value}</span>)}</div>;
}

function Candidate({ row, jobId, canReview, onSaved }) {
  const candidate = row.candidate || row;
  const [review, setReview] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function save(event) {
    event.preventDefault(); setBusy(true); setError("");
    const values = new FormData(event.currentTarget);
    try {
      await post("/overrides", { candidate_id: candidate.id, job_id: jobId,
        score: Number(values.get("score")), reason: values.get("reason") });
      setReview(false); onSaved();
    } catch (error) { setError(error.message); } finally { setBusy(false); }
  }
  return <article className="matching-row">
    <div className="candidate-heading"><div><strong>{candidate.name}</strong>
      <small>{candidate.id} · {candidate.prior_roles[0]} · {candidate.location}</small></div>
      {row.score != null && <div className="matching-score"><strong>{row.override?.new_score ?? row.score}</strong>
        <small>{row.override ? "Reviewed score" : "Match score"}</small></div>}</div>
    {row.reason ? <><p>{row.reason}</p><div className="match-detail-line">
      <span>Evidence confidence {Math.round(row.confidence * 100)}%</span>
      <span>{row.missing_skills.length ? "Missing: " + row.missing_skills.join(", ") : "All required skills listed"}</span>
    </div></> : <Chips values={candidate.skills} />}
    {row.override && <p className="override-note">{row.override.reason}</p>}
    {canReview && <div className="matching-actions"><button className="secondary compact" onClick={() => setReview(!review)}>{review ? "Cancel review" : "Review score"}</button></div>}
    {review && <form className="match-override" onSubmit={save}>
      <label>Corrected score<input type="number" name="score" min="0" max="100" required defaultValue={row.override?.new_score ?? row.score} /></label>
      <label>Review reason<input name="reason" required minLength={6} maxLength={500} /></label>
      <button className="primary compact" disabled={busy}>Save review</button></form>}
    {error && <p className="error" role="alert">{error}</p>}
  </article>;
}

function Assistant({ job, access }) {
  const [results, setResults] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function submit(event) {
    event.preventDefault(); setBusy(true); setError("");
    const form = event.currentTarget;
    const input = new FormData(form);
    try {
      setResults(await post("/agent", { message: input.get("message"), use_llm: input.has("provider"),
        job_id: job?.id, conversation_id: results?.conversation_id }));
      form.elements.message.value = "";
    } catch (error) { setError(error.message); } finally { setBusy(false); }
  }
  return <div className="matches-layout"><section className="panel match-controls">
    <div className="panel-heading"><div><h2>Search candidates</h2><p>{job?.profile.title}</p></div></div>
    <form onSubmit={submit}><label>Search request<textarea name="message" rows={3} required maxLength={800} placeholder="Only those in Pune with Python" /></label>
      {access.nvidia && <label className="check-field"><input name="provider" type="checkbox" /> Use NVIDIA tool calling</label>}
      <div className="matching-actions"><button className="primary" disabled={busy}>{busy ? "Searching…" : "Search"}</button>
        {results && <button type="button" className="secondary" disabled={busy} onClick={() => setResults(null)}>Reset search</button>}</div></form>
    {error && <p className="error" role="alert">{error}</p>}</section>
    <section className="panel match-results"><div className="panel-heading"><div><h2>Search results</h2>
      <p>{results ? results.mode === "agent" ? "Tool-assisted results" : "Structured results" : "Search by skill, city, experience, or candidate ID."}</p></div></div>
      {results && <div className="active-filters"><Chips values={Object.entries(results.filters).filter(([, value]) => value).flatMap(([key, value]) =>
        Array.isArray(value) ? value : [key === "minimum_years" ? value + "+ years" : value])} /></div>}
      {results?.rows.map(row => <Candidate key={(row.candidate || row).id} row={row} />)}
      {results?.rows.length === 0 && <p className="empty">No candidates meet these filters.</p>}
    </section>
  </div>;
}

function Parsing({ job, access }) {
  const [kind, setKind] = useState("job");
  const [text, setText] = useState("");
  const [result, setResult] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function submit(event) {
    event.preventDefault(); setBusy(true); setError(""); setResult(null);
    try { setResult(await post("/parse", { kind, text })); }
    catch (error) { setError(error.message); } finally { setBusy(false); }
  }
  return <div className="matches-layout"><section className="panel match-controls">
    <div className="panel-heading"><div><h2>Parse a document</h2><p>Use a fictional resume or job description.</p></div></div>
    <form onSubmit={submit}><label>Document type<select value={kind} onChange={event => setKind(event.target.value)}>
      <option value="job">Job description</option><option value="resume">Resume</option></select></label>
      <label>Document text<textarea rows={7} required maxLength={12000} value={text} onChange={event => setText(event.target.value)} /></label>
      <div className="matching-actions"><button className="primary" disabled={busy || !access.nvidia}>{busy ? "Parsing…" : "Extract fields"}</button>
        {job && <button type="button" className="secondary" onClick={() => { setKind("job"); setText(job.text); }}>Load sample job</button>}</div></form>
    {!access.nvidia && <p>NVIDIA access is required for extraction.</p>}
    {error && <p className="error" role="alert">{error}</p>}</section>
    <section className="panel match-results"><div className="panel-heading"><div><h2>Extracted fields</h2>
      <p>{result?.model || "Structured fields appear after extraction."}</p></div></div>
      {result && <dl className="parsed-fields">{Object.entries(result.profile).map(([key, value]) => <div key={key}>
        <dt>{key.replaceAll("_", " ")}</dt><dd>{Array.isArray(value) ? value.join(", ") || "—" : (value ?? "—")}</dd></div>)}</dl>}</section>
  </div>;
}

function Duplicates() {
  const { data, error } = useLoad("/duplicates");
  return <section className="panel table-panel"><div className="panel-heading"><div><h2>Potential duplicates</h2>
    <p>Pairs with a matching name or email and similar profile evidence.</p></div></div>
    {error && <p className="error" role="alert">{error}</p>}
    {!data && !error && <p className="empty">Checking the library…</p>}
    {data && <div className="table-scroll"><table><thead><tr><th>Candidate</th><th>Potential duplicate</th><th>Similarity</th></tr></thead>
      <tbody>{data.map(({ ids, similarity }) => <tr key={ids.join("-")}><td>{ids[0]}</td><td>{ids[1]}</td><td>{Math.round(similarity * 100)}%</td></tr>)}</tbody></table></div>}
    {data?.length === 0 && <p className="empty">No potential duplicates detected.</p>}
  </section>;
}
