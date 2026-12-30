# Copyright (c) 2026, Team ERP and contributors
# For license information, please see license.txt

"""Freight Quotation — surat penawaran tarif ke customer.

Bentuknya mengikuti surat: baris bebas (Description Of Job, Type, Unit Price,
Remarks) ditambah catatan Remarks di bawah. Baris yang diisi Charge Type akan
dipetakan ke Freight Settings per divisi saat quotation di-approve customer:

        AC -> Air Freight
        SC -> Sea Freight
        SI -> Sea Import Freight (kunci customer + origin)

Baris tanpa Charge Type hanya ikut tercetak (mis. "At Cost"), tidak masuk
Settings. Pembentukan Settings tidak otomatis: saat tombol Approve by Customer
ditekan user ditanya dulu mau menulis ke Settings atau tidak. Kalau tidak,
tarifnya berhenti di quotation ini saja.
"""

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, flt, get_fullname, now

from tbs_indoprostime.utils.audit_log import log_audit

# charge_type -> field tujuan di Freight Settings milik divisi itu.
#   price     : kolom Unit Price
#   threshold : kolom Batas (kg/cbm), hanya untuk charge bertingkat
#   item      : kolom Item
CHARGE_MAP = {
	"AC": {
		"settings": "Air Freight",
		"charges": {
			"Admin Fee": {"price": "admin_fee", "item": "admin_item"},
			"Document Fee": {"price": "document_fee", "item": "document_item"},
			"Manifest Fee": {"price": "manifest_fee", "item": "manifest_item"},
			"Agency Fee": {"price": "agency_fee", "item": "agency_item"},
			"Handling Minimum": {
				"price": "handling_min_price",
				"threshold": "handling_min_kg",
				"item": "handling_item",
			},
			"Handling Above": {
				"price": "handling_greater_price",
				"threshold": "handling_greater_kg",
				"item": "handling_item",
			},
			"Trucking Minimum": {
				"price": "box_min_price",
				"threshold": "box_min_kg",
				"item": "trucking_item",
			},
			"Trucking Above": {
				"price": "box_greater_price",
				"threshold": "box_greater_kg",
				"item": "trucking_item",
			},
		},
	},
	"SC": {
		"settings": "Sea Freight",
		"charges": {
			"Adm Charge": {"price": "admin_fee", "item": "admin_item"},
			"PIB EDI": {"price": "pib_edi_fee", "item": "pib_edi_item"},
			"Agency Fee": {"price": "agency_fee", "item": "agency_item"},
			"Clearance FCL 20": {"price": "clearance_fcl_20", "item": "clearance_item"},
			"Clearance FCL 40": {"price": "clearance_fcl_40", "item": "clearance_item"},
			"Clearance Additional Container": {
				"price": "clearance_add_container",
				"item": "clearance_item",
			},
			"Clearance LCL Minimum": {
				"price": "clearance_min_cbm_price",
				"threshold": "clearance_min_cbm",
				"item": "clearance_item",
			},
			"Clearance LCL Above": {
				"price": "clearance_greater_price",
				"threshold": "clearance_greater_than",
				"item": "clearance_item",
			},
			"Trucking FCL 20": {"price": "trucking_fcl_20", "item": "trucking_item"},
			"Trucking FCL 40": {"price": "trucking_fcl_40", "item": "trucking_item"},
			"Trucking Box Minimum": {
				"price": "box_min_price",
				"threshold": "box_min_cbm",
				"item": "trucking_item",
			},
			"Trucking Box Above": {
				"price": "box_greater_price",
				"threshold": "box_greater_cbm",
				"item": "trucking_item",
			},
			"Trucking Fuso Minimum": {
				"price": "fuso_min_price",
				"threshold": "fuso_min_cbm",
				"item": "trucking_item",
			},
			"Trucking Fuso Above": {
				"price": "fuso_greater_price",
				"threshold": "fuso_greater_cbm",
				"item": "trucking_item",
			},
		},
	},
	"SI": {
		"settings": "Sea Import Freight",
		"charges": {
			"Ocean Freight Minimum": {"price": "of_lcl01", "item": "ocean_freight_item"},
			"Ocean Freight LCL": {"price": "of_lcl", "item": "ocean_freight_item"},
			"Ocean Freight FCL 20": {"price": "of_fcl20", "item": "ocean_freight_item"},
			"Ocean Freight FCL 40": {"price": "of_fcl40", "item": "ocean_freight_item"},
			"CFS/THC Minimum": {"price": "cfs_lcl01", "item": "cfs_thc_item"},
			"CFS/THC LCL": {"price": "cfs_lcl", "item": "cfs_thc_item"},
			"CFS/THC FCL 20": {"price": "cfs_fcl20", "item": "cfs_thc_item"},
			"CFS/THC FCL 40": {"price": "cfs_fcl40", "item": "cfs_thc_item"},
			"Other Charges LCL": {"price": "oc_lcl", "item": "other_charges_item"},
			"Other Charges FCL 20": {"price": "oc_fcl20", "item": "other_charges_item"},
			"Other Charges FCL 40": {"price": "oc_fcl40", "item": "other_charges_item"},
			"LSS Minimum": {"price": "lss_lcl01", "item": "lss_item"},
			"LSS LCL": {"price": "lss_lcl", "item": "lss_item"},
			"LSS FCL 20": {"price": "lss_fcl20", "item": "lss_item"},
			"LSS FCL 40": {"price": "lss_fcl40", "item": "lss_item"},
			"EBS Minimum": {"price": "ebs_lcl01", "item": "ebs_item"},
			"EBS LCL": {"price": "ebs_lcl", "item": "ebs_item"},
			"EBS FCL 20": {"price": "ebs_fcl20", "item": "ebs_item"},
			"EBS FCL 40": {"price": "ebs_fcl40", "item": "ebs_item"},
			"Rate Restoration Minimum": {"price": "rr_lcl01", "item": "rate_item"},
			"Rate Restoration LCL": {"price": "rr_lcl", "item": "rate_item"},
			"Rate Restoration FCL 20": {"price": "rr_fcl20", "item": "rate_item"},
			"Rate Restoration FCL 40": {"price": "rr_fcl40", "item": "rate_item"},
		},
	},
}

