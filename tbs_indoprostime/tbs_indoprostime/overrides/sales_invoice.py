# Copyright (c) 2026, Team ERP and Contributors
# For license information, please see license.txt

import frappe
from frappe import _
from erpnext.accounts.doctype.sales_invoice.sales_invoice import SalesInvoice

from frappe.utils import cint, flt, strip_html

from tbs_indoprostime.tbs_indoprostime.overrides.sales_order import (
	ensure_so_items_usable,
	so_item_currency,
)
from tbs_indoprostime.tbs_indoprostime.utils import sales_tax
from tbs_indoprostime.utils.audit_log import log_audit


class CustomSalesInvoice(SalesInvoice):
	"""Custom Sales Invoice controller for TBS Indoprostime app."""

	def autoname(self):
		"""Tiap tipe invoice punya seri nomornya sendiri, seperti FoxPro.

		Padanan `INVOICE TN/DN/HN NUMBER` di fbuatfaktur.scx. Invoice tanpa tipe
		-- dibuat manual, di luar alur Customer Order -- memakai seri bawaan.
		"""
		# get(): field ini dibuat oleh patch add_invoice_type_field, jadi jangan
		# diakses sebagai atribut -- site yang belum migrate akan error
		invoice_type = self.get("custom_invoice_type")
		if invoice_type and not self.amended_from:
			self.naming_series = f"ACC-SINV-{invoice_type}-.YYYY.-"
		# Nama tidak diisi di sini: set_new_name() memanggil autoname lebih dulu,
		# lalu set_name_from_naming_options() memakai naming_series yang baru
		# diset. Document sendiri tidak punya autoname, jadi jangan panggil super.

	def validate(self):
		ensure_so_items_usable([(item.idx, item.so_detail) for item in self.items])
		self.check_so_detail_not_reused()
		self.warn_invoice_type_rows()
		self.set_job_values()
		super().validate()
		sales_tax.validate_tax_invoice_no(self)

	# Field yang tidak dibandingkan ke header Sales Order. Keduanya tidak cocok
	# dengan model app ini:
	#   currency -- valas disimpan per baris SO (custom_valas), bukan di header,
	#               jadi header SO selalu Rupiah dan invoice valas asing akan
	#               selalu ditolak. Lihat so_item_currency() dan customer_invoice.js.
	#   customer -- FoxPro menagih ke invoice.BILLTO, yang boleh berbeda dari
	#               invoice.CUSTCODE pemilik order: 1.136 dari 24.343 invoice 2025+
	#               (4,7 %), 80 % di antaranya USD ke agen luar negeri.
	# Tautan so_detail tetap diperiksa, jadi syarat POST Sales Order dan flag
	# pajak per baris tidak terpengaruh.
	SO_COMPARE_EXCLUDE = ("customer", "currency")

	def compare_values(self, ref_doc, fields, doc=None):
		if "Sales Order" in ref_doc:
			fields = [f for f in fields if f[0] not in self.SO_COMPARE_EXCLUDE]
		super().compare_values(ref_doc, fields, doc)

	def set_job_values(self):
		"""Valas job dan nilai baris dalam valas job.

		Padanan `invoice.VAL_JOB` / `RATE_JOB` dan `LINEITEM.AMT_ORIG` di FoxPro:
		tagihan boleh bervalas lain dari harga job-nya, dengan
		`AMOUNT = AMT_ORIG * RATE_JOB`. Valas job diambil dari baris Sales Order
		kalau belum diisi, karena app ini menyimpan valas per baris SO.
		"""
		job_currency = self.get("custom_job_currency") or self.currency
		# Tanpa `or 1`: kurs 0 pada valas yang berbeda harus ditolak, bukan
		# diam-diam dijadikan 1.
		job_rate = flt(self.get("custom_job_rate"))

		if job_currency == self.currency:
			job_rate = 1
		elif job_rate <= 0:
			frappe.throw(
				_("Job Rate is required when the job is in {0} and the invoice in {1}").format(
					job_currency, self.currency
				)
			)

		self.custom_job_currency = job_currency
		self.custom_job_rate = job_rate
		for item in self.items:
			item.custom_valas = job_currency
			item.custom_kurs = job_rate
			item.custom_job_amount = flt(item.amount) / job_rate

	def warn_invoice_type_rows(self):
		"""Peringatan kalau ada baris yang tidak cocok dengan tipe invoice-nya.

		Peringatan, bukan penolakan. FoxPro `fbuatfaktur.scx` menyaring hanya saat
		memilih: dialognya mencentang otomatis menurut tipe, tapi user bebas
		mencentang baris lain, dan tidak ada pemeriksaan ulang saat simpan. Data
		produksi memang memuatnya -- mis. INV 140831 tipe D berisi baris SC008
		yang `reimbust`-nya kosong.

		Flag-nya ada di Sales Order Item, bukan di baris invoice. Dicek hanya saat
		tipe atau susunan barisnya berubah, seperti
		Sales Order.warn_duplicate_house_bill, supaya tidak berbunyi di tiap save.
		"""
		invoice_type = self.get("custom_invoice_type")
		required = {"T": "custom_taxable", "D": "custom_reimbust"}.get(invoice_type)
		if not required:
			return

		so_details = [item.so_detail for item in self.items if item.so_detail]
		if not so_details:
			return

		before = self.get_doc_before_save()
		if (
			before
			and before.get("custom_invoice_type") == invoice_type
			and {item.so_detail for item in before.items} == set(so_details)
		):
			return

		flags = {
			row.name: cint(row.get(required))
			for row in frappe.get_all(
				"Sales Order Item",
				filters={"name": ["in", so_details]},
				fields=["name", required],
			)
		}
		label = _("Taxable") if invoice_type == "T" else _("Reimbursement")
		odd = [item for item in self.items if item.so_detail and not flags.get(item.so_detail)]
		if odd:
			frappe.msgprint(
				_("Row {0}: {1} is not {2}, which a type {3} invoice normally carries").format(
					", ".join(str(item.idx) for item in odd),
					", ".join(frappe.bold(item.item_code) for item in odd),
					label,
					invoice_type,
				),
				title=_("Rows Do Not Match Invoice Type"),
				indicator="orange",
			)

	def check_so_detail_not_reused(self):
		"""Satu baris Sales Order hanya boleh masuk satu Customer Invoice.

		Padanan flag `posted` di line SO FoxPro: baris yang sudah diinvoice tidak
		muncul lagi di tombol Inv. Di ERPNext `custom_customer_invoice` baru terisi
		saat submit, jadi dua draft bisa mengaku memakai baris yang sama.

		Credit Note dikecualikan: make_sales_return menyalin so_detail dari
		invoice asalnya (sales_and_purchase_return.py:548-550), jadi tanpa
		pengecualian ini setiap retur pasti bentrok dengan invoice aslinya.
		"""
		if self.is_return:
			return

		seen = {}
		for item in self.items:
			if not item.so_detail:
				continue
			if item.so_detail in seen:
				frappe.throw(
					_("Row {0}: Item is already taken by row {1}").format(item.idx, seen[item.so_detail])
				)
			seen[item.so_detail] = item.idx

		if not seen:
			return

		taken = {
			row.so_detail: row.parent
			for row in frappe.get_all(
				"Sales Invoice Item",
				filters={
					"so_detail": ["in", list(seen)],
					"docstatus": ["<", 2],
					"parent": ["!=", self.name],
				},
				fields=["so_detail", "parent"],
			)
		}
		if not taken:
			return

		for item in self.items:
			invoice = taken.get(item.so_detail)
			if invoice:
				frappe.throw(_("Row {0}: Item exists in Customer Invoice {1}").format(item.idx, invoice))

	def before_update_after_submit(self):
		sales_tax.validate_tax_invoice_no(self)
		sales_tax.validate_tax_data_not_in_skb(self)

	def calculate_taxes_and_totals(self):
		# Only while a draft is saved or submitted. Opening invoices carry no tax.
		apply = self.get("_action") in ("save", "submit") and self.is_opening != "Yes"
		if apply:
			sales_tax.prepare_taxes(self)
		super().calculate_taxes_and_totals()
		if not apply:
			return
		pph_changed = sales_tax.set_pph23(self)
		materai_changed = sales_tax.set_materai(self)
		if pph_changed or materai_changed:
			super().calculate_taxes_and_totals()

	def check_prev_docstatus(self):
		"""Jangan menuntut Sales Order sudah submit; Delivery Note tetap diperiksa.

		ERPNext menolak submit Customer Invoice kalau Sales Order-nya masih draft
		(SalesInvoice.check_prev_docstatus). Di app ini aturan itu mengunci diri
		sendiri: POST Sales Order justru mensyaratkan setiap baris sudah punya
		Customer Invoice (validate_post_conditions di overrides/sales_order.py),
		jadi invoice tidak akan pernah bisa disubmit.

		FoxPro memang membuat dan mem-POST invoice saat SO masih open:
		fbuatfaktur.scx tidak memeriksa status SO, dan POST ke ledger di
		invoice.scx hanya memeriksa voided, periode, dan otorisasi. SO di-POST
		paling akhir lewat so_post.prg.
		"""
		for d in self.get("items"):
			if (
				d.delivery_note
				and frappe.db.get_value("Delivery Note", d.delivery_note, "docstatus", cache=True) != 1
			):
				frappe.throw(_("Delivery Note {0} is not submitted").format(d.delivery_note))

	def on_submit(self):
		super().on_submit()
		self._update_so_item_links()
		self._log_invoice_audit("CN" if self.is_return else "INV")

	def on_cancel(self):
		self._clear_so_item_links()
		self._log_invoice_audit("CANCEL-CN" if self.is_return else "CANCEL-INV")
		super().on_cancel()

	def _update_so_item_links(self):
		"""Stamp nomor invoice dan sinkronkan nilai jual ke baris Sales Order.

		Padanan FoxPro update_detail (facordentry.scx): dokumen hilir yang
		menentukan, baris SO diperbarui dari situ --
		`replace invoice with xinvoice, amount with mamount, arate with mrate`.
		Sisi AP sudah begitu lewat update_sales_order_costs; tanpa ini sisi AR
		asimetris dan revenue di SalesOrder.get_order_profit() memakai nilai
		lama kalau rate di invoice diubah, sehingga cek rugi saat POST salah.

		Credit Note tidak menulis apa pun: qty dan amount-nya negatif, dan
		stamp custom_customer_invoice harus tetap menunjuk invoice aslinya.
		"""
		if self.is_return:
			return

		so_cache = {}
		for item in self.items:
			if not item.so_detail:
				continue

			values = {
				"custom_customer_invoice": self.name,
				"custom_customer_invoice_item": item.name,
			}
			values.update(self._get_so_item_sell_values(item, so_cache))

			frappe.db.set_value("Sales Order Item", item.so_detail, values, update_modified=False)

	def _get_so_item_sell_values(self, item, so_cache):
		"""Nilai jual yang ditulis balik ke baris Sales Order.

		`rate` ikut ditulis, bukan hanya `amount`: ERPNext menghitung ulang
		amount = rate * qty setiap Sales Order disimpan, jadi amount sendirian
		akan tertimpa. amount dihitung dari qty baris SO, bukan qty invoice,
		sama seperti custom_total_cost di sisi AP.

		Kalau valas invoice tidak sama dengan valas baris SO, nilainya tidak
		ditulis: rate ada dalam mata uang lain dan custom_kurs_jual akan salah.
		"""
		so_item = frappe.db.get_value(
			"Sales Order Item", item.so_detail, ["parent", "qty", "custom_valas"], as_dict=True
		)
		if not so_item:
			return {}

		if so_item.parent not in so_cache:
			so_cache[so_item.parent] = frappe.db.get_value(
				"Sales Order", so_item.parent, ["currency", "custom_valas"], as_dict=True
			) or frappe._dict()

		row_currency = so_item_currency(so_cache[so_item.parent], so_item)
		if row_currency != self.currency:
			frappe.msgprint(
				_(
					"Row {0}: invoice currency {1} does not match Sales Order line currency {2}."
					" Selling value was not written back to the Sales Order."
				).format(item.idx, self.currency, row_currency),
				indicator="orange",
			)
			return {}

		# amount dan kursnya harus berjalan bersama: revenue di get_order_profit()
		# adalah amount * custom_kurs_jual, jadi menulis amount baru dengan kurs
		# lama (atau kurs 1 karena `or 1`) justru menghasilkan angka yang salah.
		# Kurs 0 berarti belum dihitung, jadi tidak ada yang ditulis.
		kurs = flt(self.conversion_rate)
		if not kurs:
			return {}

		rate = flt(item.rate)
		return {
			"rate": rate,
			"amount": rate * flt(so_item.qty),
			"custom_kurs_jual": kurs,
		}

	def _log_invoice_audit(self, action):
		"""Catat INV / CANCEL-INV di Sales Order-nya.

		INV adalah padanan FoxPro ai_log TYPES = 'INV', notes 'Invoice : <no>'
		(faiordentry.scx). CN dipakai untuk Credit Note supaya baris retur tidak
		terbaca sebagai invoice. CANCEL-INV tidak ada di FoxPro, tapi perlu di sini:
		_clear_so_item_links() melepas custom_customer_invoice dengan
		update_modified=False sehingga tidak tercatat di Version.

		Satu baris per Sales Order, bukan per item, karena satu invoice bisa
		mengambil banyak baris dari satu SO.
		"""
		sales_orders = []
		for item in self.items:
			if item.sales_order and item.sales_order not in sales_orders:
				sales_orders.append(item.sales_order)

		for so in sales_orders:
			log_audit(
				"Sales Order",
				so,
				action,
				f"Invoice : {self.name}",
				link_doctype=self.doctype,
				link_name=self.name,
			)

	def _clear_so_item_links(self):
		"""Lepas stamp invoice dari baris Sales Order.

		rate / amount / custom_kurs_jual sengaja TIDAK dipulihkan: tidak ada
		nilai sebelum-invoice yang disimpan, dan sisi AP juga tidak memulihkan
		custom_cost saat Vendor Invoice dibatalkan. Nilai terakhir dibiarkan
		sebagai nilai terkini -- begitu stamp lepas, kolom rate di grid Sales
		Order terbuka lagi (lock_si_item_row) sehingga user bisa mengubahnya,
		dan invoice berikutnya akan menimpanya lagi.

		Credit Note tidak pernah memasang stamp (_update_so_item_links), jadi
		tidak boleh melepasnya: stamp itu milik invoice aslinya.
		"""
		if self.is_return:
			return

		for item in self.items:
			if not item.so_detail:
				continue
			frappe.db.set_value(
				"Sales Order Item",
				item.so_detail,
				{
					"custom_customer_invoice": "",
					"custom_customer_invoice_item": "",
				},
				update_modified=False,
			)


