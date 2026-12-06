import React, { useEffect, useRef, useState } from "react";
import { ChevronLeft, ChevronRight, ClipboardList, FileText, Plus, Search, Upload, X } from "lucide-react";
import { api, attachmentKinds, currency, dateLabel, modules, offerChoices, query, stageChoices, today } from "./workspace";

export function Status({ value }) {
  const tone = ["Active","Placed","Joined","Accepted","Cleared"].includes(value) ? "green" :
    ["On Hold","Awaiting Response","Final Select"].includes(value) ? "amber" :
    ["Rejected","Cancelled","Declined","Lapsed"].includes(value) ? "red" :
    ["Interview Rounds","Offered","Screening","Released","Scheduled","Interviewing","Under review"].includes(value) ? "blue" : "neutral";
  return <span className={"status " + tone}><i aria-hidden="true" />{value}</span>;
}

function display(key, value) {
  if (value === null || value === undefined || value === "") return "—";
  if (["fee", "amount", "revenue"].includes(key)) return currency(value);
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (typeof value === "string" && /^\d{4}-\d\d-\d\d/.test(value)) return dateLabel(value);
  return String(value);
}

function at(row, key) {
  return key.split(".").reduce((object, part) => object?.[part], row);
}

function useResource(path, revision = 0) {
  const [state, setState] = useState({ data: null, error: "" });
  useEffect(() => {
    let active = true;
    if (!path) return;
    api(path).then(data => { if (active) setState({ data, error: "" }); })
      .catch(error => { if (active) setState({ data: null, error: error.message }); });
    return () => { active = false; };
  }, [path, revision]);
  return state;
}

export function Records({ kind, access, revision, onOpen }) {
  const module = modules[kind];
  const [search, setSearch] = useState("");
  const [term, setTerm] = useState("");
  const [status, setStatus] = useState("");
  const [offset, setOffset] = useState(0);
  const { data, error } = useResource("/records/" + kind + "?" + query({ q: term, status, offset }), revision);
  useEffect(() => {
    const timer = setTimeout(() => { setTerm(search); setOffset(0); }, 250);
    return () => clearTimeout(timer);
  }, [search]);
  return <>
    <div className="page-heading"><div><h1>{module.name}</h1><p>{module.description}</p></div>
      {access.write.includes(kind) && <button className="primary" onClick={() => onOpen(kind)}><Plus size={17} /> New {module.one}</button>}</div>
    <section className="panel table-panel">
      <div className="table-toolbar"><label className="search-field"><Search size={17} /><input aria-label={"Search " + module.name.toLowerCase()} value={search} onChange={event => setSearch(event.target.value)} placeholder={"Search " + module.name.toLowerCase()} maxLength={150} /></label>
        <select aria-label="Status filter" value={status} onChange={event => { setStatus(event.target.value); setOffset(0); }}><option value="">All statuses</option>{module.statuses.map(option => <option key={option}>{option}</option>)}</select></div>
      {error && <p role="alert" className="error">{error}</p>}
      {!data ? !error && <p className="empty" role="status">Loading records…</p> :
        <><div className="table-scroll"><table><thead><tr><th>{module.title || "Record"}</th>{module.columns.map(([key, label]) => <th key={key}>{label}</th>)}<th>Status</th></tr></thead>
          <tbody>{data.items.map(row => <tr key={row.id}><td><button className="table-link" onClick={() => onOpen(kind, row)}>{row.title}<small>{row.reference}</small></button></td>
            {module.columns.map(([key]) => <td key={key}>{display(key.split(".").at(-1), at(row, key))}</td>)}<td><Status value={row.status} /></td></tr>)}</tbody></table></div>
          {data.items.length === 0 && <div className="empty"><ClipboardList size={24} /><p>No matching {module.name.toLowerCase()}.</p></div>}
          <div className="pagination"><span>{data.total ? offset + 1 : 0}–{Math.min(offset + data.items.length, data.total)} of {data.total} records</span><div><button className="secondary compact icon-button" aria-label="Previous page" disabled={offset === 0} onClick={() => setOffset(offset - 30)}><ChevronLeft size={17} /></button><button className="secondary compact icon-button" aria-label="Next page" disabled={offset + 30 >= data.total} onClick={() => setOffset(offset + 30)}><ChevronRight size={17} /></button></div></div></>}
    </section>
  </>;
}

