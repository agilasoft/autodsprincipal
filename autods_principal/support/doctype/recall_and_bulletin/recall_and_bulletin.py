# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

from autods_principal.rules import PrincipalError


class RecallandBulletin(Document):
	def validate(self):
		from autods_principal.dealer_mgt.lookup import appointment_covers_date, dealer_row
		from autods_principal.rules import evaluate_recall_bulletin

		self.campaign_code = (self.campaign_code or "").strip()
		self.title = (self.title or "").strip()
		units = []
		for row in self.population or []:
			row.chassis = (row.chassis or "").strip()
			dealer = dealer_row(row.dealer)
			claim = _claim_row(row.claim)
			on_date = self.issued_on or frappe.utils.today()
			units.append(
				{
					"chassis": row.chassis,
					"dealer": row.dealer,
					"dealer_found": bool(dealer),
					"dealer_status": dealer.status if dealer else "",
					"appointed": appointment_covers_date(row.dealer, self.make, on_date)
					if row.dealer and self.make
					else False,
					"claim": row.claim,
					"claim_found": bool(claim) if row.claim else True,
					"claim_dealer": claim.dealer if claim else "",
					"claim_chassis": claim.chassis if claim else "",
					"unit_status": row.unit_status,
				}
			)
		try:
			evaluate_recall_bulletin(
				campaign_code=self.campaign_code,
				title=self.title,
				make=self.make,
				make_found=bool(self.make) and bool(frappe.db.exists("Make", self.make)),
				campaign_kind=self.campaign_kind,
				units=units,
			)
		except PrincipalError as exc:
			frappe.throw(_(str(exc)))
		for row in self.population or []:
			if row.claim:
				row.unit_status = "Claimed"
			elif not row.unit_status:
				row.unit_status = "Open"


def _claim_row(name):
	if not name or not frappe.db.exists("Network Warranty Claim", name):
		return None
	return frappe.get_doc("Network Warranty Claim", name)
