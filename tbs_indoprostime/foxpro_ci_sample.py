"""Muat Customer Invoice FoxPro milik Sales Order contoh ke ERPNext.

Sumber: `ARDBF/invoice.DBF` (header) dan `ARDBF/LINEITEM.DBF` (baris), dicocokkan
ke Sales Order hasil `foxpro_so_sample` lewat penanda di `custom_notes`, dan ke
baris SO lewat `(ORDER, ITEMCODE)`.

Satu Sales Order FoxPro bisa punya beberapa invoice: dipecah per tipe
(T taxable / D reimbursement / H gabungan) dan per valas. Tipe C tidak dipakai
lagi, lihat `foxpro/so-foxpro-vs-erpnext.md` Gap 2.

Nilai PPN, PPh 23 dan materai sengaja tidak disalin dari FoxPro: app ini
menghitungnya sendiri di `utils/sales_tax.py` saat validate.

	bench --site indoprostime execute tbs_indoprostime.foxpro_ci_sample.run
	bench --site indoprostime execute tbs_indoprostime.foxpro_ci_sample.submit_all
"""

import importlib.util
import os
from collections import defaultdict

import frappe
from frappe.utils import flt, today

BASE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "foxpro")
MARKER = "[FoxPro INV {number}]"


def read_dbf(path):
	"""Baris sebuah DBF. Pola sama dengan foxpro_pv_sample: dbfdump.py di luar app."""
	spec = importlib.util.spec_from_file_location("_dbfdump", os.path.join(BASE, "dbfdump.py"))
	module = importlib.util.module_from_spec(spec)
	spec.loader.exec_module(module)
	return module.read_dbf(os.path.join(BASE, path))[1]


def get_sample_orders():
	"""Sales Order contoh -> (div, order) dari penanda di custom_notes."""
	orders = {}
	for so in frappe.get_all(
		"Sales Order",
		filters={"custom_notes": ("like", "%[FoxPro %")},
		fields=["name", "company", "customer", "custom_division", "custom_notes"],
	):
		tag = so.custom_notes.split("[FoxPro ", 1)[1].split("]", 1)[0].strip()
		if "-" not in tag:
			continue
		div, order_no = tag.split("-", 1)
		orders[(div, order_no)] = so
	return orders


def get_so_items(so_names):
	rows = defaultdict(dict)
	for row in frappe.get_all(
		"Sales Order Item",
		filters={"parent": ("in", so_names)},
		fields=["name", "parent", "item_code", "uom", "description", "custom_valas"],
	):
		rows[row.parent][row.item_code] = row
	return rows


def ensure_customer(code, log):
	"""Customer FoxPro yang belum ada di ERPNext, dibuat dari ARDBF/CUSTOMER.DBF."""
	name = "C" + code
	if frappe.db.exists("Customer", name):
		return name

	rows = read_dbf("Data_IPT/ARDBF/CUSTOMER.DBF")
	match = next((r for r in rows if str(r.get("CUSTCODE") or "").strip() == code), None)
	if not match or not (match.get("COMPANY") or "").strip():
		log.append(f"    Customer {name} tidak ada di master FoxPro")
		return None

	doc = frappe.new_doc("Customer")
	doc.customer_name = match["COMPANY"].strip()
	# Wajib dan unik, isinya sama dengan nama record pada pelanggan hasil impor.
	doc.custom_customer_code = name
	# Selling Settings menunjuk "All Customer Groups" yang bertipe Group, dan
	# Customer menolak grup. Ikut grup yang paling banyak dipakai pelanggan lain.
	doc.customer_group = frappe.db.sql(
		"""select c.customer_group from `tabCustomer` c
		join `tabCustomer Group` g on g.name = c.customer_group
		where g.is_group = 0 group by c.customer_group order by count(*) desc limit 1"""
	)[0][0]
	doc.territory = frappe.get_cached_value("Selling Settings", None, "territory")
	# Selling Settings memakai Auto Name, jadi nama dipaksa supaya sederet dengan
	# pelanggan hasil impor yang lain (C0001, C0942, ...).
	doc.name = name
	doc.flags.name_set = True
	doc.insert()
	log.append(f"    Customer {name} dibuat: {doc.customer_name}")
	return name


