"""Uji integrasi rute Flask (tanpa koneksi MySQL, memakai mock pada lapisan db)."""
import datetime
import os
import sys
import unittest
from unittest.mock import patch
from werkzeug.security import generate_password_hash

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import app as web  # noqa: E402

_HASH_UJI = generate_password_hash("sandi1234")


CONTOH_FILM = [
    {
        "id_film": 1, "id_tmdb": 101, "judul": "Dune: Part Two", "tahun_rilis": 2024,
        "genre": "Action | Science Fiction", "sinopsis": "Paul Atreides joins the Fremen.",
        "sutradara": "Denis Villeneuve", "aktor": "Timothee Chalamet | Zendaya",
        "negara": "United States of America", "poster_path": "/dune2.jpg", "popularitas": 95.0,
    },
    {
        "id_film": 2, "id_tmdb": 102, "judul": "Interstellar", "tahun_rilis": 2014,
        "genre": "Adventure | Science Fiction", "sinopsis": "A team travels through a wormhole in space.",
        "sutradara": "Christopher Nolan", "aktor": "Matthew McConaughey | Anne Hathaway",
        "negara": "United States of America", "poster_path": "/inter.jpg", "popularitas": 90.0,
    },
    {
        "id_film": 3, "id_tmdb": 103, "judul": "Blade Runner 2049", "tahun_rilis": 2017,
        "genre": "Science Fiction | Thriller", "sinopsis": "Young Blade Runner uncovers a secret.",
        "sutradara": "Denis Villeneuve", "aktor": "Ryan Gosling | Harrison Ford",
        "negara": "United States of America", "poster_path": "/br2049.jpg", "popularitas": 85.0,
    },
]


