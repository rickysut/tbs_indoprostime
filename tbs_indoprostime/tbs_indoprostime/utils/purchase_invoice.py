import json

import frappe
from frappe import _
from frappe.utils import flt, strip_html

from tbs_indoprostime.tbs_indoprostime.overrides.sales_order import (
	ensure_so_items_usable,
	get_open_sales_order,
	so_item_currency,
)


@frappe.whitelist()
def get_used_so_item_details(so_name):
	used = frappe.db.sql(
		"""
		SELECT pi_item.custom_so_detail
		FROM `tabPurchase Invoice Item` pi_item
		JOIN `tabPurchase Invoice` pi ON pi.name = pi_item.parent
		JOIN `tabSales Order Item` soi ON soi.name = pi_item.custom_so_detail
		WHERE pi_item.custom_customer_order = %s
		  AND pi.docstatus != 2
		  AND IFNULL(pi_item.custom_so_detail, '') != ''
		  AND soi.parent = %s
		""",
		(so_name, so_name),
		as_list=True,
	)
	used_by_tr_or_pv = frappe.get_all(
		"Sales Order Item",
		filters={"parent": so_name},
		or_filters={"custom_ntr": ["is", "set"], "custom_pv_no": ["is", "set"]},
		pluck="name",
	)
	return list({row[0] for row in used} | set(used_by_tr_or_pv))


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
	filters = json.loads(filters) if isinstance(filters, str) else filters or {}
	exclude_so_details = filters.pop("exclude_so_details", []) or []

	# Definisi "SO masih terbuka" harus sama dengan get_open_sales_order() di
	# overrides/sales_order.py dan dengan filter di pick_sales_order (sales_invoice.js):
	# draft, belum POST, belum VOID.
	#
	# `workflow_state: "To Bill"` dibuang: field itu hanya ada kalau Workflow
	# dibuat untuk Sales Order, dan "To Bill" adalah state docstatus 1 -- jadi
	# dipasangkan dengan `docstatus: 0` daftarnya selalu kosong, atau query-nya
	# error karena kolomnya tidak ada.
	so_filters = {
		**filters,
		"docstatus": 0,
		"custom_posted": ["is", "not set"],
		# a voided SO is dead: its items must not be pickable here
		"custom_voided": ["is", "not set"],
	}

	# Penyaringan "masih ada item yang bisa ditarik" dilakukan SEBELUM limit.
	# Kalau sesudah, satu halaman bisa tampil kosong padahal SO lain di halaman
	# berikutnya masih punya sisa.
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


def get_available_item_count(so_names):
	"""Jumlah baris per SO yang belum dipakai Vendor Invoice / TR / PV.

	Definisi "sudah dipakai" sama dengan get_used_so_item_details, hanya
	dikerjakan sekaligus untuk banyak SO supaya tidak ada query di dalam loop.
	"""
	if not so_names:
		return {}

	rows = frappe.db.sql(
		"""
		SELECT soi.parent AS so, COUNT(*) AS available
		FROM `tabSales Order Item` soi
		LEFT JOIN `tabPurchase Invoice Item` pi_item
			ON pi_item.custom_so_detail = soi.name
			AND pi_item.custom_customer_order = soi.parent
			AND pi_item.docstatus != 2
		WHERE soi.parent IN %(so_names)s
		  AND pi_item.name IS NULL
		  AND IFNULL(soi.custom_ntr, '') = ''
		  AND IFNULL(soi.custom_pv_no, '') = ''
		GROUP BY soi.parent
		""",
		{"so_names": so_names},
		as_dict=True,
	)
	return {row.so: row.available for row in rows}


@frappe.whitelist()
def get_vendor_invoice_candidates(sales_order):
	"""Line Sales Order yang masih bisa jadi Vendor Invoice, untuk dialog di form Sales Order.

	Padanan filter FoxPro `empty(ntr) and empty(vinvoice)` di tmbVinv.
	"""
	frappe.has_permission("Purchase Invoice", "create", throw=True)
	source = get_open_sales_order(sales_order)
	used = set(get_used_so_item_details(sales_order))

	return [
		{
			"so_detail": row.name,
			"item_code": row.item_code,
			"description": strip_html(row.description or "").strip().replace("\n", " ")[:80],
			"currency": so_item_currency(source, row),
			"cost": flt(row.custom_cost),
		}
		for row in source.items
		if row.name not in used
	]


