"""Inti Content-Based Filtering sesuai proposal (BAB III subbab 3.4).

    TF(t,d)   = jumlah kemunculan kata t pada dokumen d
    IDF(t)    = log10( N / df(t) )
    W(t,d)    = TF(t,d) x IDF(t)
    V_suka    = rata-rata vektor W film yang ditandai Suka
    V_rating  = sum( R_i x W_i ) / sum( R_i ), film dengan rating >= batas (rating tinggi)
    V_tonton  = rata-rata vektor W film pada riwayat tontonan
    P_u       = alpha*V_suka + beta*V_rating + gamma*V_tonton      (0,5 / 0,3 / 0,2)
    cos(P,D)  = P.D / (|P| x |D|)
    Precision@K = jumlah film relevan / K     (relevan = rating 4 atau 5)

Dokumen film = gabungan teks lima atribut (genre, sinopsis, sutradara, aktor, negara).
Nama sutradara/aktor/negara dipecah per kata, sama dengan perhitungan manual di proposal.
"""
import math
import re
from collections import Counter

from stopwords import STOPWORDS


def kata_dokumen(film):
    """Token dokumen film dari lima atribut. Pemisah ' | ' diganti spasi."""
    teks = " ".join([
        film["genre"].replace(" | ", " "),
        film["sinopsis"],
        film["sutradara"].replace(" | ", " "),
        film["aktor"].replace(" | ", " "),
        film["negara"].replace(" | ", " "),
    ])
    teks = teks.lower().replace("'s", "")
    return [w for w in re.findall(r"[a-z0-9]+", teks) if w not in STOPWORDS and len(w) > 1]


def norma(vektor):
    return math.sqrt(sum(v * v for v in vektor.values()))


def rata_rata_berbobot(vektor_list, bobot):
    """sum(bobot_i * vektor_i) / sum(bobot_i). Kosong -> {}."""
    total = sum(bobot)
    if not vektor_list or total == 0:
        return {}
    hasil = {}
    for vek, b in zip(vektor_list, bobot):
        for t, w in vek.items():
            hasil[t] = hasil.get(t, 0.0) + b * w
    return {t: v / total for t, v in hasil.items()}


def gabung_profil(v_suka, v_rating, v_tonton, alpha=0.5, beta=0.3, gamma=0.2):
    """P_u = alpha*V_suka + beta*V_rating + gamma*V_tonton (per term)."""
    p = {}
    for vek, bobot in ((v_suka, alpha), (v_rating, beta), (v_tonton, gamma)):
        for t, w in vek.items():
            p[t] = p.get(t, 0.0) + bobot * w
    return p


def precision_at_k(daftar_relevan):
    """daftar_relevan: list bool untuk K film teratas."""
    k = len(daftar_relevan)
    return sum(1 for r in daftar_relevan if r) / k if k else 0.0


