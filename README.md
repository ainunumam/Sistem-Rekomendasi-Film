# Sistem Rekomendasi Film (Content-Based Filtering)

Web Flask + MySQL untuk skripsi, disesuaikan dengan proposal BAB III: lima atribut film
(genre, sinopsis, sutradara, aktor, negara), TF-IDF, Cosine Similarity, profil preferensi
dari tiga sumber, dan evaluasi Precision@K. Data film diambil dari TMDb API dan disimpan di
MySQL karena IDF harus dihitung atas seluruh korpus sekaligus.

## Cara menjalankan

1. Pasang Python 3.10+ dan MySQL/MariaDB (nyalakan servernya), lalu:

   ```
   python -m venv .venv
   .venv\Scripts\activate          (Windows)   |   source .venv/bin/activate   (Linux/Mac)
   pip install -r requirements.txt
   ```

2. Salin `.env.example` menjadi `.env`, isi `TMDB_TOKEN` (API Read Access Token TMDb),
   `DB_USER`, `DB_PASSWORD`. Jangan unggah `.env` ke GitHub (sudah ada di `.gitignore`).

3. Buat database dan tabel, lalu akun admin:

   ```
   flask --app app init-db
   flask --app app create-admin
   ```

4. Isi data film, pilih salah satu:
   - Lewat web: masuk dengan akun admin, buka Kelola Film, isi tahun, jumlah halaman, target, lalu Mulai sinkronisasi.
   - Lewat terminal: `flask --app app sync-tmdb --max-halaman 10 --target 100` (uji kecil dulu).
   - Tanpa internet: `flask --app app import-csv data/dataset_film_2024_5_atribut.csv` (1.640 film, sama dengan BAB III).

5. Jalankan: `flask --app app run` lalu buka http://127.0.0.1:5000

Database lama dari versi sebelumnya (tabel `films`, `users`) tidak dipakai lagi. Pakai `DB_NAME` baru atau hapus database lamanya.

## Alur pengguna (sesuai wireframe proposal)

Registrasi (kata sandi min. 8 karakter + konfirmasi) -> Login -> **Onboarding** (nilai minimal 5 film dengan Suka/Tidak)
-> **Beranda** (rekomendasi + film populer, tombol Suka/Tidak di tiap kartu) -> **Cari Film** (judul, genre, negara, tahun)
-> **Detail film** (rating 1-5, Suka/Tidak, film serupa) -> **Riwayat**. Menu tambahan untuk penelitian:
**Perhitungan** (rumus lalu hasil, langkah demi langkah) dan **Evaluasi** (Precision@K).

Admin (masuk dengan email admin): dasbor, kelola film (sinkronisasi TMDb, cari, hapus), kelola pengguna (lihat, hapus), rekap evaluasi.

## Rumus (proposal 3.4)

- TF = jumlah kemunculan kata; IDF = log10(N / df); W = TF x IDF; N = jumlah film di database.
- Dokumen film = gabungan lima atribut. Nama dipecah per kata, huruf kecil, stopword bahasa Inggris dibuang.
- `P_u = 0,5 x V_suka + 0,3 x V_rating + 0,2 x V_tonton` (bisa diubah lewat ALPHA/BETA/GAMMA di `.env`).
- `cos(P_u, D) = P_u . D / (|P_u| x |D|)`; film yang menjadi sumber profil tidak direkomendasikan.
- `Precision@K = jumlah film relevan / K`; relevan = pengguna memberi rating 4 atau 5 pada film rekomendasi.

Hal yang tidak ditentukan proposal dan kuputuskan di kode (jelaskan di BAB IV bila dipakai):
- `V_suka` dan `V_tonton` = rata-rata vektor W; `V_rating` = rata-rata berbobot rating (sum R x W / sum R) khusus rating >= 4.
- Film "Tidak" tidak masuk profil (rumus tidak punya suku negatif), hanya disembunyikan dari rekomendasi.
- Riwayat tontonan = film yang detailnya pernah dibuka (satu baris per film).
- Evaluasi membekukan K film teratas saat dimulai, agar daftarnya tetap sama walau profil berubah saat kamu memberi rating.

## Pengujian

`python -m unittest discover -s tests -v` memastikan hasil kode sama dengan angka di proposal:
df, TF-IDF Bitconned, dot product 23,449755, norma 15,599931 / 16,154948, cosine 0,093049, dan
contoh profil (comedy 0,66; action 0,56; horror 0,38).

## Batasan

- Sinkronisasi dengan TMDb API belum diuji terhadap server TMDb sungguhan. Coba dulu dengan `--target 100`.
- Kelola film hanya mendukung sinkronisasi, cari, dan hapus (tanpa edit manual).
- Model TF-IDF disimpan di memori proses dan dibangun ulang saat jumlah film berubah. Cukup untuk ribuan film.
- Untuk produksi gunakan Gunicorn/WSGI, bukan `flask run`, dan ganti `SECRET_KEY`.
