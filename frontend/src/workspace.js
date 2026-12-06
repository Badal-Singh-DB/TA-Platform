export const today = () => new Date().toLocaleDateString("en-CA");
export const dateLabel = (value, options = { day: "numeric", month: "short", year: "numeric" }) =>
  value ? new Intl.DateTimeFormat("en-IN", options).format(new Date(value.length === 10 ? value + "T00:00:00" : value)) : "—";
export const currency = value => new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR" }).format(value);
export const initials = name => name.trim().split(/\s+/).slice(0, 2).map(part => part[0].toUpperCase()).join("");
export const query = values => new URLSearchParams(Object.entries(values).filter(([, value]) => value !== "" && value != null)).toString();

export async function api(path, options = {}) {
  const headers = { "X-TA-Client": "workspace", ...options.headers };
  if (options.body && !(options.body instanceof FormData)) headers["Content-Type"] = "application/json";
  const response = import.meta.env.MODE === "streamlit"
    ? await (await import("./streamlit")).requestFromStreamlit(path, options)
    : await fetch("/api/ta" + path, { ...options, headers });
  if (!response.ok) {
    const payload = await response.json().catch(() => ({}));
    const detail = Array.isArray(payload.detail)
      ? payload.detail.map(item => String(item.loc.at(-1)).replaceAll("_", " ") + " · " + item.msg).join(". ")
      : payload.detail;
    const error = new Error(detail || "The workspace could not complete the request.");
    error.status = response.status;
    throw error;
  }
  if (options.binary) return response.blob();
  return response.status === 204 ? null : response.json();
}

const field = (key, label, type = "text", choices, required = false) => ({ key, label, type, choices, required });
const statuses = {
  requisitions: ["Yet to Open", "Open", "Active", "On Hold", "Cancelled", "Closed"],
  candidates: ["Sourced", "Screening", "Interview Rounds", "Final Select", "Offered", "Joined", "Rejected", "On Hold", "Placed"],
  interviews: ["Scheduled", "Cleared", "Rejected", "Cancelled"],
  offers: ["Released", "Awaiting Response", "Accepted", "Declined", "Lapsed", "Joined"],
  placements: ["Placed"],
};
function module(name, one, title, description, parent, fields, columns) {
  return { name, one, title, description, parent, fields, columns };
}
export const modules = {
  requisitions: module("Requisitions", "requisition", "Position title", "Manage hiring demand, sourcing readiness, and target close dates.", ["projects", "Project"], [
    field("hiring_manager","Hiring manager"), field("business_unit","Business unit"), field("team","Team"), field("reference","Client reference"),
    field("recruiter","Recruiter email","email"), field("requisition_type","Requisition type","select",["New","Backfill"]),
    field("opened","Open date","date",null,true), field("target","Target close date","date",null,true),
    field("backup_for","Backup requisition","record","requisitions"), field("jd","Job description","textarea")
  ], [["project","Project"],["data.target","Target close"],["data.days_open","Days open"]]),
  candidates: module("Candidates", "candidate", "Full name", "Review submissions and follow candidate progress.", ["requisitions","Requisition"], [
    field("email","Email","email",null,true), field("phone","Phone","tel"), field("source","Source","select",["Direct","Agency"]),
    field("submitted_on","Submission date","date"), field("score","Recruiter score","number"),
    field("referral","Available for other roles","checkbox"), field("summary","Recruiter summary","textarea"), field("resume","Resume text","textarea")
  ], [["parent_title","Requisition"],["data.source","Source"],["data.score","Score"]]),
  interviews: module("Interviews", "interview", "Interview title", "Schedule rounds and record interview outcomes.", ["candidates","Candidate"], [
    field("round","Round","number",null,true), field("scheduled_at","Scheduled for","datetime-local",null,true), field("outcome","Outcome","textarea")
  ], [["parent_title","Candidate"],["data.round","Round"],["data.scheduled_at","Scheduled"]]),
  offers: module("Offers", "offer", "Offer label", "Release offers, track responses, and confirm joining.", ["candidates","Candidate"], [
    field("offer_date","Offer date","date",null,true), field("joining_date","Expected joining date","date",null,true),
    field("amount","Placement fee (INR)","money"), field("template_id","Offer template","record","templates")
  ], [["project","Project"],["data.offer_date","Issued"],["data.joining_date","Expected joining"]]),
  placements: module("Placements", "placement", "", "Find onboarded candidates, joining dates, and placement revenue.", null, [],
    [["project","Project"],["data.joined","Joined"],["data.revenue","Revenue"]]),
  projects: module("Projects", "project", "Project name", "Manage client engagements and recruiting capacity.", ["clients","Client"], [
    field("manager","Manager"), field("location","Location"), field("contact","Point of contact"), field("fee","Fee (INR)","money"),
    field("required_capacity","Required capacity","number"), field("productivity_benchmark","Productivity benchmark","number"),
    field("template","Project template"), field("payment_process","Payment process","textarea")
  ], [["parent_title","Client"],["data.manager","Manager"],["data.location","Location"]]),
  clients: module("Clients", "client", "Client name", "Maintain the client directory.", null,
    [field("location","Location"),field("contact","Point of contact")], [["data.location","Location"],["data.contact","Point of contact"]]),
  agencies: module("Agencies", "agency", "Agency name", "Manage agency partners and contract terms.", null, [
    field("email","Contact email","email",null,true), field("msa_start","Contract start","date"),field("msa_end","Contract end","date"),
    field("commission","Commission (%)","money"), field("payment_terms","Payment terms","textarea")
  ], [["data.email","Contact"],["data.commission","Commission (%)"],["data.msa_end","Contract end"]]),
  resources: module("Resources", "allocation", "Resource name", "Maintain recruiter allocation periods and roles.", ["projects","Project"], [
    field("role","Role","select",["Recruiter","Coordinator","Team Lead","Analyst"]), field("start","Start date","date",null,true),field("end","End date","date")
  ], [["project","Project"],["data.role","Role"],["data.start","Start date"]]),
  templates: module("Offer templates", "template", "Template name", "Maintain offer language by client.", ["clients","Client"],
    [field("body","Offer language","textarea")], [["parent_title","Client"],["updated_at","Updated"]]),
};
for (const [key, item] of Object.entries(modules)) item.statuses = statuses[key] ?? ["Active", "Inactive"];
export const attachmentKinds = new Set(["requisitions","candidates","agencies","templates"]);
export const stageChoices = { Sourced:["Screening","Interview Rounds","On Hold","Rejected"],
  Screening:["Interview Rounds","Final Select","On Hold","Rejected"], "Interview Rounds":["Final Select","On Hold","Rejected"],
  "Final Select":["On Hold","Rejected"], "On Hold":["Sourced","Screening","Interview Rounds","Rejected"] };
export const offerChoices = { Released:["Awaiting Response","Accepted","Declined","Lapsed"],
  "Awaiting Response":["Accepted","Declined","Lapsed"], Accepted:["Joined","Declined","Lapsed"] };

