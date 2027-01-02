"""Muat TR Refund FoxPro (trhdr_recap/trdtl_recap) ke ERPNext.

Hanya recap yang **seluruh** barisnya menunjuk Temporary Receipt hasil
`foxpro_tr_sample` yang dimuat, supaya angkanya sama persis dengan FoxPro.
Recap yang barisnya sebagian di luar TR contoh dilewati -- totalnya pasti
berbeda, dan TR Refund selalu membaca ulang total_tr/total_pv dari Temporary
Receipt (lihat TRRefund.validate_items), bukan dari angka yang diketik.

FoxPro tidak menyimpan relasi recap -> ERPNext, jadi NTR dipetakan ulang dengan
sidik jari yang sama seperti saat TR dimuat: SO FoxPro (dari penanda
"[FoxPro <DIV>-<order>]" di custom_notes), nama staff, total TR, dan pasangan
(itemcode, tr_cost) tiap baris. NTR yang sidik jarinya kembar dilewati.

Tanggal dokumen memakai hari ini, mengikuti importer lain. TR Refund tidak
punya jurnal, jadi submit di sini tidak menyentuh buku besar.

Jalankan:
    cd /home/erpkeytech/cargo
    bench --site indoprostime execute tbs_indoprostime.foxpro_trr_sample.run
    bench --site indoprostime execute tbs_indoprostime.foxpro_trr_sample.submit_all

Dry-run (tidak menyimpan apa pun):
    bench --site indoprostime execute tbs_indoprostime.foxpro_trr_sample.run --kwargs "{'dry_run': True}"
"""

import importlib.util
import os
from collections import defaultdict

import frappe
from frappe.utils import flt, today

# foxpro/ ada di root repo app, satu tingkat di atas package python ini.
BASE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "foxpro")
APDBF = os.path.join(BASE, "Data_IPT", "APDBF")
REFDBF = os.path.join(BASE, "Data_IPT", "REFDBF")
NAMING_SERIES = "TRR-.YYYY.-.#####"


def _read_dbf(path):
	spec = importlib.util.spec_from_file_location("_dbfdump", os.path.join(BASE, "dbfdump.py"))
	mod = importlib.util.module_from_spec(spec)
	spec.loader.exec_module(mod)
	if not os.path.isfile(path):
		frappe.throw(f"DBF tidak ditemukan: {path}")
	return mod.read_dbf(path)


def loaded_sales_orders():
	"""Nama Sales Order ERPNext -> '<DIV>-<order FoxPro>'."""
	mapping = {}
	for so in frappe.get_all(
		"Sales Order",
		filters={"custom_notes": ("like", "%[FoxPro %")},
		fields=["name", "custom_notes"],
	):
		first = (so.custom_notes or "").split("\n")[0].strip()
		if first.startswith("[FoxPro ") and first.endswith("]"):
			mapping[so.name] = first[len("[FoxPro ") : -1]
	return mapping


def _fingerprint(so_key, staff_name, total_tr, items):
	return (so_key, staff_name, round(flt(total_tr)), tuple(sorted(items)))


