# AutoDS Principal

Manufacturer-side dealer network for AutoDS. This app runs on the principal's own Frappe site. It does not replace dealer AutoDS.

The first slice records makes, appointed dealers, make appointments, target issues, retail delivery reports, warranty decisions, and intake batches. Capture is staff entry or file import for dealers on AutoDS and dealers off AutoDS. Live sync is not in this slice.

## Installation

```bash
cd $PATH_TO_YOUR_BENCH
bench get-app $URL_OF_THIS_REPO --branch main
bench --site <site> install-app autods_principal
```

## Tests

```bash
python3 -m unittest autods_principal.test_rules
```

These tests do not need a Frappe site.
