import csv
import json
import os
import random
import secrets
import threading
import time
from functools import wraps
from urllib.parse import urlencode

import click
from flask import (Flask, abort, flash, redirect, render_template, request,
                   session, url_for)
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import check_password_hash, generate_password_hash

import db
from config import Config
from recommender import Model, precision_at_k
from tmdb import TMDB, TMDBError, ambil_detail_tambahan, lengkapi_poster_banyak, sinkronkan

app = Flask(__name__)
app.config.from_object(Config)
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
app.teardown_appcontext(db.tutup_db)

PILIHAN_K = (5,)
FOLDER_FOTO_PROFIL = os.path.join(os.path.dirname(__file__), "static", "uploads", "profil")
EKSTENSI_FOTO = {".jpg", ".jpeg", ".png", ".webp"}
MAKS_UKURAN_FOTO = 2 * 1024 * 1024
_cache_lock = threading.Lock()
_cache = {"n": None, "model": None, "genre": [], "negara": [], "tahun": []}
_sinkron = {"berjalan": False, "pesan": "", "galat": None, "tersimpan": None, "dilewati": None, "mulai": None}


# ================================================================ util ====
def ambil_model():
    """Bangun ulang model TF-IDF hanya jika data film berubah."""
    n = db.ambil("SELECT COUNT(*) AS n FROM film", satu=True)["n"]
    with _cache_lock:
        if _cache["model"] is None or _cache["n"] != n:
            films = db.ambil("SELECT * FROM film")
            cfg = app.config
            _cache["model"] = Model(films, cfg["ALPHA"], cfg["BETA"], cfg["GAMMA"])
            _cache["n"] = n
            genre, negara, tahun = set(), set(), set()
            for f in films:
                genre.update(g for g in f["genre"].split(" | ") if g)
                negara.update(c for c in f["negara"].split(" | ") if c)
                tahun.add(f["tahun_rilis"])
            _cache["genre"], _cache["negara"] = sorted(genre), sorted(negara)
            _cache["tahun"] = sorted(tahun, reverse=True)
        return _cache["model"]


def buang_cache():
    with _cache_lock:
        _cache["n"] = None
        _cache["model"] = None


def pengguna_saat_ini():
    uid = session.get("uid")
    if not uid:
        return None
    return db.ambil("SELECT id_pengguna, nama, email, peran, onboarding_selesai, foto_profil FROM pengguna WHERE id_pengguna=%s",
                    (uid,), satu=True)


def wajib_login(f):
    @wraps(f)
    def bungkus(*a, **kw):
        if not session.get("uid"):
            flash("Masuk dulu untuk memakai fitur ini.", "info")
            return redirect(url_for("masuk", next=request.full_path.rstrip("?")))
        return f(*a, **kw)
    return bungkus


def wajib_pengguna(f):
    """Pengguna biasa yang sudah menyelesaikan onboarding."""
    @wraps(f)
    @wajib_login
    def bungkus(*a, **kw):
        u = pengguna_saat_ini()
        if u is None:
            session.clear()
            return redirect(url_for("masuk"))
        if u["peran"] == "admin":
            return redirect(url_for("admin_beranda"))
        if not u["onboarding_selesai"] and request.endpoint != "film_detail":
            return redirect(url_for("onboarding"))
        return f(*a, **kw)
    return bungkus


def wajib_admin(f):
    @wraps(f)
    @wajib_login
    def bungkus(*a, **kw):
        u = pengguna_saat_ini()
        if u is None or u["peran"] != "admin":
            abort(403)
        return f(*a, **kw)
    return bungkus


def alamat_aman(tujuan, cadangan="beranda"):
    if tujuan and tujuan.startswith("/") and not tujuan.startswith("//"):
        return tujuan
    return url_for(cadangan)


def k_dari_request(bawaan):
    try:
        k = int(request.values.get("k", bawaan))
    except ValueError:
        k = bawaan
    return k if k in PILIHAN_K or k == app.config["TOP_K"] else bawaan


@app.before_request
def periksa_csrf():
    if "csrf" not in session:
        session["csrf"] = secrets.token_hex(16)
    if request.method == "POST":
        if not secrets.compare_digest(request.form.get("csrf_token", ""), session["csrf"]):
            abort(400, "Token formulir tidak valid. Muat ulang halaman lalu coba lagi.")


@app.context_processor
def sisipkan_umum():
    return {
        "csrf_token": session.get("csrf", ""),
        "pengguna": pengguna_saat_ini() if session.get("uid") else None,
        "pilihan_k": PILIHAN_K,
        "batas_suka": app.config["BATAS_SUKA"],
        "min_onboarding": app.config["MIN_ONBOARDING"],
        "cfg": app.config,
    }


@app.template_filter("angka")
def angka(x, d=6):
    return f"{x:.{d}f}".replace(".", ",")


@app.template_filter("istilah")
def istilah(t):
    return t.replace("_", " ")


@app.template_filter("daftar")
def daftar(teks):
    return [b for b in teks.split(" | ") if b]


@app.template_filter("poster")
def poster(path):
    return f"https://image.tmdb.org/t/p/w342{path}" if path else None


# ------------------------------------------------ data preferensi pengguna ----
def sumber_pengguna(uid):
    suka = db.ambil("SELECT id_film, suka FROM preferensi_suka WHERE id_pengguna=%s", (uid,))
    rating = db.ambil("SELECT id_film, nilai_rating FROM rating WHERE id_pengguna=%s", (uid,))
    riwayat = db.ambil("SELECT id_film FROM riwayat_tontonan WHERE id_pengguna=%s ORDER BY waktu_akses", (uid,))
    return {
        "suka": [r["id_film"] for r in suka if r["suka"]],
        "tidak": [r["id_film"] for r in suka if not r["suka"]],
        "pilihan": {r["id_film"]: r["suka"] for r in suka},
        "rating": {r["id_film"]: r["nilai_rating"] for r in rating},
        "riwayat": [r["id_film"] for r in riwayat],
    }


def bentuk_profil(uid, model=None):
    """Hitung profil P_u dari tiga sumber, lalu simpan ke tabel profil_preferensi."""
    model = model or ambil_model()
    s = sumber_pengguna(uid)
    batas = app.config["BATAS_SUKA"]
    ditolak = set(s["tidak"]) | {fid for fid, r in s["rating"].items() if r < batas}
    riwayat_positif = [fid for fid in s["riwayat"] if fid not in ditolak]
    profil = model.profil(s["suka"], s["rating"], riwayat_positif, batas)
    kecuali = set(s["suka"]) | set(s["tidak"]) | set(s["rating"]) | set(s["riwayat"])
    if profil["p"]:
        vektor = json.dumps({t: round(v, 8) for t, v in profil["p"].items()}, ensure_ascii=False)
        db.jalankan(
            "INSERT INTO profil_preferensi (id_pengguna, vektor_preferensi) VALUES (%s,%s) "
            "ON DUPLICATE KEY UPDATE vektor_preferensi=VALUES(vektor_preferensi), tanggal_diperbarui=NOW()",
            (uid, vektor))
    else:
        db.jalankan("DELETE FROM profil_preferensi WHERE id_pengguna=%s", (uid,))
    return profil, kecuali, s


def hitung_rekomendasi(uid, k):
    model = ambil_model()
    profil, kecuali, s = bentuk_profil(uid, model)
    batas = app.config["BATAS_SUKA"]
    negatif = {
        fid: (batas - r) / max(1, batas - 1)
        for fid, r in s["rating"].items() if r < batas
    }
    for fid in s["tidak"]:
        negatif[fid] = 1.0
    return model, profil, model.rekomendasi(profil, kecuali, k, negatif=negatif), s, kecuali


def film_untuk_kartu(ids, lengkap=False):
    """Ambil data kartu film menurut urutan ids. lengkap=True menyertakan kelima atribut."""
    if not ids:
        return []
    kolom = ("id_film, judul, tahun_rilis, genre, sinopsis, sutradara, aktor, negara, poster_path"
             if lengkap else "id_film, judul, tahun_rilis, genre, poster_path")
    marks = ",".join(["%s"] * len(ids))
    baris = {f["id_film"]: f for f in db.ambil(f"SELECT {kolom} FROM film WHERE id_film IN ({marks})", ids)}
    return [baris[i] for i in ids if i in baris]


