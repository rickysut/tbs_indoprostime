frappe.ui.form.on("Cash Advance Settlement", {
	setup(frm) {
		frm.set_query("cash_advance", () => ({
			filters: {
				docstatus: 1,
				company: frm.doc.company,
				status: ["!=", "Completed"],
			},
		}));
		frm.set_query("cash_account", () => ({
			filters: {
				company: frm.doc.company,
				is_group: 0,
				account_type: ["in", ["Cash", "Bank"]],
			},
		}));
		frm.set_query("expense_account", "items", () => ({
			filters: { company: frm.doc.company, is_group: 0 },
		}));
		// Cost center baris mengikuti header, jadi tidak perlu query sendiri
		frm.set_query("cost_center", () => ({
			filters: { company: frm.doc.company, is_group: 0 },
		}));
	},

	onload(frm) {
		if (frm.is_new() && !frm.doc.company) {
			frm.set_value("company", frappe.defaults.get_user_default("Company"));
		}
	},

	cash_advance(frm) {
		frm.clear_table("items");
		frm.refresh_field("items");
		if (!frm.doc.cash_advance) {
			frm.set_value({ advance_amount: 0, settled_before: 0 }).then(() =>
				calculate_totals(frm)
			);
			return;
		}

		frappe.call({
			method: "tbs_indoprostime.tbs_indoprostime.doctype.cash_advance_settlement.cash_advance_settlement.get_advance_details",
			args: {
				cash_advance: frm.doc.cash_advance,
				settlement: frm.doc.__islocal ? null : frm.doc.name,
			},
			callback({ message }) {
				if (!message) return;
				// set_value dengan objek dijalankan berurutan lewat promise (form.js ->
				// run_serially), jadi hitungannya harus menunggu promise itu selesai.
				frm.set_value({
					advance_amount: message.advance_amount,
					settled_before: message.settled_before,
				}).then(() => {
					(message.items || []).forEach((row) => frm.add_child("items", row));
					frm.refresh_field("items");
					calculate_totals(frm);
				});
			},
		});
	},

	items_remove: calculate_totals,

	refresh(frm) {
		if (frm.doc.docstatus === 1 && frm.doc.cash_advance) {
			frm.add_custom_button(__("Cash Advance"), () => {
				frappe.set_route("Form", "Cash Advance", frm.doc.cash_advance);
			});
		}
		window.tbs_indoprostime?.gl_buttons?.apply(frm, {
			method: "tbs_indoprostime.tbs_indoprostime.doctype.cash_advance_settlement.cash_advance_settlement.get_gl_preview",
		});
		window.tbs_indoprostime?.horizontal_layout?.apply(frm);
	},
});

frappe.ui.form.on("Cash Advance Settlement Item", {
	amount: calculate_totals,
});

// Server menghitung ulang angka yang sama di validate(); ini supaya Settled Now
// dan Remaining ikut bergerak sebelum dokumen disimpan.
function calculate_totals(frm) {
	const total = (frm.doc.items || []).reduce((sum, row) => sum + flt(row.amount), 0);
	frm.set_value("total_settled", total);
	frm.set_value(
		"remaining_amount",
		flt(frm.doc.advance_amount) - flt(frm.doc.settled_before) - total
	);
}