# Charge bertingkat: baris "Minimum" dan "Above" memakai Item yang sama dan jadi
# satu baris Sales Order. Nilainya dihitung dari berat / volume di order itu,
# memakai rumus yang sama dengan tombol Update Rate di Sales Order:
#   pemicu <= batas  -> harga minimum
#   pemicu >  batas  -> (pemicu - batas) * harga above + harga minimum
#   (charge Minimum, charge Above, field pemicu di Sales Order)
TIERED_CHARGES = {
	"AC": [
		("Handling Minimum", "Handling Above", "custom_chgbl_weight"),
		("Trucking Minimum", "Trucking Above", "custom_chgbl_weight"),
	],
	"SC": [
		("Clearance LCL Minimum", "Clearance LCL Above", "custom_fcllcl_vol"),
		("Trucking Box Minimum", "Trucking Box Above", "custom_fcllcl_vol"),
		("Trucking Fuso Minimum", "Trucking Fuso Above", "custom_fcllcl_vol"),
	],
}

# Freight Settings tidak punya kolom valas, jadi angkanya harus ditulis dalam
# valas yang diharapkan tombol Update Rate di Sales Order
# (overrides/sales_order.py): AC dan SC rupiah, SI semuanya USD, kecuali
# Agency Fee AC yang di sana dikali kurs. Baris quotation dengan valas lain
# ditolak supaya rate card tidak terisi angka salah valas.
SETTINGS_CURRENCY = {"AC": "IDR", "SC": "IDR", "SI": "USD"}
CHARGE_CURRENCY = {("AC", "Agency Fee"): "USD"}

# Teks bawaan kolom Remarks, mengikuti surat yang dipakai sekarang. User bebas
# mengubahnya per quotation; yang di sini hanya isian awal saat Division dipilih.
DEFAULT_REMARKS = {
	"AC": (
		"<ol>"
		"<li>Both rate exclude VAT</li>"
		"<li>Exclude Extra Charge (If Any)</li>"
		"<li>We charge the greater of either the volumetric or actual weight</li>"
		"</ol>"
	),
	"SC": (
		"<ol>"
		"<li>Cargo insurance for loss or damages during this services should be covered by your good selves.</li>"
		"<li>Cancelation Trailer :<br>"
		"- On the way to Factory, will be charge 50% from Transportation Charge<br>"
		"- Already arrive at Factory, will be charge 100% from Transportation Charge</li>"
		"<li>Overnight Charges :<br>"
		"- 1st day will be charge 50% from Transportation Charge<br>"
		"- 2nd days or more will be charge 100% from Transportation Charge</li>"
		"<li>If any circumstance are greatly changed such as gasoline, transportation tariff and port tariff, "
		"we will revise our quotation accordingly</li>"
		"<li>Clearance process for Red Line, Estimated 14 Working days.</li>"
		"<li>Clearance Process for Yellow Line, Estimated 7 Working days</li>"
		"<li>Any other charges for services which are not included in this quotation, will be quoted and "
		"accepted before we carry out the services.</li>"
		"</ol>"
	),
	"SI": (
		"<ol>"
		"<li>Both rate exclude VAT</li>"
		"<li>Exclude Extra Charge (If Any)</li>"
		"<li>Any other charges for services which are not included in this quotation, will be quoted and "
		"accepted before we carry out the services.</li>"
		"</ol>"
	),
}


