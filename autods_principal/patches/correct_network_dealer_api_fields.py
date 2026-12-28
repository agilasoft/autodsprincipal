# Copyright (c) 2026, Agilasoft Technologies Inc. and contributors
# For license information, please see license.txt

"""Repair Network Dealer API fields after the original migration patch."""

from autods_principal.patches.migrate_network_dealer_api_fields import migrate_network_dealer_api_fields


def execute():
	migrate_network_dealer_api_fields(corrective=True)