def receipt_by_ntr(log):
	"""NTR FoxPro -> nama Temporary Receipt ERPNext, lewat sidik jari."""
	so_key = loaded_sales_orders()
	if not so_key:
		log.append("Tidak ada Sales Order hasil foxpro_so_sample.")
		return {}

	_, hrows = _read_dbf(os.path.join(APDBF, "TRHDR.DBF"))
	_, drows = _read_dbf(os.path.join(APDBF, "TRDTL.DBF"))
	_, srows = _read_dbf(os.path.join(REFDBF, "STAFF.DBF"))
	staffmap = {r["STAFF"].strip(): r["NAME"].strip() for r in srows}

	lines = defaultdict(list)
	for row in drows:
		if row.get("VOIDED") or row.get("LCANCEL") or not flt(row.get("TR_COST")):
			continue
		lines[row["NTR"].strip()].append(row)

	fox = defaultdict(list)
	for hdr in hrows:
		if hdr.get("VOIDED"):
			continue
		ntr = hdr["NTR"].strip()
		key = _fingerprint(
			(hdr.get("DIVISI") or "").strip() + "-" + (hdr.get("ORDER") or "").strip(),
			staffmap.get((hdr.get("STAFF") or "").strip(), ""),
			hdr.get("SUBTR"),
			[(l["ITEMCODE"].strip(), round(flt(l["TR_COST"]))) for l in lines[ntr]],
		)
		fox[key].append(ntr)

	receipts = frappe.get_all(
		"Temporary Receipt",
		filters={"sales_order": ("in", list(so_key)), "docstatus": ("!=", 2)},
		fields=["name", "sales_order", "staff", "total_tr"],
	)
	names = [r.name for r in receipts]
	staff_names = dict(
		frappe.get_all(
			"Employee",
			filters={"name": ("in", [r.staff for r in receipts if r.staff])},
			fields=["name", "employee_name"],
			as_list=True,
		)
	)
	items_by_parent = defaultdict(list)
	for item in frappe.get_all(
		"Temporary Receipt Item",
		filters={"parent": ("in", names)},
		fields=["parent", "item_code", "tr_cost"],
	):
		items_by_parent[item.parent].append((item.item_code, round(flt(item.tr_cost))))

	mapping = {}
	for tr in receipts:
		key = _fingerprint(
			so_key[tr.sales_order],
			staff_names.get(tr.staff) or "",
			tr.total_tr,
			items_by_parent[tr.name],
		)
		found = fox.get(key) or []
		if len(found) == 1:
			mapping[found[0]] = tr.name
		elif found:
			log.append(f"  {tr.name}: sidik jari kembar di FoxPro ({', '.join(found)}), dilewati")
		else:
			log.append(f"  {tr.name}: tidak ketemu di TRHDR FoxPro, dilewati")

	return mapping


def used_receipts():
	"""Temporary Receipt yang sudah dipakai TR Refund mana pun."""
	return set(
		frappe.get_all(
			"TR Refund Item",
			filters={"docstatus": ("!=", 2)},
			pluck="temporary_receipt",
		)
	)


def collect_source(log):
	"""Recap FoxPro yang seluruh barisnya punya padanan TR di ERPNext."""
	mapping = receipt_by_ntr(log)
	log.append(f"TR FoxPro yang terpetakan: {len(mapping)}")
	if not mapping:
		return []

	_, hrows = _read_dbf(os.path.join(APDBF, "trhdr_recap.DBF"))
	_, drows = _read_dbf(os.path.join(APDBF, "trdtl_recap.DBF"))

	lines = defaultdict(list)
	for row in drows:
		lines[row["TR_NO"].strip()].append(row)

	picked = []
	for hdr in hrows:
		no = hdr["TR_NO"].strip()
		rows = lines.get(no) or []
		if not rows:
			continue
		if not all(r["NTR"].strip() in mapping for r in rows):
			continue
		picked.append((hdr, rows, [mapping[r["NTR"].strip()] for r in rows]))

	picked.sort(key=lambda p: p[0]["TR_NO"])
	return picked


def build_refund(hdr, rows, receipts, log):
	data = frappe.get_all(
		"Temporary Receipt",
		filters={"name": ("in", receipts)},
		fields=["name", "company", "staff", "division", "currency", "paid_date", "docstatus"],
	)
	by_name = {d.name: d for d in data}

	for name in receipts:
		doc = by_name.get(name)
		if not doc:
			log.append(f"    {name} tidak ada lagi")
			return None
		if doc.docstatus != 1 or not doc.paid_date:
			log.append(f"    {name} belum submit/paid")
			return None

	first = by_name[receipts[0]]
	for name in receipts[1:]:
		doc = by_name[name]
		if (doc.company, doc.staff, doc.currency, doc.division) != (
			first.company,
			first.staff,
			first.currency,
			first.division,
		):
			log.append(f"    {name} beda company/staff/valas/divisi dari {first.name}")
			return None

	division = (hdr.get("DIVISI") or "").strip()
	if division and first.division and division != first.division:
		log.append(f"    divisi recap {division} != divisi TR {first.division}")
		return None

	refund = frappe.new_doc("TR Refund")
	refund.naming_series = NAMING_SERIES
	refund.transaction_date = today()
	refund.company = first.company
	refund.staff = first.staff
	refund.division = first.division or None
	refund.currency = first.currency
	refund.exchange_rate = flt(hdr.get("VALRATE")) or 1

	for row, name in zip(rows, receipts):
		refund.append(
			"items",
			{
				"temporary_receipt": name,
				"description": (row.get("DESCRIPT") or "").strip() or None,
			},
		)

	return refund


