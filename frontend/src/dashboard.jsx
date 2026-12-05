import React, { useEffect, useState } from "react";
import { ArrowDownToLine, CalendarDays, Plus } from "lucide-react";
import { api, currency, dateLabel, query } from "./workspace";
import { Status } from "./records";

const monthDay = { month: "short", day: "numeric" };
const metrics = [
  ["open", "Open requisitions", "Open, active, or on hold"],
  ["in_pipeline", "Candidates in pipeline", "Submissions in progress"],
  ["offers_issued", "Offers issued", "Released in this period"],
  ["onboarded", "Candidates onboarded", "Confirmed placements"],
];
const stageLabels = { "Interview Rounds": "Interviewing", Placed: "Onboarded" };

export function Dashboard({ page, access, revision, onOpen, onNavigate }) {
  const [projects, setProjects] = useState([]);
  const [report, setReport] = useState(null);
  const [period, setPeriod] = useState(56);
  const [project, setProject] = useState("");
  const [error, setError] = useState("");
  const [reportTab, setReportTab] = useState("Delivery");
  useEffect(() => { api("/records/projects?limit=250").then(result => setProjects(result.items)).catch(error => setError(error.message)); }, [revision]);
  useEffect(() => {
    let active = true;
    setError("");
    const start = new Date();
    start.setDate(start.getDate() - period + 1);
    api("/overview?" + query({ start: start.toLocaleDateString("en-CA"), project_id: project }))
      .then(data => { if (active) setReport(data); }).catch(error => { if (active) setError(error.message); });
    return () => { active = false; };
  }, [period, project, revision]);
  const overview = page === "overview";
  return <>
    <section className="page-heading">
      <div><h1>{overview ? "Hiring overview" : "Recruitment reporting"}</h1>
        <p>{overview ? "Track requisitions, candidate progress, and placements by project" : "Review hiring performance and recruiting capacity by project"}</p></div>
      {overview && access.write.includes("requisitions") && <button className="primary" onClick={() => onOpen("requisitions")}><Plus size={17} /> New requisition</button>}
    </section>
    <div className="dashboard-toolbar"><div className="period-display"><CalendarDays size={16} /> {report ? dateLabel(report.start, monthDay) + " – " + dateLabel(report.end) : "Reporting period"}</div>
      <div className="filters"><select aria-label="Project filter" value={project} onChange={event => setProject(event.target.value)}><option value="">All projects</option>{projects.map(row => <option key={row.id} value={row.id}>{row.title}</option>)}</select>
        <select aria-label="Reporting period" value={period} onChange={event => setPeriod(Number(event.target.value))}><option value="28">Last 4 weeks</option><option value="56">Last 8 weeks</option><option value="90">Last 90 days</option><option value="365">Last 12 months</option></select></div></div>
    {error && <p role="alert" className="error">{error}</p>}
    {!report ? !error && <p role="status" className="panel empty">Loading hiring activity…</p> : <>
      <div className="metrics">{metrics.map(([key, label, caption]) =>
        <article key={key}><p>{label}</p><strong>{report[key].toLocaleString("en-IN")}</strong><small>{caption}</small></article>)}</div>
      {overview ? <>
        <div className="overview-grid"><Trend report={report} /><Pipeline report={report} /></div>
        <section className="panel table-panel"><div className="panel-heading"><div><h2>Requisitions to watch</h2><p>Open roles with the nearest target close dates</p></div>
          <button className="secondary compact" onClick={() => onNavigate("requisitions")}>View requisitions</button></div>
          <div className="table-scroll"><table><thead><tr><th>Position</th><th>Project</th><th>Target close</th><th>Days open</th><th>Status</th></tr></thead>
            <tbody>{report.recent.map(row => <tr key={row.id}><td><button className="table-link" onClick={() => onOpen("requisitions", row)}>{row.title}<small>{row.reference}</small></button></td><td>{row.project}</td><td>{dateLabel(row.data.target)}</td><td>{row.data.days_open}</td><td><Status value={row.status} /></td></tr>)}</tbody>
          </table></div>{report.recent.length === 0 && <p className="empty">No open requisitions match this view.</p>}</section>
      </> : <>
        <div className="tabs" aria-label="Report"><button className={reportTab === "Delivery" ? "tab active" : "tab"} onClick={() => setReportTab("Delivery")}>Delivery</button><button className={reportTab === "Capacity" ? "tab active" : "tab"} onClick={() => setReportTab("Capacity")}>Capacity</button><button className={reportTab === "Agencies" ? "tab active" : "tab"} onClick={() => setReportTab("Agencies")}>Agencies</button>
          {access.power_bi && <button className={reportTab === "Power BI" ? "tab active" : "tab"} onClick={() => setReportTab("Power BI")}>Power BI</button>}</div>
        {reportTab === "Delivery" && <><div className="overview-grid delivery-grid"><Trend report={report} /><section className="panel summary"><div className="panel-heading"><h2>Delivery measures</h2></div><dl><dt>Offer acceptance</dt><dd>{report.acceptance_rate == null ? "—" : report.acceptance_rate + "%"}</dd><dt>Average time to fill</dt><dd>{report.time_to_fill == null ? "—" : report.time_to_fill + " days"}</dd><dt>Interview rounds</dt><dd>{report.interviews}</dd></dl></section></div>
          <ReportTable title="Onboarding by year" columns={["Year", "Onboarded"]} rows={report.years.map(row => [row.year, row.onboarded])} /></>}
        {reportTab === "Capacity" && <><ReportTable title="Project allocation" columns={["Project", "Allocated", "Required", "Gap", "Period headcount", "Open roles", "Onboarded", "Revenue"]} rows={report.allocation.map(row => [row.name, row.allocated, row.required, row.gap, row.period_headcount, row.open, row.onboarded, row.revenue == null ? "—" : currency(row.revenue)])} />
          {report.movement && <p className="callout">Capacity recommendation: move up to {report.movement.count} from {report.movement.from} to {report.movement.to}.</p>}
          <ReportTable title="Headcount by role" columns={["Role", "Headcount"]} rows={Object.entries(report.headcount)} /></>}
        {reportTab === "Agencies" && <ReportTable title="Agency performance" columns={["Agency", "Submissions", "Onboarded", "Conversion", "Fee %"]} rows={report.agencies.map(row => [row.agency, row.submissions, row.onboarded, row.conversion == null ? "—" : row.conversion + "%", row.fee_percent ?? "—"])} />}
        {reportTab === "Power BI" && <iframe className="power-bi" title="Power BI report" src={access.power_bi} />}
      </>}
    </>}
  </>;
}

