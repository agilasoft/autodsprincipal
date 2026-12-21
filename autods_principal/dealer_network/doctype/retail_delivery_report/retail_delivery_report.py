# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

from autods_principal.rules import PrincipalError


class RetailDeliveryReport(Document):
	def validate(self):
		self.chassis = (self.chassis or "").strip()
		self.status = self._evaluate(False)

	def before_submit(self):
		self.status = self._evaluate(True)

	def on_cancel(self):
		self.status = "Draft"
		self.db_set("status", self.status)

	def _evaluate(self, submitting):
		from autods_principal.dealer_network.lookup import (
			appointment_covers_date,
			dealer_row,
			delivery_duplicate,
		)
		from autods_principal.rules import evaluate_delivery

		dealer = dealer_row(self.dealer)
		try:
			return evaluate_delivery(
				dealer=self.dealer,
				dealer_found=bool(dealer),
				dealer_status=dealer.status if dealer else "",
				make=self.make,
				make_found=bool(self.make) and bool(frappe.db.exists("Make", self.make)),
				appointed=appointment_covers_date(self.dealer, self.make, self.delivery_date),
				chassis=self.chassis,
				delivery_date=self.delivery_date,
				source=self.source,
				duplicate=delivery_duplicate(self.make, self.chassis, self.name),
				status=self.status,
				docstatus=self.docstatus,
				submitting=submitting,
			)
		except PrincipalError as exc:
			frappe.throw(_(str(exc)))