def ensure_party_account(customer, currency, company, log):
	"""Akun piutang per valas di Customer, mekanisme standar ERPNext.

	debit_to bawaan perusahaan ber-Rupiah, jadi invoice bervalas lain ditolak
	("Party Account ... currency and document currency should be same") sampai
	Customer-nya punya baris Accounts yang akunnya sevalas.

	Satu Customer hanya bisa punya satu akun per perusahaan. Pelanggan yang
	menagih lebih dari satu valas -- 6 dari 360 di data 2025+ -- tidak tertampung.
	"""
	if currency == frappe.get_cached_value("Company", company, "default_currency"):
		return True

	doc = frappe.get_doc("Customer", customer)
	# Billing currency: transaction_base.validate_currency_for_receivable_payable...
	# menuntut akun piutang sevalas dengan default_currency Customer atau dengan
	# valas perusahaan. Semua pelanggan hasil impor ber-default_currency Rupiah,
	# jadi nilai itu sendiri bukan tanda apa-apa -- yang menentukan adalah invoice
	# yang sudah ada. Satu Customer hanya bisa punya satu billing currency.
	other = frappe.get_all(
		"Sales Invoice",
		filters={"customer": customer, "currency": ("!=", currency), "docstatus": ("<", 2)},
		fields=["currency"],
		limit=1,
	)
	if other:
		log.append(
			f"    LEWAT: {customer} sudah punya invoice ber-{other[0].currency}, "
			f"{currency} tidak tertampung"
		)
		return False
	if doc.default_currency != currency:
		log.append(f"    {customer}: billing currency {doc.default_currency or '(kosong)'} -> {currency}")
		doc.default_currency = currency

	for row in doc.accounts:
		if row.company == company:
			if frappe.db.get_value("Account", row.account, "account_currency") == currency:
				doc.save()
				return True
			log.append(
				f"    LEWAT: {customer} sudah berakun {row.account} "
				f"({currency} tidak tertampung, satu akun per perusahaan)"
			)
			return False

	# Nama akun dan account_currency tidak selalu cocok di bagan akun ini
	# (ACCOUNT RECEIVABLE (EUR) ber-account_currency USD), jadi yang dipakai
	# account_currency, lalu nama hanya untuk memilih di antara yang sevalas.
	candidates = frappe.get_all(
		"Account",
		filters={
			"company": company,
			"is_group": 0,
			"account_type": "Receivable",
			"account_currency": currency,
			"freeze_account": ("!=", "Yes"),
		},
		pluck="name",
		order_by="name",
	)
	preferred = [a for a in candidates if "ACCOUNT RECEIVABLE" in a.upper()]
	account = (preferred or candidates or [None])[0]
	if not account:
		log.append(f"    LEWAT: tidak ada akun Receivable bervalas {currency} di {company}")
		return False

	doc.append("accounts", {"company": company, "account": account})
	doc.save()
	log.append(f"    {customer}: akun piutang {currency} diisi -> {account}")
	return True


def resolve_account(code, currency, company):
	"""Akun ERPNext untuk kode GL FoxPro, disesuaikan ke valas yang diminta.

	ERPNext menolak akun pendapatan yang valasnya bukan valas invoice atau valas
	perusahaan (`validate_account_currency`). FoxPro membukukan pendapatan ke akun
	yang mengikuti valas job -- `INV 153509` ditagih Rupiah tapi `LINEITEM.GLREV`
	menunjuk `410.00.020 REVENUE (USD)` -- jadi akunnya digeser ke saudara
	sekelompok yang sevalas tagihan. Nilai barisnya sudah dalam valas tagihan,
	jadi angkanya tidak berubah.
	"""
	account = frappe.db.get_value(
		"Account",
		{"company": company, "is_group": 0, "account_number": code},
		["name", "account_name", "account_type", "account_currency", "parent_account"],
		as_dict=True,
	)
	if not account:
		return None
	if account.account_currency == currency:
		return account.name

	# Dicocokkan lewat nama, bukan sekadar "saudara yang sevalas": satu kelompok
	# berisi akun lain yang kebetulan juga Rupiah -- DISCOUNT SALES, dan REVENUE
	# (GBP)/(AUD) yang account_currency-nya memang Rupiah. Nama akun di bagan ini
	# selalu berakhiran valasnya, jadi "REVENUE (USD)" -> "REVENUE (IDR)".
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


