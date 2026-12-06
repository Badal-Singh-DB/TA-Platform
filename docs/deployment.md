# Deployment and acceptance

## Runtime

- From the project root, build with `npm --prefix frontend run build`. Serve `backend.app.ta:app` behind an HTTPS reverse proxy. Use `/api/ta/health` as a database-backed readiness probe.
- Set `TA_DEMO=false`, `TA_SECURE_COOKIES=true`, and `TA_DATABASE_URL=postgresql+psycopg://...` using a dedicated PostgreSQL database. Set an initial administrator email and Microsoft directory object ID when using Entra, or provide an initial administrator password of at least 12 characters. Keep provider secrets in the runtime secret store. Use PostgreSQL roles, backups, encryption, and a reverse-proxy body limit that accommodates 8 MB attachments. Configure trusted proxy headers for the actual reverse proxy.
- The first start creates the initial schema and administrator. Configure client, project and agency access before importing candidate data. Test with synthetic data against a staging instance before go-live.
- The `Dockerfile` packages the built UI and API in a non-root runtime. Build with `docker build -t ta-platform .` and inject the production settings at runtime.

## Microsoft and ZIP

| Integration | Application surface | Tenant configuration |
| --- | --- | --- |
| Entra ID | OAuth authorization flow and fixed-role accounts mapped by directory object ID | Register the callback `/api/ta/auth/callback` and delegated Graph `User.Read`. Configure the tenant, client, secret and redirect URL. Enforce MFA in tenant Conditional Access. |
| Microsoft Forms | Bearer-protected intake at `POST /api/ta/integrations/forms` and an optional agency form link | Connect an approved form and automation. Map the agency from a trusted source and submit candidate email, source, agency ID and requisition ID. |
| Power BI | Reports tab supports an authenticated `app.powerbi.com` embed URL | Configure the tenant report, underlying data mapping, viewer licenses and Power BI row-level security independently. |
| ZIP | Authenticated, paginated GET feeds for requisitions, candidates and offers | Agree the field contract and set a distinct integration token. This implementation serves the feed from PostgreSQL. |
| Power Automate | `python -m backend.app.ta_notifications` sends queued joins and creates a Monday briefing on an IST schedule | Set `TA_POWER_AUTOMATE_URL`, schedule the worker periodically, and deduplicate deliveries by event ID in the receiving flow. Configure stakeholder recipients and agency routing in the flow. |
| SharePoint | `python -m backend.app.ta_sharepoint` moves staged attachments to a configured SharePoint folder. Downloads continue through the same role-scoped API. | Configure an approved site and library folder, grant a dedicated application `Sites.Selected` with write access on that site, and set `TA_SHAREPOINT_CLIENT`, `TA_SHAREPOINT_SECRET`, `TA_SHAREPOINT_DRIVE`, and `TA_SHAREPOINT_FOLDER`. The tenant comes from `TA_ENTRA_TENANT`. Schedule the worker periodically. [Microsoft Graph selected permissions](https://learn.microsoft.com/graph/permissions-selected-overview) |
| Dataverse | Operational records are stored in PostgreSQL. | Native Dataverse tables, security roles, and flows are outstanding. |

## Migration and cutover

The migration command reads a normalized XLSX workbook. Use one worksheet per supported record group, named `clients`, `projects`, `agencies`, `templates`, `resources`, `requisitions`, `candidates`, `interviews`, or `offers`. Each sheet requires `key`, `title`, and `status` columns. Use `parent_ref` and `agency_ref` for relationships, and use the same field names as the corresponding application payloads for other columns. Keys are unique across the workbook.

```powershell
python -m backend.app.ta_migrate mapped-2026.xlsx --actor admin@your-company.example
python -m backend.app.ta_migrate mapped-2026.xlsx --actor admin@your-company.example --apply
```

The first invocation validates without committing and reports read, valid, and rejected rows. Apply commits a clean workbook as a single transaction. Link parent keys within the workbook or use existing record IDs. Historical terminal stages require a customer-approved mapping and replay plan. No source workbook was supplied or migrated. For cutover, freeze the source, snapshot PostgreSQL, reconcile counts and relationships in staging, and record the rollback and correction window before the production import.

## Acceptance limits

Client and recruiter assignments, sourceable requisitions, candidate and interview workflows, offer reissue, placements, audit history, scoped agency views and operational reports are implemented in the application. The agency joining event is persisted for delivery. Tenant configuration and acceptance for Entra, SharePoint, Forms, Power BI and Power Automate remain outstanding, along with native Dataverse, a client-specific historical migration, approved scoring and staffing formulae, and client production deployment. Local reports use configurable headcount targets and a simple capacity difference. Configure a separate production environment and validate access with the actual user and agency provisioning model before using live candidate data.

## Streamlit Community Cloud

Deploy the React demo from the [Streamlit Community Cloud dashboard](https://share.streamlit.io/). Select repository `Badal-Singh-DB/TA-Platform`, branch `main`, and main file `streamlit_app.py`. Choose Python 3.12 under Advanced settings. Streamlit serves the prebuilt React workspace as a custom component. The component uses the existing FastAPI workspace inside the Streamlit process. Microsoft Entra sign-in is available through the standalone FastAPI deployment.

The demo starts with synthetic data in SQLite. Cloud storage may reset on redeploy or restart. Use only synthetic data in this deployment. If enabling NVIDIA features, add `NVIDIA_API_KEY` in the app's [Secrets settings](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/secrets-management). Set `TA_SECURE_COOKIES = "true"` there for the hosted HTTPS app.

Run the same entry point locally from the repository root:

```powershell
python -m pip install -r requirements.txt
python -m streamlit run streamlit_app.py
```

The Cloud checkout includes `frontend/streamlit_dist`. After changing the React source, run `npm --prefix frontend ci`, `npm --prefix frontend run build`, and `npm --prefix frontend run build:streamlit`. Commit both updated bundles with the source. Streamlit Community Cloud uses the committed component files directly.

## Portfolio demo hosting

Run `docker compose up --build` from the project root and open `http://127.0.0.1:8080`. Compose uses a local SQLite volume and reads `NVIDIA_API_KEY` from your local environment or ignored `.env` file.

For a free public preview, connect the project repository to Render, create a Web Service using the Docker runtime, and use the root `Dockerfile`. Set `TA_DEMO=true`, `TA_SECURE_COOKIES=true`, and `TA_DATABASE_URL=sqlite:////var/lib/talent/demo.db`. Add the provider key through Render's secret settings if the preview should use live parsing. Set the health-check path to `/api/ta/health`. The free service uses ephemeral storage, so sample review history can disappear on restart. Use only fictional data in this public demo. [Render Docker deployment](https://render.com/docs/your-first-deploy) · [Free service limits](https://render.com/docs/free)

