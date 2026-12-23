# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

"""Write a Dealer Sync Log row. Secrets stay out of the message."""

import frappe

from autods_principal.autods_remote import redact_secrets


def write_sync_log(*, direction, dealer, document_type, local_name, outcome, message, secrets=()):
	if not frappe.db.exists("DocType", "Dealer Sync Log"):
		return None
	text = redact_secrets(message, secrets)
	doc = frappe.get_doc(
		{
			"doctype": "Dealer Sync Log",
			"naming_series": "DSL-.YYYY.-",
			"direction": direction,
			"dealer": dealer or "",
			"document_type": document_type or "",
			"local_name": local_name or "",
			"outcome": outcome,
			"message": text,
		}
	)
	doc.insert(ignore_permissions=True)
	return doc.name


def mark_successful_sync(dealer):
	if not dealer or not frappe.db.exists("Network Dealer", dealer):
		return
	if not frappe.db.has_column("Network Dealer", "last_successful_sync"):
		return
	frappe.db.set_value(
		"Network Dealer",
		dealer,
		"last_successful_sync",
		frappe.utils.now_datetime(),
		update_modified=False,
	)