function RecordSelect({ kind, value, onChange, required, disabled, label }) {
  const [term, setTerm] = useState("");
  const { data, error } = useResource(disabled ? null : "/records/" + kind + "?" + query({ limit: 100, q: term }));
  const selected = useResource(value ? "/records/" + kind + "/" + value : null);
  const options = data?.items || [];
  return <div className="select-field"><label>{label}
    <select aria-label={label} value={value} onChange={event => onChange(event.target.value)} required={required} disabled={disabled}>
      <option value="">Choose {label.toLowerCase()}</option>
      {value && !options.some(row => row.id === value) && <option value={value}>{selected.data?.title || "Selected record"}</option>}
      {options.map(row => <option key={row.id} value={row.id}>{row.title} · {row.reference}</option>)}
    </select></label>
    {!disabled && (data?.total > 100 || term) && <input aria-label={"Filter " + label.toLowerCase() + " options"} value={term} onChange={event => setTerm(event.target.value)} placeholder="Filter available records" />}
    {error && <small className="field-error">{error}</small>}</div>;
}

function Dialog({ title, children, onClose, wide = false }) {
  const element = useRef(null);
  useEffect(() => { element.current?.showModal(); }, []);
  return <dialog ref={element} aria-label={title} className={wide ? "drawer wide" : "drawer"} onCancel={event => { event.preventDefault(); onClose(); }} onClick={event => { if (event.target === event.currentTarget) onClose(); }}>
    <div className="drawer-inner"><header className="drawer-heading"><h2>{title}</h2><button className="icon-button" aria-label="Close dialog" onClick={onClose}><X size={21} /></button></header>{children}</div>
  </dialog>;
}

function initialValue(field, record) {
  const saved = record?.data[field.key];
  if (saved != null) return field.type === "datetime-local" ? saved.slice(0, 16) : saved;
  if (field.type === "select") return field.choices[0];
  if (field.type === "checkbox") return false;
  if (field.key === "round") return 1;
  if (["opened", "offer_date"].includes(field.key)) return today();
  if (field.type === "money") return "0";
  return "";
}

