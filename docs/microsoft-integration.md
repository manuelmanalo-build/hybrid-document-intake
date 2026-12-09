# Microsoft integration for supplier certificates

The supplier-certificate pack ([ADR 0011](adr/0011-supplier-certificate-document-type.md)) runs on
its own with CSV reference data. Three optional adapters connect it to a Microsoft estate. Each one
is off until its settings are filled in, and none of them sits in the decision path: the rules read
reference data the platform has already stored, and people approve before anything is sent.

| Adapter | What it does | Where it runs |
|---|---|---|
| SharePoint intake | Picks up new or changed PDFs in a library folder and submits them like an upload | `sharepoint-intake` Compose service (profile `microsoft`) |
| Fabric reference data | Reads purchase orders, receipts, specifications, and the approved supplier list from views in a Fabric SQL analytics endpoint | `load_certificate_reference --source fabric`, run from your terminal |
| SharePoint filing and Dynamics 365 | On approval, moves the certificate to a Released or On hold folder, sets metadata columns, and posts the lot decision to a Dynamics 365 entity | The integration worker, when Microsoft credentials are set |

```
Supplier email or portal → SharePoint "Incoming" → sharepoint-intake → review queues
Dynamics 365 (Link to Fabric) + PLM data → Fabric views → load_certificate_reference → rules
Approval → outbox → integration worker → webhook · SharePoint "Released"/"On hold" · Dynamics 365
```

All three use one Microsoft Entra app registration with a client secret (client credentials). Put
every value in `.env`, never in code or chat. Use a test tenant with trial licenses.

## 1. Register the app

1. In the Microsoft Entra admin center, go to **App registrations > New registration**. Any name;
   single tenant; no redirect URI.
2. Note the **Directory (tenant) ID** and **Application (client) ID**.
3. Under **Certificates & secrets**, create a client secret and copy its value once.
4. In `.env`:

   ```bash
   INTAKE_MICROSOFT_TENANT_ID=<directory id>
   INTAKE_MICROSOFT_CLIENT_ID=<application id>
   INTAKE_MICROSOFT_CLIENT_SECRET=<secret value>
   ```

The sections below add only the permissions each adapter needs.

## 2. SharePoint intake and filing

**Library.** Create a site (for example "Receiving") with a document library and a folder named
`Incoming`. The filer creates `Released` and `On hold` on first use. To record decisions in the
library, add text columns such as `LotDecision`, `LotNumber`, and `PONumber`.

**Permission.** Add the Microsoft Graph application permission `Sites.Selected` and grant admin
consent. Then grant the app write access to the one site, as an administrator, with
`POST https://graph.microsoft.com/v1.0/sites/{site-id}/permissions`:

```json
{
  "roles": ["write"],
  "grantedToIdentities": [
    {"application": {"id": "<application id>", "displayName": "Certificate intake"}}
  ]
}
```

For a throwaway demo tenant, `Sites.ReadWrite.All` also works, but it reaches every site.

**Drive ID.** Look up the site, then its drives, in Graph Explorer:

```
GET https://graph.microsoft.com/v1.0/sites/{hostname}:/sites/{site-path}
GET https://graph.microsoft.com/v1.0/sites/{site-id}/drives
```

Copy the `id` of the document library's drive.

**Settings.**

```bash
INTAKE_SHAREPOINT_DRIVE_ID=<drive id>
INTAKE_SHAREPOINT_INTAKE_FOLDER=Incoming
INTAKE_SHAREPOINT_RELEASED_FOLDER=Released
INTAKE_SHAREPOINT_HOLD_FOLDER=On hold
INTAKE_SHAREPOINT_POLL_SECONDS=60
# Optional: lot-decision fields to column internal names.
INTAKE_SHAREPOINT_COLUMN_MAP={"decision": "LotDecision", "lot_number": "LotNumber", "po_number": "PONumber"}
```

**Run.**

```bash
docker compose --profile local --profile microsoft --env-file .env up --build --wait
```

Drop a certificate (for example `test-data/certificates/packets/C01_certificate.pdf`) into
`Incoming`. Within a poll interval it appears in the Certificates review queue. Approve it, and the
integration worker moves it to `Released` or `On hold` and fills the mapped columns.

**How it works.** The worker calls the drive's delta query, keeps PDFs whose parent is the intake
folder, and tracks each by item ID and content tag (`cTag`), which changes only when the file's
bytes change. The idempotency key is built from both, so a retry never creates a second document
for the same file version. The delta link is saved after each batch. Polling suits a laptop; a
public deployment can add Graph change notifications to trigger the same delta call sooner.

## 3. Fabric reference data

The rules need five tables. In Fabric they are views in one schema (default `intake`) of a
lakehouse or warehouse SQL analytics endpoint, with the same columns as the CSV files in
`test-data/certificates`:

| View | Columns | Typical source |
|---|---|---|
| `po_lines` | `po_number, line_number, supplier, part_number, revision, quantity, unit, status` | Dynamics 365 purchase order lines (Link to Fabric) |
| `goods_receipts` | `receipt_number, po_number, part_number, lot_number, quantity, unit, received_date, status` | Dynamics 365 product receipts and batch numbers |
| `part_revisions` | `part_number, revision, status, description, min_shelf_life_days` | PLM export |
| `spec_characteristics` | `part_number, revision, characteristic, aliases, unit, lower_limit, upper_limit` | PLM export (aliases separated by `;`) |
| `approved_suppliers` | `supplier, part_number, status` | Quality's approved supplier list |

