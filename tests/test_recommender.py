"""Uji: perhitungan sistem harus sama dengan perhitungan manual di proposal BAB III subbab 3.4.

Jalankan dari folder proyek:  python -m unittest discover -s tests -v
"""
import csv
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from recommender import (Model, gabung_profil, precision_at_k,  # noqa: E402
                         rata_rata_berbobot)
from tmdb import ubah_ke_baris  # noqa: E402

CSV = os.path.join(os.path.dirname(__file__), "..", "data", "dataset_film_2024_5_atribut.csv")


def muat_film():
    with open(CSV, encoding="utf-8-sig", newline="") as f:
        baris = list(csv.DictReader(f))
    return [{"id_film": i + 1, "judul": b["judul"], "genre": b["genre"], "sinopsis": b["sinopsis"],
             "sutradara": b["sutradara"], "aktor": b["aktor"], "negara": b["negara_produksi"]}
            for i, b in enumerate(baris)]


class UjiProposal(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.films = muat_film()
        cls.model = Model(cls.films)
        cls.id = {f["judul"]: f["id_film"] for f in cls.films}

    def test_korpus_dan_df(self):
        m = self.model
        self.assertEqual(m.n, 1640)
        self.assertEqual([m.df[t] for t in ("crime", "documentary", "cryptocurrency", "investors", "bryan")],
                         [172, 166, 1, 2, 14])

    def test_tfidf_bitconned(self):
        m, b = self.model, self.id["Bitconned"]
        self.assertEqual(m.hitungan[b]["crime"], 2)
        self.assertAlmostEqual(m.idf["crime"], 0.979315, places=6)
        self.assertAlmostEqual(m.bobot[b]["crime"], 1.958631, places=6)
        self.assertAlmostEqual(m.bobot[b]["documentary"], 1.989472, places=6)
        self.assertAlmostEqual(m.bobot[b]["cryptocurrency"], 3.214844, places=6)
        self.assertAlmostEqual(m.bobot[b]["investors"], 2.913814, places=6)
        self.assertAlmostEqual(m.bobot[b]["bryan"], 2.068716, places=6)

    def test_cosine_cast_crew_long_distance(self):
        m = self.model
        cc, ld = self.id["Cast & Crew"], self.id["Long Distance"]
        vek = m.bobot[cc]
        dot = sum(vek[t] * w for t, w in m.bobot[ld].items() if t in vek)
        self.assertAlmostEqual(dot, 23.449755, places=6)
        self.assertAlmostEqual(m.norma[cc], 15.599931, places=6)
        self.assertAlmostEqual(m.norma[ld], 16.154948, places=5)
        self.assertAlmostEqual(m.cosine_vektor(vek, m.norma[cc], ld), 0.093049, places=6)

    def test_peringkat_teratas_cast_crew(self):
        m, cc = self.model, self.id["Cast & Crew"]
        hasil = m.rekomendasi({"p": m.bobot[cc], "norma": m.norma[cc]}, {cc}, k=2)
        urut = [(m.films[f]["judul"], round(s, 6)) for f, s in hasil]
        self.assertEqual(urut, [("Long Distance", 0.093049), ("A Carpool Karaoke Christmas", 0.067321)])

    def test_profil_gabungan_tabel_3_3(self):
        # Contoh proposal (setelah koreksi): comedy 0,66; action 0,56; horror 0,38
        v_suka = {"comedy": 0.8, "action": 0.4, "horror": 0.2}
        v_rating = {"comedy": 0.6, "action": 0.8, "horror": 0.4}
        v_tonton = {"comedy": 0.4, "action": 0.6, "horror": 0.8}
        p = gabung_profil(v_suka, v_rating, v_tonton, 0.5, 0.3, 0.2)
        self.assertAlmostEqual(p["comedy"], 0.66)
        self.assertAlmostEqual(p["action"], 0.56)
        self.assertAlmostEqual(p["horror"], 0.38)

    def test_rata_rata_berbobot(self):
        hasil = rata_rata_berbobot([{"a": 1.0}, {"a": 3.0, "b": 2.0}], [5, 4])
        self.assertAlmostEqual(hasil["a"], (5 * 1 + 4 * 3) / 9)
        self.assertAlmostEqual(hasil["b"], 4 * 2 / 9)
        self.assertEqual(rata_rata_berbobot([], []), {})

    def test_profil_dari_tiga_sumber(self):
        m = self.model
        a, b, c = self.id["Bitconned"], self.id["Cast & Crew"], self.id["Night Swim"]
        profil = m.profil([a], {b: 5, c: 2}, [a, c], batas_suka=4)
        self.assertEqual(profil["suka"], [a])
        self.assertEqual(profil["tinggi"], {b: 5})          # rating 2 tidak masuk V_rating
        self.assertEqual(profil["riwayat"], [a, c])
        t = "crime"
        v_tonton = (m.bobot[a].get(t, 0) + m.bobot[c].get(t, 0)) / 2
        harapan = 0.5 * m.bobot[a].get(t, 0) + 0.3 * m.bobot[b].get(t, 0) + 0.2 * v_tonton
        self.assertAlmostEqual(profil["p"][t], harapan)

    def test_rekomendasi_mengecualikan_sumber_profil(self):
        m = self.model
        a = self.id["Bitconned"]
        profil = m.profil([a], {}, [], 4)
        hasil = m.rekomendasi(profil, {a}, k=5)
        self.assertEqual(len(hasil), 5)
        self.assertNotIn(a, [f for f, _ in hasil])
        self.assertEqual(m.rekomendasi(m.profil([], {}, [], 4), set(), k=5), [])

    def test_rekomendasi_penalti_rating_rendah(self):
        m = self.model
        suka = self.id["Bitconned"]
        profil = m.profil([suka], {}, [], 4)
        sebelum = [f for f, _ in m.rekomendasi(profil, {suka}, k=5)]
        ditolak = sebelum[0]
        sesudah = [f for f, _ in m.rekomendasi(profil, {suka, ditolak}, k=5, negatif={ditolak: 1.0})]
        self.assertNotIn(ditolak, sesudah)
        self.assertNotEqual(sebelum, sesudah)

    def test_film_serupa(self):
        m, a = self.model, self.id["Bitconned"]
        serupa = m.film_serupa(a, 4)
        self.assertEqual(len(serupa), 4)
        self.assertNotIn(a, [f for f, _ in serupa])
        self.assertTrue(all(serupa[i][1] >= serupa[i + 1][1] for i in range(3)))

    def test_precision(self):
        self.assertAlmostEqual(precision_at_k([True, True, True, False, False]), 0.6)
        self.assertEqual(precision_at_k([]), 0.0)


class UjiTMDB(unittest.TestCase):
    def detail(self, **ubah):
        d = {
            "id": 1, "title": "Contoh", "release_date": "2024-05-01", "overview": "Sebuah cerita.",
            "genres": [{"name": "Drama"}, {"name": "Comedy"}], "poster_path": "/x.jpg", "popularity": 12.5,
            "production_countries": [{"name": "Indonesia"}],
            "credits": {
                "crew": [{"job": "Director", "name": "Sutradara A"}, {"job": "Editor", "name": "Editor B"}],
                "cast": [{"name": f"Aktor {i}", "order": i} for i in range(15)][::-1],
            },
        }
        d.update(ubah)
        return d

    def test_baris_lengkap(self):
        b = ubah_ke_baris(self.detail())
        self.assertEqual(b["id_tmdb"], 1)
        self.assertEqual(b["genre"], "Drama | Comedy")
        self.assertEqual(b["sutradara"], "Sutradara A")
        self.assertEqual(b["negara"], "Indonesia")
        self.assertEqual(b["popularitas"], 12.5)
        self.assertEqual(b["aktor"].split(" | ")[:2], ["Aktor 0", "Aktor 1"])
        self.assertEqual(len(b["aktor"].split(" | ")), 10)

    def test_atribut_kosong_dilewati(self):
        self.assertIsNone(ubah_ke_baris(self.detail(overview="  ")))
        self.assertIsNone(ubah_ke_baris(self.detail(genres=[])))
        self.assertIsNone(ubah_ke_baris(self.detail(production_countries=[])))
        d = self.detail()
        d["credits"]["crew"] = []
        self.assertIsNone(ubah_ke_baris(d))


if __name__ == "__main__":
    unittest.main()
