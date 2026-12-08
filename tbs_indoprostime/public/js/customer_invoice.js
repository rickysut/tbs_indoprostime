// Copyright (c) 2026, Team ERP and contributors
// For license information, please see license.txt

// Penyusunan Customer Invoice dari satu Sales Order, dipakai dua arah:
//   - sales_order.js    : tombol Create -> Customer Invoice (bikin SI baru)
//   - sales_invoice.js  : Get Items From -> Customer Order (isi SI yang terbuka)
//
// Mapper ERPNext (make_sales_invoice) sengaja tidak dipakai: ia menolak Sales
// Order draft ("validation": {"docstatus": ["=", 1]}), padahal di app ini SI
// justru dibuat sebelum SO di-POST. Ia juga menyalin custom_kurs (kurs beli)
// ke baris SI, bukan custom_kurs_jual.
//
// Logikanya ditaruh di bundle supaya kedua form memakai sumber yang sama.

frappe.provide("tbs_indoprostime.customer_invoice");

(function () {
	"use strict";

	// Income Account tiap Item dari tabel Item Default. Baris SI yang disusun di
	// sini tidak lewat get_item_details, jadi tanpa ini Income Account-nya kosong
	// sampai dokumen disimpan.
	function get_income_accounts(company, items) {
		const item_codes = [...new Set((items || []).map((r) => r.item_code).filter(Boolean))];
		if (!company || !item_codes.length) return Promise.resolve({});

		return frappe
			.xcall(
				"tbs_indoprostime.tbs_indoprostime.overrides.sales_order.get_item_income_accounts",
				{ company, item_codes }
			)
			.then((result) => result || {});
	}

	// Isi header Sales Invoice dari Sales Order. Dipanggil hanya saat invoice
	// belum terikat ke satu Customer Order: FoxPro (fbuatfaktur.scx) mengambil
	// header dari faktur lama kalau item ditambahkan ke faktur yang sudah ada.
	function set_header(si, so) {
		si.company = so.company;
		si.customer = so.customer;
		si.cost_center = so.cost_center;
		si.project = so.project;
		si.custom_branch = so.custom_branch;
		si.custom_division = so.custom_division;
		si.custom_customer_order = so.name;
		si.currency = so.currency || so.custom_valas || "IDR";
		si.conversion_rate = so.conversion_rate || so.custom_kurs || 1;
		si.posting_date = si.posting_date || frappe.datetime.get_today();
	}

	// Tambahkan baris Sales Order `rows` ke Sales Invoice `si`. Menambah, tidak
	// mengganti: pemanggil yang menentukan baris mana yang ikut.
	function add_items(si, so, rows, income_accounts) {
		income_accounts = income_accounts || {};

		(rows || []).forEach((row) => {
			const si_item = frappe.model.add_child(si, "Sales Invoice Item", "items");
			si_item.item_code = row.item_code;
			si_item.item_name = row.item_name;
			si_item.description = row.description;
			si_item.qty = row.qty;
			si_item.rate = row.rate;
			si_item.price_list_rate = row.rate;
			si_item.amount = row.amount;
			si_item.base_rate = row.rate;
			si_item.base_amount = row.amount;
			si_item.uom = row.uom;
			si_item.conversion_factor = row.conversion_factor || 1;
			si_item.sales_order = so.name;
			si_item.so_detail = row.name;
			si_item.custom_valas = row.custom_valas || so.currency || "IDR";
			si_item.custom_kurs = flt(row.custom_kurs_jual) || flt(so.conversion_rate) || 1;

			// Item tanpa Income Account sengaja dibiarkan kosong, biar fallback
			// bawaan ERPNext (Item Group, Brand, lalu Company) jalan saat simpan.
			if (income_accounts[row.item_code]) {
				si_item.income_account = income_accounts[row.item_code];
			}
		});
	}

	// Invoice baru dari satu SO: header plus seluruh barisnya.
	function apply_sales_order(si, so, income_accounts) {
		set_header(si, so);
		add_items(si, so, so.items, income_accounts);
	}

	Object.assign(tbs_indoprostime.customer_invoice, {
		get_income_accounts,
		set_header,
		add_items,
		apply_sales_order,
	});
})();