def _mock_ambil(sql, args=(), satu=False):
    s = " ".join(sql.split())
    if "FROM pengguna WHERE id_pengguna=%s" in s:
        uid = args[0]
        tgl = datetime.datetime(2026, 12, 1, 9, 0)
        if uid == 99:
            return {"id_pengguna": 99, "nama": "Admin", "email": "admin@test.id", "kata_sandi": _HASH_UJI, "peran": "admin", "onboarding_selesai": 1, "foto_profil": None, "tanggal_daftar": tgl}
        if uid == 2:
            return {"id_pengguna": 2, "nama": "Baru", "email": "baru@test.id", "kata_sandi": _HASH_UJI, "peran": "pengguna", "onboarding_selesai": 0, "foto_profil": None, "tanggal_daftar": tgl}
        return {"id_pengguna": 1, "nama": "Ainun", "email": "ainun@test.id", "kata_sandi": _HASH_UJI, "peran": "pengguna", "onboarding_selesai": 1, "foto_profil": None, "tanggal_daftar": tgl}
    if s == "SELECT COUNT(*) AS n FROM film":
        return {"n": len(CONTOH_FILM)}
    if s == "SELECT * FROM film":
        return CONTOH_FILM
    if "FROM film WHERE id_film=%s" in s:
        return next((f for f in CONTOH_FILM if f["id_film"] == args[0]), None)
    if "FROM film WHERE id_film IN" in s:
        ids = set(args)
        return [f for f in CONTOH_FILM if f["id_film"] in ids]
    if "SELECT poster_path FROM film" in s:
        return [{"poster_path": f["poster_path"]} for f in CONTOH_FILM]
    if "SELECT COUNT(*) AS n FROM film WHERE" in s:
        return {"n": len(CONTOH_FILM)}
    if "FROM film WHERE" in s and "ORDER BY" in s:
        return CONTOH_FILM
    if "FROM preferensi_suka" in s and "SUM(suka=1" in s:
        return {"suka": 4, "tidak": 1, "onboarding": 5}
    if "COUNT(*) AS n FROM rating" in s:
        return {"n": 12}
    if "FROM preferensi_suka ps JOIN film f" in s:
        return [{
            "id_film": 1, "judul": "Dune: Part Two", "tahun_rilis": 2024,
            "genre": "Action | Science Fiction", "poster_path": "/dune2.jpg",
            "suka": 1, "sumber": "onboarding", "waktu": datetime.datetime(2026, 12, 1, 9, 15),
        }]
    if "FROM rating r JOIN film f" in s:
        return [{
            "id_film": 1, "judul": "Dune: Part Two", "tahun_rilis": 2024,
            "genre": "Action | Science Fiction", "poster_path": "/dune2.jpg",
            "nilai_rating": 5, "waktu": datetime.datetime(2026, 12, 1, 9, 20),
        }]
    if "FROM riwayat_tontonan h JOIN film f" in s and "h.waktu_akses AS waktu" in s:
        return [{
            "id_film": 1, "judul": "Dune: Part Two", "tahun_rilis": 2024,
            "genre": "Action | Science Fiction", "poster_path": "/dune2.jpg",
            "waktu": datetime.datetime(2026, 12, 1, 10, 0),
        }]
    if "FROM preferensi_suka WHERE id_pengguna=%s AND suka=1" in s:
        return {"id_film": 1}
    if "FROM preferensi_suka WHERE id_pengguna=%s" in s:
        return [{"id_film": 1, "suka": 1}]
    if "FROM rating WHERE id_pengguna=%s" in s:
        return [{"id_film": 1, "nilai_rating": 5}]
    if "SELECT id_film FROM riwayat_tontonan WHERE id_pengguna=%s" in s:
        return [{"id_film": 1}]
    if "FROM riwayat_tontonan h JOIN film f" in s:
        if "COUNT" in s:
            return {"n": 1}
        return [{
            "id_film": 1, "judul": "Dune: Part Two", "tahun_rilis": 2024,
            "genre": "Action | Science Fiction", "poster_path": "/dune2.jpg",
            "waktu_akses": datetime.datetime(2026, 12, 1, 10, 0), "nilai_rating": 5,
        }]
    if "SELECT COUNT(*) AS n FROM riwayat_tontonan" in s:
        return {"n": 1}
    if "FROM preferensi_suka" in s and "SUM(suka=1" in s:
        return {"suka": 4, "tidak": 1}
    if "AVG(nilai_precision)" in s:
        return {"rata": 0.8}
    if "COUNT(*) AS n FROM pengguna" in s:
        return {"n": 5}
    if "COUNT(*) AS n FROM rating" in s:
        return {"n": 12}
    if "COUNT(*) AS n FROM evaluasi" in s:
        return {"n": 3}
    if "FROM pengguna WHERE peran='pengguna'" in s:
        return [{"id_pengguna": 1, "nama": "Ainun", "email": "ainun@test.id"}]
    if "FROM evaluasi WHERE id_pengguna=%s AND k=%s AND selesai=0" in s:
        return {"id_evaluasi": 10, "id_pengguna": 1, "k": 5, "detail": '[{"id_film": 2, "judul": "Interstellar", "skor": 0.5}]'}
    if "FROM evaluasi WHERE id_evaluasi=%s AND selesai=0" in s:
        return {"id_evaluasi": 10, "id_pengguna": 1, "k": 5, "detail": '[{"id_film": 2, "judul": "Interstellar", "skor": 0.5}]'}
    if "FROM pengguna p ORDER BY" in s:
        return [{
            "id_pengguna": 1, "nama": "Ainun", "email": "ainun@test.id",
            "peran": "pengguna", "onboarding_selesai": 1,
            "tanggal_daftar": datetime.datetime(2026, 12, 1, 9, 0),
            "jumlah_rating": 3, "jumlah_riwayat": 2, "jumlah_onboarding": 5,
            "jumlah_suka": 4, "jumlah_tidak": 1,
        }]
    if "FROM preferensi_suka ps JOIN pengguna p" in s:
        return [{
            "id_pengguna": 1, "id_film": 1, "suka": 1,
            "tanggal": datetime.datetime(2026, 12, 1, 9, 15),
            "nama_pengguna": "Ainun", "email": "ainun@test.id",
            "judul": "Dune: Part Two", "tahun_rilis": 2024,
            "genre": "Action | Science Fiction",
        }]
    if "FROM penilaian_web pw JOIN pengguna p" in s:
        return [{
            "id_penilaian": 1, "id_pengguna": 1, "rating": 5,
            "ulasan": "Rekomendasi akurat dan tampilan rapi.",
            "tanggal": datetime.datetime(2026, 12, 7, 17, 0),
            "nama": "Ainun", "foto_profil": None,
        }]
    return None if satu else []


