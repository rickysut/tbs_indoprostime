"""Muat Payment Voucher FoxPro milik SO contoh ke ERPNext sebagai DRAFT.

Sumbernya `<DIV>PV.DBF` (satu tabel flat per divisi, bukan header/detail),
dibatasi pada SO yang sudah dimuat oleh foxpro_so_sample dan TR yang sudah
dimuat oleh foxpro_tr_sample.

Satu baris PV dipasangkan ke baris TR lewat `PV.NTR` (9 karakter = `trdtl.ntr`
6 + `trdtl.nu` 3), sedangkan item yang dibebani diambil dari `PV.ITEMCODE`
sendiri -- keduanya bisa berbeda, dan itu memang perilaku FoxPro.

Jalankan:
    cd /home/erpkeytech/cargo
    bench --site indoprostime execute tbs_indoprostime.foxpro_pv_sample.run

Dry-run (tidak menyimpan apa pun):
    bench --site indoprostime execute tbs_indoprostime.foxpro_pv_sample.run --kwargs "{'dry_run': True}"
"""

import importlib.util
import os
from collections import defaultdict

import frappe
from frappe.utils import flt, today

# foxpro/ ada di root repo app, satu tingkat di atas package python ini.
BASE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "foxpro")
SODBF = os.path.join(BASE, "Data_IPT", "SODbf")
APDBF = os.path.join(BASE, "Data_IPT", "APDBF")

DIVISIONS = ["AC", "SC", "AI", "SI", "SE", "AE", "DI"]


def _read_dbf(path):
	spec = importlib.util.spec_from_file_location("_dbfdump", os.path.join(BASE, "dbfdump.py"))
	module = importlib.util.module_from_spec(spec)
	spec.loader.exec_module(module)
	return module.read_dbf(path)[1]


def _dbf_path(directory, name):
	for entry in os.listdir(directory):
		if entry.upper() == name.upper() + ".DBF":
			return os.path.join(directory, entry)
	frappe.throw(f"DBF tidak ditemukan: {name} di {directory}")


def _loaded_sales_orders():
	"""Penanda [FoxPro <DIV>-<order>] di custom_notes -> nama Sales Order ERPNext."""
	mapping = {}
	for row in frappe.get_all(
		"Sales Order", filters={"custom_notes": ["like", "%[FoxPro %"]}, fields=["name", "custom_notes"]
	):
		marker = row.custom_notes.split("\n")[0].strip()
		source = marker.replace("[FoxPro ", "").replace("]", "").strip()
		mapping[source] = row.name
	return mapping


def run(dry_run=False):
	sales_orders = _loaded_sales_orders()
	if not sales_orders:
		print("Tidak ada Sales Order hasil foxpro_so_sample. Jalankan loader SO dulu.")
		return {"created": [], "skipped": []}

	tr_lines = _read_dbf(_dbf_path(APDBF, "TRDTL"))
	# (ntr, nu) -> ITEMCODE baris TR itu, untuk menemukan baris TR di ERPNext
	tr_item_code = {
		(row["NTR"].strip(), str(row.get("NU") or "").strip()): row["ITEMCODE"].strip()
		for row in tr_lines
	}

	groups = defaultdict(list)
	for division in DIVISIONS:
		for row in _read_dbf(_dbf_path(SODBF, division + "PV")):
			source = f"{division}-{row.get('ORDER', '').strip()}"
			if source in sales_orders:
				groups[(division, row["NUMBER"].strip())].append((source, row))

	print(f"PV FoxPro yang cocok: {len(groups)}")
	created, skipped = [], []

	for key in sorted(groups):
		division, number = key
		rows = groups[key]
		savepoint = f"pv_{division}_{number}"
		frappe.db.savepoint(savepoint)
		try:
			doc = _build(rows, sales_orders, tr_item_code, f"{division}-{number}")
			if not doc:
				skipped.append(number)
				continue
			doc.insert()
			print(f"    dibuat: {doc.name} — {len(doc.items)} baris, total {doc.total_amount:,.0f}")
			created.append(doc.name)
			if dry_run:
				frappe.db.rollback(save_point=savepoint)
		except Exception as exc:
			frappe.db.rollback(save_point=savepoint)
			print(f"{division}-{number}: GAGAL — {exc}")
			skipped.append(number)

	if dry_run:
		frappe.db.rollback()
	else:
		frappe.db.commit()

	print(f"\nDibuat: {len(created)} | Dilewati: {len(skipped)}")
	if skipped:
		print("  PV dilewati: " + ", ".join(skipped))
	return {"created": created, "skipped": skipped}


