# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

from autods_principal.rules import PrincipalError


class DealerMakeAppointment(Document):
	def validate(self):
		from autods_principal.rules import evaluate_appointment

		try:
			evaluate_appointment(
				dealer=self.dealer,
				dealer_found=bool(self.dealer) and bool(frappe.db.exists("Network Dealer", self.dealer)),
				make=self.make,
				make_found=bool(self.make) and bool(frappe.db.exists("Make", self.make)),
				start_date=self.start_date,
				end_date=self.end_date,
			)
		except PrincipalError as exc:
			frappe.throw(_(str(exc)))
		existing = frappe.db.exists(
			"Dealer Make Appointment",
			{"dealer": self.dealer, "make": self.make, "name": ["!=", self.name]},
		)
		if existing:
			frappe.throw(_("This dealer is already appointed for that make."))
