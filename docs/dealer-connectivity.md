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
10. If the hostname changes, re-enter the API Key and API Secret. Stored credentials are not sent to a new destination until that reauthorization.

Off AutoDS, Suspended, and Ended dealers cannot enable integration or run Test Connection. Credentials stay on the record when participation or status changes.

On the dealer site, create a dedicated API user, generate keys, and grant that user read access to Company. Do not paste production secrets into tickets or source control.

### Connection Status

This app keeps the three statuses **Not Tested**, **Connected**, and **Failed** so existing records and the original migration stay compatible. A failed test stores a structured **Connection Failure Category** such as `dns`, `tls`, `timeout`, `auth`, `json`, or `company_mapping`.

Auth-only connectivity without a Company Map can still reach **Connected**. That is a separate operational state from transactional integration: Enable Integration stays refused until one Company Map entry is verified. The Test Connection dialog says so when no company is mapped.

A failed test turns Enable Integration off.

### First named dealer

After this change is deployed and migrated, configure the dealer whose code is AM and whose legal name is AutoDS Motors with that dealer's own hostname. Do not put the hostname or keys in the connector. Leave Enable Integration off until Test Connection succeeds.

## Developer

- Native fields live on `Network Dealer`. They are not Custom Fields.
- `evaluate_dealer()` still validates identity. `NetworkDealer.validate()` derives the HTTPS base URL, restores server-owned connection metadata, classifies Password fields as unchanged, replaced, or removed, and enforces integration rules.
- Connection tests capture `connection_revision`, call the dealer site with no row lock held, then persist only if that revision is still current. The persist path locks the row, writes status, and on failure also clears Enable Integration.
- Simultaneous tests are allowed. Each test keeps the revision it observed. The first persist wins only while that revision is unchanged. A later persist for the same revision writes the same configuration's result. A configuration save during a test makes the in-flight result stale.
- `autods_principal.integrations.https_transport.HardenedHTTPSTransport` is the outbound HTTPS path for Test Connection and for Dealer Connection sync. It requires HTTPS, validates the endpoint, resolves public addresses, pins the IP, checks the socket peer, verifies the TLS certificate and hostname, refuses redirects and proxies, allows only fixed API paths, bounds reads, applies connect, read, and absolute deadlines, and returns sanitized error categories.
- `DealerClient` loads a dealer with `get_password()`. Credentials are sent only when `credential_destination` matches the current endpoint.
- `NetworkDealer.test_connection()` is whitelisted. It requires an authenticated integration manager with write permission. Ordinary saves cannot forge Connection Status, last test time, last error, or failure category.
- Patch `migrate_network_dealer_api_fields` copies legacy `custom_api_*` values onto the native fields after those columns exist. Patch `correct_network_dealer_api_fields` repairs sites that already ran the original patch: it fills an empty API Base URL from Site Identifier, leaves native encrypted credentials unchanged, and removes leftover `custom_api_*` Custom Fields only after verified migration. Masked Password values are not treated as proof that encrypted credentials are absent. Decryption failures stop cleanup. Missing native schema fails the patch. Native-only configs keep their credentials, status, and Enable Integration value.

## Deploy and migrate

Do not run these commands against production from this change set until an administrator schedules the migrate.

```bash
cd $PATH_TO_YOUR_BENCH
bench --site <site> migrate
```

After migrate, confirm each On AutoDS Network Dealer has an API Base URL derived from Site Identifier, leftover `custom_api_*` fields are gone, Enable Integration is still off unless a later successful test and company map allow it, and Test Connection is run again.

Automated tests:

```bash
python3 -m unittest autods_principal.test_rules autods_principal.test_autods_contract autods_principal.test_principal_module autods_principal.test_autods_remote autods_principal.test_dealer_connectivity autods_principal.test_site_integration autods_principal.test_dealer_migration_db
```

Those tests mock outbound HTTP or use a local HTTPS stub. They do not call a live dealer site. Frappe DB migration tests run only when `FRAPPE_SITE` and `FRAPPE_BENCH` are set.