@frappe.whitelist()
def make_purchase_invoice(source_name, target_doc=None, args=None):
	frappe.has_permission("Purchase Invoice", "create", throw=True)
	source = get_open_sales_order(source_name)

	if target_doc:
		target = frappe.get_doc(json.loads(target_doc))
	else:
		target = frappe.new_doc("Purchase Invoice")

	selected_items = []
	if isinstance(args, str):
		args = json.loads(args)
	args = args or {}
	selected_items = args.get("filtered_children") or []
	# Satu Vendor Invoice satu currency, seperti filter valas di FoxPro
	currency = args.get("currency") or source.custom_valas or source.currency
	used = set(get_used_so_item_details(source_name))

	for row in source.items:
		if selected_items and row.name not in selected_items:
			continue
		if row.name in used:
			continue
		if so_item_currency(source, row) != currency:
			continue

		# rate = cost per unit, qty ikut baris Sales Order, jadi amount Purchase Invoice
		# sama dengan custom_total_cost di baris SO
		rate = flt(row.custom_cost)
		qty = flt(row.qty) or 1
		target.append(
			"items",
			{
				"item_code": row.item_code,
				"item_name": row.item_name,
				"description": row.description,
				"uom": row.uom,
				"qty": qty,
				"rate": rate,
				"custom_cost": row.custom_cost,
				"custom_total_cost": rate * qty,
				"custom_customer_order": source.name,
				"custom_so_detail": row.name,
				"custom_valas": currency,
				"custom_kurs": flt(row.custom_kurs) or flt(source.custom_kurs) or 1,
			},
		)

	if not target.items:
		frappe.throw(_("No detail cost available to be Vendor Invoice."))

	# Ambil header dari SO pertama kalau target masih kosong
	if not target.get("company"):
		target.company = source.company
	if not target.get("cost_center"):
		target.cost_center = source.cost_center
	if not target.get("project"):
		target.project = source.project
	if not target.get("custom_branch"):
		target.custom_branch = source.custom_branch
	if not target.get("custom_division"):
		target.custom_division = source.custom_division
	# Satu Vendor Invoice satu valas, dan baris di atas sudah disaring ke `currency`,
	# jadi header harus ikut. Tidak boleh pakai `if not target.get("currency")`:
	# frappe.new_doc() mengisi currency dari Global Defaults, sehingga valas
	# perusahaan akan menang atas valas baris yang dipilih user.
	#
	# Field kursnya `conversion_rate`, bukan `exchange_rate` -- Purchase Invoice
	# tidak punya `exchange_rate`, jadi versi sebelumnya tidak pernah tersimpan
	# dan PI memakai kurs pasar, bukan kurs Sales Order.
	target.currency = currency
	target.conversion_rate = get_vendor_invoice_rate(source, currency)
	if not target.get("credit_to"):
		target.credit_to = get_payable_account(target.company, target.currency)

	return target


def get_vendor_invoice_rate(source, currency):
	"""Kurs: dari header Sales Order kalau currency-nya sama, kalau beda dari baris yang cocok."""
	if currency == (source.custom_valas or source.currency):
		return flt(source.custom_kurs) or 1
	for row in source.items:
		if so_item_currency(source, row) == currency and flt(row.custom_kurs):
			return flt(row.custom_kurs)
	return 1


def get_payable_account(company, currency):
	"""Akun payable mengikuti currency, seperti `_glap` / `_glap_usd` di FoxPro.

	Hanya dipakai kalau akunnya tunggal untuk currency itu. Kalau ada lebih dari satu
	atau tidak ada, biarkan ERPNext memakai default supplier daripada menebak.
	"""
	if not company or not currency:
		return None

	accounts = frappe.get_all(
		"Account",
		filters={
			"company": company,
			"account_type": "Payable",
			"is_group": 0,
			"disabled": 0,
			"account_currency": currency,
		},
		pluck="name",
	)
	return accounts[0] if len(accounts) == 1 else None


def set_payable_account_by_currency(doc, method=None):
	"""Credit To ikut currency invoice, padanan mglap = iif(qval = 'IDR', _glap, _glap_usd).

	Jalan di before_validate supaya sudah benar sebelum ERPNext memeriksa kecocokan
	currency akun party. Pilihan user tidak diganggu selama currency akunnya sudah cocok.
	"""
	account = get_payable_account(doc.company, doc.currency)
	if not account or doc.credit_to == account:
		return

	if doc.credit_to:
		current_currency = frappe.get_cached_value("Account", doc.credit_to, "account_currency")
		if current_currency == doc.currency:
			return
		frappe.msgprint(
			_("Credit To set to {0}, following the {1} currency").format(account, doc.currency),
			alert=True,
		)

	doc.credit_to = account


def on_submit(doc, method=None):
	update_sales_order_costs(doc)
	_update_so_item_links(doc)


def on_cancel(doc, method=None):
	_clear_so_item_links(doc)


