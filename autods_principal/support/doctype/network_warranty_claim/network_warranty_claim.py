# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

from autods_principal.rules import PrincipalError


class NetworkWarrantyClaim(Document):
	def validate(self):
		self.chassis = (self.chassis or "").strip()
		self.status, self.delivery_warning = self._evaluate(False)

	def before_submit(self):
		self.status, self.delivery_warning = self._evaluate(True)

	def on_submit(self):
		from autods_principal.dealer_mgt.writeback import push_decision

		push_decision(self)

	def on_cancel(self):
		self.status = "Draft"
		self.db_set("status", self.status)

	def before_update_after_submit(self):
		from autods_principal.rules import evaluate_decision

		try:
			self.decision = evaluate_decision(self.decision)
		except PrincipalError as exc:
			frappe.throw(_(str(exc)))

	def on_update_after_submit(self):
		from autods_principal.dealer_mgt.writeback import push_decision

		push_decision(self)

	def _evaluate(self, submitting):
		from autods_principal.dealer_mgt.lookup import (
			accepted_delivery,
			captured_delivery,
			dealer_row,
		)
		from autods_principal.rules import evaluate_claim

		dealer = dealer_row(self.dealer)
		delivery_ready = (
			accepted_delivery(self.dealer, self.chassis)
			if submitting
			else captured_delivery(self.dealer, self.chassis)
		)
		try:
			return evaluate_claim(
				dealer=self.dealer,
				dealer_found=bool(dealer),
				dealer_status=dealer.status if dealer else "",
				participation=dealer.participation if dealer else "",
				chassis=self.chassis,
				failure_date=self.failure_date,
				odometer=self.odometer,
				decision=self.decision,
				accepted_delivery=delivery_ready,
				status=self.status,
				docstatus=self.docstatus,
				submitting=submitting,
			)
		except PrincipalError as exc:
			frappe.throw(_(str(exc)))