class UjiRuteFlask(unittest.TestCase):
    def setUp(self):
        web.app.config["TESTING"] = True
        web.buang_cache()
        self.client = web.app.test_client()
        self.p_ambil = patch("db.ambil", side_effect=_mock_ambil)
        self.p_jalankan = patch("db.jalankan", return_value=1)
        self.p_ambil.start()
        self.p_jalankan.start()

    def tearDown(self):
        self.p_ambil.stop()
        self.p_jalankan.stop()
        web.buang_cache()

    def _login_session(self, uid):
        with self.client.session_transaction() as sess:
            sess["uid"] = uid
            sess["csrf"] = "token-uji"

    def test_tamu_diarahkan_ke_masuk(self):
        for rute in ("/", "/cari", "/riwayat", "/admin"):
            r = self.client.get(rute)
            self.assertEqual(r.status_code, 302)
            self.assertIn("/masuk", r.headers["Location"])

    def test_halaman_masuk_tanpa_navbar_menu(self):
        r = self.client.get("/masuk")
        self.assertEqual(r.status_code, 200)
        html = r.get_data(as_text=True)
        self.assertNotIn("Masuk sebagai Admin", html)
        self.assertNotIn("Cari Film", html)

    def test_login_admin_otomatis_dari_email(self):
        from werkzeug.security import generate_password_hash
        with self.client.session_transaction() as sess:
            sess["csrf"] = "token-uji"
        admin_row = {
            "id_pengguna": 99, "nama": "Admin", "email": "admin@test.id",
            "kata_sandi": generate_password_hash("rahasia123"),
            "peran": "admin", "onboarding_selesai": 1,
        }
        with patch("db.ambil", return_value=admin_row):
            r = self.client.post("/masuk", data={
                "csrf_token": "token-uji", "email": "admin@test.id", "sandi": "rahasia123",
            })
        self.assertEqual(r.status_code, 302)
        self.assertEqual(r.headers["Location"], "/admin")

    def test_masuk_redirect_jika_sudah_login(self):
        self._login_session(1)
        r = self.client.get("/masuk")
        self.assertEqual(r.status_code, 302)
        self.assertEqual(r.headers["Location"], "/")

    def test_wajib_onboarding_sebelum_beranda(self):
        self._login_session(2)
        r = self.client.get("/")
        self.assertEqual(r.status_code, 302)
        self.assertIn("/onboarding", r.headers["Location"])

    def test_beranda_cari_riwayat_detail_pengguna(self):
        self._login_session(1)
        beranda = self.client.get("/")
        self.assertEqual(beranda.status_code, 200)
        b_html = beranda.get_data(as_text=True)
        self.assertIn("Rekomendasi untukmu", b_html)
        self.assertIn("grid-geser", b_html)
        self.assertNotIn("Karena Kamu Menyukai", b_html)
        self.assertNotIn('class="skor-kecil"', b_html)
        self.assertNotIn('class="skor-gelap"', b_html)

        cari = self.client.get("/cari?urut=terbaru")
        self.assertEqual(cari.status_code, 200)
        c_html = cari.get_data(as_text=True)
        self.assertIn("Cari Film", c_html)
        self.assertNotIn('name="pilihan"', c_html)

        riwayat = self.client.get("/riwayat")
        self.assertEqual(riwayat.status_code, 200)
        r_html = riwayat.get_data(as_text=True)
        self.assertIn("Riwayat Tontonan Anda", r_html)
        self.assertNotIn('name="rating"', r_html)

        detail = self.client.get("/film/1")
        self.assertEqual(detail.status_code, 200)
        d_html = detail.get_data(as_text=True)
        self.assertIn("Beri Rating Anda:", d_html)
        self.assertNotIn('name="pilihan"', d_html)
        self.assertIn("https://www.themoviedb.org/movie/101/watch", d_html)
        self.assertIn("https://www.youtube.com/results?search_query=Dune%3A+Part+Two+2024+trailer", d_html)
        self.assertNotIn('class="seksi-pemeran"', d_html)
        self.assertNotIn("Cosine:", d_html)
        self.assertNotIn('class="skor-gelap"', d_html)
        self.assertIn("Timothee Chalamet", d_html)

    def test_halaman_galat_404_dan_csrf(self):
        self._login_session(1)
        r404 = self.client.get("/film/99999")
        self.assertEqual(r404.status_code, 404)
        self.assertIn("Halaman tidak ditemukan", r404.get_data(as_text=True))

        r400 = self.client.post("/riwayat/1/hapus", data={})
        self.assertEqual(r400.status_code, 400)

    def test_dasbor_admin_dan_pengguna(self):
        self._login_session(99)
        r_dash = self.client.get("/admin")
        self.assertEqual(r_dash.status_code, 200)
        dash_html = r_dash.get_data(as_text=True)
        self.assertIn("Rasio Kepuasan Suka", dash_html)
        self.assertIn("80.0%", dash_html)
        self.assertIn("Ulasan Website", dash_html)

        r_user = self.client.get("/admin/pengguna")
        self.assertEqual(r_user.status_code, 200)
        u_html = r_user.get_data(as_text=True)
        self.assertIn("Ainun", u_html)
        self.assertIn("Data Pilihan Onboarding", u_html)
        self.assertIn("Dune: Part Two", u_html)

        r_del_item = self.client.post("/admin/pengguna/1/onboarding/1/hapus", data={
            "csrf_token": "token-uji", "filter_pengguna": "1",
        })
        self.assertEqual(r_del_item.status_code, 302)
        self.assertEqual(r_del_item.headers["Location"], "/admin/pengguna?pengguna=1")

        r_del_all = self.client.post("/admin/pengguna/1/onboarding/hapus-semua", data={
            "csrf_token": "token-uji",
        })
        self.assertEqual(r_del_all.status_code, 302)
        self.assertEqual(r_del_all.headers["Location"], "/admin/pengguna")

    def test_beri_suka_mencatat_sumber_detail_vs_onboarding(self):
        self._login_session(1)
        r1 = self.client.post("/film/1/suka", data={"csrf_token": "token-uji", "pilihan": "suka", "next": "/film/1"})
        self.assertEqual(r1.status_code, 302)
        sql_suka_detail = [c.args for c in web.db.jalankan.call_args_list if "preferensi_suka" in c.args[0]][0]
        self.assertEqual(sql_suka_detail[1][-1], "detail")

        web.db.jalankan.reset_mock()
        self._login_session(2)
        r2 = self.client.post("/film/1/suka", data={"csrf_token": "token-uji", "pilihan": "suka", "next": "/onboarding"})
        self.assertEqual(r2.status_code, 302)
        sql_suka_onb = [c.args for c in web.db.jalankan.call_args_list if "preferensi_suka" in c.args[0]][0]
        self.assertEqual(sql_suka_onb[1][-1], "onboarding")

    def test_ambil_tempat_nonton_tmdb(self):
        import tmdb
        tmdb._provider_cache.clear()
        respon_ok = unittest.mock.Mock(status_code=200)
        respon_ok.json.return_value = {
            "results": {
                "ID": {
                    "link": "https://www.themoviedb.org/movie/101/watch?locale=ID",
                    "flatrate": [{"provider_id": 8, "provider_name": "Netflix", "logo_path": "/nf.jpg"}],
                    "rent": [
                        {"provider_id": 8, "provider_name": "Netflix", "logo_path": "/nf.jpg"},
                        {"provider_id": 2, "provider_name": "Apple TV", "logo_path": "/atv.jpg"},
                    ],
                }
            }
        }
        with patch("tmdb.requests.get", return_value=respon_ok):
            hasil = tmdb.ambil_tempat_nonton("token-uji", 101)
        self.assertEqual(hasil["link"], "https://www.themoviedb.org/movie/101/watch?locale=ID")
        self.assertEqual([(p["nama"], p["jenis"]) for p in hasil["providers"]],
                         [("Netflix", "Langganan"), ("Apple TV", "Sewa")])

        tmdb._provider_cache.clear()
        with patch("tmdb.requests.get", side_effect=tmdb.requests.RequestException("offline")):
            fallback = tmdb.ambil_tempat_nonton("token-uji", 102)
        self.assertEqual(fallback["link"], "https://www.themoviedb.org/movie/102/watch")
        self.assertEqual(fallback["providers"], [])

    def test_halaman_tentang_dan_footer(self):
        r_tamu = self.client.get("/tentang")
        self.assertEqual(r_tamu.status_code, 200)
        html_tamu = r_tamu.get_data(as_text=True)
        self.assertIn("Tentang Website", html_tamu)
        self.assertIn("Apa Itu Website Ini?", html_tamu)
        self.assertIn("TMDb API", html_tamu)
        self.assertIn("Penilaian Website", html_tamu)
        self.assertNotIn("Metode Rekomendasi", html_tamu)
        self.assertIn("Rekomendasi akurat dan tampilan rapi.", html_tamu)

        self._login_session(1)
        r_nilai = self.client.post("/tentang", data={
            "csrf_token": "token-uji", "rating": "5", "ulasan": "Sangat membantu mencari film!",
        })
        self.assertEqual(r_nilai.status_code, 302)
        self.assertEqual(r_nilai.headers["Location"], "/tentang#penilaian-web")

        r_beranda = self.client.get("/")
        self.assertEqual(r_beranda.status_code, 200)
        html_beranda = r_beranda.get_data(as_text=True)
        self.assertIn('href="/tentang"', html_beranda)
        self.assertIn('href="/hitung"', html_beranda)
        self.assertNotIn('href="/evaluasi"', html_beranda)

    def test_admin_evaluasi_precision_dan_blokir_pengguna_biasa(self):
        self._login_session(1)
        self.assertEqual(self.client.get("/evaluasi").status_code, 403)

        self._login_session(99)
        r_eval = self.client.get("/admin/evaluasi?pengguna=1")
        self.assertEqual(r_eval.status_code, 200)
        e_html = r_eval.get_data(as_text=True)
        self.assertIn("Uji Evaluasi Pengguna (K = 5)", e_html)
        self.assertIn("Interstellar", e_html)

        r_hitung = self.client.post("/admin/evaluasi/hitung", data={
            "csrf_token": "token-uji", "id_evaluasi": "10", "rating_2": "5",
        })
        self.assertEqual(r_hitung.status_code, 302)
        self.assertEqual(r_hitung.headers["Location"], "/admin/evaluasi?lihat=10")

        # Uji rata-rata per orang (bukan per sesi): user 1 punya 2 sesi (0.0 dan 0.0 -> 0.0), user 2 punya 1 sesi (1.0) -> rata-rata = 0.5000, n = 2 penguji
        sesi_ganda = [
            {"id_evaluasi": 1, "id_pengguna": 1, "nama": "A", "k": 5, "jumlah_relevan": 0, "nilai_precision": 0.0, "tanggal": datetime.datetime(2026, 12, 10, 6, 0)},
            {"id_evaluasi": 2, "id_pengguna": 1, "nama": "A", "k": 5, "jumlah_relevan": 0, "nilai_precision": 0.0, "tanggal": datetime.datetime(2026, 12, 10, 6, 1)},
            {"id_evaluasi": 3, "id_pengguna": 2, "nama": "B", "k": 5, "jumlah_relevan": 5, "nilai_precision": 1.0, "tanggal": datetime.datetime(2026, 12, 10, 6, 2)},
        ]
        with patch("db.ambil", side_effect=lambda sql, args=(), satu=False: (
            sesi_ganda if "FROM evaluasi e JOIN pengguna p" in " ".join(sql.split()) and "ORDER BY e.tanggal DESC" in " ".join(sql.split())
            else _mock_ambil(sql, args, satu)
        )):
            r_recap = self.client.get("/admin/evaluasi")
        recap_html = r_recap.get_data(as_text=True)
        self.assertIn("Jumlah penguji", recap_html)
        self.assertIn("0,5000", recap_html)

    def test_ambil_detail_tambahan_tmdb(self):
        import tmdb
        tmdb._detail_cache.clear()
        respon_ok = unittest.mock.Mock(status_code=200)
        respon_ok.json.return_value = {
            "poster_path": "/poster_baru.jpg",
            "credits": {
                "cast": [
                    {"order": 0, "name": "Tanpa Foto", "character": "Extra", "profile_path": None},
                    {"order": 1, "name": "Timothee Chalamet", "character": "Paul Atreides", "profile_path": "/tim.jpg"},
                ]
            },
            "watch/providers": {
                "results": {
                    "ID": {
                        "link": "https://www.themoviedb.org/movie/101/watch?locale=ID",
                        "flatrate": [{"provider_id": 8, "provider_name": "Netflix", "logo_path": "/nf.jpg"}],
                    }
                }
            },
        }
        with patch("tmdb.requests.get", return_value=respon_ok):
            hasil = tmdb.ambil_detail_tambahan("token-uji", 101)
        self.assertEqual(hasil["poster_path"], "/poster_baru.jpg")
        self.assertEqual(hasil["pemeran"][0]["nama"], "Timothee Chalamet")
        self.assertEqual(hasil["pemeran"][0]["foto"], "https://image.tmdb.org/t/p/w185/tim.jpg")
        self.assertEqual(hasil["pemeran"][1]["nama"], "Tanpa Foto")
        self.assertIsNone(hasil["pemeran"][1]["foto"])
        self.assertEqual(hasil["tempat_nonton"]["providers"][0]["nama"], "Netflix")

    def test_lengkapi_poster_banyak(self):
        import tmdb
        r_ok = unittest.mock.Mock(status_code=200)
        r_ok.json.return_value = {"poster_path": "/p1.jpg", "popularity": 42.5}
        r_404 = unittest.mock.Mock(status_code=404)
        with patch("tmdb.requests.Session.get", side_effect=[r_ok, r_404]):
            hasil = tmdb.lengkapi_poster_banyak("token-uji", [(1, 101), (2, 999)], pekerja=1)
        self.assertEqual(hasil, [(1, "/p1.jpg", 42.5)])

    def test_halaman_profil_dan_ubah_nama_sandi(self):
        self._login_session(1)
        r = self.client.get("/profil")
        self.assertEqual(r.status_code, 200)
        html = r.get_data(as_text=True)
        self.assertIn("Profil Akun", html)
        self.assertIn("ainun@test.id", html)
        self.assertIn("Ringkasan Aktivitas", html)
        self.assertIn("Pilihan Onboarding", html)
        self.assertIn("Data Pilihan Onboarding", html)
        self.assertIn("Dune: Part Two", html)
        self.assertNotIn('aria-current="page">Beranda</a>', html)
        self.assertNotIn('<a href="/cari" >Cari Film</a>', html)

        for tab, teks in (("suka", "Film Disukai"), ("rating", "5 / 5"), ("riwayat", "Riwayat Tontonan")):
            rt = self.client.get(f"/profil?lihat={tab}")
            self.assertEqual(rt.status_code, 200)
            self.assertIn(teks, rt.get_data(as_text=True))

        r_ubah_onb = self.client.post("/profil", data={
            "csrf_token": "token-uji", "aksi": "ubah_onboarding",
            "id_film": "1", "pilihan": "tidak", "lihat": "onboarding",
        })
        self.assertEqual(r_ubah_onb.status_code, 302)
        self.assertEqual(r_ubah_onb.headers["Location"], "/profil?lihat=onboarding#daftar-aktivitas")

        r_ulang_onb = self.client.post("/profil", data={
            "csrf_token": "token-uji", "aksi": "ulang_onboarding",
        })
        self.assertEqual(r_ulang_onb.status_code, 302)
        self.assertEqual(r_ulang_onb.headers["Location"], "/onboarding")

        r_nama = self.client.post("/profil", data={
            "csrf_token": "token-uji", "aksi": "nama", "nama": "Ainun Baru",
        })
        self.assertEqual(r_nama.status_code, 302)
        self.assertEqual(r_nama.headers["Location"], "/profil")

        r_sandi = self.client.post("/pengaturan", data={
            "csrf_token": "token-uji", "aksi": "sandi",
            "sandi_lama": "sandi1234", "sandi_baru": "sandibaru123", "sandi_ulang": "sandibaru123",
        })
        self.assertEqual(r_sandi.status_code, 302)
        self.assertEqual(r_sandi.headers["Location"], "/pengaturan")

        r_set = self.client.get("/pengaturan")
        self.assertEqual(r_set.status_code, 200)
        set_html = r_set.get_data(as_text=True)
        self.assertIn("Ganti Kata Sandi", set_html)
        self.assertIn("Preferensi Rekomendasi", set_html)

        r_riwayat = self.client.post("/pengaturan", data={
            "csrf_token": "token-uji", "aksi": "hapus_riwayat",
        })
        self.assertEqual(r_riwayat.status_code, 302)
        self.assertEqual(r_riwayat.headers["Location"], "/pengaturan")

        r_onb = self.client.post("/pengaturan", data={
            "csrf_token": "token-uji", "aksi": "ulang_onboarding",
        })
        self.assertEqual(r_onb.status_code, 302)
        self.assertEqual(r_onb.headers["Location"], "/onboarding")

        import io
        import tempfile
        with tempfile.TemporaryDirectory() as tmpdir, patch.object(web, "FOLDER_FOTO_PROFIL", tmpdir):
            r_foto = self.client.post("/profil", data={
                "csrf_token": "token-uji", "aksi": "foto",
                "foto": (io.BytesIO(b"PNGDATA"), "avatar.png"),
            }, content_type="multipart/form-data")
            self.assertEqual(r_foto.status_code, 302)
            self.assertEqual(len(os.listdir(tmpdir)), 1)

            r_hapus = self.client.post("/profil", data={
                "csrf_token": "token-uji", "aksi": "hapus_foto",
            })
            self.assertEqual(r_hapus.status_code, 302)

    def test_rating_rendah_tidak_masuk_v_tonton_dan_beri_penalti(self):
        with patch("app.sumber_pengguna", return_value={
            "suka": [1], "tidak": [], "pilihan": {1: 1},
            "rating": {2: 1}, "riwayat": [1, 2],
        }):
            with web.app.app_context():
                _, profil, hasil, _, kecuali = web.hitung_rekomendasi(1, 5)
        self.assertEqual(profil["riwayat"], [1])
        self.assertIn(2, kecuali)
        self.assertNotIn(2, [fid for fid, _ in hasil])

    def test_onboarding_adaptif_menyesuaikan_pilihan(self):
        self._login_session(2)
        with patch("app.sumber_pengguna", return_value={
            "suka": [1], "tidak": [3], "pilihan": {1: 1, 3: 0},
            "rating": {}, "riwayat": [],
        }):
            r = self.client.get("/onboarding")
        self.assertEqual(r.status_code, 200)
        html = r.get_data(as_text=True)
        self.assertIn("Dune: Part Two", html)
        self.assertIn("Interstellar", html)
        self.assertIn("Blade Runner 2049", html)

    def test_beranda_kunci_rekomendasi_awal_selama_evaluasi(self):
        self._login_session(1)
        with patch("app.sumber_pengguna", return_value={
            "suka": [1], "tidak": [], "pilihan": {1: 1},
            "rating": {2: 1}, "riwayat": [1, 2],
        }):
            r = self.client.get("/")
        self.assertEqual(r.status_code, 200)
        html = r.get_data(as_text=True)
        self.assertIn("Semua 1 film rekomendasi awal sudah kamu beri rating.", html)
        self.assertIn("★ 1/5", html)


if __name__ == "__main__":
    unittest.main()
