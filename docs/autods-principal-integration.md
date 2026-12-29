# AutoDS and Principal integration

This guide connects one AutoDS dealer site to one Principal site. The dealer site runs AutoDS on ERPNext. The principal site runs `autods_principal` on Frappe. Both sites must be reachable over HTTPS with a certificate the other site trusts.

The intended flow is:

1. A submitted Vehicle Delivery Note or Warranty Claim on AutoDS is sent to the principal webhook, or the principal pulls the same export.
2. Principal stores draft Retail Delivery Report and Network Warranty Claim rows. Staff submit those drafts from Captured Drafts.
3. A warranty decision or a Principal Target Issue is written back to AutoDS.
4. Repeat sends of the same dealer document name do not create a second principal row.

## Credentials

Create a dedicated API user on each site. Generate an API key and API secret for that user. Store the secrets only in the Password fields named below. Do not put them in source control, tickets, or chat.

### On the AutoDS dealer site

The principal site calls this user.

Grant:

- Read on Vehicle Delivery Note
- Read on Warranty Claim
- Write on Repair Order
- Write on Principal Target
- Read on Company, if you also use Network Dealer Test Connection

### On the Principal site

The AutoDS site calls this user.

Grant one receive role:

- System Manager
- Principal Administrator
- Principal Network Manager
- Principal Warranty

Also grant read on Make, so AutoDS can pull the principal Make list.

## Settings

Use the same identity values on both sites.

| Value | AutoDS field | Principal field | Example |
| --- | --- | --- | --- |
| Dealer hostname | Principal Settings, Site Identifier | Network Dealer, Site Identifier | `dealer.example` |
| Dealer code | Principal Settings, Dealer Code | Network Dealer, Dealer Code | `AM` |
| Dealer site URL | Dealer Connection, AutoDS URL | n/a | `https://dealer.example` |
| Principal site URL | Principal Connection, Remote URL | n/a | `https://principal.example` |
| Make code | Vehicle Make code | Make code | `TOY` |

Site Identifier is the hostname only. Do not enter `https://`, a port, a path, or credentials.

Remote URL and AutoDS URL must be HTTPS site addresses with no path.

## Webhook URLs

AutoDS posts deliveries and claims to:

```text
https://principal.example/api/method/autods_principal.principal.integration.receive_export
```

AutoDS Connect checks:

```text
https://principal.example/api/method/frappe.auth.get_logged_user
https://principal.example/api/method/autods_principal.principal.integration.ping
```

Principal pulls the dealer export from:

```text
https://dealer.example/api/method/autods.principal_management.principal_export.get_export
```

The same AutoDS app also publishes a System Manager diagnostics method:

```text
https://dealer.example/api/method/autods.principal_management.principal_export.get_export_diagnostics
```

Principal writes a decision or target to:

```text
https://dealer.example/api/method/autods.principal_management.principal_inbound.receive
```

Every call sends:

```text
Authorization: token api_key:api_secret
Accept: application/json
```

POST bodies are JSON.

## Configure the AutoDS dealer site

1. Install AutoDS and open Principal Settings.
2. Set Site Identifier to the dealer hostname.
3. Set Dealer Code to the Network Dealer code used on the principal site.
4. Add a Principal Connection row:
   - Company and Vehicle Make for this dealer
   - Supplier
   - Remote URL `https://principal.example`
   - Remote Company: the principal organization name
   - API Key and API Secret of the principal receive user
   - Enabled
5. Save.
6. Use Connect on that row.
7. Turn on Auto Sync only after Connect succeeds.

Connect must log in and receive a successful principal ping. A Principal app site does not provide an ERPNext Company record. After the matching AutoDS update, Connect skips the Company lookup when the ping identifies `autods_principal`. Other remotes still need Company. AutoDS then treats a receive with rejected rows as Failed so Auto Sync can retry. Temporary HTTPS failures retry on both sites.

## Configure the Principal site

1. Install `autods_principal` and migrate.
2. Create each Make, using the same code AutoDS stores on Vehicle Make.
3. Create a Dealer Make Appointment for the dealer, make, and dates.
4. Create a Network Dealer:
   - Participation On AutoDS
   - Status Active
   - Site Identifier equal to the AutoDS Site Identifier
5. Optional connectivity check: enter the dealer API key and secret on Network Dealer, add Company Map rows, then Test Connection. That check talks to the dealer site. It does not pull deliveries.
6. Create a Dealer Connection for the same dealer:
   - AutoDS URL `https://dealer.example`
   - API Key and API Secret of the AutoDS API user
   - Enabled