# =============================================================== beranda ====
@app.route("/")
@wajib_pengguna
def beranda():
    uid = session["uid"]
    model, profil, hasil, s, kecuali = hitung_rekomendasi(uid, app.config["TOP_K"])
    eval_terbuka = _evaluasi_terbuka(uid, app.config["K_EVALUASI"])
    ids_beku = []
    if eval_terbuka:
        detail_beku = json.loads(eval_terbuka["detail"])
        ids_beku = [d["id_film"] for d in detail_beku if d["id_film"] in model.films]
    if ids_beku:
        sisa_ids = [fid for fid, _ in hasil if fid not in set(ids_beku)]
        ids_final = (ids_beku + sisa_ids)[:app.config["TOP_K"]]
        rekom = film_untuk_kartu(ids_final, lengkap=True)
        skor_beku = {d["id_film"]: d["skor"] for d in detail_beku}
        skor_baru = dict(hasil)
        for f in rekom:
            f["skor"] = skor_beku.get(f["id_film"], skor_baru.get(f["id_film"], 0.0))
    else:
        rekom = film_untuk_kartu([fid for fid, _ in hasil], lengkap=True)
        skor = dict(hasil)
        for f in rekom:
            f["skor"] = skor[f["id_film"]]
    hero = rekom[0] if rekom else None
    terisi_eval = sum(1 for fid in ids_beku if fid in s["rating"]) if ids_beku else 0

    terakhir_dilihat = db.ambil(
        "SELECT f.id_film, f.judul, f.tahun_rilis, f.genre, f.poster_path "
        "FROM riwayat_tontonan h JOIN film f ON f.id_film=h.id_film "
        "WHERE h.id_pengguna=%s ORDER BY h.waktu_akses DESC LIMIT 6", (uid,))

    ids = list(kecuali) or [0]
    marks = ",".join(["%s"] * len(ids))
    populer = db.ambil(
        f"SELECT id_film, judul, tahun_rilis, genre, poster_path FROM film WHERE id_film NOT IN ({marks}) "
        "ORDER BY popularitas DESC, id_film LIMIT 12", ids)
    return render_template(
        "beranda.html", hero=hero, rekom=rekom, populer=populer,
        terakhir_dilihat=terakhir_dilihat,
        pilihan=s["pilihan"], ada_profil=bool(profil["p"]),
        rating_pengguna=s["rating"], eval_beku=bool(ids_beku),
        terisi_eval=terisi_eval, total_eval=len(ids_beku),
        latar_poster=_latar_poster()[:12])


def _filter_cari():
    """Baca parameter pencarian film dan susun klausa SQL WHERE beserta argumennya."""
    kr = {
        k: request.args.get(k, "").strip()
        for k in ("q", "genre", "sinopsis", "sutradara", "aktor", "negara", "tahun")
    }
    try:
        halaman = max(1, int(request.args.get("hal", "1")))
    except ValueError:
        halaman = 1
    kondisi, args = ["1=1"], []
    kolom_like = (("q", "judul"), ("sinopsis", "sinopsis"), ("sutradara", "sutradara"), ("aktor", "aktor"))
    for param, kolom in kolom_like:
        if kr[param]:
            kondisi.append(f"{kolom} LIKE %s")
            args.append(f"%{kr[param]}%")
    for param, kolom in (("genre", "genre"), ("negara", "negara")):
        if kr[param]:
            kondisi.append(f"CONCAT(' | ', {kolom}, ' | ') LIKE %s")
            args.append(f"% | {kr[param]} | %")
    if kr["tahun"].isdigit():
        kondisi.append("tahun_rilis=%s")
        args.append(int(kr["tahun"]))
    return kr, halaman, " AND ".join(kondisi), args


