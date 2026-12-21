# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

from autods_principal.rules import PrincipalError


class IntakeBatch(Document):
	def validate(self):
		from autods_principal.dealer_network.lookup import dealer_row
		from autods_principal.rules import require_active_dealer

		dealer = dealer_row(self.dealer)
		if not dealer:
			frappe.throw(_("Dealer was not found."))
		try:
			require_active_dealer(dealer.status)
		except PrincipalError as exc:
			frappe.throw(_(str(exc)))
		if not self.received_at:
			self.received_at = frappe.utils.now()

	@frappe.whitelist()
	def import_file_rows(self):
		from autods_principal.dealer_network.intake import import_batch

		self.check_permission("write")
		import_batch(self)
		return {"accepted": self.accepted_count, "rejected": self.rejected_count}
