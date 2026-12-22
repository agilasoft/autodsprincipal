frappe.ui.form.on("Intake Batch", {
	refresh(frm) {
		if (!frm.is_new() && frm.doc.import_file) {
			frm.add_custom_button(__("Import File"), () => {
				frm.call("import_file_rows").then(() => frm.reload_doc());
			});
		}
	},
});