export function RecordDialog({ kind, record, parent, access, onClose, onOpen, onSaved }) {
  const module = modules[kind];
  const [item, setItem] = useState(record);
  const [editing, setEditing] = useState(!record);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [ai, setAI] = useState(record?.data.ai_review || null);
  const [revision, setRevision] = useState(0);
  const [tab, setTab] = useState("Details");
  const base = "/records/" + kind + "/" + item?.id;
  const canEdit = access.write.includes(kind) && !(kind === "offers" && ["Joined","Declined","Lapsed"].includes(item?.status));
  const allowDocuments = attachmentKinds.has(kind) && (access.audit || access.view.includes("candidates"));
  const documents = useResource(item && tab === "Documents" ? base + "/documents" : null, revision);
  const history = useResource(item && tab === "History" ? base + "/history" : null, revision);
  const children = kind === "candidates" ? ["interviews","offers"] : kind === "requisitions" ? ["candidates"] : kind === "projects" ? ["requisitions","resources"] : [];
  const tabs = ["Details", ...(children.some(child => access.view.includes(child)) ? ["Related records"] : []),
    ...(allowDocuments ? ["Documents"] : []), ...(access.audit ? ["History"] : [])];
  async function mutate(action) {
    setError(""); setBusy(true);
    try { await action(); } catch (error) { setError(error.message); } finally { setBusy(false); }
  }
  async function saveRecord(payload) {
    await mutate(async () => {
      const saved = await api(item ? base : "/records/" + kind, { method: item ? "PUT" : "POST", body: JSON.stringify(payload) });
      setItem(saved); setEditing(false); setRevision(previous => previous + 1);
      onSaved(item ? "Changes saved" : "Created " + saved.reference);
    });
  }
  function upload(event) {
    const file = event.target.files[0];
    event.target.value = "";
    if (!file) return;
    mutate(async () => {
      const form = new FormData(); form.set("file", file);
      await api(base + "/documents", { method: "POST", body: form });
      setItem(await api(base)); setRevision(previous => previous + 1); onSaved("Document attached");
    });
  }
  function download(event, doc) {
    if (import.meta.env.MODE !== "streamlit") return;
    event.preventDefault();
    mutate(async () => {
      const blob = await api(base + "/documents/" + doc.id, { binary: true });
      const link = document.createElement("a");
      link.href = URL.createObjectURL(blob);
      link.download = doc.filename;
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 1000);
    });
  }
  return <Dialog title={item ? item.title : "New " + module.one} onClose={onClose}>
    {item && <div className="record-meta"><span>{item.reference}</span><Status value={item.status} /></div>}
    {!editing && <div className="tabs drawer-tabs">{tabs.map(name => <button key={name} className={name === tab ? "tab active" : "tab"} onClick={() => { setTab(name); setError(""); }}>{name}</button>)}</div>}
    {error && <div className="error drawer-error" role="alert">{error}</div>}
    {editing ? <RecordForm kind={kind} item={item} parent={parent} access={access} busy={busy} ai={ai} onSave={saveRecord} onCancel={() => item ? setEditing(false) : onClose()} /> :
      <div className="drawer-body">
        {tab === "Details" && <>
          <dl className="record-fields">
            {item.parent_title && <div><dt>{module.parent?.[1] || "Related record"}</dt><dd>{item.parent_title}</dd></div>}
            {item.project && <div><dt>Project</dt><dd>{item.project}</dd></div>}
            {item.agency && <div><dt>Agency</dt><dd>{item.agency}</dd></div>}
            {item.data.duplicate_flag && <div><dt>Duplicate review</dt><dd>Possible match to an existing candidate.</dd></div>}
            {Object.entries(item.data).filter(([key, value]) => value != null && value !== "" &&
              !["jd_document","template_id","duplicate_flag","offer_id","backup_for","ai_review"].includes(key)).map(([key, value]) =>
                <div className={typeof value === "string" && value.length > 180 ? "span" : ""} key={key}><dt>{module.fields.find(field => field.key === key)?.label || key.replaceAll("_", " ")}</dt><dd>{display(key, value)}</dd></div>)}
          </dl>
          <div className="drawer-actions">
            {canEdit && <button className="primary" onClick={() => setEditing(true)}>Edit {module.one}</button>}
            {kind === "candidates" && canEdit && access.nvidia && <button className="secondary" disabled={busy} onClick={() => mutate(async () => { setAI(await api("/screen/" + item.id, { method: "POST", body: "{}" })); setItem(await api(base)); setRevision(previous => previous + 1); })}>{busy ? "Screening…" : "Run screening"}</button>}
          </div>
          {ai && <section className="screening callout"><h3>Screening results</h3><p>{ai.profile?.summary || ai.job?.summary}</p>
            {ai.match_score != null && <p><strong>{ai.match_score}%</strong> skill match · {ai.method}</p>}
            {ai.profile?.skills?.length > 0 && <p>Extracted skills: {ai.profile.skills.join(", ")}</p>}
            {ai.missing.length > 0 && <p>Skills to verify: {ai.missing.join(", ")}</p>}
            <small>Review the evidence before using these results. Screening does not change the candidate stage.</small>
            {canEdit && <button className="secondary compact" onClick={() => setEditing(true)}>Review and copy into record</button>}</section>}
        </>}
        {tab === "Related records" && children.filter(child => access.view.includes(child)).map(child =>
          <Related key={child} kind={child} item={item} access={access} onOpen={onOpen} revision={revision} />)}
        {tab === "Documents" && <><p>Attach PDF, DOCX, or text files up to 8 MB.</p>
          {canEdit && <label className="button secondary file-label"><Upload size={16} /> Attach document<input type="file" accept=".pdf,.docx,.txt" onChange={upload} disabled={busy} /></label>}
          {documents.error && <p className="error">{documents.error}</p>}
          {documents.data?.map(doc => <a key={doc.id} className="document-link" href={import.meta.env.MODE === "streamlit" ? "#" : "/api/ta" + base + "/documents/" + doc.id}
            onClick={event => download(event, doc)}><FileText size={18} />{doc.filename}</a>)}
          {documents.data?.length === 0 && <p className="empty">No documents attached.</p>}</>}
        {tab === "History" && <>{history.error && <p className="error">{history.error}</p>}{history.data?.map((entry, index) =>
          <article className="history-entry" key={index}><strong>{entry.from && entry.from !== entry.to ? entry.from + " → " + entry.to : entry.to}</strong>
            <small>{entry.actor} · {dateLabel(entry.at)}</small>{entry.reason && <p>{entry.reason}</p>}</article>)}</>}
      </div>}
  </Dialog>;
}

