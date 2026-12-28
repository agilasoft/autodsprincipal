# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

import unittest
from datetime import date

from autods_principal.rules import (
	PrincipalError,
	appointment_covers,
	appointment_is_duplicate,
	evaluate_appointment,
	evaluate_claim,
	evaluate_dealer,
	evaluate_dealer_connection,
	evaluate_delivery,
	evaluate_make,
	evaluate_recall_bulletin,
	evaluate_target,
	inspect_import_dealers,
	inspect_import_headers,
	password_save_action,
)


class TestRules(unittest.TestCase):
	def test_make_requires_code(self):
		with self.assertRaises(PrincipalError):
			evaluate_make(code=" ", description="Toyota")
		self.assertEqual(evaluate_make(code=" TOY ", description=" Toyota "), ("TOY", "Toyota"))

	def test_on_autods_dealer_needs_site(self):
		with self.assertRaises(PrincipalError):
			evaluate_dealer(
				dealer_code="D1",
				legal_name="North Motors",
				participation="On AutoDS",
				status="Active",
				site_identifier="",
			)
		values = evaluate_dealer(
			dealer_code="D1",
			legal_name="North Motors",
			participation="Off AutoDS",
			status="Active",
			site_identifier="",
		)
		self.assertEqual(values["participation"], "Off AutoDS")

	def test_target_period_and_quantity(self):
		status = evaluate_target(
			dealer="D1",
			dealer_found=True,
			dealer_status="Active",
			make="TOY",
			make_found=True,
			appointed=True,
			period_start="2026-01-01",
			period_end="2026-03-31",
			quantity=4,
			status="Draft",
			docstatus=0,
			submitting=False,
		)
		self.assertEqual(status, "Draft")
		with self.assertRaises(PrincipalError):
			evaluate_target(
				dealer="D1",
				dealer_found=True,
				dealer_status="Suspended",
				make="TOY",
				make_found=True,
				appointed=True,
				period_start="2026-01-01",
				period_end="2026-03-31",
				quantity=4,
				status="Draft",
				docstatus=0,
				submitting=False,
			)

	def test_delivery_rejects_duplicate_and_blank_chassis(self):
		kwargs = dict(
			dealer="D1",
			dealer_found=True,
			dealer_status="Active",
			make="TOY",
			make_found=True,
			appointed=True,
			chassis="CHS1",
			delivery_date="2026-02-01",
			source="Manual",
			duplicate=False,
			status="Draft",
			docstatus=0,
			submitting=True,
		)
		self.assertEqual(evaluate_delivery(**kwargs), "Submitted")
		kwargs["duplicate"] = True
		with self.assertRaises(PrincipalError):
			evaluate_delivery(**kwargs)
		kwargs["duplicate"] = False
		kwargs["chassis"] = ""
		with self.assertRaises(PrincipalError):
			evaluate_delivery(**kwargs)

	def test_claim_paths(self):
		status, warning = evaluate_claim(
			dealer="D1",
			dealer_found=True,
			dealer_status="Active",
			participation="Off AutoDS",
			chassis="CHS1",
			failure_date="2026-02-02",
			odometer=10,
			decision="",
			accepted_delivery=False,
			status="Draft",
			docstatus=0,
			submitting=False,
		)
		self.assertEqual((status, warning), ("Draft", 1))
		with self.assertRaises(PrincipalError):
			evaluate_claim(
				dealer="D1",
				dealer_found=True,
				dealer_status="Active",
				participation="On AutoDS",
				chassis="CHS1",
				failure_date="2026-02-02",
				odometer=10,
				decision="Partial",
				accepted_delivery=False,
				status="Draft",
				docstatus=0,
				submitting=False,
			)

	def test_import_rejects_amount_and_mixed_dealers(self):
		with self.assertRaises(PrincipalError):
			inspect_import_headers(["dealer_code", "chassis", "amount"])
		with self.assertRaises(PrincipalError):
			inspect_import_dealers(["D1", "D2"], "D1")
		inspect_import_dealers(["D1", "D1"], "D1")

	def test_recall_bulletin_keeps_decision_off_the_campaign(self):
		code, title = evaluate_recall_bulletin(
			campaign_code=" RC-1 ",
			title=" Airbag recall ",
			make="TOY",
			make_found=True,
			campaign_kind="Recall",
			units=[
				{
					"chassis": "CHS1",
					"dealer": "D1",
					"dealer_found": True,
					"dealer_status": "Active",
					"appointed": True,
					"claim": "NWC-1",
					"claim_found": True,
					"claim_dealer": "D1",
					"claim_chassis": "CHS1",
					"unit_status": "Claimed",
				}
			],
		)
		self.assertEqual((code, title), ("RC-1", "Airbag recall"))
		with self.assertRaises(PrincipalError):
			evaluate_recall_bulletin(
				campaign_code="RC-1",
				title="Airbag recall",
				make="TOY",
				make_found=True,
				campaign_kind="Recall",
				units=[
					{
						"chassis": "CHS1",
						"dealer": "D1",
						"dealer_found": True,
						"dealer_status": "Active",
						"appointed": True,
						"claim": "",
						"claim_found": True,
						"claim_dealer": "",
						"claim_chassis": "",
						"unit_status": "Claimed",
					}
				],
			)
		with self.assertRaises(PrincipalError):
			evaluate_recall_bulletin(
				campaign_code="RC-1",
				title="Airbag recall",
				make="TOY",
				make_found=True,
				campaign_kind="Recall",
				units=[
					{
						"chassis": "CHS1",
						"dealer": "D1",
						"dealer_found": True,
						"dealer_status": "Active",
						"appointed": True,
						"claim": "NWC-1",
						"claim_found": True,
						"claim_dealer": "D2",
						"claim_chassis": "CHS1",
						"unit_status": "Claimed",
					}
				],
			)

	def test_appointment_window(self):
		self.assertTrue(appointment_covers(None, None, date(2026, 2, 1)))
		self.assertFalse(appointment_covers("2026-03-01", None, "2026-02-01"))

	def test_duplicate_appointment_after_naming(self):
		# A new row already has the same name as the existing appointment.
		self.assertTrue(
			appointment_is_duplicate(
				existing_name="DMA-D1-TOY",
				current_name="DMA-D1-TOY",
				is_new=True,
			)
		)
		self.assertFalse(
			appointment_is_duplicate(
				existing_name="DMA-D1-TOY",
				current_name="DMA-D1-TOY",
				is_new=False,
			)
		)
		self.assertFalse(appointment_is_duplicate(existing_name=None, current_name="DMA-D1-TOY", is_new=True))
		with self.assertRaises(PrincipalError) as raised:
			evaluate_appointment(
				dealer="D1",
				dealer_found=True,
				make="TOY",
				make_found=True,
				start_date="2026-01-01",
				end_date=None,
				duplicate=True,
			)
		self.assertEqual(str(raised.exception), "This dealer is already appointed for that make.")

	def test_password_replace_and_remove(self):
		self.assertEqual(password_save_action("********", True), "unchanged")
		self.assertEqual(password_save_action("replacement", True), "replaced")
		self.assertEqual(password_save_action("", True), "removed")

	def test_company_map_required_for_transactional_integration(self):
		with self.assertRaises(PrincipalError):
			evaluate_dealer_connection(
				participation="On AutoDS",
				status="Active",
				site_identifier="dealer.example",
				enable_integration=1,
				has_api_key=True,
				has_api_secret=True,
				connection_status="Connected",
				company_map=[],
				credential_destination="dealer.example",
			)


if __name__ == "__main__":
	unittest.main()
