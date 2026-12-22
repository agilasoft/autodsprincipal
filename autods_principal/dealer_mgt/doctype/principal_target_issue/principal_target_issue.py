# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

from autods_principal.rules import PrincipalError


class PrincipalTargetIssue(Document):
	def validate(self):
		self.status = self._evaluate(False)

	def before_submit(self):
		self.status = self._evaluate(True)

	def on_submit(self):
		from autods_principal.dealer_mgt.writeback import push_target

		push_target(self)

	def on_cancel(self):
		self.status = "Draft"
		self.db_set("status", self.status)

	def _evaluate(self, submitting):
		from autods_principal.dealer_mgt.lookup import appointment_covers_date, dealer_row
		from autods_principal.rules import evaluate_target

		dealer = dealer_row(self.dealer)
		try:
			return evaluate_target(
				dealer=self.dealer,
				dealer_found=bool(dealer),
				dealer_status=dealer.status if dealer else "",
				make=self.make,
				make_found=bool(self.make) and bool(frappe.db.exists("Make", self.make)),
				appointed=appointment_covers_date(self.dealer, self.make, self.period_start),
				period_start=self.period_start,
				period_end=self.period_end,
				quantity=self.quantity,
				status=self.status,
				docstatus=self.docstatus,
				submitting=submitting,
			)
		except PrincipalError as exc:
			frappe.throw(_(str(exc)))
