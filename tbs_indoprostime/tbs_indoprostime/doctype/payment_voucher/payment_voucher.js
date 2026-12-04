// Nilainya diturunkan dari TR. Sama dengan read_only di payment_voucher_item.json,
// dipasang ulang di sini supaya tetap terkunci walau DocType di site belum ter-sync.
// User hanya boleh mengubah cost, description dan cost center.
const DERIVED_ITEM_FIELDS = [
	"temporary_receipt",
	"sales_order",
	"item_code",
	"job_no",
	"expense_account",
];

frappe.ui.form.on("Payment Voucher", {
	setup(frm) {
		frm.set_query("cost_center", "items", () => ({
			filters: { is_group: 0, company: frm.doc.company },
		}));
	},

	onload(frm) {
		frm.ignore_doctypes_on_cancel_all = ["Sales Order", "Temporary Receipt"];
		if (frm.is_new() && !frm.doc.company) {
			frm.set_value("company", frappe.defaults.get_user_default("Company"));
		}
	},

	refresh(frm) {
		window.tbs_indoprostime?.horizontal_layout?.apply(frm);

		// Baris hanya boleh datang dari Get TR Items, karena butuh tr_detail
		frm.set_df_property("items", "cannot_add_rows", 1);
		lock_derived_item_fields(frm);
		show_gl_preview(frm);
		show_accounting_ledger(frm);

		if (frm.doc.docstatus !== 0) return;

		frm.add_custom_button(__("Get TR Items"), () => pick_tr_items(frm));
	},

	currency: set_exchange_rate,
	transaction_date: set_exchange_rate,
});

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

// Draft: jurnal yang akan terbentuk saat PV disubmit
function show_gl_preview(frm) {
	if (frm.is_new() || frm.doc.docstatus !== 0) return;

	frm.add_custom_button(
		__("GL Preview"),
		() => {
			frappe.call({
				method: "tbs_indoprostime.tbs_indoprostime.doctype.payment_voucher.payment_voucher.get_gl_preview",
				args: { name: frm.doc.name },
				freeze: true,
				callback({ message }) {
					if (!message?.length) {
						frappe.msgprint(__("No journal entry for this PV yet"));
						return;
					}
					render_gl_preview(frm, message);
				},
			});
		},
		__("View")
	);
}

function render_gl_preview(frm, entries) {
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
				options: `<p class="text-muted small">${__(
					"Preview only, nothing is posted until the PV is submitted."
				)}</p>`,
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

// Submitted: jurnal yang benar-benar tercatat
function show_accounting_ledger(frm) {
	if (frm.doc.docstatus === 0) return;

	frm.add_custom_button(
		__("Accounting Ledger"),
		() => {
			frappe.route_options = {
				company: frm.doc.company,
				voucher_no: frm.doc.name,
				from_date: frm.doc.transaction_date,
				to_date: frappe.datetime.now_date(),
				show_cancelled_entries: frm.doc.docstatus === 2,
			};
			frappe.set_route("query-report", "General Ledger");
		},
		__("View")
	);
}

function lock_derived_item_fields(frm) {
	const grid = frm.fields_dict.items.grid;

	// Grid memakai salinan docfield per-dokumen (grid.js -> get_docfields(doctype, frm.docname)),
	// jadi read_only harus dipasang pada salinan yang dipakai grid itu sendiri.
	let changed = false;
	DERIVED_ITEM_FIELDS.forEach((fieldname) => {
		const df = (grid.docfields || []).find((d) => d.fieldname === fieldname);
		if (df && !df.read_only) {
			df.read_only = 1;
			changed = true;
		}
	});
	if (changed) grid.refresh();

	// Link read-only di grid tetap memunculkan tombol hapus (x) saat kursor lewat
	// (link.js -> mouseenter -> show_link_and_clear_buttons). Tombol buka (->) dibiarkan.
	const selectors = DERIVED_ITEM_FIELDS.map(
		(fieldname) => `.pv-items-grid [data-fieldname="${fieldname}"] .btn-clear`
	).join(",\n");
	frappe.dom.set_style(`${selectors} { display: none !important; }`, "pv-items-grid-style");
	grid.wrapper.addClass("pv-items-grid");
}

function pick_tr_items(frm) {
	if (!frm.doc.staff || !frm.doc.currency) {
		frappe.msgprint(__("Select Staff and Currency first"));
		return;
	}
	frappe.call({
		method: "tbs_indoprostime.tbs_indoprostime.doctype.payment_voucher.payment_voucher.get_tr_items",
		args: { staff: frm.doc.staff, currency: frm.doc.currency },
		callback({ message }) {
			const taken = (frm.doc.items || []).map((row) => row.tr_detail);
			const rows = (message || []).filter((row) => !taken.includes(row.tr_detail));
			if (!rows.length) {
				frappe.msgprint(__("No outstanding TR items"));
				return;
			}
			show_tr_dialog(frm, rows);
		},
	});
}

function show_tr_dialog(frm, rows) {
	const by_detail = Object.fromEntries(rows.map((row) => [row.tr_detail, row]));
	const data = rows.map((row, i) => ({ ...row, idx: i + 1, currency: frm.doc.currency }));
	const dialog = new frappe.ui.Dialog({
		title: __("Select TR Items"),
		size: "extra-large",
		fields: [
			{
				fieldname: "tr_items",
				fieldtype: "Table",
				cannot_add_rows: true,
				in_place_edit: true,
				data: data,
				get_data: () => data,
				fields: tr_item_columns(),
			},
		],
		primary_action_label: __("Add"),
		primary_action() {
			const selected = dialog.fields_dict.tr_items.grid.get_selected_children();
			if (!selected.length) {
				frappe.msgprint(__("Select at least one TR item"));
				return;
			}
			selected.forEach((row) => frm.add_child("items", by_detail[row.tr_detail]));
			frm.refresh_field("items");
			dialog.hide();
		},
	});
	// Kolom centang dan nomor baris default melebar mengikuti sisa ruang dialog
	frappe.dom.set_style(
		`.tr-items-dialog .row-check,
		.tr-items-dialog .row-index {
			flex: 0 0 auto;
			width: 36px;
			min-width: 36px;
			padding-left: 0 !important;
			padding-right: 0 !important;
		}`,
		"tr-items-dialog-style"
	);
	dialog.$wrapper.addClass("tr-items-dialog");
	dialog.show();
}

function tr_item_columns() {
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
		column("sales_order", "Data", __("Sales Order")),
		column("item_code", "Data", __("Item Code")),
		column("description", "Data", __("Description")),
		column("cost", "Currency", __("Cost"), "currency"),
	];
}
