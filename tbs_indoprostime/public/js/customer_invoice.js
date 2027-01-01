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
		// Urutan sama dengan so_item_currency() di server: custom_valas menang
		// atas currency. Pemanggil yang punya baris terpilih menimpa keduanya
		// dengan valas baris itu, karena app ini menyimpan valas per baris SO.
		si.currency = so.custom_valas || so.currency || "IDR";
		si.conversion_rate = flt(so.custom_kurs) || flt(so.conversion_rate) || 1;
		si.posting_date = si.posting_date || frappe.datetime.get_today();
	}

	// Tambahkan baris Sales Order `rows` ke Sales Invoice `si`. Menambah, tidak
	// mengganti: pemanggil yang menentukan baris mana yang ikut.
	// job_rate: kurs dari valas job ke valas tagihan, padanan RATE_JOB FoxPro.
	// 1 kalau tagihan memakai valas job itu sendiri.
	function add_items(si, so, rows, income_accounts, job_rate) {
		income_accounts = income_accounts || {};
		job_rate = flt(job_rate) || 1;

		// Nilai base_* dihitung dari kurs header yang sudah diset pemanggil;
		// sebelumnya disalin mentah dari rate/amount sehingga salah untuk valas
		// selain IDR sampai dokumen disimpan.
		const kurs = flt(si.conversion_rate) || 1;

		(rows || []).forEach((row) => {
			const si_item = frappe.model.add_child(si, "Sales Invoice Item", "items");
			si_item.item_code = row.item_code;
			si_item.item_name = row.item_name;
			si_item.description = row.description;
			si_item.qty = row.qty;
			// Nilai baris disimpan dalam valas tagihan. Nilai aslinya dalam valas
			// job dihitung ulang di server ke custom_job_amount (= AMT_ORIG).
			si_item.rate = flt(row.rate) * job_rate;
			si_item.price_list_rate = si_item.rate;
			si_item.amount = flt(row.amount) * job_rate;
			si_item.base_rate = si_item.rate * kurs;
			si_item.base_amount = si_item.amount * kurs;
			si_item.uom = row.uom;
			si_item.conversion_factor = row.conversion_factor || 1;
			si_item.sales_order = so.name;
			si_item.so_detail = row.name;
			// custom_valas / custom_kurs / custom_job_amount diisi server di
			// set_job_values(), dari valas dan kurs job di header.

			// Item tanpa Income Account sengaja dibiarkan kosong, biar fallback
			// bawaan ERPNext (Item Group, Brand, lalu Company) jalan saat simpan.
			if (income_accounts[row.item_code]) {
				si_item.income_account = income_accounts[row.item_code];
			}
		});
	}

	Object.assign(tbs_indoprostime.customer_invoice, {
		get_income_accounts,
		set_header,
		add_items,
	});
})();
