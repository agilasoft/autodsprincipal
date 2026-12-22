# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

from autods_principal.rules import PrincipalError


class NetworkDealer(Document):
	def validate(self):
		from autods_principal.rules import evaluate_dealer

		try:
			values = evaluate_dealer(
				dealer_code=self.dealer_code,
				legal_name=self.legal_name,
				participation=self.participation,
				status=self.status,
				site_identifier=self.site_identifier,
			)
		except PrincipalError as exc:
			frappe.throw(_(str(exc)))
		self.update(values)
		if self.participation == "Off AutoDS":
			self.company_map = []