# Nama perusahaan di blok tanda tangan cetakan. Tidak diambil dari DocType
# Company karena ejaan di surat berbeda ("Indo Prostime" -> "INDOPROSTIME").
COMPANY_PRINT_NAME = "PT. INDOPROSTIME TRANSPORT"


def charge_currency(division, charge_type):
	"""Valas yang harus dipakai baris quotation untuk charge_type itu."""
	return CHARGE_CURRENCY.get((division, charge_type), SETTINGS_CURRENCY[division])


class FreightQuotation(Document):
	def validate(self):
		self.validate_locked()
		self.validate_division()
		self.validate_charges()

	def validate_locked(self):
		"""Quotation yang sudah di-approve / di-reject tidak boleh diubah lagi."""
		before = self.get_doc_before_save()
		if before and before.status != "Draft":
			frappe.throw(
				_("Freight Quotation {0} sudah {1}, tidak bisa diubah lagi.").format(
					self.name, _(before.status)
				)
			)

	def validate_division(self):
		if self.division not in CHARGE_MAP:
			frappe.throw(
				_("Division {0} tidak punya Freight Settings. Pilih {1}.").format(
					self.division, ", ".join(CHARGE_MAP)
				)
			)

	def validate_charges(self):
		allowed = CHARGE_MAP[self.division]["charges"]
		seen = {}
		for row in self.charges:
			if not row.charge_type:
				continue

			if row.charge_type not in allowed:
				frappe.throw(
					_("Baris {0}: Charge Type {1} tidak berlaku untuk divisi {2}.").format(
						row.idx, row.charge_type, self.division
					)
				)

			if row.charge_type in seen:
				frappe.throw(
					_("Baris {0}: Charge Type {1} sudah dipakai di baris {2}.").format(
						row.idx, row.charge_type, seen[row.charge_type]
					)
				)
			seen[row.charge_type] = row.idx

			if row.at_cost:
				frappe.throw(
					_("Baris {0}: baris At Cost tidak punya tarif, kosongkan Charge Type-nya.").format(
						row.idx
					)
				)

			expected = charge_currency(self.division, row.charge_type)
			if (row.currency or "IDR") != expected:
				frappe.throw(
					_(
						"Baris {0}: Charge Type {1} harus dalam {2}, karena {3} menyimpan tarifnya dalam {2}."
					).format(
						row.idx, row.charge_type, expected, CHARGE_MAP[self.division]["settings"]
					)
				)

	def apply_to_settings(self):
		"""Tulis tarif baris ber-Charge Type ke Freight Settings milik customer."""
		config = CHARGE_MAP[self.division]
		doctype = config["settings"]

		filters = {"customer": self.customer}
		if self.division == "SI":
			filters["origin"] = self.origin

		name = frappe.db.get_value(doctype, filters, "name")
		settings = frappe.get_doc(doctype, name) if name else frappe.new_doc(doctype)
		settings.customer = self.customer
		if self.division == "SI":
			settings.origin = self.origin

		for row in self.charges:
			if not row.charge_type:
				continue

			target = config["charges"][row.charge_type]
			settings.set(target["price"], flt(row.unit_price))
			if target.get("threshold"):
				settings.set(target["threshold"], flt(row.threshold))
			if row.item and target.get("item"):
				settings.set(target["item"], row.item)

		settings.notes = _("Dari Freight Quotation {0} tanggal {1}").format(
			self.name, frappe.format(self.quotation_date, {"fieldtype": "Date"})
		)

		# Rate card dibuat sistem dari quotation yang sudah di-approve; user yang
		# berhak approve quotation belum tentu punya akses tulis ke Settings.
		settings.save(ignore_permissions=True)
		return settings.name

	def get_print_rows(self):
		"""Baris tabel untuk cetakan: harga sudah jadi teks sesuai valas baris."""
		rows = []
		for row in self.charges:
			rows.append(
				{
					"description": row.description,
					"type": row.type or "",
					"price": price_text(row),
					"remarks": row.remarks or "",
				}
			)
		return rows

	def get_print_signature(self):
		"""Nama dan perusahaan di blok tanda tangan cetakan."""
		return {
			"company": COMPANY_PRINT_NAME,
			"signed_by": self.signed_by or get_fullname(self.owner),
			"customer": self.customer_name or self.customer,
			"customer_signer": self.attention or "",
		}


