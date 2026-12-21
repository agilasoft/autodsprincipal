# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

from autods_principal.rules import PrincipalError


class Make(Document):
	def validate(self):
		from autods_principal.rules import evaluate_make

		try:
			code, description = evaluate_make(code=self.code, description=self.description)
		except PrincipalError as exc:
			frappe.throw(_(str(exc)))
		self.code = code
		self.description = description
