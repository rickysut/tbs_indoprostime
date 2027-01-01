// Nilainya diturunkan dari TR. Sama dengan read_only di payment_voucher_item.json,
// dipasang ulang di sini supaya tetap terkunci walau DocType di site belum ter-sync.
// User boleh mengubah cost, description, cost center, expense account dan item --
// akun biayanya diisi otomatis, tapi tetap bisa dikoreksi kalau default-nya kosong.
// item_code sengaja tidak dikunci: seperti colItem di FoxPro, satu uang muka boleh
// dibelanjakan ke baris SO lain pada SO yang sama.
const DERIVED_ITEM_FIELDS = ["temporary_receipt", "sales_order", "job_no"];

frappe.ui.form.on("Payment Voucher", {
	setup(frm) {
		frm.set_query("cost_center", "items", () => ({
			filters: { is_group: 0, company: frm.doc.company },
		}));
		frm.set_query("expense_account", "items", () => ({
			filters: { is_group: 0, company: frm.doc.company, root_type: "Expense" },
		}));
		// Padanan colItem.Valid FoxPro: item harus milik SO baris itu, dan baris SO-nya
		// belum dicap TR lain
		frm.set_query("item_code", "items", (doc, cdt, cdn) => {
			const row = locals[cdt][cdn];
			return {
				query: "tbs_indoprostime.tbs_indoprostime.doctype.payment_voucher.payment_voucher.pv_item_query",
				filters: {
					sales_order: row.sales_order,
					temporary_receipt: row.temporary_receipt,
				},
			};
		});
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
		window.tbs_indoprostime?.gl_buttons?.apply(frm, {
			method: "tbs_indoprostime.tbs_indoprostime.doctype.payment_voucher.payment_voucher.get_gl_preview",
			date_field: "transaction_date",
		});

		hide_menu_items(frm);
		setup_print(frm);

		if (frm.doc.docstatus !== 0) return;

		frm.add_custom_button(__("Get TR Items"), () => pick_tr_items(frm));
	},

	currency: set_exchange_rate,
	transaction_date: set_exchange_rate,
});

// Menu bawaan yang tidak dipakai di PV. Print/PDF dibuang supaya guard cetak
// tidak bisa ditembus lewat menu; cetak hanya lewat tombol Print.
const HIDDEN_MENU_ITEMS = ["Print", "PDF", "Email", "Jump to field", "Remind Me"];

function hide_menu_items(frm) {
	// Menu dibangun ulang tiap toolbar refresh, jadi dibuang lagi setiap kali
	setTimeout(() => {
		const labels = HIDDEN_MENU_ITEMS.map((label) => __(label));
		frm.page.menu
			?.find(".menu-item-label")
			.filter((i, el) => labels.includes($(el).text().trim()))
			.closest("li")
			.remove();
	}, 0);
}

// cmdprint FoxPro: PV yang sudah POST hanya boleh dicetak manager
function setup_print(frm) {
	frm.toolbar?.print_icon?.addClass("hide");

	if (frm.is_new()) return;

	frm.add_custom_button(__("Print"), () => {
		frappe.call({
			method: "tbs_indoprostime.tbs_indoprostime.doctype.payment_voucher.payment_voucher.validate_print",
			args: { name: frm.doc.name },
			freeze: true,
			callback() {
				frm.print_doc();
			},
		});
	});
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
	if (!frm.doc.company || !frm.doc.staff || !frm.doc.currency) {
		frappe.msgprint(__("Select Company, Staff and Currency first"));
		return;
	}
	frappe.call({
		method: "tbs_indoprostime.tbs_indoprostime.doctype.payment_voucher.payment_voucher.get_tr_items",
		args: { staff: frm.doc.staff, currency: frm.doc.currency, company: frm.doc.company },
		callback({ message }) {
			// Tidak menyaring yang sudah diambil: satu baris TR boleh dipakai beberapa
			// baris PV, lalu itemnya diganti masing-masing
			const rows = message || [];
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
