frappe.ui.form.on("Dealer Connection", {
	refresh(frm) {
		if (frm.is_new()) {
			return;
		}
		frm.add_custom_button(__("Connect"), () => {
			frm.call("connect").then(() => frm.reload_doc());
		});
		frm.add_custom_button(__("Pull Export"), () => {
			frm.call("pull_export").then(() => frm.reload_doc());
		});
	},
});