7. Use Connect. If Connect authenticates but identity is uncertain, use Diagnose Remote Settings.
8. Use Preview Remote Export on the saved Dealer Connection before Pull Export. Preview retrieves the remote export with the stored credentials and reports Make codes, chassis dependencies, master data gaps, and import blockers. It does not import rows, change last Connect status, write a sync log, or create Make or appointment records.
9. Use Retrieve Remote Export when you need the complete permitted source payload. That action is read-only and does not map or import rows.
10. Correct missing Make codes and dealer appointments on the normal forms after confirming the codes and authorized dates. Preview again, then Pull Export.

If Connect authenticates but the export fails, use Diagnose Remote Settings on the saved Dealer Connection. That read-only check logs in, reads only Site Identifier and Dealer Code from remote Principal Settings, and compares them with the linked Network Dealer. It does not change last Connect status, write a sync log, or pull export data.

### Preview Remote Export

Open a saved Dealer Connection and use **Connection > Preview Remote Export**. The button is shown only for saved records and users with write permission, the same authorization as Connect and Diagnose Remote Settings. Preview can run when last Connect failed, a previous pull failed, or the Principal site has no Make, appointment, or delivery records.

The stored API Key and API Secret must be present and bound to the current AutoDS URL. Callers cannot supply a URL, credentials, path, method, or DocType. The preview uses the fixed export endpoint.

The response separates execution `status` from `import_readiness`:

| Status | Meaning |
| --- | --- |
| `success` | The export was retrieved and analyzed. |
| `failed` | Authentication, destination, contract, identity, or size checks failed. |
| `empty` | The export contained no deliveries or claims. |
| `ready` | Every previewed row is ready, already imported, or ready for cancellation. |
| `ready_after_dependency` | Remaining work depends on another row in the same export. |
| `blocked` | At least one row is blocked or cannot be determined. |

Row `import_status` values are `ready_for_import`, `ready_after_dependency`, `already_imported`, `ready_for_cancellation`, `blocked`, and `cannot_determine`.

Preview processes deliveries before claims in memory, matching Pull Export. A captured draft delivery is enough for claim draft import. Claim submit still needs a submitted delivery. A blocked or cancelled delivery is not an available dependency.

Missing Make codes and missing or short appointments are listed as master data gaps. Delivery dates show required coverage. They are not the authorized appointment start date. Confirm Make codes and dealer authorization before creating master data. Preview does not create those records.

The preview does not guarantee the later Pull Export result. Local or remote data may change between preview and import. Preview returns allowlisted troubleshooting fields only. It does not return API secrets, raw remote bodies, customer identity, repair descriptions, or financial details. Remote values are escaped in the dialog.

The connector already rejects remote responses larger than 1,000,000 bytes. Preview also stops at 500 export rows and the dialog renders at most 100 delivery or claim rows. Summary counts still include every previewed row. Oversized exports fail safely.

Recommended workflow:

1. Diagnose Remote Settings.
2. Connect.
3. Preview Remote Export.
4. Retrieve Remote Export if the complete permitted source payload is needed.
5. Review master data gaps.
6. Confirm Make codes and dealer authorization.
7. Correct master data through normal authorized forms.
8. Preview Remote Export again.
9. Execute Pull Export.
10. Review Dealer Sync Log.
11. Verify successful automatic hourly synchronization.

### Retrieve Remote Export

Open a saved Dealer Connection and use **Connection > Retrieve Remote Export**. The button uses the same authorization as Preview Remote Export: an authenticated user, a saved record, and read plus write permission. Callers cannot supply a URL, path, credentials, or payload. The method reloads the saved connection and calls `connection_payload()`.

The Desk form invokes the whitelisted document method `DealerConnection.get_remote_export` through `frm.call`. Frappe runs that controller method through `run_doc_method`. The method then reloads the saved Dealer Connection and ignores caller-supplied destination fields. This app does not add a separate module-level `/api/method/autods_principal...` path for retrieval.

Retrieval authenticates, then performs a fresh `GET` of:

```text
https://dealer.example/api/method/autods.principal_management.principal_export.get_export
```

The response returns the complete permitted source payload. It does not call `map_delivery()` or `map_claim()`, and it does not normalize business values such as posting dates or odometer strings. Prohibited sensitive fields are rejected. They are not silently removed from business rows.

