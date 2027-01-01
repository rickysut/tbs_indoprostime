"""Muat Temporary Receipt FoxPro milik SO contoh ke ERPNext sebagai DRAFT.

Sumbernya TRHDR/TRDTL di APDBF, dibatasi pada SO yang sudah dimuat oleh
tbs_indoprostime.foxpro_so_sample (ditandai "[FoxPro <DIV>-<order>]" di
custom_notes). Tanggal memakai hari ini. Status PAID/POSTED/VOID FoxPro tidak
ikut dimuat: di ERPNext status itu baru bisa diisi setelah submit.

Jalankan:
    cd /home/erpkeytech/cargo
    bench --site indoprostime execute tbs_indoprostime.foxpro_tr_sample.run

Dry-run (tidak menyimpan apa pun):
    bench --site indoprostime execute tbs_indoprostime.foxpro_tr_sample.run --kwargs "{'dry_run': True}"
"""

import importlib.util
import os

import frappe
from frappe.utils import flt, today

# foxpro/ ada di root repo app, satu tingkat di atas package python ini.
BASE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "foxpro")
APDBF = os.path.join(BASE, "Data_IPT", "APDBF")
REFDBF = os.path.join(BASE, "Data_IPT", "REFDBF")
NAMING_SERIES = "TR-.YYYY.-.#####"
TR_TYPES = ("Other", "E-Toll")


def _read_dbf(path):
	spec = importlib.util.spec_from_file_location("_dbfdump", os.path.join(BASE, "dbfdump.py"))
	mod = importlib.util.module_from_spec(spec)
	spec.loader.exec_module(mod)
	if not os.path.isfile(path):
		frappe.throw(f"DBF tidak ditemukan: {path}")
	return mod.read_dbf(path)


def loaded_sales_orders():
	"""SO hasil foxpro_so_sample: {'<DIV>-<order FoxPro>': nama SO ERPNext}."""
	mapping = {}
	for so in frappe.get_all(
		"Sales Order",
		filters={"custom_notes": ("like", "%[FoxPro %"), "docstatus": 0},
		fields=["name", "custom_notes"],
	):
		first = (so.custom_notes or "").split("\n")[0].strip()
		if first.startswith("[FoxPro ") and first.endswith("]"):
			mapping[first[len("[FoxPro ") : -1]] = so.name
	return mapping


def account_by_number(number, company):
	number = (number or "").strip()
	if not number:
		return None
	return frappe.db.get_value("Account", {"account_number": number, "company": company}, "name")


def employee_by_staff(code, staffmap, log):
	name = staffmap.get((code or "").strip())
	if not name:
		log.append(f"    staff '{code}' tidak ada di STAFF.DBF")
		return None
	employee = frappe.db.get_value("Employee", {"employee_name": name}, "name")
	if not employee:
		log.append(f"    Employee '{name}' tidak ada di master")
	return employee


def collect_source():
	"""TR FoxPro yang SO-nya sudah dimuat, diurut per NTR."""
	so_map = loaded_sales_orders()
	_, hrows = _read_dbf(os.path.join(APDBF, "TRHDR.DBF"))
	_, drows = _read_dbf(os.path.join(APDBF, "TRDTL.DBF"))
	_, srows = _read_dbf(os.path.join(REFDBF, "STAFF.DBF"))
	staffmap = {r["STAFF"].strip(): r["NAME"].strip() for r in srows}

	lines_by_ntr = {}
	for row in drows:
		lines_by_ntr.setdefault(row["NTR"].strip(), []).append(row)

	picked = []
	for hdr in hrows:
		if hdr.get("VOIDED"):
			continue
		key = (hdr.get("DIVISI") or "").strip() + "-" + (hdr.get("ORDER") or "").strip()
		if key not in so_map:
			continue
		lines = [
			l
			for l in lines_by_ntr.get(hdr["NTR"].strip(), [])
			if not l.get("VOIDED") and not l.get("LCANCEL") and flt(l.get("TR_COST")) > 0
		]
		if lines:
			picked.append((hdr, lines, so_map[key], key))
	picked.sort(key=lambda p: p[0]["NTR"])
	return picked, staffmap


def so_item_rows(sales_order):
	"""Baris SO yang masih bebas, per item_code."""
	rows = {}
	for row in frappe.get_all(
		"Sales Order Item",
		filters={"parent": sales_order},
		fields=["name", "item_code", "custom_ntr", "custom_pv_no", "custom_purchase_invoice"],
		order_by="idx",
	):
		if row.custom_ntr or row.custom_pv_no or row.custom_purchase_invoice:
			continue
		rows.setdefault(row.item_code, []).append(row.name)
	return rows


