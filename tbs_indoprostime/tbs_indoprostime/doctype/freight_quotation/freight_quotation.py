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
