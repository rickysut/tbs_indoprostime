"""Muat contoh Sales Order dari DBF FoxPro ke ERPNext sebagai DRAFT.

Ambil 2 SO paling lengkap per divisi (AC, SC, AI, SI, SE, AE, DI), pakai
tanggal hari ini, branch Jakarta. Tidak menyentuh data lama: hanya insert.

Jalankan:
    cd /home/erpkeytech/cargo
    bench --site indoprostime execute tbs_indoprostime.foxpro_so_sample.run

Dry-run (tidak menyimpan apa pun):
    bench --site indoprostime execute tbs_indoprostime.foxpro_so_sample.run --kwargs "{'dry_run': True}"
"""

import importlib.util
import os

import frappe
from frappe.utils import flt, getdate, today

# foxpro/ ada di root repo app, satu tingkat di atas package python ini.
BASE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "foxpro")
SODBF = os.path.join(BASE, "Data_IPT", "SODbf")
DIVISIONS = ["AC", "SC", "AI", "SI", "SE", "AE", "DI"]
BRANCH = "Jakarta"
AIR_DIVISIONS = {"AC", "AI", "AE"}
MARKER = "[FoxPro {div}-{order}]"

# FoxPro HDR -> Sales Order. Tipe & validitas Link dicek dari meta saat runtime.
HEADER_MAP = {
	"DIVISI": "custom_division",
	"SOLDBY": "custom_sales",
	"VALAS": "custom_valas",
	"VALRATE": "custom_kurs",
	"EXPORTER": "custom_exporter__shipper",
	"CONSIGNEE": "custom_importer__consignee",
	"NOTIFIED": "custom_notify_party",
	"OVRAGENT": "custom_overseas_agent",
	"SHIPLINE": "custom_shipping_line",
	"GRS_WGT": "custom_gross_weight",
	"CHG_WGT": "custom_chgbl_weight",
	"QTY": "custom_qty",
	"UNIT": "custom_unit",
	"ORIGIN": "custom_origin",
	"DESTIN": "custom_destination",
	"ETD": "custom_etd",
	"ETA": "custom_eta",
	"NPIUD": "custom_bc_23",
	"BC_INVOICE": "custom_bc_invoice",
	"PIB": "custom_pib",
	"GOODS": "custom_goods",
	"MGOODS": "custom_goods__description",
	"WCODE": "custom_whkbpc",
	"KPBC": "custom_wh_kbpc_2",
	"FCL_40": "custom_fcl_40_ft20_ft",
	"FCL_20": "custom_fcl_40_ft20_ft_2",
	"FCL_CBM": "custom_fcllcl_vol",
	"LCL_CBM": "custom_fcllcl_vol_2",
	"VESSEL": "custom_mother_ves",
	"DISCHARGE": "custom_discharge",
	"DELIVERY": "custom_delivery",
	"RECEIPT": "custom_receipt",
	"NPACKAGE": "custom_no_packages",
	"MEASURE": "custom_measurement",
	"WGT_1": "custom_gr_wgt_12",
	"WGT_2": "custom_gr_wgt_12_2",
	"MMARKS": "custom_marks__numbers",
	"MARKING": "custom_marks__numbers",
	"MCTNR_SEAL": "custom_ctnr__seal_no",
	"NSEAL": "custom_ctnr__seal",
	"NO_BL": "custom_no_orig_bl",
	"SURRENDER": "custom_surender",
	"FACTORY": "custom_factory",
	"AREA": "custom_area",
	"VOLUME": "custom_type_service",
	"CARRIER_1": "custom_carrier",
	"CARRIER_2": "custom_carrier2",
	"CARRIER_3": "custom_carrier3",
	"TO_1": "custom_to",
	"TO_2": "custom_to2",
	"TO_3": "custom_to3",
	"OTHER_1": "custom_other",
	"OTHER_2": "custom_other2",
	"OTHER_3": "custom_other3",
	"DECLARED": "custom_declared",
	"INSURANCE": "custom_insurance",
	"FGT_CHG": "custom_air_freight__other_charge",
	"OTHER_CHG": "custom_air_freight__other_charge_2",
	"OTH_CHG": "custom_other_cost_notevalue",
	"COLL_FEE": "custom_collection_agency_fee",
	"AGEN_FEE": "custom_agent_charge",
	"CARR_CHG": "custom_carrier_charge",
	"COST_KG": "custom_cost__kg",
	"ISSUED": "custom_issued",
	"DT2CONS": "custom_date2con",
	"DISBURS": "custom_disbursmn",
	"PREPAID": "custom_prepaid",
	"COLLECT": "custom_collect",
	"PAYABLE": "custom_payable_at",
	"PBM": "custom_pbm",
	"DELIVERED": "custom_delivered",
	"RECV_BY": "custom_recv_by",
	"MHANDLING": "custom_handling_information",
	"MSHIP": "custom_shipping_marks",
	"PO_NO": "custom_po_number",
	"REMARK": "custom_remark",
	"FLIGHT_1": "custom_flight_ai",
	"TC_ORDER": "custom_trucking_no",
	"DP_CONT": "custom_dp_container",
	"DP_CLOSE": "custom_closed",
}

