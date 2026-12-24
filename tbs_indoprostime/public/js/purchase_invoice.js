(function () {
	const proto = frappe.ui.form.MultiSelectDialog.prototype;
	if (proto._pi_patched) return;
	proto._pi_patched = true;

	const orig = proto.add_parent_filters;
	proto.add_parent_filters = async function (filters) {
		if (this.doctype !== "Sales Order") return orig.call(this, filters);

		const names = await this.get_filtered_parents_for_child_search();
		// Kalau tidak ada parent yang cocok, paksa hasil kosong, jangan lewati filter
		filters.push(["parent", "in", names.length ? names : ["__none__"]]);
	};
})();

frappe.ui.form.on("Purchase Invoice", {
	refresh(frm) {
		hide_unwanted_connections(frm);
		setup_get_items_from(frm);
		lock_item_code_in_grid(frm);
		override_items_add_row(frm);
		hide_add_multiple_button(frm);
		hide_create_purchase_receipt(frm);
		set_item_query(frm);
		set_credit_to_query(frm);
		lock_division_when_items_exist(frm);
		lock_supplier_when_items_exist(frm);
		window.tbs_indoprostime?.horizontal_layout?.apply(frm);
	},
});

// Division harus bisa dipilih dulu: dialog Get Items From menolak jalan tanpa
// Division (lihat open_customer_order_dialog), dan query SO-nya memakai nilai itu.
// Begitu barisnya sudah masuk, field dikunci lagi -- nilainya memang ditentukan
// SO, bukan user: set_division() di utils/purchase_invoice.py menimpanya dari
// Sales Order baris pertama setiap kali dokumen divalidasi.
function lock_division_when_items_exist(frm) {
	const from_so = (frm.doc.items || []).some((row) => row.custom_customer_order);
	frm.set_df_property("custom_division", "read_only", from_so ? 1 : 0);
}

// Akun hutang harus sejalan dengan valas PI. Server menolak akun di luar
// [valas perusahaan, valas dokumen] (validate_account_currency di
// accounts_controller.py), tapi query bawaan ERPNext hanya menyaring
// account_type/company/is_group -- jadi akun IDR tetap bisa dipilih di PI USD dan
// baru ketahuan saat save. Filter valas ditambahkan di sini.
function set_credit_to_query(frm) {
	frm.set_query("credit_to", function (doc) {
		const company_currency = erpnext.get_currency(doc.company);
		const valid = [company_currency];
		if (doc.currency && doc.currency !== company_currency) valid.push(doc.currency);

		// Query sendiri, bukan filter biasa: akun yang account_currency-nya kosong
		// harus tetap tampil, dan itu tidak bisa diungkapkan dengan satu filter
		// `in` (lihat payable_account_query di utils/purchase_invoice.py).
		return {
			query: "tbs_indoprostime.tbs_indoprostime.utils.purchase_invoice.payable_account_query",
			filters: {
				company: doc.company,
				valid_currency: valid,
			},
		};
	});
}

// Pengaman kedua untuk Division: baris item normalnya hanya masuk lewat dialog
// Customer Order (item_code read-only, lihat lock_item_code_in_grid), tapi kalau
// field itu sedang tidak terkunci, daftar Item tetap terbatas pada Division
// header. Filter bawaan buying.js (is_purchase_item/has_variants) dipertahankan.
function set_item_query(frm) {
	frm.set_query("item_code", "items", function () {
		const filters = { is_purchase_item: 1, has_variants: 0 };

		if (frm.doc.custom_division) {
			filters["custom_division"] = frm.doc.custom_division;
		}

		return {
			query: "erpnext.controllers.queries.item_query",
			filters: filters,
		};
	});
}

// Hide link tertentu di tab Connections
function hide_unwanted_connections(frm) {
	const hide = ["Purchase Order", "Purchase Receipt", "Asset", "Landed Cost Voucher"];
	const hide_cols = ["Auto Repeat"];
	const hide_titles_of = ["Purchase Order"];

	const sel = hide
		.map((dt) => `.pi-hide-conn .document-link[data-doctype="${dt}"]`)
		.concat(
			hide_cols.map(
				(dt) => `.pi-hide-conn .col-md-4:has(> .document-link[data-doctype="${dt}"])`
			)
		)
		.concat(
			hide_titles_of.map(
				(dt) =>
					`.pi-hide-conn .col-md-4:has(> .document-link[data-doctype="${dt}"]) > .form-link-title`
			)
		)
		.join(", ");

	$(frm.wrapper).addClass("pi-hide-conn");
	$("#pi-hide-conn-style").remove();
	$("<style id='pi-hide-conn-style'>")
		.text(`${sel} { display: none !important; }`)
		.appendTo("head");
}