def _update_so_item_links(doc):
	for item in doc.items:
		if not item.custom_so_detail:
			continue
		frappe.db.set_value(
			"Sales Order Item",
			item.custom_so_detail,
			{
				"custom_purchase_invoice": doc.name,
				"custom_purchase_invoice_item": item.name,
			},
			update_modified=False,
		)


def _clear_so_item_links(doc):
	for item in doc.items:
		if not item.custom_so_detail:
			continue
		frappe.db.set_value(
			"Sales Order Item",
			item.custom_so_detail,
			{
				"custom_purchase_invoice": "",
				"custom_purchase_invoice_item": "",
			},
			update_modified=False,
		)


def _check_not_in_tr_or_pv(doc):
	for item in doc.items:
		if not item.custom_so_detail:
			continue

		so_item = frappe.db.get_value(
			"Sales Order Item",
			item.custom_so_detail,
			["custom_ntr", "custom_pv_no"],
			as_dict=True,
			for_update=True,
		)
		if so_item and (so_item.custom_pv_no or so_item.custom_ntr):
			frappe.throw(
				_("Row {0}: Item exists in TR/PV {1}").format(
					item.idx, so_item.custom_pv_no or so_item.custom_ntr
				)
			)


def _check_so_detail_not_reused(doc):
	"""Satu baris Sales Order hanya boleh masuk satu Vendor Invoice.

	Padanan filter `empty(vinvoice)` di FoxPro tmbVinv: di sana baris SO langsung
	di-stamp saat IPM dibuat, jadi tidak bisa terpakai dua kali. Di sini stamp baru
	terjadi saat submit, sehingga dua draft bisa mengaku memakai baris yang sama.
	"""
	seen = {}
	for item in doc.items:
		if not item.custom_so_detail:
			continue
		if item.custom_so_detail in seen:
			frappe.throw(
				_("Row {0}: Item is already taken by row {1}").format(item.idx, seen[item.custom_so_detail])
			)
		seen[item.custom_so_detail] = item.idx

	if not seen:
		return

	taken = {
		row.custom_so_detail: row.parent
		for row in frappe.get_all(
			"Purchase Invoice Item",
			filters={
				"custom_so_detail": ["in", list(seen)],
				"docstatus": ["<", 2],
				"parent": ["!=", doc.name],
			},
			fields=["custom_so_detail", "parent"],
		)
	}
	if not taken:
		return

	for item in doc.items:
		invoice = taken.get(item.custom_so_detail)
		if invoice:
			frappe.throw(_("Row {0}: Item exists in Vendor Invoice {1}").format(item.idx, invoice))


def _get_so_item(so_detail, so_cache):
	"""Baris Sales Order plus valas efektifnya, atau None kalau barisnya hilang.

	so_cache menahan header Sales Order supaya satu Vendor Invoice yang mengambil
	banyak baris dari satu SO tidak memukul DB berulang kali.
	"""
	so_item = frappe.db.get_value(
		"Sales Order Item",
		so_detail,
		["parent", "qty", "custom_valas"],
		as_dict=True,
	)
	if not so_item:
		return None

	if so_item.parent not in so_cache:
		so_cache[so_item.parent] = frappe.db.get_value(
			"Sales Order", so_item.parent, ["currency", "custom_valas"], as_dict=True
		) or frappe._dict()

	so_item.currency = so_item_currency(so_cache[so_item.parent], so_item)
	return so_item


def validate_sales_order_items(doc, method=None):
	"""Semua pemeriksaan baris Sales Order saat Vendor Invoice disimpan.

	Pemeriksaan tetap jalan di draft supaya user tahu sedini mungkin, sementara
	penulisan cost ke baris SO menunggu submit (lihat update_sales_order_costs).
	"""
	ensure_so_items_usable([(item.idx, item.custom_so_detail) for item in doc.items])
	_check_not_in_tr_or_pv(doc)
	_check_so_detail_not_reused(doc)
	_check_currency_matches_so(doc)


def _check_currency_matches_so(doc):
	"""Valas Vendor Invoice harus sama dengan valas baris Sales Order.

	`item.rate` ditulis mentah jadi `custom_cost`, jadi valas yang beda berarti
	cost tercatat dalam mata uang yang salah dan COGS di get_order_profit() ikut
	salah. FoxPro menolak hal yang sama di fSoitem_ap.scx
	("Currency doesn't match !!! You should select item of ...").

	Di sini throw, bukan skip seperti sisi AR: Vendor Invoice adalah sumber
	kebenaran cost, jadi kalau valasnya salah dokumennya sendiri yang salah.
	"""
	so_cache = {}
	for item in doc.items:
		if not item.custom_so_detail:
			continue

		so_item = _get_so_item(item.custom_so_detail, so_cache)
		if not so_item:
			continue

		if so_item.currency != doc.currency:
			frappe.throw(
				_(
					"Row {0}: Vendor Invoice currency {1} does not match Sales Order line currency {2}."
				).format(item.idx, doc.currency, so_item.currency),
				title=_("Currency Does Not Match"),
			)