@frappe.whitelist()
def get_customer_invoice_candidates(sales_order):
	"""Baris Sales Order yang belum masuk Customer Invoice mana pun.

	Padanan filter `NOT posted` di FoxPro TmbItem. Draft Customer Invoice ikut
	dihitung, karena `custom_customer_invoice` baru terisi saat submit. Flag
	taxable/reimbust ikut dikirim untuk mode pajak di dialog pemilihan item.
	"""
	frappe.has_permission("Sales Invoice", "create", throw=True)
	source = frappe.get_doc("Sales Order", sales_order)
	source.check_permission("read")
	if source.docstatus == 2 or source.custom_voided:
		frappe.throw(_("Sales Order {0} is voided or cancelled").format(sales_order))

	names = [row.name for row in source.items]
	if not names:
		return []

	used = set(
		frappe.get_all(
			"Sales Invoice Item",
			filters={"so_detail": ["in", names], "docstatus": ["<", 2]},
			pluck="so_detail",
		)
	)

	return [
		{
			"so_detail": row.name,
			"item_code": row.item_code,
			"description": strip_html(row.description or "").strip().replace("\n", " ")[:80],
			"currency": so_item_currency(source, row),
			"taxable": cint(row.custom_taxable),
			"reimbust": cint(row.custom_reimbust),
			"amount": flt(row.amount),
		}
		for row in source.items
		if row.name not in used
	]