// Ganti menu Get Items From: hide PO/PR, tambah Sales Order
function setup_get_items_from(frm) {
	const GROUP = __("Get Items From");
	const LABEL = __("Sales Order");

	function add_customer_order_button() {
		if (frm.custom_buttons && frm.custom_buttons[LABEL]) return;

		frm.add_custom_button(LABEL, () => open_customer_order_dialog(frm), GROUP);
	}

	function remove_standard_buttons() {
		[__("Purchase Order"), __("Vendor Order"), __("Purchase Receipt")].forEach((label) => {
			try {
				frm.remove_custom_button(label, GROUP);
			} catch (e) {}
		});

		$(frm.wrapper)
			.find('.inner-group-button[data-label="Get%20Items%20From"] .dropdown-menu')
			.find(
				'a[data-label="Vendor%20Order"], a[data-label="Purchase%20Receipt"], a[data-label="Purchase%20Order"]'
			)
			.remove();
	}

	clearInterval(frm._pi_get_items_timer);
	let attempts = 0;
	frm._pi_get_items_timer = setInterval(() => {
		attempts++;
		remove_standard_buttons();
		add_customer_order_button();
		if (attempts >= 12) clearInterval(frm._pi_get_items_timer);
	}, 250);
}

function override_items_add_row(frm) {
	if (frm._pi_add_row_overridden) return;
	const grid = frm.fields_dict.items && frm.fields_dict.items.grid;
	if (!grid) return;

	frm._pi_add_row_overridden = true;

	grid.add_new_row = function () {
		if (!header_ready(frm)) return;
		open_customer_order_dialog(frm);
	};
}

function lock_item_code_in_grid(frm) {
	const grid = frm.fields_dict.items && frm.fields_dict.items.grid;
	if (!grid) return;

	grid.update_docfield_property("item_code", "read_only", 1);
	grid.update_docfield_property("qty", "read_only", 1);
	grid.update_docfield_property("custom_customer_order", "read_only", 1);
	grid.refresh();
}

// Vendor Invoice baru selalu punya satu baris item kosong bawaan form. Baris itu
// tidak boleh dihitung sebagai "PI sudah berisi": kalau dihitung, valas PI
// dianggap sudah terkunci ke mata uang default dan daftar item di dialog ikut
// tersaring habis.
function real_item_rows(frm) {
	return (frm.doc.items || []).filter((row) => row.item_code);
}

function drop_blank_item_rows(frm) {
	const kept = real_item_rows(frm);
	if (kept.length === (frm.doc.items || []).length) return;

	frm.doc.items = kept;
	frm.doc.items.forEach((row, index) => {
		row.idx = index + 1;
	});
}

// Vendor harus dipilih SEBELUM item ditarik. Bukan soal filter: memilih Supplier
// menjalankan get_party_details bawaan ERPNext, yang menimpa `currency` dan
// `conversion_rate` dengan default vendor. Kalau vendor dipilih belakangan, valas
// PI balik ke default sementara barisnya sudah ikut valas Sales Order -- itu yang
// memunculkan "Vendor Invoice currency IDR does not match Sales Order line
// currency USD" saat save.
function header_ready(frm) {
	const missing = [];
	if (!frm.doc.supplier) missing.push(__("Supplier"));
	if (!frm.doc.custom_division) missing.push(__("Division"));
	if (!missing.length) return true;

	frappe.msgprint({
		title: __("Incomplete Header"),
		message: __("Please select {0} first.", [missing.join(", ")]),
		indicator: "orange",
	});
	return false;
}

// Vendor dikunci begitu ada baris item: menggantinya di tengah jalan memicu
// get_party_details lagi dan mereset valas PI.
function lock_supplier_when_items_exist(frm) {
	frm.set_df_property("supplier", "read_only", real_item_rows(frm).length ? 1 : 0);
}