A successful response includes `status`, `retrieved_at`, `payload`, `summary`, `payload_hash`, and `validation`. `summary` contains `delivery_count`, `claim_count`, and `total_rows`. `validation` contains `site_matches`, `dealer_matches`, `contract_valid`, `duplicate_references`, and `draft_rows`. `duplicate_references` and `draft_rows` are integer counts. Extra metadata such as dealer identity, hash notes, and findings may remain outside `payload`. `payload` itself is unchanged. `payload_hash` is the SHA-256 of a normalized in-memory copy. The returned payload keeps its original key and row order. Matching hashes mean the retrieved export is stable. They do not mean importer idempotency.

Retrieve Remote Export does not call Connect, Pull Export, `apply_rows()`, `apply_export()`, `mark_successful_sync()`, or `write_sync_log()`. It does not insert, save, submit, cancel, delete, or cache the payload.

Optional diagnostics use the same authorization and call:

```text
https://dealer.example/api/method/autods.principal_management.principal_export.get_export_diagnostics
```

That AutoDS method is limited to System Manager. Diagnostics counts come from the remote payload. A diagnostics failure does not block Retrieve Remote Export.

Hourly jobs then continue without a person:

- Principal pulls every enabled Dealer Connection whose last Connect succeeded.
- AutoDS, when Auto Sync is on, sends the current export and pulls Make.

## What each side stores

Principal receive and pull insert drafts. They do not submit. A second send of the same dealer document name is ignored.

A claim is accepted only after the matching delivery for that chassis is already captured. If AutoDS sends a claim first, Principal rejects that row. Principal fails the webhook when any row is rejected, keeps rows that were already accepted, and writes Dealer Sync Log. AutoDS can then retry. After the matching AutoDS update, a claim send also includes the matching submitted delivery when that delivery exists.

Dealer Sync Log records Connect, Pull, inbound receive, and write-back. API secrets are redacted.

## Synchronization reporting

Each import execution gets one execution ID and one Dealer Sync Log summary. Row results are stored on Dealer Sync Result. Hourly sync also writes one Dealer Sync Run aggregate. Raw exports are not stored.

Terminal counters reconcile as:

```text
total_rows = created + updated + skipped + cancelled + rejected + conflicts + unprocessed
```

Warnings are counted separately. The importer does not update existing documents, so `updated` stays 0. A skipped row means the source identity was already imported (`ALREADY_IMPORTED`). It does not mean the source content was compared and found unchanged.

Legacy response fields remain: `accepted`, `rejected`, `row_count`, `exceptions`, and `site_identifier`. `accepted` is `created + updated + skipped + cancelled`.

Business outcomes are Success, No Changes, Partial Success, and Failed. Technical status is Complete or Failed. The legacy `outcome` field stays Success or Failed. Partial Success and Failed keep legacy outcome Failed. A valid empty export is No Changes.

`last_successful_sync` advances only for Success and No Changes. Partial Success and Failed do not advance it.

A missing On AutoDS delivery dependency still rejects the claim. Draft delivery still satisfies claim capture. The rejection message is: `No matching non-cancelled retail delivery exists for this dealer and chassis.`

Historical logs without an execution ID keep unknown counters. Desk shows Unknown instead of treating default zeros as verified counts. A newly recorded retrieval failure is a structured result with `stats_available = 0` and an execution-level `failure_reason_code`.

Hourly sync inspects each dealer business outcome, continues after a dealer failure, commits each dealer as its own transaction boundary, and writes one Dealer Sync Run. It does not write a second authoritative failure log. Success plus No Changes is Success. Known operation totals stay distinguishable from unavailable statistics. Scheduled Job Log stays on framework values. Pull Export timing includes remote retrieval.

Temporary HTTPS failures are retried up to three times. Login failures and validation errors are not retried.

## After a failed send

1. Open Dealer Sync Log on the principal site and Principal Sync Log on the AutoDS site.
2. Confirm both Site Identifier values match.
3. Confirm the principal receive user still has a receive role.
4. Confirm Dealer Connection is Enabled and last Connect succeeded.
5. Confirm the Make code exists and the dealer is appointed for that make on the delivery date.
6. Pull Export again, or wait for the hourly jobs.

## Manual fallback

If a webhook cannot run, export the AutoDS payload and apply it on AutoDS Export, or Pull Export from Dealer Connection. File apply is not idempotent: a document already reported is rejected. Pull and webhook receive are idempotent.
