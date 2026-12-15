"""Klien TMDb API: mengambil film dan melengkapi lima atribut (genre, sinopsis, sutradara, aktor, negara)."""
from concurrent.futures import ThreadPoolExecutor, as_completed
import threading
import time

import requests

BASE = "https://api.themoviedb.org/3"
JUMLAH_AKTOR = 10
_PROVIDER_TTL = 6 * 3600
_provider_lock = threading.Lock()
_provider_cache = {}
_detail_cache = {}
_KATEGORI_TONTON = (
    ("flatrate", "Langganan"),
    ("free", "Gratis"),
    ("ads", "Iklan"),
    ("rent", "Sewa"),
    ("buy", "Beli"),
)


class TMDBError(Exception):
    pass


class TMDB:
    def __init__(self, token):
        if not token:
            raise TMDBError("TMDB_TOKEN kosong. Isi TMDB_TOKEN di file .env.")
        self.s = requests.Session()
        self.s.headers.update({"Authorization": f"Bearer {token}", "accept": "application/json"})

    def _get(self, path, params=None, coba=4):
        for percobaan in range(coba):
            try:
                r = self.s.get(f"{BASE}{path}", params=params, timeout=20)
            except requests.RequestException as e:
                if percobaan == coba - 1:
                    raise TMDBError(f"Gagal terhubung ke TMDb: {e}") from e
                time.sleep(1.5 * (percobaan + 1))
                continue
            if r.status_code == 429:
                time.sleep(int(r.headers.get("Retry-After", "2")) + 1)
                continue
            if r.status_code == 401:
                raise TMDBError("Token ditolak TMDb (401). Periksa TMDB_TOKEN: harus 'API Read Access Token'.")
            if r.status_code >= 500:
                time.sleep(1.5 * (percobaan + 1))
                continue
            r.raise_for_status()
            return r.json()
        raise TMDBError(f"TMDb tidak merespons dengan benar untuk {path}")

    def kandidat(self, tahun, halaman):
        data = self._get("/discover/movie", {
            "primary_release_year": tahun, "language": "en-US", "include_adult": "false",
            "sort_by": "popularity.desc", "page": halaman,
        })
        return data.get("results", []), data.get("total_pages", 0)

    def detail(self, tmdb_id):
        return self._get(f"/movie/{tmdb_id}", {"language": "en-US", "append_to_response": "credits"})


def ubah_ke_baris(d):
    """Ubah respons detail TMDb menjadi satu baris film. None jika ada atribut yang kosong."""
    genre = " | ".join(g["name"] for g in d.get("genres", []) if g.get("name"))
    sinopsis = (d.get("overview") or "").strip()
    kru = d.get("credits", {}).get("crew", [])
    sutradara = " | ".join(dict.fromkeys(c["name"] for c in kru if c.get("job") == "Director" and c.get("name")))
    pemeran = sorted(d.get("credits", {}).get("cast", []), key=lambda c: c.get("order", 999))
    aktor = " | ".join(c["name"] for c in pemeran[:JUMLAH_AKTOR] if c.get("name"))
    negara = " | ".join(c["name"] for c in d.get("production_countries", []) if c.get("name"))
    tahun = (d.get("release_date") or "")[:4]
    if not (genre and sinopsis and sutradara and aktor and negara and tahun.isdigit()):
        return None
    return {
        "id_tmdb": d["id"], "judul": d.get("title") or d.get("original_title") or "",
        "tahun_rilis": int(tahun), "genre": genre, "sinopsis": sinopsis, "sutradara": sutradara,
        "aktor": aktor, "negara": negara, "poster_path": d.get("poster_path"),
        "popularitas": d.get("popularity"),
    }


def sinkronkan(klien, tahun, max_halaman, target, simpan, lapor=print):
    """Ambil film dari TMDb, simpan hanya yang lima atributnya lengkap.

    target = 0 berarti tidak dibatasi. Mengembalikan (tersimpan, dilewati).
    """
    tersimpan = dilewati = 0
    for halaman in range(1, max_halaman + 1):
        hasil, total_halaman = klien.kandidat(tahun, halaman)
        if not hasil:
            break
        for kandidat in hasil:
            baris = ubah_ke_baris(klien.detail(kandidat["id"]))
            if baris is None:
                dilewati += 1
                continue
            simpan(baris)
            tersimpan += 1
            if target and tersimpan >= target:
                return tersimpan, dilewati
            time.sleep(0.03)
        lapor(f"Halaman {halaman}/{min(max_halaman, total_halaman)}: tersimpan {tersimpan}, dilewati {dilewati}")
        if halaman >= total_halaman:
            break
    return tersimpan, dilewati


def _ekstrak_tempat_nonton(data_region, link_bawaan):
    providers = []
    terlihat = set()
    for kunci_kat, label in _KATEGORI_TONTON:
        for p in (data_region or {}).get(kunci_kat) or []:
            pid = p.get("provider_id")
            nama = p.get("provider_name")
            if not nama or pid in terlihat:
                continue
            terlihat.add(pid)
            logo_path = p.get("logo_path")
            providers.append({
                "nama": nama,
                "jenis": label,
                "logo": f"https://image.tmdb.org/t/p/w45{logo_path}" if logo_path else None,
            })
            if len(providers) >= 8:
                break
        if len(providers) >= 8:
            break
    return {"link": (data_region or {}).get("link") or link_bawaan, "providers": providers}


