# Agent Instructions

For every task in this repository, always invoke and follow the skill:

- `frappe-erpnext-engineering-assistant:frappe-erpnext-engineering-assistant`

This applies to all code changes, reviews, debugging, migrations, and operational guidance for the Frappe/ERPNext custom app `tbs_indoprostime`.

## Rules

1. **Jangan Over Engineering** — Keep solutions simple; avoid unnecessary abstraction, layers, or cleverness.
2. **Jika Ragu Harus Tanya, Jangan Asumsi Sendiri** — Ask when something is unclear, missing, or could affect behavior; do not silently assume.
3. **Tidak Boleh Menghapus Database Tanpa Disuruh** — Never drop, truncate, or delete data unless explicitly requested and approved.
4. **Untuk Perubahan Besar, Selalu Backup File Lama Nya** — For large changes, preserve the original files or state before overwriting.
5. **Jangan Jalankan `bench` Sendiri** — Jangan pernah menjalankan `bench build`, `bench restart`,
   `bench migrate`, `clear-cache`, atau perintah bench lain yang mengubah state. Cukup tulis
   perintahnya, user yang menjalankan.
6. **Jangan Menghapus Apa Pun Tanpa Konfirmasi** — Tidak boleh menghapus berkas, record,
   DocType, tabel, branch, atau commit tanpa izin eksplisit lebih dulu. Termasuk **hapus
   tidak langsung**: kalau sebuah perintah bisa menghapus sesuatu sebagai efek samping,
   sebutkan risikonya sebelum menyuruh user menjalankannya. Contoh nyata: `bench migrate`
   menjalankan `remove_orphan_doctypes()`, yang menghapus record DocType mana pun yang
   `get_controller()`-nya melempar ImportError — satu impor salah pernah membuat DocType
   Temporary Receipt dan Payment Voucher terhapus.
7. **Verifikasi Impor, Bukan Cuma Syntax** — `python3 -m py_compile` tidak me-resolve impor,
   jadi lolosnya tidak membuktikan apa-apa. Setiap impor internal baru harus dicek berkas
   tujuannya benar-benar ada. Perhatikan app ini punya `utils/` dan `overrides/` di dua
   level: `tbs_indoprostime.utils.*` (audit_log, print_log) dan
   `tbs_indoprostime.tbs_indoprostime.utils.*` (accounting, clearing, purchase_invoice,
   sales_tax).