# Master yang boleh dibuat otomatis kalau belum ada (disetujui user).
AUTO_CREATE = {"Sales Person", "UOM", "Business Partner"}


def _read_dbf(table):
	spec = importlib.util.spec_from_file_location("_dbfdump", os.path.join(BASE, "dbfdump.py"))
	mod = importlib.util.module_from_spec(spec)
	spec.loader.exec_module(mod)
	for fname in os.listdir(SODBF):
		if fname.upper() == table.upper() + ".DBF":
			return mod.read_dbf(os.path.join(SODBF, fname))
	frappe.throw(f"DBF tidak ditemukan: {table}")


def pick_source_records():
	"""2 SO per divisi dengan field terisi paling banyak, punya line, tidak voided."""
	picked = {}
	for div in DIVISIONS:
		_, hrows = _read_dbf(div + "HDR")
		_, lrows = _read_dbf(div + "LINE")

		lines_by_order = {}
		for row in lrows:
			lines_by_order.setdefault(row.get("ORDER", ""), []).append(row)

		cands = []
		for hdr in hrows:
			if hdr.get("VOIDED"):
				continue
			if (hdr.get("WRITTEN") or "") < "2025-01-01":
				continue
			lines = lines_by_order.get(hdr.get("ORDER", ""), [])
			if not lines:
				continue
			filled = sum(1 for v in hdr.values() if v not in ("", 0, False, None))
			has_amount = any(l.get("AMOUNT") for l in lines)
			has_cost = any(l.get("COST") for l in lines)
			score = filled * 10 + len(lines) + (20 if has_amount and has_cost else 0)
			cands.append((-score, hdr.get("WRITTEN"), hdr, lines))

		cands.sort(key=lambda c: (c[0], c[1]))
		picked[div] = [(c[2], c[3]) for c in cands[:2]]
	return picked


def ensure_master(doctype, value, log):
	"""Kembalikan nama record kalau ada / berhasil dibuat, selain itu None."""
	value = (value or "").strip()
	if not value:
		return None
	if frappe.db.exists(doctype, value):
		return value
	if doctype not in AUTO_CREATE:
		log.append(f"    lewat: {doctype} '{value}' tidak ada di master")
		return None

	doc = frappe.new_doc(doctype)
	if doctype == "Sales Person":
		doc.sales_person_name = value
		doc.is_group = 0
		root = frappe.db.get_value("Sales Person", {"is_group": 1, "parent_sales_person": ("in", ("", None))})
		if root:
			doc.parent_sales_person = root
	elif doctype == "UOM":
		doc.uom_name = value
	elif doctype == "Business Partner":
		doc.bp_code = value
		doc.partner_name = value
		doc.partner_type = "Company"
	doc.insert(ignore_permissions=True)
	log.append(f"    master baru: {doctype} '{doc.name}'")
	return doc.name


def coerce(meta, fieldname, value, log):
	"""Samakan nilai FoxPro dengan fieldtype ERPNext. None = jangan diisi."""
	df = meta.get_field(fieldname)
	if not df or value in ("", None):
		return None

	ftype = df.fieldtype
	if ftype in ("Float", "Currency", "Percent", "Int"):
		return flt(value) or None
	if ftype == "Check":
		return 1 if value not in ("", 0, False, None) else 0
	if ftype in ("Date", "Datetime"):
		try:
			return getdate(value)
		except Exception:
			return None
	if ftype == "Select":
		options = [o for o in (df.options or "").split("\n") if o]
		text = str(value).strip().upper()
		for opt in options:
			if opt.upper() == text or opt.upper().startswith(text):
				return opt
		return None
	if ftype == "Link":
		return ensure_master(df.options, str(value), log)
	text = str(value).strip()
	return text[:140] if ftype == "Data" else text


