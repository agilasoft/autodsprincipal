frappe.ui.form.on("Dealer Sync Log", {
	refresh(frm) {
		render_sync_counts(frm);
	},
});

function sync_text(value) {
	return frappe.utils.escape_html(value == null ? "" : String(value));
}

function count_label(frm, fieldname) {
	if (!frm.doc.stats_available) {
		return __("Unknown");
	}
	const value = frm.doc[fieldname];
	return value == null || value === "" ? __("Unknown") : String(value);
}

function render_sync_counts(frm) {
	if (!frm.fields_dict.created_count) {
		return;
	}
	const unknown = !frm.doc.stats_available;
	["total_rows", "created_count", "updated_count", "skipped_count", "cancelled_count", "rejected_count", "conflict_count", "unprocessed_count", "warning_count"].forEach(
		(fieldname) => {
			frm.set_df_property(fieldname, "description", unknown ? __("Unknown for this historical or incomplete log.") : "");
		}
	);
	if (!frm.doc.structured_result && frm.doc.outcome) {
		frm.dashboard.set_headline(
			__("Legacy outcome: {0}. Business outcome was not recorded for this log.", [sync_text(frm.doc.outcome)])
		);
	} else if (frm.doc.structured_result && frm.doc.failure_reason_code) {
		frm.dashboard.set_headline(
			__("Failure reason: {0}. {1}", [
				sync_text(frm.doc.failure_reason_code),
				sync_text(frm.doc.message || ""),
			])
		);
	}
}

frappe.listview_settings["Dealer Sync Log"] = {
	formatters: {
		created_count(value, df, doc) {
			if (!doc.stats_available) {
				return __("Unknown");
			}
			return value;
		},
		skipped_count(value, df, doc) {
			if (!doc.stats_available) {
				return __("Unknown");
			}
			return value;
		},
		rejected_count(value, df, doc) {
			if (!doc.stats_available) {
				return __("Unknown");
			}
			return value;
		},
		business_outcome(value, df, doc) {
			return value || doc.outcome || "";
		},
	},
};