def ambil_tempat_nonton(token, tmdb_id, region="ID"):
    """Ambil daftar platform streaming resmi dari TMDb Watch Providers untuk suatu region.

    Mengembalikan dict {"link": url_tmdb_watch, "providers": [...]}.
    Tidak melempar error saat jaringan/API bermasalah agar halaman detail tetap terbuka.
    """
    link_bawaan = f"https://www.themoviedb.org/movie/{tmdb_id}/watch"
    if not token or not tmdb_id:
        return {"link": link_bawaan, "providers": []}

    kunci = (int(tmdb_id), region)
    sekarang = time.time()
    with _provider_lock:
        entri = _provider_cache.get(kunci)
        if entri and sekarang - entri[0] < _PROVIDER_TTL:
            return entri[1]

    try:
        r = requests.get(
            f"{BASE}/movie/{tmdb_id}/watch/providers",
            headers={"Authorization": f"Bearer {token}", "accept": "application/json"},
            timeout=3.5,
        )
        if r.status_code != 200:
            return {"link": link_bawaan, "providers": []}
        data_region = (r.json().get("results") or {}).get(region) or {}
    except (requests.RequestException, ValueError):
        return {"link": link_bawaan, "providers": []}

    hasil = _ekstrak_tempat_nonton(data_region, link_bawaan)
    with _provider_lock:
        if len(_provider_cache) >= 500:
            _provider_cache.clear()
        _provider_cache[kunci] = (sekarang, hasil)
    return hasil


def ambil_detail_tambahan(token, tmdb_id, region="ID"):
    """Ambil pemeran (foto + peran), poster cadangan, dan tempat nonton dalam satu panggilan TMDb."""
    link_bawaan = f"https://www.themoviedb.org/movie/{tmdb_id}/watch"
    kosong = {"poster_path": None, "pemeran": [], "tempat_nonton": {"link": link_bawaan, "providers": []}}
    if not token or not tmdb_id:
        return kosong

    kunci = (int(tmdb_id), region)
    sekarang = time.time()
    with _provider_lock:
        entri = _detail_cache.get(kunci)
        if entri and sekarang - entri[0] < _PROVIDER_TTL:
            return entri[1]

    try:
        r = requests.get(
            f"{BASE}/movie/{tmdb_id}",
            params={"language": "en-US", "append_to_response": "credits,watch/providers"},
            headers={"Authorization": f"Bearer {token}", "accept": "application/json"},
            timeout=3.5,
        )
        if r.status_code != 200:
            return kosong
        d = r.json()
    except (requests.RequestException, ValueError):
        return kosong

    cast_raw = sorted((d.get("credits") or {}).get("cast") or [], key=lambda c: c.get("order", 999))
    pemeran = []
    for c in cast_raw[:15]:
        nama = (c.get("name") or "").strip()
        if not nama:
            continue
        foto_path = c.get("profile_path")
        pemeran.append({
            "nama": nama,
            "peran": (c.get("character") or "").strip(),
            "foto": f"https://image.tmdb.org/t/p/w185{foto_path}" if foto_path else None,
        })
    pemeran.sort(key=lambda p: p["foto"] is None)

    data_region = ((d.get("watch/providers") or {}).get("results") or {}).get(region) or {}
    hasil = {
        "poster_path": d.get("poster_path"),
        "pemeran": pemeran,
        "tempat_nonton": _ekstrak_tempat_nonton(data_region, link_bawaan),
    }
    with _provider_lock:
        if len(_detail_cache) >= 500:
            _detail_cache.clear()
        _detail_cache[kunci] = (sekarang, hasil)
    return hasil


def lengkapi_poster_banyak(token, daftar_film, pekerja=6, lapor=None):
    """Ambil poster_path dan popularitas dari TMDb secara paralel untuk daftar (id_film, id_tmdb)."""
    if not token:
        raise TMDBError("TMDB_TOKEN kosong. Isi TMDB_TOKEN di file .env.")
    total = len(daftar_film)
    if total == 0:
        return []

    tls = threading.local()

    def _sesi():
        if not hasattr(tls, "s"):
            s = requests.Session()
            s.headers.update({"Authorization": f"Bearer {token}", "accept": "application/json"})
            tls.s = s
        return tls.s

    def _ambil_satu(item):
        id_film, id_tmdb = item
        s = _sesi()
        for coba in range(3):
            try:
                r = s.get(f"{BASE}/movie/{id_tmdb}", timeout=10)
            except requests.RequestException:
                time.sleep(0.5 * (coba + 1))
                continue
            if r.status_code == 401:
                raise TMDBError("Token ditolak TMDb (401). Periksa TMDB_TOKEN di file .env.")
            if r.status_code == 404:
                return None
            if r.status_code == 429:
                time.sleep(int(r.headers.get("Retry-After", "2")) + 1)
                continue
            if r.status_code >= 500:
                time.sleep(0.5 * (coba + 1))
                continue
            if r.status_code != 200:
                return None
            d = r.json()
            poster_path = d.get("poster_path")
            popularitas = d.get("popularity")
            if poster_path or popularitas is not None:
                return (id_film, poster_path, popularitas)
            return None
        return None

    hasil = []
    ketemu_poster = 0
    with ThreadPoolExecutor(max_workers=max(1, pekerja)) as pool:
        futures = [pool.submit(_ambil_satu, item) for item in daftar_film]
        for idx, fut in enumerate(as_completed(futures), 1):
            res = fut.result()
            if res is not None:
                hasil.append(res)
                if res[1]:
                    ketemu_poster += 1
            if lapor and (idx % 100 == 0 or idx == total):
                lapor(f"Memproses {idx}/{total} film: {ketemu_poster} poster ditemukan")
    return hasil