def build_sales_order(div, hdr, lines, log):
	so = frappe.new_doc("Sales Order")
	meta = so.meta
	order_no = str(hdr.get("ORDER") or "").strip()

	so.custom_division = div
	so.custom_branch = BRANCH
	so.transaction_date = today()
	so.delivery_date = today()
	so.customer = "C" + str(hdr.get("CUSTCODE") or "").strip()
	if not frappe.db.exists("Customer", so.customer):
		log.append(f"    LEWAT SO {div}-{order_no}: Customer {so.customer} tidak ada")
		return None

	for src, target in HEADER_MAP.items():
		if src not in hdr:
			continue
		value = coerce(meta, target, hdr.get(src), log)
		if value is not None and not so.get(target):
			so.set(target, value)

	# MAWB/HAWB pakai field laut untuk divisi laut.
	if div in AIR_DIVISIONS:
		so.custom_mawb = (hdr.get("MAWB") or "").strip() or None
		so.custom_hawb = (hdr.get("HAWB") or "").strip() or None
	else:
		so.custom_mbl = (hdr.get("MAWB") or "").strip() or None
		so.custom_hbl = (hdr.get("HAWB") or "").strip() or None

	# custom_freight wajib; FoxPro: P = Prepaid, C = Collect.
	if not so.custom_freight:
		so.custom_freight = "Collect" if str(hdr.get("FREIGHT") or "").strip().upper() == "C" else "Prepaid"
	if not so.custom_valas:
		so.custom_valas = "IDR"
	if not flt(so.custom_kurs):
		so.custom_kurs = 1

	notes = MARKER.format(div=div, order=order_no)
	if (hdr.get("NOTES") or "").strip():
		notes += "\n" + hdr["NOTES"].strip()
	so.custom_notes = notes

	seen = set()
	for line in lines:
		item_code = (line.get("ITEMCODE") or "").strip()
		if not item_code or item_code in seen:
			continue
		if not frappe.db.exists("Item", item_code):
			log.append(f"    lewat baris: Item {item_code} tidak ada")
			continue
		seen.add(item_code)
		so.append(
			"items",
			{
				"item_code": item_code,
				"description": (line.get("DESCRIPT") or "").strip() or item_code,
				"qty": 1,
				"rate": flt(line.get("AMOUNT")),
				"delivery_date": today(),
				"custom_cost": flt(line.get("COST")),
				"custom_kurs": flt(line.get("RATE")) or 1,
				"custom_kurs_jual": flt(line.get("ARATE")) or 1,
				"custom_valas": (line.get("VALAS") or "").strip() or so.custom_valas,
				"custom_taxable": 1 if line.get("TAXABLE") else 0,
				"custom_reimbust": 1 if line.get("REIMBUST") else 0,
			},
		)

	if not so.items:
		log.append(f"    LEWAT SO {div}-{order_no}: tidak ada baris item yang valid")
		return None
	return so


def run(dry_run=False):
	log = []
	created, skipped = [], []
	picked = pick_source_records()

	for div in DIVISIONS:
		for hdr, lines in picked.get(div, []):
			order_no = str(hdr.get("ORDER") or "").strip()
			marker = MARKER.format(div=div, order=order_no)
			log.append(f"{div}-{order_no} ({len(lines)} baris FoxPro)")

			if frappe.db.exists("Sales Order", {"custom_notes": ("like", "%" + marker + "%")}):
				log.append("    LEWAT: sudah pernah dimuat")
				skipped.append(marker)
				continue

			savepoint = f"sp_{div}_{order_no}"
			frappe.db.savepoint(savepoint)
			try:
				so = build_sales_order(div, hdr, lines, log)
				if not so:
					skipped.append(marker)
					continue
				if dry_run:
					so.run_method("validate")
					log.append(f"    OK (dry-run) {len(so.items)} baris")
					frappe.db.rollback(save_point=savepoint)
					continue
				so.insert(ignore_permissions=True)
				log.append(f"    dibuat: {so.name} — {len(so.items)} baris, total {so.grand_total:,.0f}")
				created.append(so.name)
			except Exception as exc:
				frappe.db.rollback(save_point=savepoint)
				log.append(f"    GAGAL: {exc}")
				skipped.append(marker)

	if dry_run:
		frappe.db.rollback()
	else:
		frappe.db.commit()

	print("\n".join(log))
	print(f"\nDibuat: {len(created)} | Dilewati: {len(skipped)}")
	if created:
		print("  " + ", ".join(created))
	return {"created": created, "skipped": skipped}


def post_all(dry_run=False):
	"""POST semua Sales Order contoh yang masih draft.

	POST di FoxPro = submit Sales Order di sini, dan `before_submit` memeriksa
	enam syarat `TmbPost.Click`. SO yang belum memenuhinya dilaporkan apa adanya,
	bukan dilewati diam-diam.

	    bench --site indoprostime execute tbs_indoprostime.foxpro_so_sample.post_all
	"""
	names = frappe.get_all(
		"Sales Order",
		filters={"custom_notes": ("like", "%[FoxPro %"), "docstatus": 0},
		fields=["name", "custom_notes"],
		order_by="name",
	)
	done, failed = [], []
	for so in names:
		tag = so.custom_notes.split("[FoxPro ", 1)[1].split("]", 1)[0].strip()
		savepoint = "post_" + so.name.replace("-", "_")
		frappe.db.savepoint(savepoint)
		try:
			doc = frappe.get_doc("Sales Order", so.name)
			doc.submit()
			done.append(so.name)
			print(f"    POST {tag} ({so.name}) OK")
			if dry_run:
				frappe.db.rollback(save_point=savepoint)
		except Exception as exc:
			frappe.db.rollback(save_point=savepoint)
			message = frappe.utils.strip_html(str(exc)).strip().splitlines()[0]
			failed.append((tag, message))

	print(f"\nDraft: {len(names)} | POST: {len(done)} | belum memenuhi syarat: {len(failed)}")
	for tag, message in failed:
		print(f"    {tag}: {message[:130]}")
	if dry_run:
		print("DRY RUN: semua dikembalikan.")