def build_invoice(hdr, lines, so, so_items, log):
	number = hdr["INVOICE"].strip()
	bill_to = str(hdr.get("BILLTO") or "").strip()
	customer = ensure_customer(bill_to, log) if bill_to else None
	if not customer:
		log.append(f"    LEWAT INV {number}: Customer C{bill_to} tidak ada")
		return None

	# BILLTO dipakai apa adanya: ia identitas penagihan di FoxPro, dan satu pihak
	# BILLTO hampir selalu satu valas (6 dari 360 di data 2025+), beda dengan
	# CUSTCODE pemilik order (118 dari 362). CustomSalesInvoice.compare_values
	# yang melonggarkan perbandingan customer ke header Sales Order.
	if customer != so.customer:
		log.append(f"    INV {number}: ditagih ke {customer}, order milik {so.customer}")

	currency = (hdr.get("VALAS") or "IDR").strip() or "IDR"
	if not ensure_party_account(customer, currency, so.company, log):
		log.append(f"    LEWAT INV {number}: akun piutang {currency} tidak tersedia")
		return None

	si = frappe.new_doc("Sales Invoice")
	si.company = so.company
	si.customer = customer
	si.posting_date = today()
	si.set_posting_time = 1
	si.custom_division = so.custom_division
	si.custom_customer_order = so.name
	si.custom_invoice_type = (hdr.get("TYPES") or "").strip() or None

	# VALAS = valas tagihan, VAL_JOB = valas harga job. Keduanya boleh berbeda,
	# dan nilai baris disimpan dalam valas tagihan (LINEITEM.AMOUNT).
	si.currency = currency
	si.conversion_rate = flt(hdr.get("VALRATE")) or 1
	si.custom_job_currency = (hdr.get("VAL_JOB") or "").strip() or si.currency
	si.custom_job_rate = flt(hdr.get("RATE_JOB")) or 1
	si.remarks = MARKER.format(number=number)

	for line in lines:
		item_code = line["ITEMCODE"].strip()
		so_item = so_items.get(so.name, {}).get(item_code)
		if not so_item:
			log.append(f"    LEWAT INV {number}: baris SO {item_code} tidak ada di {so.name}")
			return None

		# qty 1 dengan rate = AMOUNT: FoxPro menyimpan nilai baris invoice saja,
		# tanpa qty tersendiri, jadi total invoice tetap persis sama.
		row = {
			"item_code": item_code,
			"qty": 1,
			"uom": so_item.uom,
			"rate": flt(line.get("AMOUNT")),
			"description": (line.get("DESCRIPT") or "").strip() or so_item.description,
			"sales_order": so.name,
			"so_detail": so_item.name,
		}
		glrev = (line.get("GLREV") or "").strip()
		if glrev:
			account = resolve_account(glrev, si.currency, so.company)
			if account:
				row["income_account"] = account
			else:
				log.append(f"    INV {number}: akun {glrev} bervalas {si.currency} tidak ada")
		si.append("items", row)

	if not si.items:
		log.append(f"    LEWAT INV {number}: tidak ada baris")
		return None
	return si


def run(dry_run=False):
	orders = get_sample_orders()
	so_items = get_so_items([so.name for so in orders.values()])

	inv_rows = read_dbf("Data_IPT/ARDBF/invoice.DBF")
	line_rows = read_dbf("Data_IPT/ARDBF/LINEITEM.DBF")

	by_invoice = defaultdict(list)
	for row in line_rows:
		by_invoice[row["INVOICE"].strip()].append(row)

	wanted = []
	for hdr in inv_rows:
		key = ((hdr.get("DIVISI") or "").strip(), (hdr.get("ORDER") or "").strip())
		if key in orders and not hdr.get("VOIDED"):
			wanted.append((key, hdr))
	wanted.sort(key=lambda item: item[1]["INVOICE"])

	log = []
	created, skipped = [], []
	for key, hdr in wanted:
		number = hdr["INVOICE"].strip()
		marker = MARKER.format(number=number)
		if frappe.db.exists("Sales Invoice", {"remarks": ("like", "%" + marker + "%")}):
			log.append(f"    LEWAT INV {number}: sudah ada di ERPNext")
			skipped.append(number)
			continue

		so = orders[key]
		lines = [
			row for row in by_invoice.get(number, []) if (row.get("ORDER") or "").strip() == key[1]
		]
		savepoint = "ci_" + number
		frappe.db.savepoint(savepoint)
		try:
			si = build_invoice(hdr, lines, so, so_items, log)
			if not si:
				skipped.append(number)
				continue
			si.insert()
			created.append((number, si.name, si.custom_invoice_type, si.currency, si.grand_total))
			log.append(
				f"    INV {number} -> {si.name} tipe={si.custom_invoice_type} "
				f"{si.currency} {si.grand_total:,.2f} ({len(si.items)} baris)"
			)
			if dry_run:
				frappe.db.rollback(save_point=savepoint)
		except Exception as exc:
			frappe.db.rollback(save_point=savepoint)
			skipped.append(number)
			log.append(f"    GAGAL INV {number}: {exc}")

	print("\n".join(log))
	print(f"\nInvoice FoxPro cocok: {len(wanted)} | dibuat: {len(created)} | dilewati: {len(skipped)}")
	if dry_run:
		print("DRY RUN: semua dikembalikan, nomor di atas tidak dipakai.")


