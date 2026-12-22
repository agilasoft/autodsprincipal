# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class PrincipalSettings(Document):
	def validate(self):
		self.organization_name = (self.organization_name or "").strip()
