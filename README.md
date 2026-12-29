# AutoDS Principal

Manufacturer-side app for AutoDS. This app runs on the principal's own Frappe site. It does not replace dealer AutoDS.

Principal is the overview module. Its workspace shows number cards and a chart. Dashboards named Principal, Principal Network, and Principal Support count dealers, connections, retail deliveries, and claims. Those dashboards read records that stay in Dealers and Support.

Dealers holds dealer network records and the AutoDS integration:

- Network Dealer, Dealer Make Appointment, Principal Target Issue
- Retail Delivery Report, Intake Batch
- AutoDS Export and Dealer Connection
- Captured Drafts, the queue that submits captured delivery drafts
- Native API Connection fields on Network Dealer, used to test a dealer site over pinned HTTPS

Support holds warranty and campaign records:

- Network Warranty Claim, including decision and failed-part return
- Claims Awaiting Decision
- Captured Drafts, the same queue for submitting captured claim drafts
- Recall and Bulletin, a campaign population across dealers

OEM Setup holds Make and Dealer Mgt Settings. Capture for Off AutoDS dealers stays staff entry or file import. Hourly pull, webhook receive, AutoDS Export apply, and Intake Batch insert draft Retail Delivery Report and draft Network Warranty Claim rows. Staff submit those drafts from Captured Drafts. A delivery in the same AutoDS payload is treated as captured for the matching On AutoDS claim check. Network Dealer stores API Key and API Secret as Password fields. See `docs/dealer-connectivity.md`. Claim decisions stay on Network Warranty Claim.

Desk lists Principal, Dealers, OEM Setup, and Support on the module dock, the same way ERPNext lists its modules. Each module keeps its workspace and icon. The ping and receive_export methods stay on `autods_principal.dealers.integration`. `autods_principal.principal.integration` re-exports them for the published webhook path. Dealer Connection stays in Dealers.

## Installation

```bash
cd $PATH_TO_YOUR_BENCH
bench get-app $URL_OF_THIS_REPO --branch main
bench --site <site> install-app autods_principal
```

## Site setup

The two sites talk over HTTPS with API keys. The full credential, webhook, retry, and logging steps are in `docs/autods-principal-integration.md`.

On the AutoDS dealer site:

1. Create an API user that can read Vehicle Delivery Note and Warranty Claim, write Repair Order, and write Principal Target.
2. In Principal Settings, set Site Identifier to the dealer hostname and set Dealer Code.
3. On Principal Connection, set the remote URL to the principal site.
4. Connect, then turn on Auto Sync.

On the principal site:

1. Create a Network Dealer with Participation On AutoDS and the same Site Identifier.
2. Create an API user with a receive role: System Manager, Principal Administrator, Principal Network Manager, or Principal Warranty.
3. Create a Dealer Connection for that dealer. Set the AutoDS URL and the AutoDS API key and secret. Both credentials must be entered for that URL. After a URL change, re-enter both credentials.
4. Connect, then Preview Remote Export or Retrieve Remote Export, then Pull Export. Preview and retrieval are read-only and do not import rows. Pull Export reports created, skipped, and rejected counts and a business outcome.

## Tests

```bash
python3 -m unittest autods_principal.test_rules autods_principal.test_autods_contract autods_principal.test_principal_module autods_principal.test_autods_remote autods_principal.test_diagnose_remote_settings autods_principal.test_preview_remote_export autods_principal.test_get_remote_export autods_principal.test_sync_reporting autods_principal.test_sync_reporting_corrections autods_principal.test_rel_012_source_docstatus autods_principal.test_dealer_connectivity autods_principal.test_site_integration autods_principal.test_dealer_migration_db autods_principal.test_dealer_connection_db autods_principal.test_sync_reporting_db
```

These tests do not need a Frappe site, except `test_dealer_migration_db` and `test_dealer_connection_db`, which run only when `AUTODS_TEST_ENV=1` and a local Frappe site is configured. They refuse production sites and do not call a live dealer site. See `docs/dealer-connectivity.md`.