class Model:
    """Korpus TF-IDF dari seluruh film di database. Kunci film = id_film."""

    def __init__(self, films, alpha=0.5, beta=0.3, gamma=0.2):
        self.alpha, self.beta, self.gamma = alpha, beta, gamma
        self.films = {f["id_film"]: f for f in films}
        self.hitungan = {}
        self.panjang = {}
        df = Counter()
        for fid, film in self.films.items():
            token = kata_dokumen(film)
            self.hitungan[fid] = Counter(token)
            self.panjang[fid] = len(token)
            df.update(self.hitungan[fid].keys())
        self.df = df
        self.n = len(self.films)
        self.idf = {t: math.log10(self.n / c) for t, c in df.items()}
        self.bobot = {fid: {t: c * self.idf[t] for t, c in cnt.items()} for fid, cnt in self.hitungan.items()}
        self.norma = {fid: norma(w) for fid, w in self.bobot.items()}

    # ---- profil pengguna ------------------------------------------------
    def profil(self, suka_ids, rating, riwayat_ids, batas_suka=4):
        """suka_ids: film bertanda Suka; rating: {id_film: nilai}; riwayat_ids: film yang dibuka."""
        suka = [f for f in suka_ids if f in self.bobot]
        tinggi = {f: r for f, r in rating.items() if r >= batas_suka and f in self.bobot}
        riwayat = [f for f in riwayat_ids if f in self.bobot]
        v_suka = rata_rata_berbobot([self.bobot[f] for f in suka], [1] * len(suka))
        v_rating = rata_rata_berbobot([self.bobot[f] for f in tinggi], list(tinggi.values()))
        v_tonton = rata_rata_berbobot([self.bobot[f] for f in riwayat], [1] * len(riwayat))
        p = gabung_profil(v_suka, v_rating, v_tonton, self.alpha, self.beta, self.gamma)
        return {
            "suka": suka, "tinggi": tinggi, "riwayat": riwayat,
            "v_suka": v_suka, "v_rating": v_rating, "v_tonton": v_tonton,
            "p": p, "norma": norma(p), "sum_r": sum(tinggi.values()),
        }

    # ---- cosine similarity ----------------------------------------------
    def cosine_vektor(self, vektor, norma_vektor, film_id):
        nd = self.norma.get(film_id, 0.0)
        if not vektor or norma_vektor == 0 or nd == 0:
            return 0.0
        dot = sum(vektor[t] * w for t, w in self.bobot[film_id].items() if t in vektor)
        return dot / (norma_vektor * nd)

    def rekomendasi(self, profil, kecuali, k=10, negatif=None):
        """Film yang belum menjadi sumber profil, diurutkan menurut skor kemiripan (dikurangi penalti rating rendah)."""
        if not profil["p"]:
            return []
        neg_items = [(self.bobot[f], b) for f, b in (negatif or {}).items() if f in self.bobot and b > 0]
        v_neg = rata_rata_berbobot([w for w, _ in neg_items], [b for _, b in neg_items]) if neg_items else {}
        n_neg = norma(v_neg)
        skor = []
        for fid in self.films:
            if fid in kecuali:
                continue
            cos_pos = self.cosine_vektor(profil["p"], profil["norma"], fid)
            cos_neg = self.cosine_vektor(v_neg, n_neg, fid) if v_neg else 0.0
            skor.append((fid, max(0.0, cos_pos - cos_neg)))
        skor.sort(key=lambda x: (-x[1], x[0]))
        return skor[:k]

    def film_serupa(self, film_id, n=4):
        """Film dengan vektor paling mirip dengan film tertentu (untuk halaman detail)."""
        if film_id not in self.bobot:
            return []
        vek, nv = self.bobot[film_id], self.norma[film_id]
        skor = [(fid, self.cosine_vektor(vek, nv, fid)) for fid in self.films if fid != film_id]
        skor.sort(key=lambda x: (-x[1], x[0]))
        return skor[:n]

    # ---- rincian perhitungan untuk halaman BAB IV -----------------------
    def rincian(self, profil, film_id):
        p = profil["p"]
        baris, dot = [], 0.0
        for t, w in self.bobot[film_id].items():
            if t in p and p[t] * w > 0:
                kontribusi = p[t] * w
                dot += kontribusi
                baris.append({
                    "term": t, "f": self.hitungan[film_id][t], "df": self.df[t], "idf": self.idf[t],
                    "w": w, "p": p[t], "kontribusi": kontribusi,
                })
        baris.sort(key=lambda b: -b["kontribusi"])
        nd = self.norma[film_id]
        cos = dot / (profil["norma"] * nd) if profil["norma"] and nd else 0.0
        return {"film": self.films[film_id], "panjang": self.panjang[film_id], "baris": baris,
                "dot": dot, "norma_p": profil["norma"], "norma_d": nd, "cosine": cos}

    def term_teratas_profil(self, profil, jumlah=15):
        urut = sorted(profil["p"].items(), key=lambda x: -x[1])[:jumlah]
        return [{"term": t, "df": self.df[t], "idf": self.idf[t],
                 "v_suka": profil["v_suka"].get(t, 0.0), "v_rating": profil["v_rating"].get(t, 0.0),
                 "v_tonton": profil["v_tonton"].get(t, 0.0), "p": v} for t, v in urut]
