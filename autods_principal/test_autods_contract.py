# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

import unittest

from autods_principal.autods_contract import (
	inspect_export_payload,
	map_claim,
	map_delivery,
	require_autods_dealer,
)
from autods_principal.rules import PrincipalError

DELIVERY = {
	"name": "VDN-2026-00001",
	"docstatus": 1,
	"posting_date": "2026-02-01",
	"chassis_number": "CHS1",
	"vehicle_unit": "CHS1",
	"make": "TOY",
}
CLAIM = {
	"name": "WC-2026-00001",
	"docstatus": 1,
	"repair_order": "RO-2026-00001",
	"vehicle_unit": "CHS1",
	"vehicle_chassis_number": "CHS1",
	"failure_date": "2026-03-01",
	"odometer": "1200",
	"coverage": "Standard",
	"campaign": "",
	"failed_part_return": 0,
}


class TestAutoDSContract(unittest.TestCase):
	def test_payload_matches_dealer_site(self):
		payload = inspect_export_payload(
			{"site_identifier": "north.example", "deliveries": [DELIVERY], "claims": [CLAIM]},
			dealer_site="north.example",
		)
		self.assertEqual(payload["site_identifier"], "north.example")
		with self.assertRaises(PrincipalError):
			inspect_export_payload(
				{"site_identifier": "other.example", "deliveries": [DELIVERY]},
				dealer_site="north.example",
			)

	def test_export_rejects_customer_and_amount_fields(self):
		bad = dict(DELIVERY)
		bad["customer_name"] = "Hidden"
		with self.assertRaises(PrincipalError):
			inspect_export_payload(
				{"site_identifier": "north.example", "deliveries": [bad]},
				dealer_site="north.example",
			)
		money = dict(DELIVERY)
		money["grand_total"] = 1
		with self.assertRaises(PrincipalError):
			inspect_export_payload(
				{"site_identifier": "north.example", "deliveries": [money]},
				dealer_site="north.example",
			)

	def test_map_submitted_delivery_and_claim(self):
		delivery = map_delivery(DELIVERY)
		self.assertEqual(delivery["chassis"], "CHS1")
		self.assertEqual(delivery["make"], "TOY")
		self.assertEqual(delivery["source"], "AutoDS")
		self.assertFalse(delivery["cancelled"])
		claim = map_claim(CLAIM)
		self.assertEqual(claim["odometer"], 1200)
		self.assertEqual(claim["dealer_document_reference"], "WC-2026-00001")

	def test_draft_is_not_a_network_fact(self):
		draft = dict(DELIVERY)
		draft["docstatus"] = 0
		with self.assertRaises(PrincipalError):
			map_delivery(draft)

	def test_cancelled_delivery_is_marked(self):
		cancelled = dict(DELIVERY)
		cancelled["docstatus"] = 2
		self.assertTrue(map_delivery(cancelled)["cancelled"])

	def test_off_autods_dealer_cannot_export(self):
		with self.assertRaises(PrincipalError):
			require_autods_dealer(participation="Off AutoDS", site_identifier="")
		require_autods_dealer(participation="On AutoDS", site_identifier="north.example")

	def test_empty_lists_are_allowed_for_pull(self):
		payload = inspect_export_payload(
			{"site_identifier": "north.example", "deliveries": [], "claims": []},
			dealer_site="north.example",
			allow_empty=True,
		)
		self.assertEqual(payload["deliveries"], [])
		with self.assertRaises(PrincipalError):
			inspect_export_payload(
				{"site_identifier": "north.example", "deliveries": [], "claims": []},
				dealer_site="north.example",
			)


if __name__ == "__main__":
	unittest.main()