def price_text(row):
	"""Kolom Unit Price pada cetakan.

	Rp. 350,000 untuk IDR, USD 50.00 untuk USD, "At Cost" untuk baris at cost,
	dan kosong untuk baris tanpa tarif (baris judul seperti "Service charge").
	"""
	if row.at_cost:
		return _("At Cost")

	value = flt(row.unit_price)
	if not value:
		return ""

	if row.currency == "USD":
		return f"USD {value:,.2f}"
	return f"Rp. {value:,.0f}"


@frappe.whitelist()
def get_division_config(division):
	"""Dipakai form: daftar Charge Type dan teks Remarks bawaan per divisi."""
	config = CHARGE_MAP.get(division)
	return {
		"charge_types": sorted(config["charges"]) if config else [],
		"charge_currency": (
			{charge: charge_currency(division, charge) for charge in config["charges"]}
			if config
			else {}
		),
		"settings_doctype": config["settings"] if config else None,
		"default_remarks": DEFAULT_REMARKS.get(division, ""),
		"all_default_remarks": list(DEFAULT_REMARKS.values()),
	}


@frappe.whitelist()
def approve(name, update_settings=0):
	"""Approve by Customer. update_settings=1 sekaligus menulis ke Freight Settings."""
	doc = frappe.get_doc("Freight Quotation", name)
	doc.check_permission("write")

	if doc.status != "Draft":
		frappe.throw(_("Freight Quotation {0} sudah {1}.").format(doc.name, _(doc.status)))

	# Item dipakai saat charge ditarik jadi baris Sales Order, dan hanya baris
	# ber-Charge Type yang ikut ditarik. Dicek di sini, bukan di validate(),
	# supaya draft boleh disimpan setengah jadi; setelah Approved quotation jadi
	# read-only dan Item tidak bisa ditambahkan lagi.
	missing = [str(row.idx) for row in doc.charges if row.charge_type and not row.at_cost and not row.item]
	if missing:
		frappe.throw(
			_(
				"Baris {0}: kolom Item wajib diisi sebelum approve, karena dipakai saat ditarik ke Sales Order."
			).format(", ".join(missing))
		)

	settings_doctype = None
	settings_name = None
	if cint(update_settings):
		settings_doctype = CHARGE_MAP[doc.division]["settings"]
		settings_name = doc.apply_to_settings()

	doc.db_set(
		{
			"status": "Approved",
			"approved_by": frappe.session.user,
			"approved_on": now(),
			"settings_doctype": settings_doctype,
			"settings_name": settings_name,
		}
	)

	detail = (
		_("Freight Settings {0} diperbarui").format(settings_name)
		if settings_name
		else _("Tanpa pembaruan Freight Settings")
	)
	log_audit("Freight Quotation", doc.name, "APPROVE", detail)

	return {"status": "Approved", "settings_doctype": settings_doctype, "settings_name": settings_name}


@frappe.whitelist()
def reject(name):
	doc = frappe.get_doc("Freight Quotation", name)
	doc.check_permission("write")

	if doc.status != "Draft":
		frappe.throw(_("Freight Quotation {0} sudah {1}.").format(doc.name, _(doc.status)))

	doc.db_set("status", "Rejected")
	log_audit("Freight Quotation", doc.name, "REJECT")

	return {"status": "Rejected"}


