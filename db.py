import threading

import pymysql
import pymysql.cursors
from flask import current_app, g

_migrasi_lock = threading.Lock()
_migrasi_selesai = False


def koneksi_baru(dengan_db=True):
    cfg = current_app.config
    return pymysql.connect(
        host=cfg["DB_HOST"], port=cfg["DB_PORT"], user=cfg["DB_USER"],
        password=cfg["DB_PASSWORD"], database=cfg["DB_NAME"] if dengan_db else None,
        charset="utf8mb4", cursorclass=pymysql.cursors.DictCursor, autocommit=True,
    )


def _pastikan_skema(conn):
    """Tambahkan kolom baru pada tabel lama jika memakai database versi sebelumnya."""
    global _migrasi_selesai
    if _migrasi_selesai or current_app.config.get("TESTING"):
        return
    with _migrasi_lock:
        if _migrasi_selesai:
            return
        migrasi = [
            (
                "preferensi_suka",
                "sumber",
                "ALTER TABLE preferensi_suka "
                "ADD COLUMN sumber ENUM('onboarding','detail') NOT NULL DEFAULT 'onboarding' AFTER suka",
            ),
            (
                "pengguna",
                "foto_profil",
                "ALTER TABLE pengguna ADD COLUMN foto_profil VARCHAR(255) NULL AFTER onboarding_selesai",
            ),
        ]
        with conn.cursor() as cur:
            for tabel, kolom, alter_sql in migrasi:
                cur.execute(
                    "SELECT 1 FROM INFORMATION_SCHEMA.COLUMNS "
                    "WHERE TABLE_SCHEMA=%s AND TABLE_NAME=%s AND COLUMN_NAME=%s",
                    (current_app.config["DB_NAME"], tabel, kolom),
                )
                if cur.fetchone() is None:
                    cur.execute(alter_sql)
            cur.execute(
                "CREATE TABLE IF NOT EXISTS penilaian_web ("
                "id_penilaian INT AUTO_INCREMENT PRIMARY KEY, "
                "id_pengguna INT NOT NULL UNIQUE, "
                "rating TINYINT NOT NULL, "
                "ulasan TEXT NOT NULL, "
                "tanggal TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP, "
                "FOREIGN KEY (id_pengguna) REFERENCES pengguna(id_pengguna) ON DELETE CASCADE, "
                "CHECK (rating BETWEEN 1 AND 5)"
                ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4"
            )
        _migrasi_selesai = True


def get_db():
    if "db" not in g:
        g.db = koneksi_baru()
        _pastikan_skema(g.db)
    return g.db


def tutup_db(_error=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def ambil(sql, args=(), satu=False):
    with get_db().cursor() as cur:
        cur.execute(sql, args)
        return cur.fetchone() if satu else cur.fetchall()


def jalankan(sql, args=()):
    with get_db().cursor() as cur:
        cur.execute(sql, args)
        return cur.lastrowid


def init_db(path_schema):
    """Buat database (jika belum ada) lalu semua tabel."""
    nama = current_app.config["DB_NAME"]
    conn = koneksi_baru(dengan_db=False)
    with conn.cursor() as cur:
        cur.execute(f"CREATE DATABASE IF NOT EXISTS `{nama}` CHARACTER SET utf8mb4")
    conn.close()
    conn = koneksi_baru()
    with open(path_schema, encoding="utf-8") as f:
        perintah = [s.strip() for s in f.read().split(";") if s.strip()]
    with conn.cursor() as cur:
        for p in perintah:
            cur.execute(p)
    conn.close()


SQL_UPSERT_FILM = """
INSERT INTO film (id_tmdb, judul, tahun_rilis, genre, sinopsis, sutradara, aktor, negara, poster_path, popularitas)
VALUES (%(id_tmdb)s, %(judul)s, %(tahun_rilis)s, %(genre)s, %(sinopsis)s, %(sutradara)s, %(aktor)s,
        %(negara)s, %(poster_path)s, %(popularitas)s)
ON DUPLICATE KEY UPDATE judul=VALUES(judul), tahun_rilis=VALUES(tahun_rilis), genre=VALUES(genre),
    sinopsis=VALUES(sinopsis), sutradara=VALUES(sutradara), aktor=VALUES(aktor),
    negara=VALUES(negara), poster_path=VALUES(poster_path), popularitas=VALUES(popularitas)
"""
