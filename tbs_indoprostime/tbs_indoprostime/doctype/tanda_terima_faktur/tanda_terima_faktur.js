frappe.ui.form.on("Tanda Terima Faktur", {
	setup(frm) {
		frm.set_query("sales_invoice", "items", () => ({
			filters: {
				docstatus: 1,
				company: frm.doc.company,
				customer: frm.doc.customer,
				currency: frm.doc.currency,
				outstanding_amount: [">", 0],
				custom_ttf_no: ["is", "not set"],
			},
		}));
	},

	onload(frm) {
		// The invoices only point back to this TTF, they must not be cancelled with it
		frm.ignore_doctypes_on_cancel_all = ["Sales Invoice"];
	},

	refresh(frm) {
		if (frm.doc.docstatus === 0) {
			frm.add_custom_button(__("Get Invoices"), () => get_invoices(frm));
		}
		window.tbs_indoprostime?.horizontal_layout?.apply(frm);
	},

	company: clear_items,
	customer: clear_items,
	currency: clear_items,
});

function clear_items(frm) {
	frm.clear_table("items");
	frm.refresh_field("items");
}

function get_invoices(frm) {
	const { company, customer, currency, received_date, name } = frm.doc;
	if (!company || !customer || !currency) {
		frappe.msgprint(__("Select Company, Customer and Currency first"));
		return;
	}

	frappe.call({
		method: "tbs_indoprostime.tbs_indoprostime.doctype.tanda_terima_faktur.tanda_terima_faktur.get_outstanding_invoices",
		args: { company, customer, currency, received_date, ttf: name },
		freeze: true,
		callback({ message }) {
			const rows = (frm.doc.items || []).filter((row) => row.sales_invoice);
			const existing = new Set(rows.map((row) => row.sales_invoice));
			const invoices = (message || []).filter((row) => !existing.has(row.sales_invoice));
			if (!invoices.length) {
				frappe.msgprint(__("No outstanding invoice to add"));
				return;
			}
			frm.doc.items = rows;
			invoices.forEach((invoice) => frm.add_child("items", invoice));
			frm.doc.items.forEach((row, i) => (row.idx = i + 1));
			frm.refresh_field("items");
			frm.dirty();
		},
	});
}