function Trend({ report }) {
  const max = Math.max(4, Math.ceil(Math.max(...report.series.map(row => Math.max(row.submissions, row.joins))) / 4) * 4);
  return <section className="panel trend"><div className="panel-heading"><div><h2>Hiring activity</h2><p>Candidate submissions and confirmed onboardings</p></div></div>
    <div className="chart-legend"><span><i /> Submissions</span><span><i /> Onboardings</span></div>
    <div className="chart" role="img" aria-label="Bar chart of candidate submissions and onboardings by period">
      <div className="axis">{[max, max * .75, max * .5, max * .25, 0].map(value => <span key={value}>{value}</span>)}</div>
      <div className="chart-body"><div className="gridlines">{Array.from({ length: 5 }, (_, i) => <i key={i} />)}</div>
        <div className="bars">{report.series.map(row => <div className="bar-group" key={row.label}><div className="bar-pair" title={dateLabel(row.label, monthDay) + " · " + row.submissions + " submissions · " + row.joins + " onboardings"}>
          <span style={{ height: (row.submissions / max * 100) + "%" }} /><span style={{ height: (row.joins / max * 100) + "%" }} /></div><small>{dateLabel(row.label, monthDay)}</small></div>)}</div>
      </div></div>
    <details className="chart-data"><summary>View chart data</summary><div className="table-scroll"><table><thead><tr><th>Period start</th><th>Submissions</th><th>Onboardings</th></tr></thead><tbody>{report.series.map(row => <tr key={row.label}><td>{dateLabel(row.label)}</td><td>{row.submissions}</td><td>{row.joins}</td></tr>)}</tbody></table></div></details>
  </section>;
}

function Pipeline({ report }) {
  const max = Math.max(1, ...report.pipeline.map(row => row.count));
  return <section className="panel pipeline"><div className="panel-heading"><div><h2>Candidate pipeline</h2><p>Submissions by current stage</p></div></div>
    <div className="pipeline-rows">{report.pipeline.map(row => <div key={row.stage}><span>{stageLabels[row.stage] || row.stage}</span><div className="track" aria-hidden="true"><i style={{ width: 100 * row.count / max + "%" }} /></div><strong>{row.count}</strong></div>)}</div>
  </section>;
}

function ReportTable({ title, columns, rows }) {
  function download() {
    const csv = [columns, ...rows].map(row => row.map(value => {
      const text = String(value);
      const safe = typeof value === "string" && /^[=+@-]/.test(text.trimStart()) ? "'" + text : text;
      return '"' + safe.replaceAll('"', '""') + '"';
    }).join(",")).join("\r\n");
    const url = URL.createObjectURL(new Blob(["\ufeff", csv], { type: "text/csv;charset=utf-8" }));
    const anchor = document.createElement("a"); anchor.href = url; anchor.download = title.toLowerCase().replaceAll(" ", "-") + ".csv";
    anchor.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  return <section className="panel table-panel report-table"><div className="panel-heading"><h2>{title}</h2><button className="secondary compact" onClick={download}><ArrowDownToLine size={16} /> Export CSV</button></div><div className="table-scroll"><table><thead><tr>{columns.map(col => <th key={col}>{col}</th>)}</tr></thead><tbody>{rows.map((row, i) => <tr key={i}>{row.map((value, j) => <td key={j}>{value}</td>)}</tr>)}</tbody></table></div>{rows.length === 0 && <p className="empty">No results for this period.</p>}</section>;
}