function Related({ kind, item, access, onOpen, revision }) {
  const { data, error } = useResource("/records/" + kind + "?" + query({ parent_id: item.id, limit: 30 }), revision);
  return <section className="related"><div><h3>{modules[kind].name}</h3>{access.write.includes(kind) && <button className="secondary compact" onClick={() => onOpen(kind, null, item.id)}><Plus size={15} /> Add {modules[kind].one}</button>}</div>
    {error && <p className="error">{error}</p>}
    {data?.items.map(row => <button className="related-row" key={row.id} onClick={() => onOpen(kind, row)}><span>{row.title}</span><Status value={row.status} /></button>)}
    {data?.items.length === 0 && <p className="empty">No related records.</p>}</section>;
}

function RecordForm({ kind, item, parent, access, ai, busy, onSave, onCancel }) {
  const module = modules[kind];
  const choices = kind === "candidates" ? item ? [item.status, ...(stageChoices[item.status] || [])] : ["Sourced"] :
    kind === "offers" ? item ? [item.status, ...(offerChoices[item.status] || [])] : ["Released","Awaiting Response"] : module.statuses;
  const [title, setTitle] = useState(item?.title || "");
  const [parentId, setParent] = useState(item?.parent_id || parent || "");
  const [agency, setAgency] = useState(item?.agency_id || "");
  const [status, setStatus] = useState(item?.status || (kind === "requisitions" ? "Open" : choices[0]));
  const [reason, setReason] = useState("");
  const [data, setData] = useState(() => Object.fromEntries(module.fields.map(field => [field.key, initialValue(field, item)])));
  function set(key, value) { setData(previous => ({ ...previous, [key]: value })); }
  function submit(event) {
    event.preventDefault();
    const payload = {};
    for (const field of module.fields) {
      const value = data[field.key];
      if (value === "" && ["number","date","datetime-local","record","money"].includes(field.type)) continue;
      payload[field.key] = field.type === "number" ? Number(value) :
        field.type === "datetime-local" ? new Date(value).toISOString() : value;
    }
    onSave({ title: kind === "offers" ? title || "Offer" : title, status, parent_id: parentId || null,
      agency_id: kind === "candidates" && data.source === "Agency" ? agency || null : null,
      data: payload, version: item?.version, reason });
  }
  const fields = module.fields.filter(field => field.key !== "source" || item || access.view.includes("agencies"));
  return <form className="record-form" onSubmit={submit}>
    <div className="drawer-body form-grid">
      {kind !== "offers" && <label className="span">{module.title}<input value={title} required maxLength={180} onChange={event => setTitle(event.target.value)} /></label>}
      {module.parent && <RecordSelect kind={module.parent[0]} value={parentId} onChange={setParent} required disabled={Boolean(item || parent)} label={module.parent[1]} />}
      <label>Status<select value={status} onChange={event => setStatus(event.target.value)}>{choices.map(value => <option key={value}>{value}</option>)}</select></label>
      {fields.map(field => {
        if (field.type === "record") return access.view.includes(field.choices) ? <RecordSelect key={field.key} kind={field.choices} value={data[field.key]} onChange={value => set(field.key, value)} label={field.label} /> : null;
        if (field.type === "checkbox") return <label className="check-field" key={field.key}><input type="checkbox" checked={data[field.key]} onChange={event => set(field.key, event.target.checked)} />{field.label}</label>;
        return <label key={field.key} className={field.type === "textarea" ? "span" : undefined}>{field.label}
          {field.type === "textarea" ? <textarea rows={4} maxLength={20000} value={data[field.key]} onChange={event => set(field.key, event.target.value)} /> :
            field.type === "select" ? <select value={data[field.key]} disabled={Boolean(item) && field.key === "source"} onChange={event => set(field.key, event.target.value)}>{field.choices.map(value => <option key={value}>{value}</option>)}</select> :
              <input type={field.type === "money" ? "number" : field.type} min={field.key === "round" ? 1 : 0} max={["round","score"].includes(field.key) ? 100 : undefined} step={["money"].includes(field.type) ? "0.01" : field.key === "productivity_benchmark" ? "any" : undefined}
                required={field.required} disabled={Boolean(item) && field.key === "round"} value={data[field.key]} onChange={event => set(field.key, event.target.value)} />}</label>;
      })}
      {kind === "candidates" && data.source === "Agency" && access.view.includes("agencies") &&
        <RecordSelect kind="agencies" value={agency} onChange={setAgency} required disabled={Boolean(item)} label="Agency" />}
      {kind === "requisitions" && ["Closed","Cancelled"].includes(status) && <label className="span">Closure override reason<textarea value={reason} onChange={event => setReason(event.target.value)} /></label>}
      {ai && <div className="callout span"><p>Copy the screening result into the editable recruiter fields.</p><button type="button" className="secondary" onClick={() => setData(previous => ({ ...previous, score: ai.match_score ?? previous.score, summary: ai.profile?.summary || previous.summary }))}>Copy score and summary</button></div>}
    </div>
    <footer className="drawer-footer"><button type="button" className="secondary" onClick={onCancel}>Cancel</button><button className="primary" disabled={busy}>{busy ? "Saving…" : item ? "Save changes" : "Create " + module.one}</button></footer>
  </form>;
}

