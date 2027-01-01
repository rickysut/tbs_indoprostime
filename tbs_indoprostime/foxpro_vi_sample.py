"""Muat Vendor Invoice (IPM) FoxPro milik Sales Order contoh ke ERPNext.

Sumber: `APDBF/VINVOICE.DBF` (header) dan `APDBF/VLINE.DBF` (baris). Dicocokkan
ke Sales Order hasil `foxpro_so_sample` lewat penanda di `custom_notes`.

Satu IPM membebani banyak job sekaligus -- `029191` menagih 180 order dalam satu
dokumen -- dan tautannya ada di `VLINE.ORDER` per baris, bukan di `ORDER` header,
yang cuma order yang kebetulan terbuka saat dokumen dibuat dan sering kosong.
Karena order lain itu tidak ada di site ini, yang dimuat **hanya porsi milik SO
contoh**: nilainya lebih kecil dari dokumen FoxPro aslinya, dan selisihnya
dicatat di `remarks`.

Dokumennya disusun `utils.purchase_invoice.make_purchase_invoice()` -- jalur yang
sama dengan tombol di form Sales Order -- lalu hanya header vendor dan akunnya
yang diisi dari FoxPro:

	GLAP   -> credit_to       akun hutang per valas
	GLCOGS -> expense_account akun biaya per baris
	REFNO  -> bill_no         nomor invoice milik vendor

	bench --site indoprostime execute tbs_indoprostime.foxpro_vi_sample.run
	bench --site indoprostime execute tbs_indoprostime.foxpro_vi_sample.submit_all
"""

import importlib.util
import os
from collections import defaultdict

import frappe
from frappe.utils import flt, today

from tbs_indoprostime.tbs_indoprostime.utils.purchase_invoice import make_purchase_invoice

BASE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "foxpro")
MARKER = "[FoxPro VINV {number}]"


def read_dbf(path):
	spec = importlib.util.spec_from_file_location("_dbfdump", os.path.join(BASE, "dbfdump.py"))
	module = importlib.util.module_from_spec(spec)
	spec.loader.exec_module(module)
	return module.read_dbf(os.path.join(BASE, path))[1]


def get_sample_orders():
	"""(div, order) -> Sales Order, dari penanda di custom_notes."""
	orders = {}
	for so in frappe.get_all(
		"Sales Order",
		filters={"custom_notes": ("like", "%[FoxPro %")},
		fields=["name", "company", "custom_division", "custom_notes"],
	):
		tag = so.custom_notes.split("[FoxPro ", 1)[1].split("]", 1)[0].strip()
		if "-" in tag:
			div, order_no = tag.split("-", 1)
			orders[(div, order_no)] = so
	return orders


def get_invoice_lines(orders):
	"""VINVOICE -> (kunci SO contoh, baris VLINE, total cost seluruh dokumen)."""
	mine = defaultdict(list)
	totals = defaultdict(float)
	for row in read_dbf("Data_IPT/APDBF/VLINE.DBF"):
		number = row["INVOICE"].strip()
		totals[number] += flt(row.get("COST"))
		key = ((row.get("DIVISI") or "").strip(), (row.get("ORDER") or "").strip())
		if key in orders:
			mine[number].append((key, row))

	out = {}
	for number, rows in mine.items():
		keys = {key for key, _ in rows}
		if len(keys) > 1:
			# Belum pernah terjadi di sampel ini; make_purchase_invoice hanya
			# menerima satu Sales Order sebagai sumber.
			print(f"    LEWAT VINV {number}: membebani {len(keys)} SO contoh sekaligus")
			continue
		out[number] = (keys.pop(), [row for _, row in rows], totals[number])
	return out


def resolve_account(code, currency, company):
	"""Akun ERPNext untuk kode GL FoxPro, disesuaikan ke valas yang diminta.

	Sama dengan foxpro_ci_sample.resolve_account: nama akun di bagan ini selalu
	berakhiran valasnya, jadi penggantinya dicari lewat nama -- bukan sekadar
	"saudara sekelompok yang sevalas", yang bisa menjaring akun lain.
	"""
	account = frappe.db.get_value(
		"Account",
		{"company": company, "is_group": 0, "account_number": code},
		["name", "account_name", "account_currency", "parent_account"],
		as_dict=True,
	)
	if not account:
		return None
	if account.account_currency == currency:
		return account.name

	target = account.account_name.replace(f"({account.account_currency})", f"({currency})")
	if target == account.account_name:
		return None

	siblings = frappe.get_all(
		"Account",
		filters={
			"company": company,
			"is_group": 0,
			"parent_account": account.parent_account,
			"account_name": target,
			"account_currency": currency,
		},
		pluck="name",
		order_by="name",
	)
	return siblings[0] if siblings else None


def _portion_note(mine, doc_total, currency):
	return (
		f"(porsi SO ini {currency} {mine:,.2f} dari {currency} {doc_total:,.2f} "
		f"di dokumen FoxPro)"
	)


