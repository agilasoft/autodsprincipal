# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

from autods_principal.rules import PrincipalError


class AutoDSExport(Document):
	def validate(self):
		from autods_principal.autods_contract import require_autods_dealer
		from autods_principal.dealer_mgt.lookup import dealer_row
		from autods_principal.rules import require_active_dealer

		dealer = dealer_row(self.dealer)
		if not dealer:
			frappe.throw(_("Dealer was not found."))
		try:
			require_active_dealer(dealer.status)
			require_autods_dealer(
				participation=dealer.participation,
				site_identifier=dealer.site_identifier,
			)
		except PrincipalError as exc:
			frappe.throw(_(str(exc)))
		self.site_identifier = dealer.site_identifier
		if not self.received_at:
			self.received_at = frappe.utils.now()

	@frappe.whitelist()
	def apply_payload(self):
		from autods_principal.dealer_mgt.autods_apply import apply_export

		self.check_permission("write")
		apply_export(self)
		return {"accepted": self.accepted_count, "rejected": self.rejected_count}
