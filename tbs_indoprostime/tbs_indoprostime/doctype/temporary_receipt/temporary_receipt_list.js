// Badge dokumen mengikuti field Status TR (Draft / Unpaid / Paid / Posted /
// Cancelled / Void), bukan docstatus. Warnanya diambil dari tabel States di
// DocType. Dua flag di bawah mematikan badge bawaan "Draft" (docstatus 0) dan
// "Cancelled" (docstatus 2) -- yang kedua penting, karena di TR "Cancelled"
// berarti pembayarannya dibatalkan (c_paid), bukan dokumennya mati. Dokumen
// yang mati statusnya "Void".
//
// Berlaku di Form juga, bukan cuma List: frappe.model.init_doctype menjalankan
// berkas _list.js ini begitu meta doctype dimuat (model.js: __list_js).
frappe.listview_settings["Temporary Receipt"] = {
	has_indicator_for_draft: 1,
	has_indicator_for_cancelled: 1,

	// POST massal, padanan tr_post.scx FoxPro: TR yang dipilih di-POST bersama
	// dan memakai satu Closing No.
	onload(listview) {
		listview.page.add_actions_menu_item(
			__("Post (Closing)"),
			() => {
				const names = listview.get_checked_items(true);
				if (!names.length) return;
				frappe.call({
					method: "tbs_indoprostime.tbs_indoprostime.doctype.temporary_receipt.temporary_receipt.post_temporary_receipts",
					args: { names },
					freeze: true,
					callback({ message }) {
						listview.refresh();
						frappe.msgprint({
							title: __("Posted"),
							message: __("{0} TR posted in closing {1}", [
								message.posted.length,
								message.closing_no,
							]),
							indicator: "green",
						});
					},
				});
			},
			false
		);

		listview.page.add_actions_menu_item(
			__("Undo Post (Closing)"),
			() => {
				const rows = listview.get_checked_items();
				const numbers = [...new Set(rows.map((d) => d.closing_no).filter(Boolean))];
				if (numbers.length !== 1) {
					frappe.msgprint(__("Select TR from exactly one Closing No"));
					return;
				}
				frappe.prompt(
					[{ fieldname: "reason", label: __("Reason"), fieldtype: "Small Text", reqd: 1 }],
					({ reason }) => {
						frappe.call({
							method: "tbs_indoprostime.tbs_indoprostime.doctype.temporary_receipt.temporary_receipt.unpost_temporary_receipts",
							args: { closing_no: numbers[0], reason },
							freeze: true,
							callback({ message }) {
								listview.refresh();
								frappe.show_alert({
									message: __("{0} TR un-posted", [message.length]),
									indicator: "orange",
								});
							},
						});
					},
					__("Undo Post {0}", [numbers[0]]),
					__("Authorize")
				);
			},
			false
		);
	},
};
