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
7. Use Connect, then Pull Export.
8. If Connect authenticates but the export fails, use Diagnose Remote Settings on the saved Dealer Connection. That read-only check logs in, reads only Site Identifier and Dealer Code from remote Principal Settings, and compares them with the linked Network Dealer. It does not change last Connect status, write a sync log, or pull export data.

Hourly jobs then continue without a person:

- Principal pulls every enabled Dealer Connection whose last Connect succeeded.
- AutoDS, when Auto Sync is on, sends the current export and pulls Make.

## What each side stores

Principal receive and pull insert drafts. They do not submit. A second send of the same dealer document name is ignored.

A claim is accepted only after the matching delivery for that chassis is already captured. If AutoDS sends a claim first, Principal rejects that row. Principal fails the webhook when any row is rejected, keeps rows that were already accepted, and writes Dealer Sync Log. AutoDS can then retry. After the matching AutoDS update, a claim send also includes the matching submitted delivery when that delivery exists.

Dealer Sync Log records Connect, Pull, inbound receive, and write-back. API secrets are redacted.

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
