# Copyright (c) 2027, Team ERP and Contributors
# For license information, please see license.txt

"""Contoh Cash Advance + Cash Advance Settlement untuk pengujian.

Bukan hasil impor FoxPro: `adv_hdr.DBF` tidak ada di Data_IPT sama sekali dan
semua baris cashOUT_hdr bertipe 'P', jadi tidak ada data asal yang bisa
dipetakan. Data di sini sintetis, dibuat supaya tiga jalur di controller
Cash Advance Settlement punya contoh nyata:

    unsettled      disubmit, belum ada settlement
    partly         satu settlement sebagian, advance masih terbuka
    overspend      biaya melebihi advance, ditutup lewat kas (close_advance)

Kasus "sisa lebih lalu ditutup" sudah diwakili CA-2026-00001 yang dibuat
manual, jadi tidak diulang di sini.

Pakai:

    cd /home/erpkeytech/cargo
    bench --site indoprostime execute tbs_indoprostime.cash_advance_sample.run
    bench --site indoprostime execute tbs_indoprostime.cash_advance_sample.run --kwargs "{'dry_run': True}"
"""

import frappe
from frappe.utils import flt, today

COMPANY = "Indo Prostime Transport"
ADVANCE_ACCOUNT = "110.21.010 - CASH ADVANCE OPERATIONAL (IDR) - IPT"
CASH_ACCOUNT = "110.10.030 - CASH OPERATIONAL (IDR) - IPT"
EXPENSE_ACCOUNT = "590.10.030 - OTHER EXPENSES - IPT"
COST_CENTER = "AIR COURIER SERVICE - IPT"

SAMPLES = [
	{
		"key": "unsettled",
		"purpose": "Uang muka operasional gudang",
		"employee_number": "CGK",
		"branch": "Jakarta",
		"remarks": "[Sample cash_advance_sample.unsettled] Belum ada pertanggungjawaban.",
		"items": [
			("Sewa forklift", 500000),
			("Upah buruh muat", 750000),
		],
		"settlements": [],
	},
	{
		"key": "partly",
		"purpose": "Uang muka pengurusan dokumen",
		"employee_number": "YAT",
		"branch": "Jakarta",
		"remarks": "[Sample cash_advance_sample.partly] Settlement sebagian, advance masih terbuka.",
		"items": [
			("Materai dan fotokopi", 200000),
			("Ongkos kurir dokumen", 300000),
			("Parkir dan tol", 150000),
		],
		"settlements": [
			{
				"close_advance": 0,
				"remarks": "Pertanggungjawaban tahap 1",
				"items": [
					("Materai dan fotokopi", 185000),
					("Ongkos kurir dokumen", 120000),
				],
			},
		],
	},
	{
		"key": "overspend",
		"purpose": "Uang muka perjalanan dinas Surabaya",
		"employee_number": "GPR",
		"branch": "Surabaya",
		"remarks": "[Sample cash_advance_sample.overspend] Biaya melebihi advance, ditutup lewat kas.",
		"items": [
			("Tiket dan penginapan", 1500000),
			("Transport lokal", 400000),
		],
		"settlements": [
			{
				"close_advance": 1,
				"remarks": "Pertanggungjawaban penuh, kekurangan dibayar kas",
				"items": [
					("Tiket dan penginapan", 1750000),
					("Transport lokal", 395000),
				],
			},
		],
	},
]


def employee_by_code(code):
	"""Employee dengan kode staff FoxPro tertentu (Employee.employee_number)."""
	name = frappe.db.get_value("Employee", {"employee_number": code}, "name")
	if not name:
		frappe.throw(f"Employee dengan Employee Number {code} tidak ada")
	return name


def already_loaded(key):
	return frappe.db.exists(
		"Cash Advance", {"remarks": ("like", f"%cash_advance_sample.{key}%"), "docstatus": ("!=", 2)}
	)


def build_advance(sample, log):
	advance = frappe.new_doc("Cash Advance")
	advance.naming_series = "CA-.YYYY.-.#####"
	advance.posting_date = today()
	advance.company = COMPANY
	advance.purpose = sample["purpose"]
	advance.employee = employee_by_code(sample["employee_number"])
	advance.branch = sample["branch"]
	advance.currency = "IDR"
	advance.conversion_rate = 1
	advance.cost_center = COST_CENTER
	advance.advance_account = ADVANCE_ACCOUNT
	advance.cash_account = CASH_ACCOUNT
	advance.remarks = sample["remarks"]

	for description, amount in sample["items"]:
		advance.append("items", {"description": description, "amount": amount})

	log.append(
		f"  {sample['key']}: {sample['employee_number']} "
		f"{len(sample['items'])} baris, total {flt(sum(a for _, a in sample['items'])):,.0f}"
	)
	return advance


def build_settlement(advance, spec):
	settlement = frappe.new_doc("Cash Advance Settlement")
	settlement.naming_series = "CAS-.YYYY.-.#####"
	settlement.posting_date = today()
	settlement.cash_advance = advance.name
	settlement.conversion_rate = 1
	settlement.close_advance = spec["close_advance"]
	settlement.remarks = spec["remarks"]
	if spec["close_advance"]:
		settlement.cash_account = CASH_ACCOUNT

	# ca_detail menunjuk baris rencana, supaya Settled per baris ikut terisi
	detail_by_description = {row.description: row.name for row in advance.items}
	for description, amount in spec["items"]:
		settlement.append(
			"items",
			{
				"expense_account": EXPENSE_ACCOUNT,
				"description": description,
				"amount": amount,
				"ca_detail": detail_by_description.get(description),
			},
		)
	return settlement


def run(dry_run=False):
	log = ["Sample Cash Advance:"]
	created, skipped = [], []

	for sample in SAMPLES:
		if already_loaded(sample["key"]):
			skipped.append(sample["key"])
			log.append(f"  {sample['key']}: sudah ada, dilewati")
			continue

		savepoint = f"ca_{sample['key']}"
		frappe.db.savepoint(savepoint)
		try:
			advance = build_advance(sample, log)
			if dry_run:
				continue

			advance.insert()
			advance.submit()
			for spec in sample["settlements"]:
				settlement = build_settlement(advance, spec)
				settlement.insert()
				settlement.submit()
				log.append(
					f"    {settlement.name}: settled {flt(settlement.total_settled):,.0f}, "
					f"sisa {flt(settlement.remaining_amount):,.0f}"
					f"{', close' if settlement.close_advance else ''}"
				)

			status = frappe.db.get_value("Cash Advance", advance.name, "status")
			log.append(f"    {advance.name}: status {status}")
			created.append(advance.name)
		except Exception as exc:
			frappe.db.rollback(save_point=savepoint)
			log.append(f"  {sample['key']}: GAGAL - {exc}")

	print("\n".join(log))
	print(f"\nDibuat: {len(created)} | Dilewati: {len(skipped)}")
	return {"created": created, "skipped": skipped}
