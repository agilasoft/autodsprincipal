frappe.ui.form.on("AutoDS Export", {
	refresh(frm) {
		if (!frm.is_new() && frm.doc.payload_file) {
			frm.add_custom_button(__("Apply Export"), () => {
				frm.call("apply_payload").then(() => frm.reload_doc());
			});
		}
	},
});