function open_customer_order_dialog(frm) {
	if (!header_ready(frm)) return;

	// "SO masih terbuka" ditentukan sales_order_query di server (draft, belum
	// POST, belum VOID). Dulu di sini ada workflow_state: "To Bill" yang membuat
	// daftarnya selalu kosong.
	const filters = {
		custom_division: frm.doc.custom_division,
	};
	const existing_so_details = real_item_rows(frm)
		.map((row) => row.custom_so_detail)
		.filter(Boolean);

	show_customer_order_dialog(frm, filters, existing_so_details);
}

function show_customer_order_dialog(frm, filters, existing_so_details) {
	const d = new frappe.ui.Dialog({
		title: __("Sales Order"),
		fields: [
			{
				fieldname: "source_so",
				fieldtype: "Link",
				label: __("Sales Order"),
				options: "Sales Order",
				reqd: 1,
				get_query: () => ({
					query: "tbs_indoprostime.tbs_indoprostime.utils.purchase_invoice.sales_order_query",
					filters: { ...filters, custom_division: frm.doc.custom_division, exclude_so_details: existing_so_details },
				}),
			},
			{
				fieldname: "items",
				fieldtype: "Table",
				label: __("Items"),
				cannot_add_rows: true,
				in_place_edit: false,
				fields: [
					{
						fieldname: "so_detail",
						fieldtype: "Data",
						hidden: 1,
					},
					{
						fieldname: "item_code",
						fieldtype: "Link",
						options: "Item",
						in_list_view: 1,
						label: __("Item Code"),
						read_only: 1,
					},
					{
						fieldname: "item_name",
						fieldtype: "Data",
						in_list_view: 1,
						label: __("Item Name"),
						read_only: 1,
					},
					{
						fieldname: "currency",
						fieldtype: "Data",
						in_list_view: 1,
						label: __("Currency"),
						read_only: 1,
					},
					{
						fieldname: "custom_cost",
						fieldtype: "Currency",
						in_list_view: 1,
						label: __("Cost"),
						read_only: 1,
					},
				],
			},
		],
		primary_action_label: __("Add Items"),
		primary_action: () => {
			const rows = (d.fields_dict.items.df.data || []).filter((row) => row.__checked);
			if (!rows.length) {
				frappe.msgprint(__("Please select at least one item."));
				return;
			}

			// Satu Vendor Invoice satu valas, seperti filter valas di FoxPro
			// (fSoitem_ap.scx: "Currency doesn't match !!! You should select item of ...").
			// Daftar item sudah disaring ke valas PI kalau PI sudah berisi, jadi
			// cek ini hanya menutup kasus PI yang masih kosong.
			const currencies = [...new Set(rows.map((row) => row.currency))];
			if (currencies.length > 1) {
				frappe.msgprint({
					message: __("Please select items of one currency only. Selected: {0}", [
						currencies.join(", "),
					]),
					title: __("Currency Does Not Match"),
					indicator: "red",
				});
				return;
			}

			const so_name = d.get_value("source_so");
			const row_currency = currencies[0];
			const row_kurs = flt(rows[0].kurs) || 1;

			// PI kosong: valas dan kurs ikut baris yang dipilih, bukan header SO --
			// app ini menyimpan valas per baris SO. Fieldnya `conversion_rate`;
			// Purchase Invoice tidak punya `exchange_rate`.
			if (!real_item_rows(frm).length) {
				// Valas vendor hanya default; yang menentukan utang adalah valas
				// baris Sales Order. Jadi ikuti baris, tapi beri tahu kalau beda.
				const party_currency = frm.doc.currency;
				frappe.model.set_value(frm.doctype, frm.docname, "currency", row_currency);
				frappe.model.set_value(frm.doctype, frm.docname, "conversion_rate", row_kurs);

				if (party_currency && party_currency !== row_currency) {
					frappe.msgprint({
						message: __(
							"This Vendor Invoice is set to {0}, following the selected Sales Order lines. The default currency of {1} is {2}.",
							[row_currency, frm.doc.supplier, party_currency]
						),
						title: __("Currency Follows Sales Order"),
						indicator: "blue",
					});
				}
			} else if (frm.doc.currency !== row_currency) {
				frappe.msgprint({
					message: __("This Vendor Invoice is in {0}. Items in {1} cannot be mixed in.", [
						frm.doc.currency,
						row_currency,
					]),
					title: __("Currency Does Not Match"),
					indicator: "red",
				});
				return;
			}

			drop_blank_item_rows(frm);

			for (const row of rows) {
				// Cost masuk apa adanya, tanpa konversi: update_sales_order_costs
				// menulis `rate` ini balik jadi custom_cost baris SO, jadi nilai
				// terkonversi akan merusak cost di Customer Order. Valas sudah
				// dipastikan sama di atas.
				const custom_cost = flt(row.custom_cost);

				// qty ikut baris Sales Order, rate tetap cost per unit
				const qty = flt(row.qty) || 1;

				const pi_item = frappe.model.add_child(frm.doc, "Purchase Invoice Item", "items");
				pi_item.item_code = row.item_code;
				pi_item.item_name = row.item_name;
				pi_item.description = row.description;
				pi_item.uom = row.uom;
				pi_item.qty = qty;
				pi_item.rate = custom_cost;
				pi_item.price_list_rate = custom_cost;
				pi_item.amount = custom_cost * qty;
				pi_item.custom_cost = custom_cost;
				pi_item.custom_total_cost = custom_cost * qty;
				pi_item.custom_valas = row.currency;
				pi_item.custom_kurs = flt(row.kurs) || 1;
				pi_item.custom_customer_order = so_name;
				pi_item.custom_so_detail = row.so_detail;
				pi_item.sales_order = so_name;
			}

			frm.refresh_field("items");
			lock_division_when_items_exist(frm);
			lock_supplier_when_items_exist(frm);

			// Trigger recalculation of parent totals
			frm.dirty();
			frm.trigger("calculate_taxes_and_totals");

			d.hide();
		},
	});

	d.fields_dict.source_so.$input.on("awesomplete-selectcomplete", () => {
		frappe.run_serially([
			() => {
				const so_name = d.get_value("source_so");
				if (!so_name) {
					d.fields_dict.items.df.data = [];
					d.fields_dict.items.grid.refresh();
					return;
				}

				frappe.model.with_doc("Sales Order", so_name, () => {
					const so = frappe.model.get_doc("Sales Order", so_name);
					frappe.call({
						method:
							"tbs_indoprostime.tbs_indoprostime.utils.purchase_invoice.get_used_so_item_details",
						args: { so_name },
						callback: (r) => {
							if (r.exc) return;
							const used = new Set([...(r.message || []), ...(existing_so_details || [])]);

							// Valas PI mengunci pilihan begitu PI sudah berisi item;
							// PI yang masih kosong boleh melihat semua valas lalu
							// mengikuti baris yang dipilih.
							const pi_currency = real_item_rows(frm).length ? frm.doc.currency : null;

							const unused = so.items
								.filter((row) => !used.has(row.name))
								.map((row) => ({
									so_detail: row.name,
									item_code: row.item_code,
									item_name: row.item_name,
									custom_cost: row.custom_cost,
									description: row.description,
									uom: row.uom,
									qty: row.qty,
									// urutan sama dengan so_item_currency() di server
									currency:
										row.custom_valas || so.custom_valas || so.currency || "IDR",
									kurs: flt(row.custom_kurs) || flt(so.custom_kurs) || 1,
									__checked: 0,
								}));

							const rows = unused.filter(
								(row) => !pi_currency || row.currency === pi_currency
							);

							// Jangan diam-diam "No Data": SO-nya memang masih punya
							// baris, yang membuangnya adalah filter valas.
							if (unused.length && !rows.length) {
								frappe.msgprint({
									message: __(
										"This Vendor Invoice is in {0}, while the remaining items of {1} are in {2}.",
										[
											frm.doc.currency,
											so_name,
											[...new Set(unused.map((row) => row.currency))].join(", "),
										]
									),
									title: __("Currency Does Not Match"),
									indicator: "orange",
								});
							}

							d.fields_dict.items.df.data = rows;
							d.fields_dict.items.grid.refresh();
						},
					});
				});
			},
		]);
	});

	d.show();
}

function hide_add_multiple_button(frm) {
	if (frm._add_multiple_hidden) return;
	frm._add_multiple_hidden = true;

	$(frm.wrapper).addClass("pi-hide-add-multiple");

	if ($("#pi-hide-add-multiple-style").length) return;

	$("<style id='pi-hide-add-multiple-style'>")
		.text(".pi-hide-add-multiple .grid-add-multiple-rows { display: none !important; }")
		.appendTo("head");
}

function hide_create_purchase_receipt(frm) {
	setTimeout(() => {
		try {
			frm.remove_custom_button(__("Purchase Receipt"), __("Create"));
		} catch (e) {
			// tombol tidak ditemukan, abaikan
		}
	}, 1200);
}
