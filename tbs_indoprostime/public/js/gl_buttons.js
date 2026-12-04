// Copyright (c) 2026, Team ERP and contributors
// For license information, please see license.txt

// Dua tombol di grup "View" untuk dokumen app ini yang posting ke GL:
//   - GL Preview        : draft, jurnal yang akan terbentuk saat submit (belum ditulis)
//   - Accounting Ledger : setelah submit/cancel, jurnal yang benar-benar tercatat
//
// Dipakai dari refresh():
//   tbs_indoprostime.gl_buttons.apply(frm, {
//       method: "<dotted path>.get_gl_preview",   // @frappe.whitelist(), terima {name}
//       date_field: "posting_date",               // tanggal dokumen, default posting_date
//       preview_docstatus: [0],                   // docstatus mana yang dapat tombol GL Preview
//       note: __("..."),                          // catatan di bawah tabel preview
//   });
//
// preview_docstatus dipakai dokumen yang jurnalnya baru terbentuk setelah submit
// (Giro, Deposit Entry: jurnal muncul saat Clear), jadi previewnya perlu tetap ada
// di docstatus 1. Default [0] supaya form lain tidak berubah.

frappe.provide("tbs_indoprostime.gl_buttons");

(function () {
	"use strict";

	function apply(frm, opts) {
		const date_field = (opts && opts.date_field) || "posting_date";
		add_gl_preview(frm, opts || {});
		add_accounting_ledger(frm, date_field);
	}

	// Jurnal yang akan terbentuk, belum ditulis ke GL
	function add_gl_preview(frm, opts) {
		const method = opts.method;
		const allowed = opts.preview_docstatus || [0];
		if (!method || frm.is_new() || !allowed.includes(frm.doc.docstatus)) return;

		frm.add_custom_button(
			__("GL Preview"),
			() => {
				frappe.call({
					method: method,
					args: { name: frm.doc.name },
					freeze: true,
					callback({ message }) {
						if (!message || !message.length) {
							frappe.msgprint(__("No journal entry for this document yet"));
							return;
						}
						render_gl_preview(frm, message, opts.note);
					},
				});
			},
			__("View")
		);
	}

	function render_gl_preview(frm, entries, note) {
		const currency = erpnext.get_currency(frm.doc.company);
		const money = (value) => format_currency(value, currency);
		const columns = [
			{ name: __("Posting Date"), editable: false, width: 110 },
			{ name: __("Account"), editable: false, width: 260 },
			{ name: __("Against"), editable: false, width: 260 },
			{ name: __("Debit"), editable: false, width: 130, align: "right", format: money },
			{ name: __("Credit"), editable: false, width: 130, align: "right", format: money },
		];
		const data = entries.map((row) => [
			frappe.datetime.str_to_user(row.posting_date) || "",
			row.account || "",
			row.against || "",
			flt(row.debit),
			flt(row.credit),
		]);

		const dialog = new frappe.ui.Dialog({
			title: __("GL Preview"),
			size: "extra-large",
			fields: [
				{ fieldtype: "HTML", fieldname: "preview" },
				{
					fieldtype: "HTML",
					fieldname: "note",
					options: `<p class="text-muted small">${
						note || __("Preview only, nothing is posted until the document is submitted.")
					}</p>`,
				},
			],
		});

		dialog.show();
		// Lebar kolom baru bisa dihitung setelah dialog tampil
		setTimeout(() => {
			new frappe.DataTable(dialog.get_field("preview").wrapper, {
				columns,
				data,
				layout: "fluid",
				serialNoColumn: false,
				checkboxColumn: false,
				dynamicRowHeight: true,
				showTotalRow: true,
				disableReorderColumn: true,
				noDataMessage: __("No Data"),
			});
		}, 200);
	}

	// Submitted / cancelled: jurnal yang benar-benar tercatat
	function add_accounting_ledger(frm, date_field) {
		if (frm.doc.docstatus === 0) return;

		frm.add_custom_button(
			__("Accounting Ledger"),
			() => {
				frappe.route_options = {
					company: frm.doc.company,
					voucher_no: frm.doc.name,
					from_date: frm.doc[date_field],
					to_date: frappe.datetime.now_date(),
					show_cancelled_entries: frm.doc.docstatus === 2,
				};
				frappe.set_route("query-report", "General Ledger");
			},
			__("View")
		);
	}

	Object.assign(tbs_indoprostime.gl_buttons, { apply });
})();
