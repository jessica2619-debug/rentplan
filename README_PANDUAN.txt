PANDUAN INSTALASI RENTPLAN
==========================

1. Ekstrak ZIP ke C:\penyewaan-kendaraan
   Pastikan app.py berada langsung di C:\penyewaan-kendaraan\app.py

2. Database yang dipakai adalah penyewaan_kendaraan.
   Aplikasi TIDAK membuat atau menghapus database. Data proyek dan aktivitas
   yang sudah ada akan dibaca dari database tersebut.

3. Pengaturan koneksi ada di app.py, bagian DB_CONFIG:
   host=localhost, user=root, password kosong, port=3306.
   Jika akun MySQL Anda memakai password, ubah nilai password di sana.

4. Jalankan XAMPP Control Panel dan Start MySQL.
   Apache tidak wajib untuk aplikasi Flask.

5. Buka PowerShell:
   cd C:\penyewaan-kendaraan
   .\venv\Scripts\Activate.ps1
   Jika folder venv belum ada:
   py -m venv venv
   .\venv\Scripts\Activate.ps1

6. Instal dependensi:
   pip install -r requirements.txt

7. Jalankan:
   python app.py

8. Buka browser:
   http://127.0.0.1:5001

Menu: Dashboard, Proyek, Aktivitas, CPM, PERT, Jaringan AON, Gantt,
Simulasi, dan Laporan.

CATATAN:
- Aplikasi menggunakan proyek dengan ID terkecil pada tabel projects.
- Perhitungan CPM menggunakan duration_cpm.
- PERT: TE=(a+4m+b)/6 dan varians=((b-a)/6)^2.
- Simpangan baku proyek adalah akar jumlah varians pada jalur kritis PERT.
- Peluang target menggunakan pendekatan distribusi normal.
- Hari ke-0 dianggap awal proyek.
- Tambah aktivitas melalui menu Aktivitas; predecessor aktivitas baru
  tetap perlu dibuat pada activity_dependencies.
- Simulasi mengubah durasi dalam salinan data, menyimpan hasil ke tabel
  simulation_scenarios dan simulation_results, tanpa mengubah data asli.


REVISI SIMULASI KETERLAMBATAN
=============================
Halaman Simulasi sekarang memakai tambahan keterlambatan (hari) pada aktivitas terpilih.
Setelah tombol Jalankan Simulasi ditekan, aplikasi menampilkan perbandingan sebelum dan
sesudah untuk:
- Durasi proyek dan jalur kritis CPM (termasuk jika ada lebih dari satu jalur kritis).
- Tabel perhitungan CPM lengkap: ES, EF, LS, LF, slack, dan status.
- Perhitungan PERT: a, m, b, TE, varians, slack, status, durasi harapan,
  varians proyek, simpangan baku, dan peluang selesai sesuai target.
- Diagram AON SVG sebelum dan sesudah; aktivitas kritis berwarna merah.
- Gantt Chart sebelum dan sesudah.

Asumsi simulasi PERT:
Tambahan keterlambatan ditambahkan pada estimasi optimistis (a), paling mungkin (m),
dan pesimistis (b) untuk aktivitas yang dipilih. Ini merupakan asumsi simulasi agar
dampak keterlambatan ikut terlihat pada analisis PERT. Data aktivitas asli di database
tidak diubah; skenario hanya disimpan sebagai riwayat simulasi.

Cara menerapkan revisi:
1. Ekstrak ZIP revisi ke C:\ (folder penyewaan-kendaraan akan ditimpa dengan file revisi).
2. Jangan hapus database MySQL penyewaan_kendaraan.
3. Jalankan aplikasi seperti biasa dari PowerShell:
   cd C:\penyewaan-kendaraan
   .\venv\Scripts\python.exe app.py
4. Buka http://127.0.0.1:5001 lalu masuk ke menu Simulasi.
