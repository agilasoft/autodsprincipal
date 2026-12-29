# Dealer connectivity

Native API Connection fields on Network Dealer let the principal site test a dealer AutoDS site over HTTPS. Dealer Connection pull and write-back use the same pinned HTTPS transport. This slice does not create remote users.

Frappe token authentication is described in the [REST API documentation](https://docs.frappe.io/framework/user/en/api/rest). The connector sends `Authorization: token api_key:api_secret`.

## Administrator

1. Open an Active Network Dealer with Participation **On AutoDS**.
2. Set **Site Identifier** to the dealer hostname only, for example `dealer.example`. Do not enter a URL, port, path, query, or credentials.
3. Save. **API Base URL** is filled as `https://` plus that hostname.
4. Enter the dealer API Key and API Secret. Those values are Password fields. They are hidden on print and reports, and they are not copied.
5. Add every remote Company on **Company Map**. A map Site Identifier, when present, must match the dealer hostname.
6. Save, then use **Test Connection**. The form must already be saved and must have no unsaved changes. The test can run before integration is enabled.
7. The test checks, in order: `GET /api/method/ping` returns `pong`; `GET /api/method/frappe.auth.get_logged_user` returns a nonempty user name other than Guest; `GET /api/resource/Company/<name>` succeeds for every company map row.
8. Turn on **Enable Integration** only after Connection Status is **Connected** and at least one Company Map row is present.
9. Changing the hostname, credentials, company map, participation, or Active/Suspended/Ended status clears the successful test. Test again before enabling integration.
10. Rotating one credential is allowed while the hostname stays the same. If the hostname changes, re-enter **both** the API Key and the API Secret. Replacing only one credential does not authorize the unchanged credential for the new destination. A missing stored destination fails closed: credentials are not sent.

Off AutoDS, Suspended, and Ended dealers cannot enable integration or run Test Connection. Credentials stay on the record when participation or status changes. Off AutoDS dealers do not keep an API Base URL.

On the dealer site, create a dedicated API user, generate keys, and grant that user read access to Company. Do not paste production secrets into tickets or source control.

### Connection Status

This app keeps the three statuses **Not Tested**, **Connected**, and **Failed** so existing records and the original migration stay compatible. A failed test stores a structured **Connection Failure Category** such as `dns`, `tls`, `timeout`, `auth`, `json`, or `company_mapping`.

Auth-only connectivity without a Company Map can still reach **Connected**. That is a separate operational state from transactional integration: Enable Integration stays refused until one Company Map entry is verified. The Test Connection dialog says so when no company is mapped.

A failed test turns Enable Integration off.

### First named dealer

After this change is deployed and migrated, configure the dealer whose code is AM and whose legal name is AutoDS Motors with that dealer's own hostname. Do not put the hostname or keys in the connector. Leave Enable Integration off until Test Connection succeeds. If Credential Destination is empty after migrate, re-enter both credentials before Test Connection.

## Developer

- Native fields live on `Network Dealer`. They are not Custom Fields.
- `evaluate_dealer()` still validates identity. `NetworkDealer.validate()` derives the HTTPS base URL, restores server-owned connection metadata, classifies Password fields as unchanged, replaced, or removed, and enforces integration rules.
- Credential destination binding is stored on the document. Clients do not substitute the current endpoint when that field is empty. `next_credential_destination()` keeps an existing binding when one credential is rotated at the same endpoint, and it requires both credentials to be re-entered after an endpoint change.
- Connection tests capture `connection_revision`, call the dealer site with no row lock held, then persist only if that revision is still current. The persist path takes a Frappe `for_update` lock, reloads the document, writes status, and on failure also clears Enable Integration.
- Simultaneous tests are allowed. Each test keeps the revision it observed. Persist takes the row lock in arrival order. While the revision is unchanged, a later persist for that same revision writes that configuration's result, so the last writer wins. A configuration save during a test increments the revision, so the in-flight result is stale and is discarded. A change followed by a reversion still increments the revision twice, so the original in-flight test stays stale.
- `autods_principal.integrations.https_transport.HardenedHTTPSTransport` is the outbound HTTPS path for Test Connection and for Dealer Connection sync. It requires HTTPS, validates the endpoint, resolves public addresses, pins the IP, checks the socket peer, verifies the TLS certificate and hostname, refuses redirects and proxies, allows only fixed API paths, bounds reads, and applies one absolute monotonic deadline across DNS, TCP, TLS, request, headers, body, address fallback, retry delays, and retries. Slow fragments cannot extend the request past that deadline. Connect and read inactivity timeouts still apply inside the remaining deadline.
- JSON parsing rejects invalid UTF-8, excessive nesting, resource-limit overruns, and unexpected structures. HTTP handling rejects invalid or duplicate Content-Length, ambiguous Transfer-Encoding, and incomplete or oversized bodies. Parser exceptions stay inside connection-failure handling. Export payloads are not rewritten because a business value contains a credential substring. Diagnostics, logs, errors, and Test Connection results still redact secrets.
- `DealerClient` loads a dealer with `get_password()`. Credentials are sent only when `credential_destination` matches the current endpoint.
- `NetworkDealer.test_connection()` is whitelisted. It requires an authenticated integration manager with write permission. Ordinary saves cannot forge Connection Status, last test time, last error, or failure category.
- Patch `migrate_network_dealer_api_fields` copies recognized legacy `custom_api_*` Custom Fields onto the native fields after those columns exist. Patch `correct_network_dealer_api_fields` repairs sites that already ran the original patch. Patch `finalize_network_dealer_connectivity` is the later idempotent repair: leftover obsolete columns alone do not invalidate a native Connected dealer or an enabled integration; native credentials stay; mixed-source pairs keep native values and are flagged; decryption failures block cleanup; missing schema fails; only recognized legacy fields are removed; Off AutoDS dealers lose API URLs; cleanup is verified; a correct config is left unchanged. Migration does not implicitly authorize credentials for an unverified destination.

## Deploy and migrate

Do not run these commands against production from this change set until an administrator schedules the migrate.

```bash
cd $PATH_TO_YOUR_BENCH
bench --site <site> migrate
```

After migrate, confirm each On AutoDS Network Dealer has an API Base URL derived from Site Identifier, leftover `custom_api_*` fields are gone, Enable Integration is still off unless a later successful test and company map allow it, and Test Connection is run again. If credentials are present and Credential Destination is empty, re-enter both credentials.

Automated tests:

```bash
python3 -m unittest autods_principal.test_rules autods_principal.test_autods_contract autods_principal.test_principal_module autods_principal.test_autods_remote autods_principal.test_diagnose_remote_settings autods_principal.test_preview_remote_export autods_principal.test_get_remote_export autods_principal.test_sync_reporting autods_principal.test_sync_reporting_corrections autods_principal.test_rel_012_source_docstatus autods_principal.test_dealer_connectivity autods_principal.test_site_integration autods_principal.test_dealer_migration_db autods_principal.test_dealer_connection_db autods_principal.test_sync_reporting_db
```

Those tests mock outbound HTTP or use a local HTTPS stub. They do not call a live dealer site. Frappe DB tests run only when `AUTODS_TEST_ENV=1`, `FRAPPE_SITE`, and `FRAPPE_BENCH` are set, and they refuse production site names. A skipped mandatory DB test is missing verification.