def build_invoice(hdr, rows, so, doc_total, log):
	number = hdr["INVOICE"].strip()
	supplier = "V" + str(hdr.get("VENDCODE") or "").strip()
	if not frappe.db.exists("Supplier", supplier):
		log.append(f"    LEWAT VINV {number}: Supplier {supplier} tidak ada")
		return None

	currency = (hdr.get("VALAS") or "IDR").strip() or "IDR"
	so_details = {}
	for row in rows:
		item_code = row["ITEMCODE"].strip()
		name = frappe.db.get_value(
			"Sales Order Item", {"parent": so.name, "item_code": item_code}, "name"
		)
		if not name:
			log.append(f"    LEWAT VINV {number}: baris SO {item_code} tidak ada di {so.name}")
			return None
		so_details[name] = row

	doc = make_purchase_invoice(
		so.name, args={"filtered_children": list(so_details), "currency": currency}
	)
	doc.supplier = supplier
	doc.posting_date = today()
	doc.set_posting_time = 1
	doc.bill_no = (hdr.get("REFNO") or "").strip() or number
	doc.bill_date = hdr.get("WRITTEN") or today()
	doc.remarks = MARKER.format(number=number)
	mine = sum(flt(row.get("COST")) for row in rows)
	if abs(doc_total - mine) > 0.005:
		# IPM-nya membebani job lain juga, yang tidak ada di site ini
		doc.remarks += " " + _portion_note(mine, doc_total, currency)

	# GLAP: akun hutang per valas. get_payable_account() sengaja mengembalikan
	# None kalau akun sevalas itu lebih dari satu -- dan memang ada tiga akun USD
	# -- jadi di sini akunnya diambil dari FoxPro, bukan ditebak.
	glap = (hdr.get("GLAP") or "").strip()
	if glap:
		account = resolve_account(glap, currency, so.company)
		if account:
			doc.credit_to = account
		else:
			log.append(f"    VINV {number}: akun hutang {glap} bervalas {currency} tidak ada")

	for item in doc.items:
		row = so_details.get(item.custom_so_detail)
		glcogs = (row.get("GLCOGS") or "").strip() if row else ""
		if not glcogs:
			continue
		account = resolve_account(glcogs, currency, so.company)
		if account:
			item.expense_account = account
		else:
			log.append(f"    VINV {number}: akun biaya {glcogs} bervalas {currency} tidak ada")
	return doc


def run(dry_run=False):
	orders = get_sample_orders()
	by_invoice = get_invoice_lines(orders)

	wanted = []
	for hdr in read_dbf("Data_IPT/APDBF/VINVOICE.DBF"):
		number = hdr["INVOICE"].strip()
		if number in by_invoice and not hdr.get("VOIDED"):
			wanted.append((number, hdr))
	wanted.sort(key=lambda item: item[0])

	log = []
	created, skipped = [], []
	for number, hdr in wanted:
		marker = MARKER.format(number=number)
		if frappe.db.exists("Purchase Invoice", {"remarks": ("like", "%" + marker + "%")}):
			log.append(f"    LEWAT VINV {number}: sudah ada di ERPNext")
			skipped.append(number)
			continue

		so_key, rows, doc_total = by_invoice[number]

		savepoint = "vi_" + number
		frappe.db.savepoint(savepoint)
		try:
			doc = build_invoice(hdr, rows, orders[so_key], doc_total, log)
			if not doc:
				skipped.append(number)
				continue
			doc.insert()
			created.append(number)
			log.append(
				f"    VINV {number} -> {doc.name} {doc.supplier} "
				f"{doc.currency} {doc.grand_total:,.2f} ({len(doc.items)} baris)"
			)
			if dry_run:
				frappe.db.rollback(save_point=savepoint)
		except Exception as exc:
			frappe.db.rollback(save_point=savepoint)
			skipped.append(number)
			log.append(f"    GAGAL VINV {number}: {exc}")

	print("\n".join(log))
	print(f"\nVendor Invoice FoxPro cocok: {len(wanted)} | dibuat: {len(created)} | dilewati: {len(skipped)}")
	if dry_run:
		print("DRY RUN: semua dikembalikan, nomor di atas tidak dipakai.")


def submit_all(dry_run=False):
	"""Submit semua Vendor Invoice hasil loader yang masih draft."""
	names = frappe.get_all(
		"Purchase Invoice",
		filters={"remarks": ("like", "%[FoxPro VINV %"), "docstatus": 0},
		pluck="name",
		order_by="name",
	)
	done, failed = [], []
	for name in names:
		savepoint = "vi_submit_" + name.replace("-", "_")
		frappe.db.savepoint(savepoint)
		try:
			doc = frappe.get_doc("Purchase Invoice", name)
			doc.submit()
			done.append(name)
			if dry_run:
				frappe.db.rollback(save_point=savepoint)
		except Exception as exc:
			frappe.db.rollback(save_point=savepoint)
			failed.append((name, str(exc).splitlines()[0][:120]))

	print(f"Draft: {len(names)} | submitted: {len(done)} | gagal: {len(failed)}")
	for name, err in failed:
		print(f"    GAGAL {name}: {err}")