@frappe.whitelist()
def get_sales_order_charges(quotation, sales_order):
	"""Baris Charges yang bisa dipakai sebagai baris Sales Order.

	Dipanggil tombol Get Items From > Quotation di Sales Order. Division dan
	Customer sudah dipaksa terisi di form; dicek ulang di sini supaya pemanggilan
	lewat API tidak bisa menarik quotation milik customer/divisi lain.
	"""
	so = frappe.parse_json(sales_order) or {}

	doc = frappe.get_doc("Freight Quotation", quotation)
	doc.check_permission("read")

	if doc.status != "Approved":
		frappe.throw(_("Freight Quotation {0} belum Approved.").format(doc.name))

	if doc.division != so.get("custom_division"):
		frappe.throw(
			_("Freight Quotation {0} untuk Division {1}, bukan {2}.").format(
				doc.name, doc.division, so.get("custom_division") or "-"
			)
		)

	if doc.customer != so.get("customer"):
		frappe.throw(
			_("Freight Quotation {0} untuk Customer {1}, bukan {2}.").format(
				doc.name, doc.customer, so.get("customer") or "-"
			)
		)

	rows = []
	skipped = []
	blocked = []
	used = set()

	for row, pair_row, driver_field in _tiered_pairs(doc):
		used.update({row.idx, pair_row.idx})

		if not row.item:
			skipped.append({"description": row.description, "reason": _("Tanpa Item")})
			continue

		driver = flt(so.get(driver_field))
		if driver <= 0:
			label = frappe.get_meta("Sales Order").get_label(driver_field)
			blocked.append({"description": row.description, "reason": _("Isi {0} dulu").format(_(label))})
			continue

		threshold = flt(row.threshold)
		if driver <= threshold:
			amount = flt(row.unit_price)
			description = row.description
		else:
			amount = (driver - threshold) * flt(pair_row.unit_price) + flt(row.unit_price)
			description = (
				f"{row.description} ({driver:,.0f}-{threshold:,.0f})"
				f" x {flt(pair_row.unit_price):,.0f} + {flt(row.unit_price):,.0f}"
			)

		rows.append(_charge_row(row, description, amount))

	for row in doc.charges:
		if row.idx in used:
			continue

		if row.at_cost:
			skipped.append({"description": row.description, "reason": _("At Cost")})
			continue

		if not flt(row.unit_price):
			skipped.append({"description": row.description, "reason": _("Tanpa tarif")})
			continue

		if not row.item:
			skipped.append({"description": row.description, "reason": _("Tanpa Item")})
			continue

		rows.append(_charge_row(row, row.description, flt(row.unit_price)))

	rows.sort(key=lambda r: r["idx"])
	_fill_item_details(rows, skipped)

	return {"rows": rows, "skipped": skipped + blocked}


def _tiered_pairs(doc):
	"""(baris Minimum, baris Above, field pemicu) untuk charge bertingkat divisi ini."""
	by_charge_type = {}
	for row in doc.charges:
		if row.charge_type:
			by_charge_type.setdefault(row.charge_type, row)

	pairs = []
	for min_type, above_type, driver_field in TIERED_CHARGES.get(doc.division, []):
		min_row = by_charge_type.get(min_type)
		above_row = by_charge_type.get(above_type)
		if min_row and above_row:
			pairs.append((min_row, above_row, driver_field))

	return pairs


def _charge_row(row, description, amount):
	return {
		"key": str(row.idx),
		"idx": row.idx,
		"item_code": row.item,
		"item_name": row.item_name,
		"description": description,
		"rate": flt(amount),
		"currency": row.currency or "IDR",
	}


def _fill_item_details(rows, skipped):
	"""Ambil item_name, UOM dan flag pajak dari Item master, seperti baris yang
	ditambah lewat grid. Item yang sudah tidak ada dibuang dari pilihan."""
	item_codes = list({row["item_code"] for row in rows})
	if not item_codes:
		return

	items = {
		item.name: item
		for item in frappe.get_all(
			"Item",
			filters={"name": ("in", item_codes)},
			fields=["name", "item_name", "stock_uom", "custom_taxable", "custom_reimbust"],
		)
	}

	for row in list(rows):
		item = items.get(row["item_code"])
		if not item:
			rows.remove(row)
			skipped.append({
				"description": row["description"],
				"reason": _("Item {0} tidak ada").format(row["item_code"]),
			})
			continue

		row["item_name"] = item.item_name
		row["uom"] = item.stock_uom or "Unit"
		row["taxable"] = cint(item.custom_taxable)
		row["reimbust"] = cint(item.custom_reimbust)