def run(dry_run=False):
	log = []
	created, skipped = [], []
	picked = collect_source(log)
	log.append(f"Recap FoxPro yang cocok penuh: {len(picked)}")
	taken = used_receipts()

	for hdr, rows, receipts in picked:
		no = hdr["TR_NO"].strip()
		log.append(f"Recap {no} ({hdr.get('DIVISI')} {hdr.get('WRITTEN')}, {len(rows)} baris)")

		already = [r for r in receipts if r in taken]
		if already:
			log.append(f"    TR sudah dipakai TR Refund lain: {', '.join(already)}")
			skipped.append(no)
			continue

		savepoint = "sp_trr_" + no
		frappe.db.savepoint(savepoint)
		try:
			refund = build_refund(hdr, rows, receipts, log)
			if not refund:
				frappe.db.rollback(save_point=savepoint)
				skipped.append(no)
				continue
			if dry_run:
				refund.run_method("validate")
				log.append(
					f"    OK (dry-run) TR {refund.total_tr:,.0f} / PV {refund.total_pv:,.0f}"
					f" / balance {refund.balance:,.0f}"
					f" — FoxPro {flt(hdr.get('BALANCE')):,.0f}"
				)
				frappe.db.rollback(save_point=savepoint)
				continue
			refund.insert(ignore_permissions=True)
			taken.update(receipts)
			log.append(
				f"    dibuat: {refund.name} — TR {refund.total_tr:,.0f} / PV {refund.total_pv:,.0f}"
				f" / balance {refund.balance:,.0f}"
				f" — FoxPro {flt(hdr.get('BALANCE')):,.0f}"
			)
			created.append(refund.name)
		except Exception as exc:
			frappe.db.rollback(save_point=savepoint)
			log.append(f"    GAGAL: {exc}")
			skipped.append(no)

	if dry_run:
		frappe.db.rollback()
	else:
		frappe.db.commit()

	print("\n".join(log))
	print(f"\nDibuat: {len(created)} | Dilewati: {len(skipped)}")
	if skipped:
		print("  Recap dilewati: " + ", ".join(skipped))
	return {"created": created, "skipped": skipped}


def submit_all(dry_run=False, mark_print=True):
	"""Submit setiap TR Refund draft, lalu stempel printed_date seperti tombol Print.

	FoxPro selalu mengisi trhdr_recap.printed, jadi mark_print=True meniru itu
	lewat jalur yang sama dengan form (mark_printed, termasuk audit log-nya).

	Jalankan:
	    bench --site indoprostime execute tbs_indoprostime.foxpro_trr_sample.submit_all
	"""
	from tbs_indoprostime.tbs_indoprostime.doctype.tr_refund.tr_refund import mark_printed

	names = frappe.get_all(
		"TR Refund", filters={"docstatus": 0}, pluck="name", order_by="name"
	)
	log = [f"TR Refund draft: {len(names)}"]
	done, failed = [], []

	for name in names:
		savepoint = "trr_sub_" + name.replace("-", "_")
		frappe.db.savepoint(savepoint)
		try:
			doc = frappe.get_doc("TR Refund", name)
			doc.submit()
			if mark_print:
				mark_printed(name)
			doc.reload()
			log.append(
				f"  {name}: docstatus={doc.docstatus} balance={doc.balance:,.0f}"
				f" printed={doc.printed_date or '-'}"
			)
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
