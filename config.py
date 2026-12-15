import os

from dotenv import load_dotenv

load_dotenv()


class Config:
    SECRET_KEY = os.getenv("SECRET_KEY", "ganti-dengan-kunci-acak")
    TMDB_TOKEN = os.getenv("TMDB_TOKEN", "")
    DB_HOST = os.getenv("DB_HOST", "127.0.0.1")
    DB_PORT = int(os.getenv("DB_PORT", "3306"))
    DB_USER = os.getenv("DB_USER", "root")
    DB_PASSWORD = os.getenv("DB_PASSWORD", "")
    DB_NAME = os.getenv("DB_NAME", "rekomendasi_film")
    TAHUN_RILIS = int(os.getenv("TAHUN_RILIS", "2024"))
    TOP_K = int(os.getenv("TOP_K", "10"))                 # jumlah rekomendasi di Beranda
    K_EVALUASI = int(os.getenv("K_EVALUASI", "5"))        # K bawaan untuk Precision@K
    BATAS_SUKA = int(os.getenv("BATAS_SUKA", "4"))        # rating >= batas = rating tinggi = relevan
    # Bobot profil: Pu = ALPHA*V_suka + BETA*V_rating + GAMMA*V_tonton (proposal 3.4, jumlahnya 1)
    ALPHA = float(os.getenv("ALPHA", "0.5"))
    BETA = float(os.getenv("BETA", "0.3"))
    GAMMA = float(os.getenv("GAMMA", "0.2"))
    MIN_ONBOARDING = int(os.getenv("MIN_ONBOARDING", "5"))
    JUMLAH_ONBOARDING = int(os.getenv("JUMLAH_ONBOARDING", "50"))
    JUMLAH_PER_HALAMAN = 24
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
