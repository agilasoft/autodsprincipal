# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

"""Write a warranty decision or a target quantity back to the dealer AutoDS site."""

import frappe
from frappe import _

from autods_principal.autods_remote import post_inbound, redact_secrets
from autods_principal.dealer_mgt.lookup import connection_for_dealer, dealer_row
from autods_principal.dealer_mgt.sync_log import write_sync_log
from autods_principal.rules import PrincipalError, clean

DECISIONS = ("Accepted", "Partial", "Rejected")


def push_decision(claim):
	if clean(claim.source) != "AutoDS":
		return
	decision = clean(claim.decision)
	if decision not in DECISIONS:
		return
	reference = clean(claim.dealer_document_reference)
	if not reference:
		frappe.throw(_("An AutoDS claim needs the dealer Warranty Claim name."))
	_post(
		claim.dealer,
		{
			"kind": "decision",
			"dealer_document_reference": reference,
			"decision": decision,
		},
		document_type="Network Warranty Claim",
		local_name=claim.name,
	)


def push_target(issue):
	dealer = dealer_row(issue.dealer)
	if not dealer or clean(dealer.participation) != "On AutoDS":
		return
	_post(
		issue.dealer,
		{
			"kind": "target",
			"vehicle_make": clean(issue.make),
			"quantity": issue.quantity,
		},
		document_type="Principal Target Issue",
		local_name=issue.name,
	)


def _post(dealer, payload, *, document_type, local_name):
	connection = connection_for_dealer(dealer)
	if not connection or not connection.enabled:
		frappe.throw(_("Dealer Connection was not found for this dealer."))
	secrets = (
		connection.get_password("api_key") if connection.api_key else "",
		connection.get_password("api_secret") if connection.api_secret else "",
	)
	try:
		post_inbound(connection.connection_payload(), payload)
		write_sync_log(
			direction="Out",
			dealer=dealer,
			document_type=document_type,
			local_name=local_name,
			outcome="Success",
			message="Wrote {0}.".format(payload.get("kind")),
			secrets=secrets,
		)
	except PrincipalError as exc:
		message = redact_secrets(str(exc), secrets)
		write_sync_log(
			direction="Out",
			dealer=dealer,
			document_type=document_type,
			local_name=local_name,
			outcome="Failed",
			message=message,
			secrets=secrets,
		)
		frappe.throw(_(message))