@app.route("/cari")
@wajib_pengguna
def cari():
    ambil_model()
    kr, halaman, where, args = _filter_cari()
    urut = request.args.get("urut", "populer")
    order_map = {
        "populer": "popularitas DESC, judul",
        "judul": "judul",
        "terbaru": "tahun_rilis DESC, popularitas DESC, judul",
    }
    if urut not in order_map:
        urut = "populer"
    per = app.config["JUMLAH_PER_HALAMAN"]
    total = db.ambil(f"SELECT COUNT(*) AS n FROM film WHERE {where}", args, satu=True)["n"]
    films = db.ambil(
        f"SELECT id_film, judul, tahun_rilis, genre, poster_path FROM film WHERE {where} "
        f"ORDER BY {order_map[urut]} LIMIT %s OFFSET %s", args + [per, (halaman - 1) * per])
    qs_dict = {k: v for k, v in kr.items() if v}
    if urut != "populer":
        qs_dict["urut"] = urut
    return render_template(
        "cari.html", films=films, total=total, kr=kr, urut=urut,
        qs=urlencode(qs_dict),
        halaman=halaman, jumlah_halaman=max(1, -(-total // per)),
        pilihan=sumber_pengguna(session["uid"])["pilihan"],
        daftar_genre=_cache["genre"], daftar_negara=_cache["negara"], daftar_tahun=_cache["tahun"],
        latar_poster=_latar_poster()[:12])


@app.route("/film/<int:id_film>")
@wajib_login
def film_detail(id_film):
    u = pengguna_saat_ini()
    f = db.ambil("SELECT * FROM film WHERE id_film=%s", (id_film,), satu=True)
    if not f:
        abort(404)
    info_tmdb = (
        {
            "poster_path": None,
            "pemeran": [],
            "tempat_nonton": {"link": f"https://www.themoviedb.org/movie/{f['id_tmdb']}/watch", "providers": []},
        }
        if app.config.get("TESTING")
        else ambil_detail_tambahan(app.config["TMDB_TOKEN"], f["id_tmdb"])
    )
    if not f.get("poster_path") and info_tmdb.get("poster_path"):
        f = dict(f)
        f["poster_path"] = info_tmdb["poster_path"]
        if not app.config.get("TESTING"):
            db.jalankan(
                "UPDATE film SET poster_path=%s WHERE id_film=%s AND (poster_path IS NULL OR poster_path='')",
                (info_tmdb["poster_path"], id_film))
    pemeran = info_tmdb["pemeran"] if any(p["foto"] for p in info_tmdb["pemeran"]) else []
    tempat_nonton = info_tmdb["tempat_nonton"]
    kueri_trailer = urlencode({"search_query": f"{f['judul']} {f['tahun_rilis']} trailer"})
    url_trailer = f"https://www.youtube.com/results?{kueri_trailer}"
    if u["peran"] == "admin":
        return render_template("film.html", f=f, nilai=None, pilihan=None, serupa=[],
                               skor_profil=None, admin=True,
                               pemeran=pemeran, tempat_nonton=tempat_nonton, url_trailer=url_trailer)
    if not u["onboarding_selesai"]:
        return redirect(url_for("onboarding"))
    uid = u["id_pengguna"]
    # Mencatat riwayat tontonan setiap kali detail film dibuka (Gambar 3.6 proposal)
    db.jalankan("INSERT INTO riwayat_tontonan (id_pengguna, id_film) VALUES (%s,%s) "
                "ON DUPLICATE KEY UPDATE waktu_akses=NOW()", (uid, id_film))
    model = ambil_model()
    profil, _, s = bentuk_profil(uid, model)
    skor_profil = model.cosine_vektor(profil["p"], profil["norma"], id_film) if profil["p"] else None
    serupa_raw = model.film_serupa(id_film, 4)
    serupa = film_untuk_kartu([fid for fid, _ in serupa_raw])
    skor_serupa = dict(serupa_raw)
    for item in serupa:
        item["skor"] = skor_serupa[item["id_film"]]
    return render_template("film.html", f=f, nilai=s["rating"].get(id_film),
                           pilihan=s["pilihan"].get(id_film), serupa=serupa,
                           skor_profil=skor_profil, admin=False,
                           pemeran=pemeran, tempat_nonton=tempat_nonton, url_trailer=url_trailer)


@app.route("/film/<int:id_film>/rating", methods=["POST"])
@wajib_pengguna
def beri_rating(id_film):
    try:
        nilai = int(request.form.get("rating", ""))
    except ValueError:
        abort(400)
    if nilai not in range(1, 6) or not db.ambil("SELECT 1 FROM film WHERE id_film=%s", (id_film,), satu=True):
        abort(400)
    db.jalankan("INSERT INTO rating (id_pengguna, id_film, nilai_rating) VALUES (%s,%s,%s) "
                "ON DUPLICATE KEY UPDATE nilai_rating=VALUES(nilai_rating)", (session["uid"], id_film, nilai))
    bentuk_profil(session["uid"])
    return redirect(alamat_aman(request.form.get("next")))


@app.route("/film/<int:id_film>/hapus-rating", methods=["POST"])
@wajib_pengguna
def hapus_rating(id_film):
    db.jalankan("DELETE FROM rating WHERE id_pengguna=%s AND id_film=%s", (session["uid"], id_film))
    bentuk_profil(session["uid"])
    return redirect(alamat_aman(request.form.get("next")))


@app.route("/film/<int:id_film>/suka", methods=["POST"])
def beri_suka(id_film):
    """pilihan = suka | tidak | hapus"""
    if not session.get("uid"):
        abort(403)
    u = pengguna_saat_ini()
    if u is None or u["peran"] != "pengguna":
        abort(403)
    pilihan = request.form.get("pilihan")
    if not db.ambil("SELECT 1 FROM film WHERE id_film=%s", (id_film,), satu=True):
        abort(404)
    if pilihan in ("suka", "tidak"):
        sumber = "detail" if u["onboarding_selesai"] else "onboarding"
        db.jalankan("INSERT INTO preferensi_suka (id_pengguna, id_film, suka, sumber) VALUES (%s,%s,%s,%s) "
                    "ON DUPLICATE KEY UPDATE suka=VALUES(suka), sumber=VALUES(sumber)",
                    (u["id_pengguna"], id_film, 1 if pilihan == "suka" else 0, sumber))
    elif pilihan == "hapus":
        db.jalankan("DELETE FROM preferensi_suka WHERE id_pengguna=%s AND id_film=%s", (u["id_pengguna"], id_film))
    else:
        abort(400)
    if u["onboarding_selesai"]:
        bentuk_profil(u["id_pengguna"])
    return redirect(alamat_aman(request.form.get("next")))


# ================================================================== akun ====
def _arah_setelah_login(u, tujuan=None):
    if u["peran"] == "admin":
        return redirect(url_for("admin_beranda"))
    if not u["onboarding_selesai"]:
        return redirect(url_for("onboarding"))
    return redirect(alamat_aman(tujuan))


def _latar_poster():
    baris = db.ambil(
        "SELECT poster_path FROM film WHERE poster_path IS NOT NULL "
        "ORDER BY popularitas DESC, id_film LIMIT 18")
    return [b["poster_path"] for b in baris]


@app.route("/daftar", methods=["GET", "POST"])
def daftar_akun():
    u = pengguna_saat_ini()
    if u is not None:
        return _arah_setelah_login(u)
    if request.method == "POST":
        nama = request.form.get("nama", "").strip()
        email = request.form.get("email", "").strip().lower()
        sandi = request.form.get("sandi", "")
        ulang = request.form.get("sandi_ulang", "")
        if not nama or "@" not in email or len(sandi) < 8:
            flash("Isi nama, email yang valid, dan kata sandi minimal 8 karakter.", "galat")
        elif sandi != ulang:
            flash("Konfirmasi kata sandi tidak sama.", "galat")
        elif db.ambil("SELECT 1 FROM pengguna WHERE email=%s", (email,), satu=True):
            flash("Email ini sudah terdaftar. Silakan masuk.", "galat")
        else:
            uid = db.jalankan("INSERT INTO pengguna (nama, email, kata_sandi) VALUES (%s,%s,%s)",
                              (nama, email, generate_password_hash(sandi)))
            session.clear()
            session["uid"] = uid
            return redirect(url_for("onboarding"))
    return render_template("daftar.html", latar_poster=_latar_poster())


@app.route("/masuk", methods=["GET", "POST"])
def masuk():
    u = pengguna_saat_ini()
    if u is not None and request.method == "GET":
        return _arah_setelah_login(u, request.args.get("next"))
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        u = db.ambil("SELECT * FROM pengguna WHERE email=%s", (email,), satu=True)
        if not u or not check_password_hash(u["kata_sandi"], request.form.get("sandi", "")):
            flash("Email atau kata sandi salah.", "galat")
        else:
            session.clear()
            session["uid"] = u["id_pengguna"]
            return _arah_setelah_login(u, request.args.get("next"))
    return render_template("masuk.html", latar_poster=_latar_poster())


@app.route("/keluar", methods=["POST"])
def keluar():
    session.clear()
    return redirect(url_for("masuk"))


@app.route("/tentang", methods=["GET", "POST"])
def tentang():
    u = pengguna_saat_ini()
    if request.method == "POST":
        if not u:
            flash("Masuk dulu untuk memberi penilaian website.", "info")
            return redirect(url_for("masuk", next=url_for("tentang")))
        if u["peran"] != "pengguna":
            abort(403)
        try:
            nilai = int(request.form.get("rating", ""))
        except ValueError:
            nilai = 0
        ulasan = request.form.get("ulasan", "").strip()
        if nilai not in range(1, 6):
            flash("Pilih bintang 1 sampai 5 terlebih dahulu.", "galat")
        elif not ulasan or len(ulasan) > 1000:
            flash("Tulis ulasan singkatmu tentang website ini (maksimal 1000 karakter).", "galat")
        else:
            db.jalankan(
                "INSERT INTO penilaian_web (id_pengguna, rating, ulasan) VALUES (%s,%s,%s) "
                "ON DUPLICATE KEY UPDATE rating=VALUES(rating), ulasan=VALUES(ulasan), tanggal=NOW()",
                (u["id_pengguna"], nilai, ulasan))
            flash("Terima kasih! Penilaian website berhasil disimpan.", "info")
            return redirect(url_for("tentang") + "#penilaian-web")

    ulasan_list = db.ambil(
        "SELECT pw.id_penilaian, pw.id_pengguna, pw.rating, pw.ulasan, pw.tanggal, p.nama, p.foto_profil "
        "FROM penilaian_web pw JOIN pengguna p ON p.id_pengguna=pw.id_pengguna "
        "ORDER BY pw.tanggal DESC")
    total_ulasan = len(ulasan_list)
    rata_rating = (sum(x["rating"] for x in ulasan_list) / total_ulasan) if total_ulasan else 0.0
    distribusi = {b: sum(1 for x in ulasan_list if x["rating"] == b) for b in (5, 4, 3, 2, 1)}
    penilaian_saya = next((x for x in ulasan_list if u and x["id_pengguna"] == u["id_pengguna"]), None)
    return render_template(
        "tentang.html", ulasan_list=ulasan_list, total_ulasan=total_ulasan,
        rata_rating=rata_rating, distribusi=distribusi, penilaian_saya=penilaian_saya)


@app.route("/tentang/penilaian/<int:id_penilaian>/hapus", methods=["POST"])
@wajib_admin
def admin_hapus_penilaian_web(id_penilaian):
    db.jalankan("DELETE FROM penilaian_web WHERE id_penilaian=%s", (id_penilaian,))
    flash("Penilaian website dihapus.", "info")
    return redirect(url_for("tentang") + "#penilaian-web")


def _hapus_berkas_foto(nama_file):
    if not nama_file:
        return
    jalur = os.path.join(FOLDER_FOTO_PROFIL, os.path.basename(nama_file))
    if os.path.isfile(jalur):
        try:
            os.remove(jalur)
        except OSError:
            pass


@app.route("/profil", methods=["GET", "POST"])
@wajib_login
def profil():
    uid = session["uid"]
    akun = db.ambil(
        "SELECT id_pengguna, nama, email, kata_sandi, peran, onboarding_selesai, foto_profil, tanggal_daftar "
        "FROM pengguna WHERE id_pengguna=%s", (uid,), satu=True)
    if akun is None:
        session.clear()
        return redirect(url_for("masuk"))

    if request.method == "POST":
        aksi = request.form.get("aksi")
        if aksi == "foto":
            berkas = request.files.get("foto")
            eks = os.path.splitext((berkas.filename if berkas else "") or "")[1].lower()
            if not berkas or eks not in EKSTENSI_FOTO:
                flash("Pilih gambar berformat JPG, PNG, atau WebP.", "galat")
            else:
                data = berkas.read(MAKS_UKURAN_FOTO + 1)
                if not data or len(data) > MAKS_UKURAN_FOTO:
                    flash("Ukuran foto maksimal 2 MB.", "galat")
                else:
                    os.makedirs(FOLDER_FOTO_PROFIL, exist_ok=True)
                    nama_baru = f"u{uid}_{secrets.token_hex(6)}{eks}"
                    with open(os.path.join(FOLDER_FOTO_PROFIL, nama_baru), "wb") as f_out:
                        f_out.write(data)
                    _hapus_berkas_foto(akun.get("foto_profil"))
                    db.jalankan("UPDATE pengguna SET foto_profil=%s WHERE id_pengguna=%s", (nama_baru, uid))
                    flash("Foto profil berhasil diperbarui.", "info")
                    return redirect(url_for("profil"))
        elif aksi == "hapus_foto":
            _hapus_berkas_foto(akun.get("foto_profil"))
            db.jalankan("UPDATE pengguna SET foto_profil=NULL WHERE id_pengguna=%s", (uid,))
            flash("Foto profil dihapus.", "info")
            return redirect(url_for("profil"))
        elif aksi == "nama":
            nama = request.form.get("nama", "").strip()
            if not nama or len(nama) > 100:
                flash("Isi nama yang valid (maksimal 100 karakter).", "galat")
            else:
                db.jalankan("UPDATE pengguna SET nama=%s WHERE id_pengguna=%s", (nama, uid))
                flash("Nama profil berhasil diperbarui.", "info")
                return redirect(url_for("profil"))
        elif aksi == "ubah_onboarding" and akun["peran"] == "pengguna":
            id_film = request.form.get("id_film", type=int)
            pilihan = request.form.get("pilihan")
            lihat_balik = request.form.get("lihat", "onboarding")
            if not id_film or pilihan not in ("suka", "tidak", "hapus"):
                abort(400)
            if pilihan == "hapus":
                db.jalankan("DELETE FROM preferensi_suka WHERE id_pengguna=%s AND id_film=%s", (uid, id_film))
            else:
                db.jalankan(
                    "UPDATE preferensi_suka SET suka=%s WHERE id_pengguna=%s AND id_film=%s",
                    (1 if pilihan == "suka" else 0, uid, id_film))
            if akun["onboarding_selesai"]:
                bentuk_profil(uid)
            flash("Pilihan film diperbarui.", "info")
            return redirect(url_for("profil", lihat=lihat_balik) + "#daftar-aktivitas")
        elif aksi == "ulang_onboarding" and akun["peran"] == "pengguna":
            db.jalankan("UPDATE pengguna SET onboarding_selesai=0 WHERE id_pengguna=%s", (uid,))
            session.pop("batch_onboarding", None)
            flash("Silakan perbarui pilihan film onboardingmu.", "info")
            return redirect(url_for("onboarding"))
        else:
            abort(400)

    ringkas = None
    lihat = request.args.get("lihat", "onboarding").strip()
    if lihat not in ("suka", "tidak", "rating", "riwayat", "onboarding"):
        lihat = "onboarding"
    daftar_aktivitas = []
    if akun["peran"] == "pengguna":
        suka_row = db.ambil(
            "SELECT COALESCE(SUM(suka=1), 0) AS suka, COALESCE(SUM(suka=0), 0) AS tidak, "
            "COALESCE(SUM(sumber='onboarding'), 0) AS onboarding "
            "FROM preferensi_suka WHERE id_pengguna=%s", (uid,), satu=True) or {}
        rating_n = db.ambil("SELECT COUNT(*) AS n FROM rating WHERE id_pengguna=%s", (uid,), satu=True)["n"]
        riwayat_n = db.ambil("SELECT COUNT(*) AS n FROM riwayat_tontonan WHERE id_pengguna=%s", (uid,), satu=True)["n"]
        ringkas = {
            "suka": int(suka_row.get("suka") or 0),
            "tidak": int(suka_row.get("tidak") or 0),
            "rating": rating_n,
            "riwayat": riwayat_n,
            "onboarding": int(suka_row.get("onboarding") or 0),
        }
        if lihat == "suka":
            daftar_aktivitas = db.ambil(
                "SELECT f.id_film, f.judul, f.tahun_rilis, f.genre, f.poster_path, ps.suka, ps.sumber, ps.tanggal AS waktu "
                "FROM preferensi_suka ps JOIN film f ON f.id_film=ps.id_film "
                "WHERE ps.id_pengguna=%s AND ps.suka=1 ORDER BY ps.tanggal DESC", (uid,))
        elif lihat == "tidak":
            daftar_aktivitas = db.ambil(
                "SELECT f.id_film, f.judul, f.tahun_rilis, f.genre, f.poster_path, ps.suka, ps.sumber, ps.tanggal AS waktu "
                "FROM preferensi_suka ps JOIN film f ON f.id_film=ps.id_film "
                "WHERE ps.id_pengguna=%s AND ps.suka=0 ORDER BY ps.tanggal DESC", (uid,))
        elif lihat == "rating":
            daftar_aktivitas = db.ambil(
                "SELECT f.id_film, f.judul, f.tahun_rilis, f.genre, f.poster_path, r.nilai_rating, r.tanggal_rating AS waktu "
                "FROM rating r JOIN film f ON f.id_film=r.id_film "
                "WHERE r.id_pengguna=%s ORDER BY r.tanggal_rating DESC", (uid,))
        elif lihat == "riwayat":
            daftar_aktivitas = db.ambil(
                "SELECT f.id_film, f.judul, f.tahun_rilis, f.genre, f.poster_path, h.waktu_akses AS waktu "
                "FROM riwayat_tontonan h JOIN film f ON f.id_film=h.id_film "
                "WHERE h.id_pengguna=%s ORDER BY h.waktu_akses DESC", (uid,))
        else:
            daftar_aktivitas = db.ambil(
                "SELECT f.id_film, f.judul, f.tahun_rilis, f.genre, f.poster_path, ps.suka, ps.sumber, ps.tanggal AS waktu "
                "FROM preferensi_suka ps JOIN film f ON f.id_film=ps.id_film "
                "WHERE ps.id_pengguna=%s AND ps.sumber='onboarding' ORDER BY ps.tanggal DESC", (uid,))
    return render_template("profil.html", akun=akun, ringkas=ringkas, lihat=lihat, daftar_aktivitas=daftar_aktivitas)


@app.route("/pengaturan", methods=["GET", "POST"])
@wajib_login
def pengaturan():
    uid = session["uid"]
    akun = db.ambil(
        "SELECT id_pengguna, nama, email, kata_sandi, peran, onboarding_selesai "
        "FROM pengguna WHERE id_pengguna=%s", (uid,), satu=True)
    if akun is None:
        session.clear()
        return redirect(url_for("masuk"))

    if request.method == "POST":
        aksi = request.form.get("aksi")
        if aksi == "sandi":
            sandi_lama = request.form.get("sandi_lama", "")
            sandi_baru = request.form.get("sandi_baru", "")
            sandi_ulang = request.form.get("sandi_ulang", "")
            if not check_password_hash(akun["kata_sandi"], sandi_lama):
                flash("Kata sandi lama salah.", "galat")
            elif len(sandi_baru) < 8:
                flash("Kata sandi baru minimal 8 karakter.", "galat")
            elif sandi_baru != sandi_ulang:
                flash("Konfirmasi kata sandi baru tidak sama.", "galat")
            else:
                db.jalankan("UPDATE pengguna SET kata_sandi=%s WHERE id_pengguna=%s",
                            (generate_password_hash(sandi_baru), uid))
                flash("Kata sandi berhasil diubah.", "info")
                return redirect(url_for("pengaturan"))
        elif aksi == "ulang_onboarding" and akun["peran"] == "pengguna":
            db.jalankan("UPDATE pengguna SET onboarding_selesai=0 WHERE id_pengguna=%s", (uid,))
            session.pop("batch_onboarding", None)
            flash("Silakan pilih ulang film favoritmu di onboarding.", "info")
            return redirect(url_for("onboarding"))
        elif aksi == "hapus_riwayat" and akun["peran"] == "pengguna":
            db.jalankan("DELETE FROM riwayat_tontonan WHERE id_pengguna=%s", (uid,))
            if akun["onboarding_selesai"]:
                bentuk_profil(uid)
            flash("Riwayat tontonan berhasil dibersihkan.", "info")
            return redirect(url_for("pengaturan"))
        else:
            abort(400)

    return render_template("pengaturan.html", akun=akun)


# ============================================================== onboarding ====
def _batch_onboarding(ulang=False):
    """Film untuk dinilai Suka/Tidak. Diambil dari film terpopuler, disimpan di session agar stabil."""
    if ulang or "batch_onboarding" not in session:
        jumlah = app.config["JUMLAH_ONBOARDING"]
        kandidat = db.ambil("SELECT id_film FROM film WHERE poster_path IS NOT NULL "
                            "ORDER BY popularitas DESC, id_film LIMIT 300")
        if len(kandidat) < jumlah:
            kandidat = db.ambil("SELECT id_film FROM film ORDER BY popularitas DESC, id_film LIMIT 300")
        ids = [r["id_film"] for r in kandidat]
        session["batch_onboarding"] = random.sample(ids, min(jumlah, len(ids)))
    return session["batch_onboarding"]



@app.route("/onboarding")
@wajib_login
def onboarding():
    u = pengguna_saat_ini()
    if u["peran"] == "admin":
        return redirect(url_for("admin_beranda"))
    if u["onboarding_selesai"]:
        return redirect(url_for("beranda"))

    model = ambil_model()
    s = sumber_pengguna(u["id_pengguna"])
    kr, halaman, where, args = _filter_cari()
    aktif = any(kr.values())
    per = app.config["JUMLAH_PER_HALAMAN"]

    if aktif:
        total = db.ambil(
            f"SELECT COUNT(*) AS n FROM film WHERE {where}",
            args, satu=True
        )["n"]

        hasil = db.ambil(
            f"SELECT id_film FROM film WHERE {where} "
            "ORDER BY judul LIMIT %s OFFSET %s",
            args + [per, (halaman - 1) * per]
        )

        ids = [f["id_film"] for f in hasil]
        films = film_untuk_kartu(ids, lengkap=True)
        qs = urlencode({k: v for k, v in kr.items() if v})
        jumlah_halaman = max(1, -(-total // per))

    else:
        sudah_dipilih = list(s["pilihan"].keys())
        target = app.config["JUMLAH_ONBOARDING"]
        sisa = max(0, target - len(sudah_dipilih))
        if s["suka"] and sisa > 0:
            profil_onb = model.profil(s["suka"], {}, [], app.config["BATAS_SUKA"])
            negatif_onb = {fid: 1.0 for fid in s["tidak"]}
            adaptif = [fid for fid, _ in model.rekomendasi(profil_onb, set(sudah_dipilih), k=sisa, negatif=negatif_onb)]
            terpakai = set(sudah_dipilih) | set(adaptif)
            cadangan = [fid for fid in _batch_onboarding() if fid not in terpakai][:max(0, sisa - len(adaptif))]
            ids = sudah_dipilih + adaptif + cadangan
        else:
            batch = _batch_onboarding()
            if s["tidak"] and sisa > 0:
                profil_neg = model.profil(s["tidak"], {}, [], app.config["BATAS_SUKA"])
                kandidat = [fid for fid in batch if fid not in s["pilihan"]]
                kandidat.sort(key=lambda fid: model.cosine_vektor(profil_neg["p"], profil_neg["norma"], fid))
                ids = sudah_dipilih + kandidat[:sisa]
            else:
                ids = batch
        films = film_untuk_kartu(ids, lengkap=True)
        total = len(films)
        qs = ""
        halaman = 1
        jumlah_halaman = 1

    return render_template(
        "onboarding.html",
        films=films,
        pilihan=s["pilihan"],
        terjawab=len(s["pilihan"]),
        ada_film=bool(films),
        kr=kr,
        aktif=aktif,
        total=total,
        qs=qs,
        halaman=halaman,
        jumlah_halaman=jumlah_halaman,
        daftar_genre=_cache["genre"],
        daftar_negara=_cache["negara"],
        daftar_tahun=_cache["tahun"],
        latar_poster=_latar_poster()[:12]
    )



@app.route("/onboarding/acak", methods=["POST"])
@wajib_login
def onboarding_acak():
    _batch_onboarding(ulang=True)
    return redirect(url_for("onboarding"))


@app.route("/onboarding/lanjut", methods=["POST"])
@wajib_login
def onboarding_lanjut():
    uid = session["uid"]
    s = sumber_pengguna(uid)
    if not s["suka"] and len(s["pilihan"]) >= app.config["MIN_ONBOARDING"]:
        flash("Pilih \"Suka\" pada setidaknya satu film agar sistem bisa membentuk profilmu.", "galat")
        return redirect(url_for("onboarding"))
    if len(s["pilihan"]) < app.config["MIN_ONBOARDING"]:
        flash(f"Nilai minimal {app.config['MIN_ONBOARDING']} film dulu.", "galat")
        return redirect(url_for("onboarding"))
    db.jalankan("UPDATE pengguna SET onboarding_selesai=1 WHERE id_pengguna=%s", (uid,))
    session.pop("batch_onboarding", None)
    k = app.config["K_EVALUASI"]
    model, _, hasil_awal, _, _ = hitung_rekomendasi(uid, k)
    if hasil_awal and _evaluasi_terbuka(uid, k) is None and not db.ambil(
        "SELECT 1 FROM evaluasi WHERE id_pengguna=%s AND k=%s AND selesai=1", (uid, k), satu=True
    ):
        detail_awal = [{"id_film": fid, "judul": model.films[fid]["judul"], "skor": round(skor, 6)}
                       for fid, skor in hasil_awal]
        db.jalankan("INSERT INTO evaluasi (id_pengguna, k, detail) VALUES (%s,%s,%s)",
                    (uid, k, json.dumps(detail_awal, ensure_ascii=False)))
    return redirect(url_for("beranda"))


# ================================================================ riwayat ====
@app.route("/riwayat")
@wajib_pengguna
def riwayat():
    uid = session["uid"]
    try:
        halaman = max(1, int(request.args.get("hal", "1")))
    except ValueError:
        halaman = 1
    per = 15
    total = db.ambil("SELECT COUNT(*) AS n FROM riwayat_tontonan WHERE id_pengguna=%s", (uid,), satu=True)["n"]
    jumlah_halaman = max(1, -(-total // per))
    halaman = min(halaman, jumlah_halaman)
    films = db.ambil(
        "SELECT f.id_film, f.judul, f.tahun_rilis, f.genre, f.poster_path, h.waktu_akses, r.nilai_rating "
        "FROM riwayat_tontonan h JOIN film f ON f.id_film=h.id_film "
        "LEFT JOIN rating r ON r.id_film=h.id_film AND r.id_pengguna=h.id_pengguna "
        "WHERE h.id_pengguna=%s ORDER BY h.waktu_akses DESC LIMIT %s OFFSET %s",
        (uid, per, (halaman - 1) * per))
    return render_template(
        "riwayat.html", films=films, total=total, per=per,
        halaman=halaman, jumlah_halaman=jumlah_halaman,
        latar_poster=_latar_poster()[:12])


@app.route("/riwayat/<int:id_film>/hapus", methods=["POST"])
@wajib_pengguna
def hapus_riwayat(id_film):
    uid = session["uid"]
    db.jalankan("DELETE FROM riwayat_tontonan WHERE id_pengguna=%s AND id_film=%s", (uid, id_film))
    bentuk_profil(uid)
    return redirect(alamat_aman(request.form.get("next"), "riwayat"))


# ======================================================== halaman BAB IV ====
@app.route("/hitung")
@app.route("/hitung/<int:id_film>")
@wajib_pengguna
def hitung(id_film=None):
    k = k_dari_request(app.config["K_EVALUASI"])
    model, profil, hasil, s, kecuali = hitung_rekomendasi(session["uid"], k)
    if not profil["p"]:
        return render_template("hitung.html", kosong=True)
    if id_film is None:
        id_film = hasil[0][0] if hasil else None
    elif id_film not in model.films:
        abort(404)
    ids_peringkat = [fid for fid, _ in hasil]
    return render_template(
        "hitung.html", kosong=False, model=model, profil=profil, k=k,
        film_suka=[model.films[f] for f in profil["suka"]],
        film_tinggi=[(model.films[f], r) for f, r in profil["tinggi"].items()],
        film_riwayat=[model.films[f] for f in profil["riwayat"]],
        peringkat=[(model.films[fid], skor) for fid, skor in hasil], ids_peringkat=ids_peringkat,
        term_profil=model.term_teratas_profil(profil),
        rincian=model.rincian(profil, id_film) if id_film else None,
        sudah_terpakai=id_film in kecuali if id_film else False)


# ============================================================== evaluasi ====
def _evaluasi_terbuka(uid, k):
    return db.ambil("SELECT * FROM evaluasi WHERE id_pengguna=%s AND k=%s AND selesai=0 "
                    "ORDER BY id_evaluasi DESC LIMIT 1", (uid, k), satu=True)


@app.route("/evaluasi")
@wajib_admin
def evaluasi():
    return redirect(url_for("admin_evaluasi"))


# ================================================================== admin ====
@app.route("/admin")
@wajib_admin
def admin_beranda():
    pref = db.ambil(
        "SELECT COALESCE(SUM(suka=1 AND sumber='detail'), 0) AS suka, "
        "COALESCE(SUM(suka=0 AND sumber='detail'), 0) AS tidak "
        "FROM preferensi_suka",
        satu=True)
    suka_n, tidak_n = int(pref["suka"] or 0), int(pref["tidak"] or 0)
    total_pref = suka_n + tidak_n
    rata_p = db.ambil("SELECT AVG(nilai_precision) AS rata FROM evaluasi WHERE selesai=1", satu=True)["rata"]
    penilaian = db.ambil("SELECT COUNT(*) AS n, AVG(rating) AS rata FROM penilaian_web", satu=True) or {}
    ringkas = {
        "film": db.ambil("SELECT COUNT(*) AS n FROM film", satu=True)["n"],
        "pengguna": db.ambil("SELECT COUNT(*) AS n FROM pengguna WHERE peran='pengguna'", satu=True)["n"],
        "rating": db.ambil("SELECT COUNT(*) AS n FROM rating", satu=True)["n"],
        "evaluasi": db.ambil("SELECT COUNT(*) AS n FROM evaluasi WHERE selesai=1", satu=True)["n"],
        "suka": suka_n,
        "tidak": tidak_n,
        "tingkat_suka": round(suka_n / total_pref * 100, 1) if total_pref else None,
        "rata_precision": float(rata_p) if rata_p is not None else None,
        "ulasan_web": int(penilaian.get("n") or 0),
        "rata_web": float(penilaian["rata"]) if penilaian.get("rata") is not None else None,
    }
    return render_template("admin_beranda.html", ringkas=ringkas)


@app.route("/admin/film")
@wajib_admin
def admin_film():
    q = request.args.get("q", "").strip()
    try:
        halaman = max(1, int(request.args.get("hal", "1")))
    except ValueError:
        halaman = 1
    per = 30
    where, args = ("judul LIKE %s", [f"%{q}%"]) if q else ("1=1", [])
    total = db.ambil(f"SELECT COUNT(*) AS n FROM film WHERE {where}", args, satu=True)["n"]
    films = db.ambil(f"SELECT id_film, id_tmdb, judul, tahun_rilis, genre, negara FROM film WHERE {where} "
                     "ORDER BY judul LIMIT %s OFFSET %s", args + [per, (halaman - 1) * per])
    return render_template("admin_film.html", films=films, total=total, q=q,
                           qs=urlencode({"q": q}) if q else "",
                           halaman=halaman, jumlah_halaman=max(1, -(-total // per)),
                           sinkron=dict(_sinkron), tahun_bawaan=app.config["TAHUN_RILIS"])


def _kerja_sinkron(tahun, max_halaman, target):
    with app.app_context():
        conn = db.koneksi_baru()
        try:
            klien = TMDB(app.config["TMDB_TOKEN"])

            def simpan(baris):
                with conn.cursor() as cur:
                    cur.execute(db.SQL_UPSERT_FILM, baris)

            def lapor(pesan):
                _sinkron["pesan"] = pesan

            t, d = sinkronkan(klien, tahun, max_halaman, target, simpan, lapor)
            _sinkron.update(tersimpan=t, dilewati=d, pesan=f"Selesai. Tersimpan {t} film, dilewati {d} (atribut tidak lengkap).")
        except Exception as e:  # noqa: BLE001 - ditampilkan ke admin
            _sinkron["galat"] = str(e)
        finally:
            conn.close()
            buang_cache()
            _sinkron["berjalan"] = False


@app.route("/admin/film/sinkron", methods=["POST"])
@wajib_admin
def admin_sinkron():
    if _sinkron["berjalan"]:
        flash("Sinkronisasi sedang berjalan.", "info")
        return redirect(url_for("admin_film"))
    if not app.config["TMDB_TOKEN"]:
        flash("TMDB_TOKEN belum diisi di file .env.", "galat")
        return redirect(url_for("admin_film"))
    try:
        tahun = int(request.form.get("tahun", app.config["TAHUN_RILIS"]))
        max_halaman = max(1, min(500, int(request.form.get("max_halaman", 10))))
        target = max(0, int(request.form.get("target", 0)))
    except ValueError:
        abort(400)
    _sinkron.update(berjalan=True, pesan="Memulai sinkronisasi...", galat=None, tersimpan=None,
                    dilewati=None, mulai=time.strftime("%H:%M:%S"))
    threading.Thread(target=_kerja_sinkron, args=(tahun, max_halaman, target), daemon=True).start()
    return redirect(url_for("admin_film"))


@app.route("/admin/film/<int:id_film>/hapus", methods=["POST"])
@wajib_admin
def admin_hapus_film(id_film):
    db.jalankan("DELETE FROM film WHERE id_film=%s", (id_film,))
    buang_cache()
    flash("Film dihapus.", "info")
    return redirect(url_for("admin_film"))


@app.route("/admin/pengguna")
@wajib_admin
def admin_pengguna():
    baris = db.ambil(
        "SELECT p.id_pengguna, p.nama, p.email, p.peran, p.onboarding_selesai, p.tanggal_daftar, "
        "(SELECT COUNT(*) FROM rating r WHERE r.id_pengguna=p.id_pengguna) AS jumlah_rating, "
        "(SELECT COUNT(*) FROM riwayat_tontonan h WHERE h.id_pengguna=p.id_pengguna) AS jumlah_riwayat, "
        "(SELECT COUNT(*) FROM preferensi_suka ps WHERE ps.id_pengguna=p.id_pengguna AND ps.sumber='onboarding') AS jumlah_onboarding, "
        "(SELECT COUNT(*) FROM preferensi_suka ps WHERE ps.id_pengguna=p.id_pengguna AND ps.suka=1 AND ps.sumber='detail') AS jumlah_suka, "
        "(SELECT COUNT(*) FROM preferensi_suka ps WHERE ps.id_pengguna=p.id_pengguna AND ps.suka=0 AND ps.sumber='detail') AS jumlah_tidak "
        "FROM pengguna p ORDER BY p.tanggal_daftar DESC")
    id_filter = request.args.get("pengguna", type=int)
    sql_onb = (
        "SELECT ps.id_pengguna, ps.id_film, ps.suka, ps.tanggal, "
        "p.nama AS nama_pengguna, p.email, f.judul, f.tahun_rilis, f.genre "
        "FROM preferensi_suka ps "
        "JOIN pengguna p ON p.id_pengguna=ps.id_pengguna "
        "JOIN film f ON f.id_film=ps.id_film "
        "WHERE ps.sumber='onboarding' "
    )
    if id_filter:
        sql_onb += "AND ps.id_pengguna=%s "
        args_onb = (id_filter,)
    else:
        args_onb = ()
    sql_onb += "ORDER BY ps.tanggal DESC, p.nama, f.judul"
    data_onboarding = db.ambil(sql_onb, args_onb)
    pengguna_dipilih = next((b for b in baris if b["id_pengguna"] == id_filter), None) if id_filter else None
    return render_template(
        "admin_pengguna.html", baris=baris, data_onboarding=data_onboarding,
        id_filter=id_filter, pengguna_dipilih=pengguna_dipilih)


@app.route("/admin/pengguna/<int:id_pengguna>/onboarding/<int:id_film>/hapus", methods=["POST"])
@wajib_admin
def admin_hapus_onboarding_item(id_pengguna, id_film):
    db.jalankan(
        "DELETE FROM preferensi_suka WHERE id_pengguna=%s AND id_film=%s AND sumber='onboarding'",
        (id_pengguna, id_film))
    bentuk_profil(id_pengguna)
    flash("Data pilihan onboarding dihapus.", "info")
    id_filter = request.form.get("filter_pengguna", type=int)
    return redirect(url_for("admin_pengguna", pengguna=id_filter) if id_filter else url_for("admin_pengguna"))


@app.route("/admin/pengguna/<int:id_pengguna>/onboarding/hapus-semua", methods=["POST"])
@wajib_admin
def admin_hapus_onboarding_semua(id_pengguna):
    db.jalankan("DELETE FROM preferensi_suka WHERE id_pengguna=%s AND sumber='onboarding'", (id_pengguna,))
    db.jalankan("UPDATE pengguna SET onboarding_selesai=0 WHERE id_pengguna=%s AND peran='pengguna'", (id_pengguna,))
    bentuk_profil(id_pengguna)
    flash("Semua data pilihan onboarding pengguna dihapus.", "info")
    id_filter = request.form.get("filter_pengguna", type=int)
    return redirect(url_for("admin_pengguna", pengguna=id_filter) if id_filter else url_for("admin_pengguna"))


@app.route("/admin/pengguna/<int:id_pengguna>/hapus", methods=["POST"])
@wajib_admin
def admin_hapus_pengguna(id_pengguna):
    if id_pengguna == session["uid"]:
        flash("Akun yang sedang dipakai tidak bisa dihapus.", "galat")
    else:
        db.jalankan("DELETE FROM pengguna WHERE id_pengguna=%s", (id_pengguna,))
        flash("Pengguna dihapus.", "info")
    return redirect(url_for("admin_pengguna"))


@app.route("/admin/evaluasi")
@wajib_admin
def admin_evaluasi():
    k = app.config["K_EVALUASI"]
    pengguna_uji = db.ambil(
        "SELECT id_pengguna, nama, email FROM pengguna "
        "WHERE peran='pengguna' AND onboarding_selesai=1 ORDER BY nama")
    uid_uji = request.args.get("pengguna", type=int)
    lihat = request.args.get("lihat", type=int)

    uji_aktif = None
    uji_detail = []
    uji_kosong = False
    sudah_dievaluasi = False
    hasil_lihat = None
    hasil_detail = []
    pengguna_dipilih = next((p for p in pengguna_uji if p["id_pengguna"] == uid_uji), None) if uid_uji else None

    if pengguna_dipilih:
        e_selesai = db.ambil(
            "SELECT e.*, p.nama, p.email FROM evaluasi e JOIN pengguna p ON p.id_pengguna=e.id_pengguna "
            "WHERE e.id_pengguna=%s AND e.k=%s AND e.selesai=1 ORDER BY e.id_evaluasi DESC LIMIT 1",
            (uid_uji, k), satu=True)
        if e_selesai:
            sudah_dievaluasi = True
            hasil_lihat = e_selesai
            hasil_detail = json.loads(e_selesai["detail"])
        else:
            e = _evaluasi_terbuka(uid_uji, k)
            model = ambil_model()
            profil, _, _ = bentuk_profil(uid_uji, model)
            rated_rows = db.ambil(
                "SELECT id_film, nilai_rating FROM rating WHERE id_pengguna=%s "
                "ORDER BY tanggal_rating DESC LIMIT %s", (uid_uji, k))
            rated_ids = [r["id_film"] for r in rated_rows if r["id_film"] in model.films]

            if rated_ids:
                sumber_ids = list(rated_ids)
                if len(sumber_ids) < k:
                    if e is not None:
                        for d in json.loads(e["detail"]):
                            if d["id_film"] in model.films and d["id_film"] not in sumber_ids:
                                sumber_ids.append(d["id_film"])
                    if len(sumber_ids) < k:
                        _, _, hasil_tambahan, _, _ = hitung_rekomendasi(uid_uji, k)
                        for fid, _ in hasil_tambahan:
                            if fid not in sumber_ids:
                                sumber_ids.append(fid)
                    sumber_ids = sumber_ids[:k]
                detail_baru = [
                    {
                        "id_film": fid,
                        "judul": model.films[fid]["judul"],
                        "skor": round(model.cosine_vektor(profil["p"], profil["norma"], fid), 6) if profil["p"] else 0.0,
                    }
                    for fid in sumber_ids
                ]
                if e is None:
                    idv = db.jalankan("INSERT INTO evaluasi (id_pengguna, k, detail) VALUES (%s,%s,%s)",
                                      (uid_uji, k, json.dumps(detail_baru, ensure_ascii=False)))
                    e = db.ambil("SELECT * FROM evaluasi WHERE id_evaluasi=%s", (idv,), satu=True)
                else:
                    detail_json = json.dumps(detail_baru, ensure_ascii=False)
                    db.jalankan("UPDATE evaluasi SET detail=%s WHERE id_evaluasi=%s", (detail_json, e["id_evaluasi"]))
                    e = dict(e)
                    e["detail"] = detail_json
            elif e is None:
                model, _, hasil, _, _ = hitung_rekomendasi(uid_uji, k)
                if not hasil:
                    uji_kosong = True
                else:
                    detail_baru = [{"id_film": fid, "judul": model.films[fid]["judul"], "skor": round(skor, 6)}
                                   for fid, skor in hasil]
                    idv = db.jalankan("INSERT INTO evaluasi (id_pengguna, k, detail) VALUES (%s,%s,%s)",
                                      (uid_uji, k, json.dumps(detail_baru, ensure_ascii=False)))
                    e = db.ambil("SELECT * FROM evaluasi WHERE id_evaluasi=%s", (idv,), satu=True)

            if e is not None:
                uji_aktif = e
                uji_detail = json.loads(e["detail"])
                rating = sumber_pengguna(uid_uji)["rating"]
                film_map = {f["id_film"]: f for f in film_untuk_kartu([d["id_film"] for d in uji_detail])}
                for d in uji_detail:
                    d["film"] = film_map.get(d["id_film"])
                    d["rating"] = rating.get(d["id_film"])

    if lihat and not hasil_lihat:
        hasil_lihat = db.ambil(
            "SELECT e.*, p.nama, p.email FROM evaluasi e JOIN pengguna p ON p.id_pengguna=e.id_pengguna "
            "WHERE e.id_evaluasi=%s AND e.selesai=1", (lihat,), satu=True)
        if hasil_lihat:
            hasil_detail = json.loads(hasil_lihat["detail"])

    baris = db.ambil(
        "SELECT e.id_evaluasi, e.id_pengguna, p.nama, e.k, e.jumlah_relevan, e.nilai_precision, e.tanggal "
        "FROM evaluasi e JOIN pengguna p ON p.id_pengguna=e.id_pengguna WHERE e.selesai=1 ORDER BY e.tanggal DESC")
    per_orang = {}
    for b in baris:
        per_orang.setdefault(b["k"], {}).setdefault(b["id_pengguna"], []).append(float(b["nilai_precision"]))
    ringkasan = []
    for kk, grup in sorted(per_orang.items()):
        nilai_orang = [sum(v) / len(v) for v in grup.values()]
        ringkasan.append({"k": kk, "n": len(nilai_orang), "rata": sum(nilai_orang) / len(nilai_orang)})
    return render_template(
        "admin_evaluasi.html", baris=baris, ringkasan=ringkasan, k=k,
        pengguna_uji=pengguna_uji, pengguna_dipilih=pengguna_dipilih,
        uji_aktif=uji_aktif, uji_detail=uji_detail, uji_kosong=uji_kosong,
        sudah_dievaluasi=sudah_dievaluasi, hasil_lihat=hasil_lihat, hasil_detail=hasil_detail)


@app.route("/admin/evaluasi/hitung", methods=["POST"])
@wajib_admin
def admin_evaluasi_hitung():
    id_eval = request.form.get("id_evaluasi", type=int) or 0
    e = db.ambil("SELECT * FROM evaluasi WHERE id_evaluasi=%s AND selesai=0", (id_eval,), satu=True)
    if not e:
        abort(404)
    uid_uji = e["id_pengguna"]
    detail = json.loads(e["detail"])
    rating_input = {}
    for d in detail:
        fid = d["id_film"]
        val = request.form.get(f"rating_{fid}", type=int)
        if val not in range(1, 6):
            flash("Isi rating 1 sampai 5 untuk seluruh film rekomendasi.", "galat")
            return redirect(url_for("admin_evaluasi", pengguna=uid_uji))
        rating_input[fid] = val

    for fid, val in rating_input.items():
        db.jalankan(
            "INSERT INTO rating (id_pengguna, id_film, nilai_rating) VALUES (%s,%s,%s) "
            "ON DUPLICATE KEY UPDATE nilai_rating=VALUES(nilai_rating)", (uid_uji, fid, val))
    bentuk_profil(uid_uji)

    flags = []
    for d in detail:
        d["rating"] = rating_input[d["id_film"]]
        d["relevan"] = d["rating"] >= app.config["BATAS_SUKA"]
        flags.append(d["relevan"])
    nilai = precision_at_k(flags)
    db.jalankan("UPDATE evaluasi SET jumlah_relevan=%s, nilai_precision=%s, detail=%s, selesai=1 WHERE id_evaluasi=%s",
                (sum(flags), round(nilai, 4), json.dumps(detail, ensure_ascii=False), e["id_evaluasi"]))
    flash(f"Evaluasi Precision@{e['k']} disimpan ({sum(flags)}/{e['k']} relevan = {nilai:.2f}).", "info")
    return redirect(url_for("admin_evaluasi", lihat=e["id_evaluasi"]))


@app.route("/admin/evaluasi/baru", methods=["POST"])
@wajib_admin
def admin_evaluasi_baru():
    uid_uji = request.form.get("id_pengguna", type=int)
    if not uid_uji:
        abort(400)
    db.jalankan("DELETE FROM evaluasi WHERE id_pengguna=%s AND k=%s AND selesai=0",
                (uid_uji, app.config["K_EVALUASI"]))
    return redirect(url_for("admin_evaluasi", pengguna=uid_uji))


@app.route("/admin/evaluasi/<int:id_evaluasi>/hapus", methods=["POST"])
@wajib_admin
def admin_evaluasi_hapus(id_evaluasi):
    db.jalankan("DELETE FROM evaluasi WHERE id_evaluasi=%s", (id_evaluasi,))
    flash("Data evaluasi dihapus.", "info")
    return redirect(url_for("admin_evaluasi"))


# ============================================================= halaman galat ===
_PESAN_GALAT = {
    400: ("Permintaan tidak valid", "Periksa kembali data atau muat ulang halaman lalu coba lagi."),
    403: ("Akses ditolak", "Kamu tidak memiliki izin untuk membuka halaman ini."),
    404: ("Halaman tidak ditemukan", "Film atau halaman yang kamu cari tidak tersedia."),
    500: ("Terjadi kesalahan server", "Maaf, ada gangguan sementara pada sistem. Silakan coba lagi."),
}


@app.errorhandler(400)
@app.errorhandler(403)
@app.errorhandler(404)
@app.errorhandler(500)
def tangani_galat(e):
    kode = getattr(e, "code", 500)
    judul, keterangan = _PESAN_GALAT.get(kode, _PESAN_GALAT[500])
    detail = getattr(e, "description", "") if kode == 400 else ""
    return render_template("galat.html", kode=kode, judul=judul, keterangan=keterangan, detail=detail), kode


# ============================================================ perintah CLI ====
@app.cli.command("init-db")
def cli_init_db():
    """Buat database dan semua tabel."""
    db.init_db(os.path.join(os.path.dirname(__file__), "schema.sql"))
    click.echo("Database dan tabel siap.")


@app.cli.command("create-admin")
@click.option("--nama", prompt=True)
@click.option("--email", prompt=True)
@click.password_option()
def cli_create_admin(nama, email, password):
    """Buat akun admin."""
    email = email.strip().lower()
    if db.ambil("SELECT 1 FROM pengguna WHERE email=%s", (email,), satu=True):
        raise click.ClickException("Email sudah terdaftar.")
    db.jalankan("INSERT INTO pengguna (nama, email, kata_sandi, peran, onboarding_selesai) VALUES (%s,%s,%s,'admin',1)",
                (nama, email, generate_password_hash(password)))
    click.echo(f"Admin {email} dibuat.")


@app.cli.command("sync-tmdb")
@click.option("--tahun", default=lambda: app.config["TAHUN_RILIS"], show_default="TAHUN_RILIS di .env")
@click.option("--max-halaman", default=100, show_default=True, help="Maksimal halaman kandidat (20 film per halaman).")
@click.option("--target", default=0, show_default=True, help="Berhenti setelah sekian film lengkap tersimpan. 0 = tanpa batas.")
def cli_sync(tahun, max_halaman, target):
    """Ambil film dari TMDb API dan simpan ke MySQL (hanya yang lima atributnya lengkap)."""
    try:
        klien = TMDB(app.config["TMDB_TOKEN"])
        conn = db.get_db()

        def simpan(baris):
            with conn.cursor() as cur:
                cur.execute(db.SQL_UPSERT_FILM, baris)

        tersimpan, dilewati = sinkronkan(klien, tahun, max_halaman, target, simpan, click.echo)
    except TMDBError as e:
        raise click.ClickException(str(e))
    click.echo(f"Selesai. Tersimpan: {tersimpan} film. Dilewati karena atribut tidak lengkap: {dilewati}.")


@app.cli.command("import-csv")
@click.argument("berkas", type=click.Path(exists=True))
def cli_import_csv(berkas):
    """Cadangan offline: impor CSV (kolom tmdb_id, judul, tahun_rilis, genre, sinopsis, sutradara, aktor, negara_produksi)."""
    conn = db.get_db()
    n = 0
    with open(berkas, encoding="utf-8-sig", newline="") as f, conn.cursor() as cur:
        for b in csv.DictReader(f):
            cur.execute(db.SQL_UPSERT_FILM, {
                "id_tmdb": int(b["tmdb_id"]), "judul": b["judul"], "tahun_rilis": int(b["tahun_rilis"]),
                "genre": b["genre"], "sinopsis": b["sinopsis"], "sutradara": b["sutradara"], "aktor": b["aktor"],
                "negara": b.get("negara_produksi") or b.get("negara", ""), "poster_path": b.get("poster_path") or None,
                "popularitas": float(b["popularitas"]) if b.get("popularitas") else None})
            n += 1
    click.echo(f"{n} film diimpor.")


@app.cli.command("lengkapi-poster")
@click.option("--batas", default=0, show_default=True, help="Maksimal film yang diproses. 0 = semua yang belum punya poster.")
@click.option("--pekerja", default=6, show_default=True, help="Jumlah koneksi paralel ke TMDb.")
def cli_lengkapi_poster(batas, pekerja):
    """Lengkapi poster_path dan popularitas dari TMDb untuk film di database yang belum punya poster."""
    sql = "SELECT id_film, id_tmdb FROM film WHERE poster_path IS NULL OR poster_path='' ORDER BY id_film"
    baris = db.ambil(f"{sql} LIMIT %s", (batas,)) if batas > 0 else db.ambil(sql)
    if not baris:
        click.echo("Semua film sudah punya poster.")
        return
    daftar = [(r["id_film"], r["id_tmdb"]) for r in baris]
    click.echo(f"Mengambil poster dari TMDb untuk {len(daftar)} film...")
    try:
        hasil = lengkapi_poster_banyak(app.config["TMDB_TOKEN"], daftar, pekerja=pekerja, lapor=click.echo)
    except TMDBError as e:
        raise click.ClickException(str(e))
    conn = db.get_db()
    diperbarui = 0
    with conn.cursor() as cur:
        for id_film, poster_path, popularitas in hasil:
            cur.execute(
                "UPDATE film SET poster_path=COALESCE(NULLIF(poster_path, ''), %s), "
                "popularitas=COALESCE(popularitas, %s) WHERE id_film=%s",
                (poster_path, popularitas, id_film))
            if poster_path:
                diperbarui += 1
    buang_cache()
    click.echo(f"Selesai. {diperbarui} poster film berhasil disimpan ke database.")


if __name__ == "__main__":
    app.run(debug=os.getenv("FLASK_DEBUG") == "1")