def build_tr(hdr, lines, sales_order, staffmap, log):
	company = frappe.db.get_value("Sales Order", sales_order, "company")
	staff = employee_by_staff(hdr.get("STAFF"), staffmap, log)
	if not staff:
		return None

	gl_cash = account_by_number(hdr.get("GLCASH"), company)
	gl_tr = account_by_number(hdr.get("GLTR"), company)
	if not gl_cash or not gl_tr:
		log.append(f"    akun GL tidak ketemu: cash {hdr.get('GLCASH')} / tr {hdr.get('GLTR')}")
		return None

	tr = frappe.new_doc("Temporary Receipt")
	tr.naming_series = NAMING_SERIES
	tr.transaction_date = today()
	tr.company = company
	tr.sales_order = sales_order
	tr.staff = staff
	tr.tr_type = (hdr.get("TYPES") or "").strip() if (hdr.get("TYPES") or "").strip() in TR_TYPES else "Other"
	tr.account_no = (hdr.get("AC_NO") or "").strip() or None
	tr.account_name = (hdr.get("AC_NAME") or "").strip() or None
	tr.currency = (hdr.get("VALAS") or "").strip() or "IDR"
	tr.exchange_rate = flt(hdr.get("VALRATE")) or 1
	tr.gl_cash = gl_cash
	tr.gl_tr = gl_tr

	available = so_item_rows(sales_order)
	for line in lines:
		item_code = (line.get("ITEMCODE") or "").strip()
		free = available.get(item_code)
		if not free:
			log.append(f"    baris {item_code}: tidak ada baris SO yang masih bebas")
			return None
		tr.append(
			"items",
			{
				"item_code": item_code,
				"so_detail": free.pop(0),
				"description": (line.get("DESCRIPT") or "").strip() or item_code,
				"tr_cost": flt(line.get("TR_COST")),
			},
		)

	return tr


def run(dry_run=False):
	log = []
	created, skipped = [], []
	picked, staffmap = collect_source()
	log.append(f"TR FoxPro yang cocok: {len(picked)}")

	for hdr, lines, sales_order, key in picked:
		ntr = hdr["NTR"].strip()
		log.append(f"NTR {ntr} ({key} -> {sales_order}, {len(lines)} baris)")

		savepoint = "sp_tr_" + ntr
		frappe.db.savepoint(savepoint)
		try:
			tr = build_tr(hdr, lines, sales_order, staffmap, log)
			if not tr:
				frappe.db.rollback(save_point=savepoint)
				skipped.append(ntr)
				continue
			if dry_run:
				tr.run_method("validate")
				log.append(f"    OK (dry-run) total {tr.total_tr:,.0f}")
				frappe.db.rollback(save_point=savepoint)
				continue
			tr.insert(ignore_permissions=True)
			log.append(f"    dibuat: {tr.name} — total {tr.total_tr:,.0f} {tr.currency}")
			created.append(tr.name)
		except Exception as exc:
			frappe.db.rollback(save_point=savepoint)
			log.append(f"    GAGAL: {exc}")
			skipped.append(ntr)

	if dry_run:
		frappe.db.rollback()
	else:
		frappe.db.commit()

	print("\n".join(log))
	print(f"\nDibuat: {len(created)} | Dilewati: {len(skipped)}")
	if skipped:
		print("  NTR dilewati: " + ", ".join(skipped))
	return {"created": created, "skipped": skipped}


def submit_and_pay(dry_run=False, pay=True):
	"""Submit lalu PAY setiap TR draft hasil run(), lewat jalur yang sama dengan form.

	PAY memakai set_status_date(..., "pay") persis seperti tombol di form, jadi
	paid_date diisi hari ini dan sync_gl_entries() membuat GL Entry sungguhan
	(debit gl_tr, kredit gl_cash). Submit saja belum menjurnal: get_gl_state()
	mengembalikan kosong selama paid_date belum ada.

	pay=False untuk submit saja, tanpa menyentuh buku besar.

	Jalankan:
	    bench --site indoprostime execute tbs_indoprostime.foxpro_tr_sample.submit_and_pay
	"""
	from tbs_indoprostime.tbs_indoprostime.doctype.temporary_receipt.temporary_receipt import (
		set_status_date,
	)

	names = frappe.get_all(
		"Temporary Receipt",
		filters={"docstatus": 0, "name": ["like", "TR-%"]},
		pluck="name",
		order_by="name",
	)
	log = [f"TR draft: {len(names)}"]
	done, failed = [], []

	for name in names:
		savepoint = f"tr_pay_{name.replace('-', '_')}"
		frappe.db.savepoint(savepoint)
		try:
			doc = frappe.get_doc("Temporary Receipt", name)
			doc.submit()
			if pay:
				set_status_date(name, "pay")
			doc.reload()
			log.append(f"  {name}: docstatus={doc.docstatus} status={doc.status} gl_state={doc.gl_state or '-'}")
			done.append(name)
			if dry_run:
				frappe.db.rollback(save_point=savepoint)
		except Exception as exc:
			frappe.db.rollback(save_point=savepoint)
			log.append(f"  {name}: GAGAL — {exc}")
			failed.append(name)

	if dry_run:
		frappe.db.rollback()
	else:
		frappe.db.commit()

	print("\n".join(log))
	print(f"\nBerhasil: {len(done)} | Gagal: {len(failed)}")
	if failed:
		print("  Gagal: " + ", ".join(failed))
	return {"done": done, "failed": failed}
