frappe.ui.form.on("VAT Out Entry", {
	refresh(frm) {
		frm.disable_save();
		frm.set_df_property("items", "cannot_add_rows", true);
		if (!frm.doc.company) {
			frm.set_value("company", frappe.defaults.get_user_default("Company"));
		}
		frm.add_custom_button(__("Get Invoices"), () => get_invoices(frm));
		frm.page.set_primary_action(__("Update Invoices"), () => update_invoices(frm));
	},

	company: clear_items,
	from_date: clear_items,
});

function clear_items(frm) {
	frm.clear_table("items");
	frm.refresh_field("items");
}

function get_invoices(frm) {
	frm.call({ doc: frm.doc, method: "get_invoices", freeze: true }).then((r) => {
		if (r.exc) return;
		frm.refresh_field("items");
		if (!(frm.doc.items || []).length) {
			frappe.msgprint(__("No invoice is waiting for a Tax Invoice No"));
		}
	});
}

function update_invoices(frm) {
	frm.call({ doc: frm.doc, method: "update_invoices", freeze: true }).then((r) => {
		if (r.exc) return;
		frm.refresh_field("items");
		frappe.show_alert({ message: __("{0} invoices updated", [r.message]), indicator: "green" });
	});
}
