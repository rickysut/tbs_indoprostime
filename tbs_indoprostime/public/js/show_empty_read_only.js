// Copyright (c) 2026, Team ERP and contributors
// For license information, please see license.txt

// Frappe menyembunyikan field read-only yang nilainya kosong (lihat
// frappe/public/js/frappe/form/controls/base_control.js -> get_status,
// aturan "hide if no value"). Patch ini membatalkan aturan itu saja, jadi
// field read-only tetap tampil (label + nilai kosong) pada dokumen baru,
// draft, saved, maupun submitted.
//
// Yang TIDAK diubah:
// - field hidden / hidden_due_to_dependency tetap tersembunyi
// - field tanpa izin baca tetap tersembunyi
// - field di dalam grid (child table) tidak terpengaruh (only_input)
// - field yang punya df.get_status sendiri dibiarkan apa adanya

(function () {
	"use strict";

	const proto = frappe.ui.form.Control.prototype;
	if (proto.__tbs_show_empty_read_only) return;

	const original_get_status = proto.get_status;

	proto.get_status = function (explain) {
		const status = original_get_status.call(this, explain);

		if (status !== "None") return status;
		if (!this.doctype || this.only_input) return status;
		if (this.df && this.df.get_status) return status;

		// status "None" bisa datang dari hidden / dependency / permission,
		// atau dari aturan "hide if no value". Hitung ulang status murni dari
		// permission: kalau masih boleh dibaca, berarti tadi disembunyikan
		// hanya karena nilainya kosong.
		const perm_status = frappe.perm.get_field_display_status(
			this.df,
			frappe.model.get_doc(this.doctype, this.docname),
			this.perm || (this.frm && this.frm.perm)
		);

		if (perm_status === "None") return "None";

		if (explain) console.log("By TBS Show Empty Read-only: Read");
		return "Read";
	};

	proto.__tbs_show_empty_read_only = true;
})();
