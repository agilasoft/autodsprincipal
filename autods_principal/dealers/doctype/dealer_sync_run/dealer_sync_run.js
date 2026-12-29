frappe.ui.form.on("Dealer Sync Run", {
	refresh(frm) {
		if (!frm.doc.aggregate_stats_complete) {
			frm.dashboard.set_headline(
				__("Known operation totals exclude dealers whose source statistics were unavailable.")
			);
		}
	},
});