export function Auxiliary({ page, access, revision, onSaved }) {
  const [offset, setOffset] = useState(0);
  const [selected, setSelected] = useState(undefined);
  const path = page === "audit" ? "/audit?offset=" + offset : page === "users" ? "/users" : "/agency";
  const { data, error } = useResource(path, revision);
  const details = {
    agency: ["My submissions", "Check the current status of candidates submitted by your agency."],
    audit: ["Audit log", "Review record creation, updates, and hiring stage changes."],
    users: ["User access", "Manage workspace accounts, roles, and project access."],
  }[page];
  const items = page === "audit" ? data?.items : data;
  return <>
    <div className="page-heading"><div><h1>{details[0]}</h1><p>{details[1]}</p></div>
      {page === "users" && <button className="primary" onClick={() => setSelected(null)}><Plus size={17} /> Add user</button>}
      {page === "agency" && access.forms_url && <a className="button primary" href={access.forms_url} target="_blank" rel="noreferrer">Submit a candidate</a>}</div>
    {error && <p className="error" role="alert">{error}</p>}
    <section className="panel table-panel"><div className="table-scroll"><table><thead><tr>
      {(page === "agency" ? ["Candidate","Reference","Submitted","Status"] : page === "audit" ?
        ["Record","Change","Actor","Date","Reason"] : ["Name","Email","Role","Access"]).map(column => <th key={column}>{column}</th>)}
    </tr></thead><tbody>{items?.map((row, index) => <tr key={row.id || row.reference || index}>
      {page === "agency" ? <><td>{row.name}</td><td>{row.reference}</td><td>{dateLabel(row.submitted)}</td><td><Status value={row.status} /></td></> :
        page === "audit" ? <><td>{row.title}<small>{row.record}</small></td><td>{row.from && row.from !== row.to ? row.from + " → " + row.to : row.action + " · " + row.to}</td><td>{row.actor}</td><td>{dateLabel(row.at)}</td><td>{row.reason || "—"}</td></> :
          <><td><button className="table-link" onClick={() => setSelected(row)}>{row.name}</button></td><td>{row.email}</td><td>{row.role}</td><td><Status value={row.active ? "Active" : "Inactive"} /></td></>}
    </tr>)}</tbody></table></div>
      {!items && !error && <p className="empty" role="status">Loading records…</p>}
      {items?.length === 0 && <p className="empty">No records to display.</p>}
      {page === "audit" && <div className="pagination"><span>Audit entries {offset + 1}–{offset + (items?.length || 0)}</span><div>
        <button className="secondary compact" disabled={offset === 0} onClick={() => setOffset(offset - 30)}>Previous</button>
        <button className="secondary compact" disabled={!data?.more} onClick={() => setOffset(offset + 30)}>Next</button></div></div>}
    </section>
    {selected !== undefined && <UserDialog item={selected} onClose={() => setSelected(undefined)} onSaved={() => { setSelected(undefined); onSaved("User access saved"); }} />}
  </>;
}