def update_sales_order_costs(doc, method=None):
	"""Tulis cost dan kurs Vendor Invoice ke baris Sales Order-nya.

	Dipanggil saat submit, bukan saat validate: draft yang ditinggalkan tidak
	boleh sudah mengubah cost di Customer Order. Sisi AR juga menulis saat submit
	(_update_so_item_links di overrides/sales_invoice.py).

	Padanan FoxPro update_detail (facordentry.scx) / vinvoice.scx: dokumen hilir
	yang menentukan, baris SO diperbarui dari situ.
	"""
	so_cache = {}
	for item in doc.items:
		if not item.custom_so_detail:
			continue

		so_item = _get_so_item(item.custom_so_detail, so_cache)
		if not so_item:
			continue

		# Sudah dijamin sama oleh _check_currency_matches_so saat save; kalau toh
		# berbeda, lebih baik tidak menulis apa pun daripada menulis cost yang salah.
		if so_item.currency != doc.currency:
			continue

		new_cost = flt(item.rate)
		values = {
			"custom_cost": new_cost,
			"custom_total_cost": new_cost * flt(so_item.qty),
		}

		# Padanan FoxPro `replace cost with lineitem.cost, rate with lineitem.rate`:
		# kurs beli ikut dokumen hilir, seperti Temporary Receipt dan Payment Voucher.
		#
		# Hanya kalau kursnya terisi. Jangan pakai `or 1`: kurs 0 berarti belum
		# dihitung, dan menulis 1 akan menghapus kurs baris SO yang sudah benar --
		# COGS di get_order_profit() jadi cost valas dikali 1.
		if flt(doc.conversion_rate):
			values["custom_kurs"] = flt(doc.conversion_rate)

		frappe.db.set_value(
			"Sales Order Item", item.custom_so_detail, values, update_modified=False
		)


def set_division(doc, method=None):
	"""Isi Division dari Sales Order yang dirujuk barisnya.

	Purchase Invoice menyimpan link Sales Order di item (`custom_customer_order`),
	bukan di header, jadi divisinya tidak bisa diambil lewat fetch_from seperti
	Sales Invoice. Dipakai filter Divisi di laporan AP (lihat
	`foxpro/ar-ap-statement.md` §4).

	Diambil dari baris pertama yang punya Sales Order; satu Vendor Invoice selalu
	lahir dari satu SO (lihat make_purchase_invoice di berkas ini).
	"""
	orders = [item.custom_customer_order for item in doc.items if item.custom_customer_order]
	if not orders:
		return

	doc.custom_division = frappe.db.get_value("Sales Order", orders[0], "custom_division")


def set_pph_amount(doc, method=None):
	"""Jumlahkan baris yang ditandai PPh 23, padanan `VINVOICE.AMOUNT_PPH`.

	FoxPro menurunkan angka ini dengan mencocokkan teks deskripsi baris
	('PPH 23' / 'PPH23'); di sini sumbernya checkbox `custom_pph` per baris.
	PPh di sisi AP bukan pajak yang dipotong melainkan baris biaya, jadi
	nilainya ikut masuk `net_total` dan tidak membuat baris pajak apa pun.
	"""
	doc.custom_pph_amount = sum(flt(item.amount) for item in doc.items if item.custom_pph)


@frappe.whitelist()
def payable_account_query(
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
	"""Akun hutang yang valasnya diterima server untuk Vendor Invoice ini.

	validate_account_currency (accounts_controller.py) hanya menerima akun ber-valas
	valas perusahaan atau valas dokumen. Akun yang account_currency-nya kosong ikut
	ditampilkan: get_account_currency (account.py:483) menganggapnya valas
	perusahaan, jadi selalu lolos -- dan filter `in` biasa akan membuangnya.
	"""
	filters = frappe.parse_json(filters) if isinstance(filters, str) else filters or {}
	valid_currency = [c for c in (filters.get("valid_currency") or []) if c]

	account_filters = {
		"account_type": "Payable",
		"is_group": 0,
	}
	if filters.get("company"):
		account_filters["company"] = filters["company"]
	if txt:
		account_filters["name"] = ["like", f"%{txt}%"]

	return frappe.get_list(
		"Account",
		fields=["name", "account_currency"],
		filters=account_filters,
		or_filters=[
			["account_currency", "in", valid_currency],
			["account_currency", "is", "not set"],
		]
		if valid_currency
		else None,
		limit_start=start,
		limit_page_length=page_length,
		order_by="name",
		as_list=True,
	)
