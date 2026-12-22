# Dealer connectivity

Native API Connection fields on Network Dealer let the principal site test a dealer AutoDS site over HTTPS. This slice does not sync records, run scheduled jobs, or create remote users.

Frappe token authentication is described in the [REST API documentation](https://docs.frappe.io/framework/user/en/api/rest). The connector sends `Authorization: token api_key:api_secret`.

## Administrator

1. Open an Active Network Dealer with Participation **On AutoDS**.
2. Set **Site Identifier** to the dealer hostname only, for example `dealer.example`. Do not enter a URL, port, path, query, or credentials.
3. Save. **API Base URL** is filled as `https://` plus that hostname.
4. Enter the dealer API Key and API Secret. Those values are Password fields. They are hidden on print and reports, and they are not copied.
5. Add every remote Company on **Company Map**. A map Site Identifier, when present, must match the dealer hostname.
6. Save, then use **Test Connection**. The test can run before integration is enabled.
7. The test checks, in order: `GET /api/method/ping` returns `pong`; `GET /api/method/frappe.auth.get_logged_user` returns a user other than Guest; `GET /api/resource/Company/<name>` succeeds for every company map row.
8. Turn on **Enable Integration** only after Connection Status is **Connected**.
9. Changing the hostname, credentials, or company map clears the successful test. Test again before enabling integration.

Off AutoDS, Suspended, and Ended dealers cannot enable integration or run Test Connection. Credentials stay on the record when participation or status changes.

On the dealer site, create a dedicated API user, generate keys, and grant that user read access to Company. Do not paste production secrets into tickets or source control.

### First named dealer

After this change is deployed and migrated, configure the dealer whose code is AM and whose legal name is AutoDS Motors with that dealer's own hostname. Do not put the hostname or keys in the connector. Leave Enable Integration off until Test Connection succeeds.

## Developer

- Native fields live on `Network Dealer`. They are not Custom Fields.
- `evaluate_dealer()` still validates identity. `NetworkDealer.validate()` also derives the HTTPS base URL and enforces integration rules.
- `autods_principal.integrations.dealer_client.DealerClient` loads a dealer with `get_password()`, uses timeouts, parses JSON, and returns sanitized results.
- Outbound calls are HTTPS only, TLS verification stays on, redirects are refused, DNS and the connected peer must be public addresses, and only the three fixed API paths are allowed.
- `NetworkDealer.test_connection()` is whitelisted. It requires an authenticated integration manager with write permission. It stores status, last test time, and a sanitized error. It does not update Last Successful Sync.
- Patch `migrate_network_dealer_api_fields` copies legacy `custom_*` values onto the native fields after those columns exist. It uses Frappe password APIs, skips masked placeholders, does not overwrite native values, does not enable integration, and removes only those legacy Custom Fields after a copy check. The patch is safe when the Custom Fields are absent.

## Deploy and migrate

Do not run these commands against production from this change set until an administrator schedules the migrate.

```bash
cd $PATH_TO_YOUR_BENCH
bench --site <site> migrate
```

Automated tests:

```bash
python3 -m unittest autods_principal.test_rules autods_principal.test_autods_contract autods_principal.test_principal_module autods_principal.test_autods_remote autods_principal.test_dealer_connectivity
```

Those tests mock outbound HTTP. They do not call a live dealer site.