def get_foxpro_income_accounts(doc):
	"""Akun pendapatan tiap baris menurut LINEITEM.GLREV, per idx baris.

	Dibaca ulang dari FoxPro, bukan dari akun yang tersimpan di dokumen: akun
	tersimpan bisa saja sudah salah, dan kalau valasnya kebetulan sudah cocok
	tidak akan pernah dikoreksi.
	"""
	number = doc.remarks.split("[FoxPro INV ", 1)[1].split("]", 1)[0].strip()
	glrev_by_item = {}
	for row in read_dbf("Data_IPT/ARDBF/LINEITEM.DBF"):
		if row["INVOICE"].strip() == number:
			glrev_by_item[row["ITEMCODE"].strip()] = (row.get("GLREV") or "").strip()

	wanted = {}
	for item in doc.items:
		glrev = glrev_by_item.get(item.item_code)
		if not glrev:
			continue
		account = resolve_account(glrev, doc.currency, doc.company)
		if not account:
			print(f"    {doc.name} baris {item.idx}: akun {glrev} bervalas {doc.currency} tidak ada")
		elif account != item.income_account:
			wanted[item.idx] = account
	return wanted


def fix_income_accounts(dry_run=False):
	"""Betulkan akun pendapatan pada draft hasil loader."""
	names = frappe.get_all(
		"Sales Invoice",
		filters={"remarks": ("like", "%[FoxPro INV %"), "docstatus": 0},
		pluck="name",
		order_by="name",
	)
	fixed = []
	for name in names:
		doc = frappe.get_doc("Sales Invoice", name)
		wanted = get_foxpro_income_accounts(doc)
		if not wanted:
			continue
		for item in doc.items:
			if item.idx in wanted:
				print(f"    {name} baris {item.idx}: {item.income_account} -> {wanted[item.idx]}")
				item.income_account = wanted[item.idx]
		doc.save()
		fixed.append(name)

	if dry_run:
		frappe.db.rollback()
	print(f"Draft: {len(names)} | diperbaiki: {len(fixed)}")


def reissue(name, dry_run=False):
	"""Batalkan satu Customer Invoice, terbitkan ulang dengan akun yang benar.

	Dipakai untuk invoice yang sudah terlanjur submit dengan akun pendapatan
	keliru. Membuat GL Entry pembatalan, lalu dokumen amended yang di-submit.
	"""
	doc = frappe.get_doc("Sales Invoice", name)
	if doc.docstatus != 1:
		print(f"{name}: docstatus {doc.docstatus}, bukan submitted -- tidak diapa-apakan")
		return

	doc.cancel()
	print(f"{name}: dibatalkan")

	amended = frappe.copy_doc(doc)
	amended.amended_from = name
	wanted = get_foxpro_income_accounts(amended)
	for item in amended.items:
		if item.idx in wanted:
			print(f"    baris {item.idx}: {item.income_account} -> {wanted[item.idx]}")
			item.income_account = wanted[item.idx]
	amended.insert()
	amended.submit()
	print(f"{name} -> {amended.name} ({amended.currency} {amended.grand_total:,.2f})")

	if dry_run:
		frappe.db.rollback()
		print("DRY RUN: pembatalan dan penerbitan ulang dikembalikan.")


def submit_all(dry_run=False):
	"""Submit semua Customer Invoice hasil loader yang masih draft."""
	names = frappe.get_all(
		"Sales Invoice",
		filters={"remarks": ("like", "%[FoxPro INV %"), "docstatus": 0},
		pluck="name",
		order_by="name",
	)
	done, failed = [], []
	for name in names:
		savepoint = "ci_submit_" + name.replace("-", "_")
		frappe.db.savepoint(savepoint)
		try:
			doc = frappe.get_doc("Sales Invoice", name)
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