function UserDialog({ item, onClose, onSaved }) {
  const [role, setRole] = useState(item?.role || "Recruiter");
  const [agency, setAgency] = useState(item?.agency_id || "");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const projects = useResource("/records/projects?limit=250");
  async function submit(event) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const payload = { name: form.get("name"), email: form.get("email"), role,
      project_ids: form.getAll("projects"), agency_id: role === "Agency" ? agency || null : null,
      active: form.has("active"), entra_subject: form.get("entra_subject") || null };
    if (form.get("password")) payload.password = form.get("password");
    setBusy(true); setError("");
    try { await api("/users" + (item ? "/" + item.id : ""), { method: item ? "PUT" : "POST", body: JSON.stringify(payload) }); onSaved(); }
    catch (error) { setError(error.message); } finally { setBusy(false); }
  }
  return <Dialog title={item ? "Edit user" : "Add user"} onClose={onClose}>
    <form onSubmit={submit}><div className="drawer-body form-grid">
      {error && <p className="error span" role="alert">{error}</p>}
      <label>Name<input name="name" required defaultValue={item?.name} /></label>
      <label>Email<input type="email" name="email" required defaultValue={item?.email} /></label>
      <label>Role<select value={role} onChange={event => setRole(event.target.value)}>
        {["Admin","Recruiter","Coordinator","Team Lead","Leadership","Finance","Agency"].map(name => <option key={name}>{name}</option>)}
      </select></label>
      <label className="check-field"><input name="active" type="checkbox" defaultChecked={item?.active ?? true} /> Active access</label>
      <label className="span">Password<input type="password" name="password" autoComplete="new-password" minLength={12} maxLength={256} placeholder={item ? "Leave blank to keep the existing password" : "At least 12 characters for password access"} /></label>
      {role !== "Agency" && <label className="span">Microsoft directory object ID<input name="entra_subject" defaultValue={item?.entra_subject || ""} /></label>}
      {role === "Agency" ? <RecordSelect kind="agencies" label="Agency" required value={agency} onChange={setAgency} /> :
        ["Recruiter","Coordinator","Team Lead"].includes(role) && <fieldset className="span"><legend>Project access</legend>{projects.error && <p className="error">{projects.error}</p>}
          {projects.data?.items.map(project => <label className="check-field" key={project.id}><input type="checkbox" name="projects" value={project.id} defaultChecked={item?.project_ids.includes(project.id)} /> {project.title}</label>)}</fieldset>}
    </div><footer className="drawer-footer"><button type="button" className="secondary" onClick={onClose}>Cancel</button><button className="primary" disabled={busy}>Save user</button></footer></form>
  </Dialog>;
}
