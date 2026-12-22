# AutoDS Principal

Manufacturer-side Dealer Mgt app for AutoDS. This app runs on the principal's own Frappe site. It does not replace dealer AutoDS.

Dealer Mgt holds every dealer-related record and the AutoDS integration:

- Make, Network Dealer, Dealer Make Appointment, Principal Target Issue
- Retail Delivery Report, Network Warranty Claim, Intake Batch
- AutoDS Export, which accepts a least-privilege snapshot from an On AutoDS dealer site

Capture for Off AutoDS dealers is staff entry or file import. Capture for On AutoDS dealers is the same, plus AutoDS Export. Live pull or push against a dealer site is not in this slice. Secrets stay off these records.

## Installation

```bash
cd $PATH_TO_YOUR_BENCH
bench get-app $URL_OF_THIS_REPO --branch main
bench --site <site> install-app autods_principal
```

## Tests

```bash
python3 -m unittest autods_principal.test_rules autods_principal.test_autods_contract
```

These tests do not need a Frappe site.