def _build(rows, sales_orders, tr_item_code, label):
	items = []
	receipts = set()
	for source, row in rows:
		cost = flt(row.get("COST"))
		if cost <= 0:
			print(f"{label}: baris {row['ITEMCODE'].strip()} dilewati — COST kosong di FoxPro")
			continue

		sales_order = sales_orders[source]
		tr_detail = _find_tr_detail(row, sales_order, tr_item_code, label)
		so_detail = frappe.db.get_value(
			"Sales Order Item",
			{"parent": sales_order, "item_code": row["ITEMCODE"].strip()},
			"name",
		)
		if not tr_detail or not so_detail:
			continue

		items.append(
			{
				"temporary_receipt": tr_detail[0],
				"tr_detail": tr_detail[1],
				"sales_order": sales_order,
				"so_detail": so_detail,
				"item_code": row["ITEMCODE"].strip(),
				"description": (row.get("DESCRIPT") or "").strip() or None,
				"cost": cost,
			}
		)
		receipts.add(tr_detail[0])

	if not items:
		print(f"{label}: tidak ada baris yang bisa dimuat")
		return None

	# Staff, valas dan kurs diambil dari TR-nya: set_tr_values menuntut ketiganya sama
	tr = frappe.db.get_value(
		"Temporary Receipt",
		receipts.pop(),
		["company", "staff", "currency", "exchange_rate"],
		as_dict=True,
	)
	return frappe.get_doc(
		{
			"doctype": "Payment Voucher",
			"company": tr.company,
			"staff": tr.staff,
			"currency": tr.currency,
			"exchange_rate": tr.exchange_rate,
			"transaction_date": today(),
			"items": items,
		}
	)


def _find_tr_detail(row, sales_order, tr_item_code, label):
	"""PV.NTR -> baris TRDTL -> item baris itu -> baris TR di ERPNext."""
	ntr = (row.get("NTR") or "").strip()
	item_code = tr_item_code.get((ntr[:6], ntr[6:]))
	if not item_code:
		print(f"{label}: NTR {ntr} tidak ada di TRDTL")
		return None

	so_detail = frappe.db.get_value(
		"Sales Order Item", {"parent": sales_order, "item_code": item_code}, "name"
	)
	tr_item = frappe.db.get_value(
		"Temporary Receipt Item", {"so_detail": so_detail}, ["parent", "name"]
	)
	if not tr_item:
		print(f"{label}: baris TR untuk {item_code} (NTR {ntr}) belum ada di ERPNext")
		return None
	return tr_item


def submit_all(dry_run=False):
	"""Submit setiap PV draft hasil run().

	Submit membentuk jurnal biaya (debit akun biaya per baris, kredit gl_tr) dan
	menutup TR yang saldonya sudah habis atau terlampaui.

	Jalankan:
	    bench --site indoprostime execute tbs_indoprostime.foxpro_pv_sample.submit_all
	"""
	names = frappe.get_all(
		"Payment Voucher",
		filters={"docstatus": 0, "name": ["like", "PV-%"]},
		pluck="name",
		order_by="name",
	)
	print(f"PV draft: {len(names)}")
	done, failed, closed = [], [], []

	for name in names:
		savepoint = f"pv_submit_{name.replace('-', '_')}"
		frappe.db.savepoint(savepoint)
		try:
			doc = frappe.get_doc("Payment Voucher", name)
			receipts = {row.temporary_receipt for row in doc.items}
			doc.submit()
			shut = [
				tr
				for tr in receipts
				if frappe.db.get_value("Temporary Receipt", tr, "posted_date")
			]
			closed.extend(shut)
			print(f"    {name}: total {doc.total_amount:,.0f} | TR tertutup: {', '.join(shut) or '-'}")
			done.append(name)
			if dry_run:
				frappe.db.rollback(save_point=savepoint)
		except Exception as exc:
			frappe.db.rollback(save_point=savepoint)
			print(f"    {name}: GAGAL — {exc}")
			failed.append(name)

	if dry_run:
		frappe.db.rollback()
	else:
		frappe.db.commit()

	print(f"\nSubmit: {len(done)} | Gagal: {len(failed)} | TR tertutup: {len(set(closed))}")
	if failed:
		print("  Gagal: " + ", ".join(failed))
	return {"submitted": done, "failed": failed, "closed": sorted(set(closed))}