def get_available_item_count(so_names):
	"""Jumlah baris per SO yang belum masuk Customer Invoice mana pun.

	Definisi "sudah dipakai" sama dengan get_customer_invoice_candidates:
	Sales Invoice Item yang docstatus < 2 (draft ikut dihitung).
	"""
	if not so_names:
		return {}

	rows = frappe.db.sql(
		"""
		SELECT soi.parent AS so, COUNT(*) AS available
		FROM `tabSales Order Item` soi
		LEFT JOIN `tabSales Invoice Item` sii
			ON sii.so_detail = soi.name AND sii.docstatus < 2
		WHERE soi.parent IN %(so_names)s
		  AND sii.name IS NULL
		GROUP BY soi.parent
		""",
		{"so_names": so_names},
		as_dict=True,
	)
	return {row.so: row.available for row in rows}


@frappe.whitelist()
def sales_order_query(
	doctype,
	txt,
	searchfield,
	start,
	page_length,
	filters=None,
	as_dict=False,
	reference_doctype=None,
	ignore_user_permissions=False,
):
	"""Link query SO untuk dialog Get Items From di Customer Invoice.

	SO yang semua barisnya sudah terinvoice tidak ditampilkan, supaya user tidak
	memilih nomor yang ujungnya ditolak dengan "No item of ... is left to invoice".
	"""
	frappe.has_permission("Sales Invoice", "create", throw=True)
	filters = frappe.parse_json(filters) if isinstance(filters, str) else filters or {}

	# Sama dengan get_open_sales_order() di overrides/sales_order.py dan dengan
	# sales_order_query di utils/purchase_invoice.py: draft, belum POST, belum VOID.
	so_filters = {
		"docstatus": 0,
		"custom_posted": ["is", "not set"],
		"custom_voided": ["is", "not set"],
	}
	for key in ("company", "customer"):
		if filters.get(key):
			so_filters[key] = filters[key]

	# Penyaringan "masih ada yang bisa ditagih" harus dilakukan SEBELUM limit,
	# kalau tidak satu halaman bisa kosong padahal SO lain masih ada.
	open_names = frappe.get_list(
		"Sales Order", filters=so_filters, pluck="name", limit_page_length=0
	)
	available = get_available_item_count(open_names)
	if not available:
		return []

	data = frappe.get_list(
		"Sales Order",
		fields=["name", "transaction_date", "customer", "customer_name"],
		filters={**so_filters, "name": ["in", list(available)]},
		or_filters=(
			[["name", "like", f"%{txt}%"], ["customer_name", "like", f"%{txt}%"]] if txt else None
		),
		limit_start=start,
		limit_page_length=page_length,
		order_by="transaction_date desc, name desc",
	)

	return [
		[
			d.name,
			f"{d.transaction_date or ''} | {d.customer_name or d.customer or ''}"
			f" | {available[d.name]} item(s) available",
		]
		for d in data
	]
