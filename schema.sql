-- Skema mengikuti rancangan PDM dan Class Diagram pada proposal (BAB III):
-- pengguna, film, rating, riwayat_tontonan, profil_preferensi.
-- Dua tabel tambahan: preferensi_suka (pilihan Suka/Tidak) dan evaluasi (Precision@K).

CREATE TABLE IF NOT EXISTS pengguna (
    id_pengguna INT AUTO_INCREMENT PRIMARY KEY,
    nama VARCHAR(100) NOT NULL,
    email VARCHAR(150) NOT NULL UNIQUE,
    kata_sandi VARCHAR(255) NOT NULL,
    peran ENUM('pengguna','admin') NOT NULL DEFAULT 'pengguna',
    onboarding_selesai TINYINT(1) NOT NULL DEFAULT 0,
    foto_profil VARCHAR(255) NULL,
    tanggal_daftar TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS film (
    id_film INT AUTO_INCREMENT PRIMARY KEY,
    id_tmdb INT NOT NULL UNIQUE,
    judul VARCHAR(255) NOT NULL,
    tahun_rilis SMALLINT NOT NULL,
    genre VARCHAR(255) NOT NULL,
    sinopsis TEXT NOT NULL,
    sutradara VARCHAR(500) NOT NULL,
    aktor TEXT NOT NULL,
    negara VARCHAR(500) NOT NULL,
    poster_path VARCHAR(255) NULL,
    popularitas DOUBLE NULL,
    INDEX idx_judul (judul)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS rating (
    id_pengguna INT NOT NULL,
    id_film INT NOT NULL,
    nilai_rating TINYINT NOT NULL,
    tanggal_rating TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (id_pengguna, id_film),
    FOREIGN KEY (id_pengguna) REFERENCES pengguna(id_pengguna) ON DELETE CASCADE,
    FOREIGN KEY (id_film) REFERENCES film(id_film) ON DELETE CASCADE,
    CHECK (nilai_rating BETWEEN 1 AND 5)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS preferensi_suka (
    id_pengguna INT NOT NULL,
    id_film INT NOT NULL,
    suka TINYINT(1) NOT NULL,
    sumber ENUM('onboarding','detail') NOT NULL DEFAULT 'onboarding',
    tanggal TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (id_pengguna, id_film),
    FOREIGN KEY (id_pengguna) REFERENCES pengguna(id_pengguna) ON DELETE CASCADE,
    FOREIGN KEY (id_film) REFERENCES film(id_film) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS riwayat_tontonan (
    id_riwayat INT AUTO_INCREMENT PRIMARY KEY,
    id_pengguna INT NOT NULL,
    id_film INT NOT NULL,
    waktu_akses TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY uq_riwayat (id_pengguna, id_film),
    FOREIGN KEY (id_pengguna) REFERENCES pengguna(id_pengguna) ON DELETE CASCADE,
    FOREIGN KEY (id_film) REFERENCES film(id_film) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS profil_preferensi (
    id_profil INT AUTO_INCREMENT PRIMARY KEY,
    id_pengguna INT NOT NULL UNIQUE,
    vektor_preferensi LONGTEXT NOT NULL,
    tanggal_diperbarui TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    FOREIGN KEY (id_pengguna) REFERENCES pengguna(id_pengguna) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS evaluasi (
    id_evaluasi INT AUTO_INCREMENT PRIMARY KEY,
    id_pengguna INT NOT NULL,
    k TINYINT NOT NULL,
    jumlah_relevan TINYINT NULL,
    nilai_precision DECIMAL(5,4) NULL,
    detail LONGTEXT NOT NULL,
    selesai TINYINT(1) NOT NULL DEFAULT 0,
    tanggal TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (id_pengguna) REFERENCES pengguna(id_pengguna) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS penilaian_web (
    id_penilaian INT AUTO_INCREMENT PRIMARY KEY,
    id_pengguna INT NOT NULL UNIQUE,
    rating TINYINT NOT NULL,
    ulasan TEXT NOT NULL,
    tanggal TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    FOREIGN KEY (id_pengguna) REFERENCES pengguna(id_pengguna) ON DELETE CASCADE,
    CHECK (rating BETWEEN 1 AND 5)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
