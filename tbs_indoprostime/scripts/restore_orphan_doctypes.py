# Copyright (c) 2026, Team ERP and contributors
# For license information, please see license.txt

"""Pulihkan DocType yang dihapus `remove_orphan_doctypes()` saat bench migrate.

Saat migrate, frappe memanggil `get_controller()` untuk setiap DocType standar. Yang
melempar ImportError dianggap orphan lalu record DocType-nya dihapus
(frappe/model/sync.py). Tabel datanya TIDAK di-drop, jadi isi `tab<DocType>` masih utuh
dan record-nya tinggal di-import ulang dari file JSON di app.

Script ini mencari DocType yang file JSON-nya ada di app tapi record-nya hilang dari
`tabDocType`, lalu meng-import ulang. DocType yang controller-nya masih gagal di-import
TIDAK dipulihkan — kalau dipaksa, migrate berikutnya akan menghapusnya lagi; perbaiki
dulu impornya.

Jalankan:
	# 1. periksa dulu, tidak mengubah apa pun
	bench --site <site> execute tbs_indoprostime.scripts.restore_orphan_doctypes.run --kwargs "{'dry_run': True}"

	# 2. pulihkan
	bench --site <site> execute tbs_indoprostime.scripts.restore_orphan_doctypes.run

	# batasi ke DocType tertentu
	bench --site <site> execute tbs_indoprostime.scripts.restore_orphan_doctypes.run \
		--kwargs "{'doctypes': ['Temporary Receipt', 'Payment Voucher']}"

Sesudah pulih: bench --site <site> clear-cache && bench restart
"""

import importlib
import json
import os

import frappe

SKIP_DIRS = {".git", "__pycache__", "node_modules", "dist", "public"}


def run(doctypes=None, dry_run=False):
	"""Import ulang record DocType yang file JSON-nya ada tapi record-nya hilang."""
	if isinstance(doctypes, str):
		doctypes = [doctypes]
	wanted = set(doctypes) if doctypes else None

	missing = []
	for info in _iter_doctype_files():
		if wanted and info.name not in wanted:
			continue
		if frappe.db.exists("DocType", info.name):
			continue
		missing.append(info)

	if wanted:
		found = {d.name for d in missing}
		for name in sorted(wanted - found):
			if frappe.db.exists("DocType", name):
				print(f"- {name}: record DocType masih ada, tidak perlu dipulihkan")
			else:
				print(f"- {name}: file JSON tidak ditemukan di app mana pun, dilewati")

	if not missing:
		print("Tidak ada DocType yang perlu dipulihkan.")
		return

	print(f"\n{len(missing)} DocType hilang dari tabDocType:\n")
	restored, blocked = [], []

	for info in sorted(missing, key=lambda d: d.name):
		rows = _row_count(info.name)
		rows_text = "tabel tidak ada" if rows is None else f"{rows} baris"
		error = _controller_error(info)

		if error:
			blocked.append((info.name, error))
			print(f"  [GAGAL]  {info.name} ({rows_text}) -> controller error: {error}")
			continue

		if dry_run:
			print(f"  [DRY]    {info.name} ({rows_text}) <- {info.json_path}")
			continue

		frappe.reload_doc(frappe.scrub(info.module), "doctype", frappe.scrub(info.name), force=True)
		restored.append(info.name)
		print(f"  [PULIH]  {info.name} ({rows_text}) <- {info.json_path}")

	if restored:
		frappe.db.commit()
		frappe.clear_cache()

	print("\nRingkasan:")
	print(f"  dipulihkan : {len(restored)}")
	print(f"  dilewati   : {len(blocked)} (controller masih error)")
	if dry_run:
		print("  mode dry_run, tidak ada perubahan yang disimpan")

	if blocked:
		print("\nPerbaiki impor berikut dulu, baru jalankan ulang script ini:")
		for name, error in blocked:
			print(f"  - {name}: {error}")
	elif restored:
		print("\nLanjutkan dengan: bench --site <site> clear-cache && bench restart")


def _iter_doctype_files():
	"""Semua file definisi DocType milik app yang terpasang di site ini."""
	for app in frappe.get_installed_apps():
		app_path = frappe.get_app_path(app)
		apps_dir = os.path.dirname(app_path)
		for root, dirs, _files in os.walk(app_path):
			dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
			if os.path.basename(os.path.dirname(root)) != "doctype":
				continue
			folder = os.path.basename(root)
			json_path = os.path.join(root, folder + ".json")
			if not os.path.exists(json_path):
				continue
			with open(json_path) as f:
				data = json.load(f)
			if data.get("doctype") != "DocType" or not data.get("name"):
				continue
			yield frappe._dict(
				name=data["name"],
				module=data.get("module"),
				app=app,
				folder=root,
				json_path=json_path,
				controller=os.path.relpath(os.path.join(root, folder + ".py"), apps_dir)
				.replace(os.sep, ".")
				.removesuffix(".py"),
			)


def _row_count(doctype):
	"""Jumlah baris di tab<DocType>, atau None kalau tabelnya memang tidak ada.

	Pakai SQL langsung, bukan `frappe.db.count`: record DocType-nya belum ada sehingga
	get_meta() akan gagal. Nama tabel tidak bisa jadi parameter, jadi nama yang
	mengandung backtick ditolak — namanya sendiri berasal dari file JSON di app.
	"""
	if "`" in doctype or not frappe.db.table_exists(doctype):
		return None
	return frappe.db.sql(f"SELECT COUNT(*) FROM `tab{doctype}`")[0][0]


def _controller_error(info):
	"""Pesan error kalau controller DocType ini tidak bisa di-import, selain itu None.

	Dipulihkan hanya kalau impornya bersih. Kalau masih error, migrate berikutnya akan
	menghapus record-nya lagi.
	"""
	if not info.module:
		return "field 'module' kosong di file JSON"
	if not os.path.exists(os.path.join(info.folder, os.path.basename(info.folder) + ".py")):
		return "file controller .py tidak ada"
	try:
		importlib.import_module(info.controller)
	except ImportError as e:
		return f"{type(e).__name__}: {e}"
	return None
