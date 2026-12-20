// Copyright (c) 2026, Team ERP and contributors
// For license information, please see license.txt

frappe.ui.form.on("TR Refund", {
	setup(frm) {
		// Hanya TR milik staff, valas dan divisi yang sama, dan sudah PAID.
		// Sama dengan filter grdTr.colNtr.Valid di FoxPro tr_recap.scx.
		frm.set_query("temporary_receipt", "items", () => {
			const filters = {
				docstatus: 1,
				company: frm.doc.company,
				staff: frm.doc.staff,
				currency: frm.doc.currency,
				paid_date: ["is", "set"],
			};
			if (frm.doc.division) {
				filters.division = frm.doc.division;
			}
			return { filters: filters };
		});
	},

	onload(frm) {
		frm.ignore_doctypes_on_cancel_all = ["Temporary Receipt"];
		if (frm.is_new() && !frm.doc.company) {
			frm.set_value("company", frappe.defaults.get_user_default("Company"));
		}
	},

	refresh(frm) {
		window.tbs_indoprostime?.horizontal_layout?.apply(frm);
		setup_print(frm);

		if (frm.doc.docstatus !== 0) return;

		frm.add_custom_button(__("Get Temporary Receipts"), () => pick_receipts(frm));
	},

	currency: set_exchange_rate,
	transaction_date: set_exchange_rate,
});

function setup_print(frm) {
	frm.toolbar?.print_icon?.addClass("hide");

	if (frm.is_new()) return;

	// mark_printed mengisi printed_date dan mencatat jejak per TR,
	// padanan fLogs_add('trlog.dbf', ..., 'TR RECAP') di frecap_trprint.scx
	frm.add_custom_button(__("Print"), () => {
		frappe.call({
			method: "tbs_indoprostime.tbs_indoprostime.doctype.tr_refund.tr_refund.mark_printed",
			args: { name: frm.doc.name },
			freeze: true,
			callback() {
				// print_doc mengambil dokumen dari server, jadi printed_date
				// yang baru diisi mark_printed sudah ikut tercetak
				frm.print_doc();
			},
		});
	});
}

function pick_receipts(frm) {
	if (!frm.doc.company || !frm.doc.staff || !frm.doc.currency) {
		frappe.msgprint(__("Select Company, Staff and Currency first"));
		return;
	}

	frappe.call({
		method: "tbs_indoprostime.tbs_indoprostime.doctype.tr_refund.tr_refund.get_tr_candidates",
		args: {
			company: frm.doc.company,
			staff: frm.doc.staff,
			currency: frm.doc.currency,
			division: frm.doc.division,
		},
		callback({ message }) {
			const taken = (frm.doc.items || []).map((row) => row.temporary_receipt);
			const rows = (message || []).filter((row) => !taken.includes(row.name));
			if (!rows.length) {
				frappe.msgprint(__("No paid Temporary Receipt found"));
				return;
			}
			show_receipt_dialog(frm, rows);
		},
	});
}

function show_receipt_dialog(frm, rows) {
	const by_name = Object.fromEntries(rows.map((row) => [row.name, row]));
	const data = rows.map((row, i) => ({
		...row,
		temporary_receipt: row.name,
		idx: i + 1,
		currency: frm.doc.currency,
	}));

	const dialog = new frappe.ui.Dialog({
		title: __("Select Temporary Receipts"),
		size: "extra-large",
		fields: [
			{
				fieldname: "receipts",
				fieldtype: "Table",
				cannot_add_rows: true,
				in_place_edit: true,
				data: data,
				get_data: () => data,
				fields: receipt_columns(),
			},
		],
		primary_action_label: __("Add"),
		primary_action() {
			const selected = dialog.fields_dict.receipts.grid.get_selected_children();
			if (!selected.length) {
				frappe.msgprint(__("Select at least one Temporary Receipt"));
				return;
			}
			selected.forEach((row) => {
				const receipt = by_name[row.temporary_receipt];
				frm.add_child("items", {
					temporary_receipt: receipt.name,
					transaction_date: receipt.transaction_date,
					sales_order: receipt.sales_order,
					job_no: receipt.job_no,
					total_tr: receipt.total_tr,
					total_pv: receipt.total_pv,
					balance: receipt.balance,
				});
			});
			frm.refresh_field("items");
			dialog.hide();
		},
	});

	dialog.show();
}

function receipt_columns() {
	const column = (fieldname, fieldtype, label, options) => ({
		fieldname: fieldname,
		fieldtype: fieldtype,
		label: label,
		options: options,
		in_list_view: 1,
		read_only: 1,
		columns: 2,
	});
	return [
		column("temporary_receipt", "Data", __("TR No")),
		column("transaction_date", "Date", __("Date")),
		column("job_no", "Data", __("Job No")),
		column("total_tr", "Currency", __("Total TR"), "currency"),
		column("total_pv", "Currency", __("Total PV"), "currency"),
		column("balance", "Currency", __("Balance"), "currency"),
	];
}

function set_exchange_rate(frm) {
	if (!frm.doc.company || !frm.doc.currency) return;

	frappe.db.get_value("Company", frm.doc.company, "default_currency").then(({ message }) => {
		const company_currency = message && message.default_currency;
		if (!company_currency) return;
		if (frm.doc.currency === company_currency) {
			frm.set_value("exchange_rate", 1);
			return;
		}
		frappe.call({
			method: "erpnext.setup.utils.get_exchange_rate",
			args: {
				from_currency: frm.doc.currency,
				to_currency: company_currency,
				transaction_date: frm.doc.transaction_date,
			},
			callback({ message: rate }) {
				if (rate) frm.set_value("exchange_rate", rate);
			},
		});
	});
}