**Getting the data in.** In Power Apps, **Link to Microsoft Fabric** makes Dynamics 365 data
available in OneLake; finance and operations tables are not selected by default, so add the
purchasing and receipt tables yourself. For PLM data without a connector, upload the export to the
lakehouse and load it to a table. Table and column names differ by version and configuration, so
write the views against what your lakehouse shows. A starting point, with Dynamics 365 table names
to check:

```sql
CREATE VIEW intake.po_lines AS
SELECT l.purchid AS po_number, CAST(l.linenumber AS int) AS line_number,
       v.name AS supplier, l.itemid AS part_number, r.revision,
       l.purchqty AS quantity, l.purchunit AS unit,
       CASE WHEN l.purchstatus = 3 THEN 'CLOSED' ELSE 'OPEN' END AS status
FROM purchline AS l
JOIN purchtable AS h ON h.purchid = l.purchid
JOIN vendors AS v ON v.accountnum = h.orderaccount         -- your vendor name source
JOIN plm_ordered_revisions AS r ON r.purchid = l.purchid    -- revision ordered, from PLM or a note
                                AND r.itemid = l.itemid;
```

**Access.** Add the app to the Fabric workspace with the Viewer role, and make sure your tenant's
admin settings allow service principals to use Fabric APIs.

**Load.** Run from the repository root in your terminal. `mssql-python` is Microsoft's SQL driver
and is not a project dependency, so add it for this command only:

```bash
export PYTHONPATH=.:services/api/src:services/orchestrator/src
export INTAKE_FABRIC_SQL_CONNECTION_STRING="Server=<endpoint>.datawarehouse.fabric.microsoft.com;Database=<lakehouse>;Authentication=ActiveDirectoryServicePrincipal;UID=<application id>;PWD=<secret>;Encrypt=yes"
uv run --with mssql-python python -m intake_api.load_certificate_reference \
    --source fabric --export-dir test-data/certificates-fabric
```

`--export-dir` validates every row and writes the five CSV files without touching a database.
Check that the authentication keyword is supported by your driver version; for a sign-in from your
own account, `Authentication=ActiveDirectoryInteractive` also works on a laptop. Then load the files
with the Compose job:

```bash
docker compose --env-file .env run --rm \
  -v ./test-data/certificates-fabric:/workspace/fabric:ro \
  certificate-reference-data python -m intake_api.load_certificate_reference /workspace/fabric
```

Without `--export-dir`, the command loads straight into the database at `INTAKE_DATABASE_URL`.

**Freshness.** Linked and mirrored data trails the source system. The platform records which
reference data it used, so decisions can be replayed. A production deployment should re-check the
lot in Dynamics 365 or the MES before it releases material.

## 4. Dynamics 365 lot decisions

On approval, the worker posts the lot decision to one OData entity in Dynamics 365 finance and
operations. Which entity depends on the installation: inventory blocking is how Supply Chain
Management holds received stock, quality orders track inspections, and many companies add their own
entity. A trial environment cannot be customized, so use an existing public entity there.

1. In Dynamics 365, go to **System administration > Setup > Microsoft Entra applications** and add
   the application ID with a user that has the needed security roles.
2. Open `https://<environment>.operations.dynamics.com/data/$metadata` and find the entity's public
   collection name and field names.
3. In `.env`:

   ```bash
   INTAKE_DYNAMICS_BASE_URL=https://<environment>.operations.dynamics.com
   INTAKE_DYNAMICS_LOT_DECISION_ENTITY=<public collection name>
   INTAKE_DYNAMICS_COMPANY=<legal entity, for example USMF>
   INTAKE_DYNAMICS_FIELD_MAP={"lot_number": "<batch field>", "decision": "<status field>", "event_key": "<unique reference field>"}
   ```

With a field map, only mapped fields are sent; the available fields are `event_key`, `decision`,
`certificate_number`, `supplier_name`, `po_number`, `part_number`, `part_revision`, `lot_number`,
`quantity`, `quantity_unit`, `receipt_number`, `reason_codes`, and `nonconformance_summary`.
Delivery is at least once, so map `event_key` to a field the entity keeps unique.

**No code alternative: Power Automate.** Point `INTAKE_ZAPIER_HOOK_URL_SUPPLIER_CERTIFICATE` at a
flow that starts with **When an HTTP request is received**, and use the Fin & Ops Apps connector
inside the flow. The request body is the same event as
`docs/integrations/samples/approved-supplier-certificate.json`, which can be pasted into the
trigger to generate its schema.

## What is sent, and what is not

- The outbox event carries the reviewed certificate data and the lot decision, never the PDF.
- SharePoint filing moves the existing file; nothing is uploaded back.
- A failure at any step fails the delivery, and the worker retries with backoff and moves the
  event to the dead-letter list after the maximum attempts, as for Zapier. The webhook and the
  SharePoint steps are safe to repeat.
- Secrets live only in `.env`; token requests and errors never log them.
