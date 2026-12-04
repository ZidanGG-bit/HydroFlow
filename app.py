"""
Dashboard Penjualan & Monitoring HydroFlow dengan panel admin tersembunyi dan integrasi Model AI (.pkl).

Jalankan      : streamlit run app.py
Login         : semua pengunjung wajib masuk dengan akun Google (lihat .streamlit/secrets.toml.example)
Buka admin    : komputer Ctrl + Alt + K, HP ketuk logo di sidebar 5 kali, lalu masukkan PIN. Salah PIN 3 kali = akun Google diblokir
Atur PIN      : .streamlit/secrets.toml  ->  ADMIN_PIN = "pin-rahasiamu"
                (atau variabel lingkungan ADMIN_PIN). Bawaan: admin123
Penyimpanan   : folder data_dashboard/ di samping app.py
                (dashboards.json + berkas unggahan)
Model AI      : hydro_model.pkl & hydro_forecast.pkl di samping app.py (atau di dalam folder Model_AI/)
"""
from __future__ import annotations

import hmac
import html
import json
import os
import pickle
import threading
import uuid
import warnings
import zlib
from collections import deque
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
import streamlit.components.v1 as components

# ---------------------------------------------------------------------------
# Konstanta
# ---------------------------------------------------------------------------
BASE_DIR = Path(__file__).parent
FOLDER = BASE_DIR / "data_dashboard"
FILE_KONFIG = FOLDER / "dashboards.json"
FOLDER_UNGGAH = FOLDER / "unggahan"
LOKASI_MODEL_AI = (BASE_DIR / "hydro_model.pkl", BASE_DIR / "Model_AI" / "hydro_model.pkl")
LOKASI_FORECAST_AI = (BASE_DIR / "hydro_forecast.pkl", BASE_DIR / "Model_AI" / "hydro_forecast.pkl")

PIN_BAWAAN = "admin123"
FILE_AKUN = FOLDER / "akun.json"
MAKS_GAGAL = 3
WIB = timezone(timedelta(hours=7))

BULAN = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"]
HARI = ["Sen", "Sel", "Rab", "Kam", "Jum", "Sab", "Min"]
PRESET = ["7 hari terakhir", "30 hari terakhir", "90 hari terakhir", "Bulan ini", "Tahun ini", "Semua data", "Kustom"]

PALET = {
    "Teal": dict(utama="#0F766E", tua="#134E4A", lembut="#CFE8E4", sangat="#F0FAF8", terang="#2DD4BF"),
    "Biru": dict(utama="#1D4ED8", tua="#1E3A8A", lembut="#D6E2FB", sangat="#EFF4FF", terang="#60A5FA"),
    "Ungu": dict(utama="#6D28D9", tua="#4C1D95", lembut="#E4DBFA", sangat="#F6F3FF", terang="#A78BFA"),
    "Oranye": dict(utama="#C2410C", tua="#7C2D12", lembut="#FADFCB", sangat="#FFF6EE", terang="#FB923C"),
    "Hijau": dict(utama="#15803D", tua="#14532D", lembut="#D2EEDB", sangat="#F0FAF3", terang="#4ADE80"),
    "Rose": dict(utama="#BE123C", tua="#881337", lembut="#F9D5DD", sangat="#FFF1F3", terang="#FB7185"),
}

WIDGET = {
    "sorotan": "Sorotan singkat",
    "tren": "Tren harian",
    "dim2": "Peringkat dimensi 2 (mis. kategori)",
    "dim1": "Peringkat dimensi 1 (mis. wilayah)",
    "heatmap": "Peta panas dimensi 1 dan 2",
    "pola_hari": "Pola per hari dalam seminggu",
    "tabel": "Tab data rinci dan unduhan",
}
LEBAR = {"tren": 2, "dim2": 1, "dim1": 1, "heatmap": 2, "pola_hari": 3}

LABEL_BAWAAN = {
    "nilai": "Pendapatan",
    "jumlah": "Jumlah order",
    "tambahan": "Pelanggan baru",
    "dim1": "Wilayah",
    "dim2": "Kategori",
    "satuan": "order",
}

LIVE_BAWAAN = {
    "topik": "hydro123",
    "label1": "Sensor Ultrasonik",
    "label2": "Sensor 2",
    "ambang": 50.0,
    "refresh": 2,
    "offline": 10,
}
RENTANG_LIVE = {"15 menit": 15, "1 jam": 60, "6 jam": 360, "24 jam": 1440}
KUNCI_LIVE = ("sensor1", "sensor2", "jarak", "servo", "relay", "status")
LABEL_AI_BAWAAN = {0: "AMAN", 1: "HATI-HATI", 2: "BAHAYA", 3: "DI LUAR JANGKAUAN"}

esc = html.escape


# ---------------------------------------------------------------------------
# Pemuatan Model AI (hydro_model.pkl & hydro_forecast.pkl)
# ---------------------------------------------------------------------------
@st.cache_resource(show_spinner=False)
def muat_model_ai() -> tuple[dict | None, str | None]:
    """Memuat file hydro_model.pkl (klasifikasi status) sekali ke memori aplikasi."""
    path_ditemukan = next((p for p in LOKASI_MODEL_AI if p.exists()), None)
    if path_ditemukan is None:
        return None, "File hydro_model.pkl tidak ditemukan di folder aplikasi."
    try:
        with open(path_ditemukan, "rb") as f:
            paket = pickle.load(f)
        if not isinstance(paket, dict) or "model" not in paket:
            return None, "Format isi hydro_model.pkl tidak sesuai."
        paket["_path"] = str(path_ditemukan.name)
        return paket, None
    except Exception as e:  # noqa: BLE001
        return None, f"{type(e).__name__}: {e}"


@st.cache_resource(show_spinner=False)
def muat_model_forecast() -> tuple[dict | None, str | None]:
    """Memuat file hydro_forecast.pkl (prediksi grafik ke depan) sekali ke memori aplikasi."""
    path_f = next((p for p in LOKASI_FORECAST_AI if p.exists()), None)
    if path_f is None:
        return None, "File hydro_forecast.pkl tidak ditemukan di folder aplikasi."
    try:
        with open(path_f, "rb") as f:
            paket = pickle.load(f)
        if not isinstance(paket, dict) or "model" not in paket:
            return None, "Format isi hydro_forecast.pkl tidak sesuai."
        paket["_path"] = str(path_f.name)
        return paket, None
    except Exception as e:  # noqa: BLE001
        return None, f"{type(e).__name__}: {e}"


def prediksi_ai(jarak_cm) -> tuple[str, float | None]:
    """Memprediksi status ketinggian air dan persentase keyakinan untuk satu nilai jarak."""
    if jarak_cm is None or pd.isna(jarak_cm):
        return "-", None
    paket, _ = muat_model_ai()
    if paket is None:
        return "-", None
    try:
        model = paket["model"]
        label_map = paket.get("label_map") or LABEL_AI_BAWAAN
        fitur = (paket.get("features") or ["jarak_cm"])[0]
        df_in = pd.DataFrame({fitur: [float(jarak_cm)]})
        kode = int(model.predict(df_in)[0])
        status = str(label_map.get(kode, label_map.get(str(kode), "TIDAK DIKETAHUI")))
        yakin = None
        if hasattr(model, "predict_proba"):
            proba = model.predict_proba(df_in)[0]
            yakin = float(np.max(proba)) * 100.0
        return status, yakin
    except Exception:  # noqa: BLE001
        return "-", None


def prediksi_ai_seri(seri: pd.Series) -> list[str]:
    """Memprediksi status ketinggian air secara massal untuk kolom tabel."""
    paket, _ = muat_model_ai()
    if paket is None or seri.empty:
        return ["-"] * len(seri)
    hasil = ["-"] * len(seri)
    valid_mask = seri.notna()
    if not valid_mask.any():
        return hasil
    try:
        model = paket["model"]
        label_map = paket.get("label_map") or LABEL_AI_BAWAAN
        fitur = (paket.get("features") or ["jarak_cm"])[0]
        df_in = pd.DataFrame({fitur: seri[valid_mask].astype(float).values})
        kode_arr = model.predict(df_in)
        for pos, kode in zip(np.where(valid_mask)[0], kode_arr):
            k = int(kode)
            hasil[pos] = str(label_map.get(k, label_map.get(str(k), "TIDAK DIKETAHUI")))
    except Exception:  # noqa: BLE001
        pass
    return hasil


def prediksi_grafik_ai(df: pd.DataFrame, kolom_waktu: str = "waktu", kolom_nilai: str = "sensor1") -> pd.DataFrame:
    """Menghasilkan titik waktu & jarak masa depan berdasarkan window pembacaan terakhir."""
    paket, _ = muat_model_forecast()
    if paket is None or df.empty or kolom_nilai not in df.columns:
        return pd.DataFrame(columns=["waktu", "prediksi"])

    win = int(paket.get("window_size", 5))
    valid = df[[kolom_waktu, kolom_nilai]].dropna().tail(win)
    if len(valid) < win:
        return pd.DataFrame(columns=["waktu", "prediksi"])

    try:
        v = valid[kolom_nilai].astype(float).tolist()
        fitur = np.array([v + [v[-1] - v[-2], (v[-1] - v[0]) / len(v)]])
        delta_pred = paket["model"].predict(fitur)[0]

        selisih_waktu = valid[kolom_waktu].diff().dropna()
        step = selisih_waktu.median() if not selisih_waktu.empty else pd.Timedelta(seconds=2)
        if step <= pd.Timedelta(0):
            step = pd.Timedelta(seconds=2)

        waktu_akhir = valid[kolom_waktu].iloc[-1]
        nilai_akhir = v[-1]

        waktu_list = [waktu_akhir] + [waktu_akhir + step * (i + 1) for i in range(len(delta_pred))]
        nilai_list = [nilai_akhir] + [float(np.clip(nilai_akhir + d, 2.0, 400.0)) for d in delta_pred]
        return pd.DataFrame({"waktu": waktu_list, "prediksi": nilai_list})
    except Exception:  # noqa: BLE001
        return pd.DataFrame(columns=["waktu", "prediksi"])


# ---------------------------------------------------------------------------
# Penyimpanan konfigurasi (tanpa pemanggilan st.*, aman sebelum set_page_config)
# ---------------------------------------------------------------------------
def dashboard_bawaan() -> dict:
    return {
        "id": "penjualan-demo",
        "nama": "Ringkasan Penjualan",
        "ikon": "📊",
        "deskripsi": "Pendapatan, order, dan pelanggan baru dari seluruh wilayah.",
        "aktif": True,
        "warna": "Teal",
        "sumber": "simulasi",
        "file": None,
        "nama_file": None,
        "versi": "0",
        "kolom": {
            "tanggal": "tanggal",
            "dim1": "wilayah",
            "dim2": "kategori",
            "nilai": "pendapatan",
            "jumlah": "order",
            "tambahan": "pelanggan_baru",
        },
        "label": dict(LABEL_BAWAAN),
        "format_nilai": "rupiah",
        "widget": list(WIDGET),
    }


def simpan_konfig(konfig: dict) -> None:
    FOLDER.mkdir(parents=True, exist_ok=True)
    sementara = FILE_KONFIG.with_suffix(".tmp")
    sementara.write_text(json.dumps(konfig, ensure_ascii=False, indent=2), encoding="utf-8")
    sementara.replace(FILE_KONFIG)


def muat_konfig() -> dict:
    FOLDER_UNGGAH.mkdir(parents=True, exist_ok=True)
    if FILE_KONFIG.exists():
        try:
            konfig = json.loads(FILE_KONFIG.read_text(encoding="utf-8"))
            konfig.setdefault("aplikasi", {"nama": "Dashboard HydroFlow"})
            konfig.setdefault("dashboards", [])
            return konfig
        except (json.JSONDecodeError, OSError):
            pass
    konfig = {"aplikasi": {"nama": "Dashboard HydroFlow"}, "dashboards": [dashboard_bawaan()]}
    simpan_konfig(konfig)
    return konfig


KONFIG = muat_konfig()

st.set_page_config(
    page_title=KONFIG["aplikasi"].get("nama", "Dashboard HydroFlow"),
    page_icon="🌊",
    layout="wide",
    initial_sidebar_state="expanded",
)


# ---------------------------------------------------------------------------
# Akun Google, percobaan PIN, dan pemblokiran
# ---------------------------------------------------------------------------
@st.cache_resource
def _kunci_akun() -> threading.Lock:
    return threading.Lock()


def _sekarang() -> str:
    return datetime.now(WIB).strftime("%Y-%m-%d %H:%M")


def baca_akun() -> dict:
    try:
        return json.loads(FILE_AKUN.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def ubah_akun(email: str, fungsi) -> dict:
    """Membaca, mengubah, dan menyimpan satu catatan akun secara aman terhadap akses bersamaan."""
    with _kunci_akun():
        data = baca_akun()
        rec = data.setdefault(
            email,
            {"nama": "", "gagal": 0, "diblokir": False, "alasan": "", "waktu_blokir": "", "terakhir_masuk": ""},
        )
        fungsi(rec)
        FOLDER.mkdir(parents=True, exist_ok=True)
        sementara = FILE_AKUN.with_suffix(".tmp")
        sementara.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        sementara.replace(FILE_AKUN)
        return dict(rec)


def catat_masuk(email: str, nama: str) -> dict:
    def f(r: dict) -> None:
        r["nama"] = nama or r.get("nama", "")
        r["terakhir_masuk"] = _sekarang()

    return ubah_akun(email, f)


def catat_pin_salah(email: str) -> dict:
    def f(r: dict) -> None:
        r["gagal"] = int(r.get("gagal", 0)) + 1
        if r["gagal"] >= MAKS_GAGAL and not r.get("diblokir"):
            r["diblokir"] = True
            r["alasan"] = f"Salah memasukkan PIN admin {MAKS_GAGAL} kali"
            r["waktu_blokir"] = _sekarang()

    return ubah_akun(email, f)


def catat_pin_benar(email: str) -> dict:
    return ubah_akun(email, lambda r: r.update(gagal=0))


def atur_blokir(email: str, blokir: bool) -> dict:
    def f(r: dict) -> None:
        r["diblokir"] = blokir
        if blokir:
            r["alasan"], r["waktu_blokir"] = "Diblokir oleh admin", _sekarang()
        else:
            r["gagal"], r["alasan"], r["waktu_blokir"] = 0, "", ""

    return ubah_akun(email, f)


def rahasia(nama: str):
    try:
        nilai = st.secrets.get(nama)
    except Exception:  # noqa: BLE001
        nilai = None
    return nilai if nilai is not None else os.environ.get(nama)


def daftar_rahasia(nama: str) -> list[str]:
    nilai = rahasia(nama)
    if not nilai:
        return []
    butir = nilai.split(",") if isinstance(nilai, str) else list(nilai)
    return [str(x).strip().lower() for x in butir if str(x).strip()]


def boleh_admin(email: str) -> bool:
    daftar = daftar_rahasia("ADMIN_EMAILS")
    return not daftar or email in daftar


def auth_siap() -> bool:
    try:
        a = st.secrets.get("auth")
        return bool(a) and all(
            k in a for k in ("redirect_uri", "cookie_secret", "client_id", "client_secret", "server_metadata_url")
        )
    except Exception:  # noqa: BLE001
        return False


def info_user(kunci: str):
    try:
        return st.user.get(kunci)
    except Exception:  # noqa: BLE001
        return getattr(st.user, kunci, None)


def keluar() -> None:
    st.session_state.admin_ok = False
    st.session_state.admin_terbuka = False
    st.session_state.akun_dicatat = None
    st.logout()


def halaman_gerbang(judul: str, teks: str, tombol: str | None = None, aksi=None) -> None:
    """Halaman penuh untuk login atau penolakan akses. Selalu menghentikan skrip."""
    nama_app = KONFIG["aplikasi"].get("nama", "Dashboard HydroFlow")
    _, tengah, _ = st.columns([1, 1.4, 1])
    with tengah:
        st.write("")
        st.write("")
        with st.container(key="kartu_gerbang"):
            st.markdown(
                f'<div class="brand"><div class="logo">{esc(nama_app[:1].upper())}</div>'
                f'<div><div class="nama">{esc(nama_app)}</div><div class="tag">Pantauan sistem & bisnis harian</div></div></div>'
                f'<div class="judul-kartu" style="font-size:20px;margin-top:18px">{esc(judul)}</div>'
                f'<div class="sub-kartu" style="font-size:13.5px;line-height:1.6;margin:4px 0 14px">{teks}</div>',
                unsafe_allow_html=True,
            )
            if tombol:
                st.button(tombol, type="primary", on_click=aksi, width="stretch", key="btn_gerbang")
    st.stop()


def gerbang() -> tuple[str, str]:
    """Memastikan pengunjung sudah login Google dan tidak diblokir. Mengembalikan (email, nama)."""
    if not auth_siap():
        halaman_gerbang(
            "Login Google belum diatur",
            "Tambahkan bagian <b>[auth]</b> ke <code>.streamlit/secrets.toml</code> (atau Settings, Secrets di Streamlit Cloud) "
            "berisi redirect_uri, cookie_secret, client_id, client_secret, dan server_metadata_url. "
            "Contohnya ada di berkas <code>secrets.toml.example</code>.",
        )
    if not getattr(st.user, "is_logged_in", False):
        halaman_gerbang(
            "Masuk untuk melihat dashboard",
            "Gunakan akun Google-mu. Halaman ini hanya bisa dibuka setelah berhasil masuk.",
            "Masuk dengan Google",
            st.login,
        )

    email = str(info_user("email") or "").strip().lower()
    nama = str(info_user("name") or email)
    if not email or info_user("email_verified") is False:
        halaman_gerbang(
            "Email belum terverifikasi", "Akun Google ini tidak memiliki email yang terverifikasi.", "Keluar", keluar
        )

    boleh_email, boleh_domain = daftar_rahasia("ALLOWED_EMAILS"), daftar_rahasia("ALLOWED_DOMAINS")
    if (boleh_email or boleh_domain) and not (email in boleh_email or email.split("@")[-1] in boleh_domain):
        halaman_gerbang(
            "Akun tidak diizinkan", f"<b>{esc(email)}</b> tidak memiliki akses ke dashboard ini.", "Keluar", keluar
        )

    if st.session_state.get("akun_dicatat") != email:
        catat_masuk(email, nama)
        st.session_state.akun_dicatat = email

    rec = baca_akun().get(email, {})
    if rec.get("diblokir"):
        halaman_gerbang(
            "Akun diblokir",
            f"Akun <b>{esc(email)}</b> diblokir. Alasan: {esc(rec.get('alasan') or '-')}. "
            "Hubungi pemilik aplikasi untuk membuka blokir.",
            "Keluar",
            keluar,
        )
    return email, nama


# ---------------------------------------------------------------------------
# Gaya dan pintasan keyboard
# ---------------------------------------------------------------------------
CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700;800&display=swap');
:root { --utama:__UTAMA__; --tua:__TUA__; --aksen:__TERANG__; --aksen-rgb:__TERANG_RGB__;
        --kertas:#0F1716; --panel:#162220; --sisi:#121C1B; --isian:#1B2928; --garis:#263634; --garis2:#35504C;
        --tinta:#E6EEEC; --muted:#93A5A1; color-scheme:dark; }
html, body, .stApp, [class*="css"], button, input, textarea { font-family:'Plus Jakarta Sans', sans-serif; }
.stApp { background:var(--kertas); color:var(--tinta); }
.block-container { padding-top:1.6rem; padding-bottom:3rem; max-width:1320px; }
#MainMenu, footer, [data-testid="stToolbar"], [data-testid="stDecoration"] { visibility:hidden; }
header[data-testid="stHeader"] { background:transparent; }

/* elemen pembantu yang tidak boleh makan tempat */
div[data-testid="stElementContainer"]:has(style), div[data-testid="element-container"]:has(style) { display:none; }
.st-key-toggle_admin { display:none !important; }
div[data-testid="stElementContainer"]:has(iframe[height="0"]), div[data-testid="element-container"]:has(iframe[height="0"]) {
  position:absolute; width:0; height:0; overflow:hidden; opacity:0; pointer-events:none; }

/* sidebar */
section[data-testid="stSidebar"] { background:var(--sisi); border-right:1px solid var(--garis); }
.brand { display:flex; align-items:center; gap:11px; margin:2px 0 10px; user-select:none; -webkit-user-select:none; }
.brand .logo { width:34px; height:34px; border-radius:9px; background:var(--utama); color:#F4FBF9;
               display:grid; place-items:center; font-weight:800; font-size:16px; }
.brand .nama { font-size:15px; font-weight:700; line-height:1.2; color:var(--tinta); }
.brand .tag { font-size:12px; color:var(--muted); }
.sb-label { font-size:12.5px; font-weight:600; color:var(--muted); margin:16px 0 2px; }
.sb-info { font-size:13px; color:#B7C5C2; line-height:1.55; }
kbd { background:#1F2E2C; border:1px solid var(--garis2); border-bottom-width:2px; border-radius:6px;
      padding:1px 6px; font-size:11.5px; font-family:inherit; color:var(--tinta); }

/* kepala halaman */
.kepala { display:flex; justify-content:space-between; align-items:flex-end; gap:16px; flex-wrap:wrap; margin:0 0 18px; }
.kepala .judul { font-size:28px; font-weight:800; letter-spacing:-.6px; line-height:1.15; color:var(--tinta); }
.kepala .sub { font-size:14px; color:var(--muted); margin-top:4px; max-width:60ch; }
.kepala .meta { display:flex; gap:8px; flex-wrap:wrap; }
.pil { border:1px solid var(--garis); background:var(--panel); border-radius:999px; padding:5px 13px;
       font-size:12.5px; font-weight:600; color:#B7C5C2; }
.pil.aksen { background:rgba(var(--aksen-rgb),.12); border-color:rgba(var(--aksen-rgb),.32); color:var(--aksen); }
.pil.on { background:rgba(52,211,153,.14); border-color:rgba(52,211,153,.35); color:#5EE0A8; }
.pil.off { background:rgba(248,113,113,.14); border-color:rgba(248,113,113,.35); color:#FF9D9D; }

/* KPI: kartu pertama diisi warna aksen, sisanya panel gelap */
.kpi { position:relative; overflow:hidden; background:var(--panel); border:1px solid var(--garis); border-radius:14px;
       padding:16px 18px 15px; height:100%; }
.kpi .label { font-size:13px; font-weight:600; color:var(--muted); }
.kpi .nilai { font-size:26px; font-weight:800; letter-spacing:-.8px; margin-top:6px; color:var(--tinta); }
.kpi .baris { display:flex; align-items:center; gap:8px; margin-top:10px; }
.kpi .ket { font-size:12px; color:#7F918D; }
.kpi .spark { position:absolute; right:14px; top:16px; width:88px; height:34px; }
.kpi.utama { background:var(--utama); border-color:var(--utama); }
.kpi.utama .label { color:rgba(244,251,249,.8); }
.kpi.utama .nilai { color:#F4FBF9; }
.kpi.utama .ket { color:rgba(244,251,249,.75); }
.chip { font-size:12px; font-weight:700; border-radius:999px; padding:2px 9px; }
.chip.naik { background:rgba(52,211,153,.14); color:#5EE0A8; }
.chip.turun { background:rgba(248,113,113,.14); color:#FF9D9D; }
.chip.datar { background:#223331; color:var(--muted); }
.kpi.utama .chip { background:rgba(244,251,249,.18); color:#F4FBF9; }

/* sorotan: satu panel, butir dipisah garis tipis */
.strip { display:flex; background:var(--panel); border:1px solid var(--garis); border-radius:14px; margin:14px 0 6px; overflow:hidden; }
.strip .butir { flex:1; padding:13px 18px; min-width:0; }
.strip .butir + .butir { border-left:1px solid var(--garis); }
.strip .k { font-size:12.5px; font-weight:600; color:var(--muted); }
.strip .v { font-size:16px; font-weight:700; margin-top:2px; color:var(--tinta); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.strip .ket2 { font-size:12.5px; color:#7F918D; margin-top:1px; }

/* panel grafik */
div[class*="st-key-kartu"] { background:var(--panel); border:1px solid var(--garis); border-radius:14px; padding:16px 18px 10px; }
.judul-kartu { font-size:15px; font-weight:700; color:var(--tinta); }
.sub-kartu { font-size:12.5px; color:var(--muted); margin-bottom:4px; }

/* widget Streamlit diselaraskan dengan tema gelap, apa pun tema bawaan browser */
.stApp p, .stApp li, .stApp label, .stApp h1, .stApp h2, .stApp h3, .stApp h4,
[data-testid="stWidgetLabel"] p { color:var(--tinta); }
[data-testid="stCaptionContainer"], [data-testid="stCaptionContainer"] p { color:var(--muted) !important; }

[data-testid^="stBaseButton-primary"] { background:var(--utama) !important; border:1px solid var(--utama) !important; color:#F4FBF9 !important; border-radius:10px; }
[data-testid^="stBaseButton-primary"] p { color:#F4FBF9 !important; }
[data-testid^="stBaseButton-primary"]:hover { filter:brightness(1.18); }
[data-testid^="stBaseButton-secondary"] { background:var(--isian) !important; border:1px solid var(--garis2) !important; color:var(--tinta) !important; border-radius:10px; }
[data-testid^="stBaseButton-secondary"] p { color:var(--tinta) !important; }
[data-testid^="stBaseButton-secondary"]:hover { border-color:var(--aksen) !important; }
[data-testid^="stBaseButton-secondary"]:hover p { color:var(--aksen) !important; }
[data-testid^="stBaseButton"]:disabled { opacity:.4; }

button[data-baseweb="tab"] { font-weight:600; color:var(--muted) !important; }
button[data-baseweb="tab"] p { color:inherit !important; }
button[data-baseweb="tab"][aria-selected="true"] { color:var(--aksen) !important; }
div[data-baseweb="tab-highlight"] { background:var(--aksen) !important; }
div[data-baseweb="tab-border"] { background:var(--garis) !important; }

[data-baseweb="input"], [data-baseweb="base-input"], [data-baseweb="textarea"], [data-baseweb="select"] > div {
  background:var(--isian) !important; border-color:var(--garis2) !important; }
input, textarea { color:var(--tinta) !important; }
input::placeholder, textarea::placeholder { color:var(--muted) !important; opacity:1; }
[data-baseweb="select"] div, [data-baseweb="select"] span, [data-baseweb="select"] svg { color:var(--tinta); }
[data-baseweb="tag"] { background:rgba(var(--aksen-rgb),.18) !important; }
[data-baseweb="tag"] span, [data-baseweb="tag"] svg { color:var(--aksen) !important; fill:var(--aksen) !important; }
[data-baseweb="popover"] ul, [data-baseweb="popover"] > div, [data-baseweb="menu"], [data-baseweb="calendar"] { background:var(--isian) !important; }
[data-baseweb="menu"] li, [data-baseweb="menu"] li *, [data-baseweb="calendar"] * { color:var(--tinta) !important; }
[data-baseweb="menu"] li:hover { background:#243634 !important; }

[data-testid="stAlert"] { background:rgba(var(--aksen-rgb),.08) !important; border:1px solid rgba(var(--aksen-rgb),.25); border-radius:12px; }
[data-testid="stAlert"] p { color:var(--tinta) !important; }
[data-testid="stToast"] { background:var(--isian) !important; border:1px solid var(--garis2); box-shadow:0 8px 24px rgba(0,0,0,.4); }
[data-testid="stToast"] * { color:var(--tinta) !important; }
[data-testid="stFileUploaderDropzone"] { background:var(--isian) !important; border:1px dashed var(--garis2) !important; }
[data-testid="stFileUploaderDropzone"] small, [data-testid="stFileUploaderDropzone"] span { color:var(--muted) !important; }

.akun { display:flex; align-items:center; gap:10px; background:var(--panel); border:1px solid var(--garis);
        border-radius:12px; padding:10px 12px; margin-bottom:8px; }
.akun .av { width:32px; height:32px; border-radius:50%; background:rgba(var(--aksen-rgb),.18); color:var(--aksen);
            display:grid; place-items:center; font-weight:800; font-size:14px; flex:none; }
.akun .info { min-width:0; }
.akun .n { font-size:13px; font-weight:700; color:var(--tinta); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.akun .e { font-size:12px; color:var(--muted); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }

/* panel admin */
.adm-bar { background:var(--panel); border:1px solid var(--garis); border-left:4px solid var(--aksen);
           border-radius:14px; padding:18px 24px; margin-bottom:14px; }
.adm-bar .t { font-size:21px; font-weight:800; letter-spacing:-.3px; color:var(--tinta); }
.adm-bar .s { font-size:13px; color:var(--muted); margin-top:3px; }
.adm-nama { font-size:15px; font-weight:700; color:var(--tinta); }
.adm-sub { font-size:12.5px; color:var(--muted); margin-top:2px; }
.status { font-size:11.5px; font-weight:700; border-radius:999px; padding:2px 9px; margin-left:8px; vertical-align:middle; }
.status.on { background:rgba(52,211,153,.14); color:#5EE0A8; }
.status.off { background:#223331; color:var(--muted); }
.status.blok { background:rgba(248,113,113,.14); color:#FF9D9D; }
.kosong { text-align:center; padding:90px 20px; color:var(--muted); background:var(--panel); border:1px solid var(--garis); border-radius:14px; }
.kosong .h { font-size:20px; font-weight:700; color:var(--tinta); margin-bottom:6px; }
</style>
"""

HOTKEY_JS = """
<script>
(function () {
  var p = window.parent;
  if (p.__dashAdminPintasan) return;
  p.__dashAdminPintasan = true;

  function tekanToggle() {
    var doc = p.document;
    var btn = doc.querySelector(".st-key-toggle_admin button");
    if (!btn) {
      btn = Array.prototype.slice.call(doc.querySelectorAll("button"))
        .filter(function (b) { return b.innerText.trim() === "toggle_admin"; })[0];
    }
    if (btn) btn.click();
  }

  // Komputer: Ctrl + Alt + K
  p.document.addEventListener("keydown", function (e) {
    if (e.repeat) return;
    if (e.ctrlKey && e.altKey && !e.shiftKey && !e.metaKey && e.code === "KeyK") {
      e.preventDefault();
      tekanToggle();
    }
  }, true);

  // HP: ketuk logo di sidebar 5 kali dalam 3 detik
  var ketukan = 0, waktu = null;
  p.document.addEventListener("click", function (e) {
    var el = e.target && e.target.closest ? e.target.closest(".brand") : null;
    if (!el) return;
    ketukan += 1;
    clearTimeout(waktu);
    waktu = setTimeout(function () { ketukan = 0; }, 3000);
    if (ketukan >= 5) { ketukan = 0; tekanToggle(); }
  }, true);
})();
</script>
"""


def suntik_css(pal: dict) -> None:
    css = CSS.replace("__TERANG_RGB__", "@@RGB@@")
    for kunci, token in (
        ("utama", "__UTAMA__"),
        ("tua", "__TUA__"),
        ("lembut", "__LEMBUT__"),
        ("sangat", "__SANGAT__"),
        ("terang", "__TERANG__"),
    ):
        css = css.replace(token, pal[kunci])
    h = pal["terang"].lstrip("#")
    css = css.replace("@@RGB@@", ",".join(str(int(h[i : i + 2], 16)) for i in (0, 2, 4)))
    st.markdown(css, unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# Data
# ---------------------------------------------------------------------------
@st.cache_data(ttl=6 * 3600, show_spinner=False)
def data_simulasi() -> pd.DataFrame:
    rng = np.random.default_rng(42)
    akhir = pd.Timestamp.today().normalize() - pd.Timedelta(days=1)
    tanggal = pd.date_range(akhir - pd.Timedelta(days=364), akhir, freq="D")
    wilayah = {"Jakarta": 1.6, "Surabaya": 1.1, "Bandung": 0.9, "Medan": 0.8, "Makassar": 0.6}
    kategori = {"Elektronik": 1.5, "Fashion": 1.2, "Makanan": 1.0, "Rumah Tangga": 0.8, "Olahraga": 0.5}

    baris = []
    for t in tanggal:
        musim = 1 + 0.15 * np.sin(2 * np.pi * t.dayofyear / 365) + (0.25 if t.dayofweek >= 5 else 0)
        tren = 1 + 0.0008 * (t - tanggal[0]).days
        for w, bw in wilayah.items():
            for k, bk in kategori.items():
                order = int(rng.poisson(14 * bw * bk * musim * tren))
                nilai_order = max(rng.normal(185_000 * bk**0.5, 20_000), 30_000)
                baru = int(rng.binomial(order, 0.28))
                baris.append((t, w, k, order, order * nilai_order, baru))

    return pd.DataFrame(baris, columns=["tanggal", "wilayah", "kategori", "order", "pendapatan", "pelanggan_baru"])


@st.cache_data(show_spinner="Membaca data...")
def baca_file(path: str, mtime: float) -> pd.DataFrame:
    if path.lower().endswith((".xlsx", ".xls")):
        return pd.read_excel(path)
    return pd.read_csv(path, sep=None, engine="python", encoding_errors="replace")


def ke_tanggal(s: pd.Series) -> pd.Series:
    """Tanggal ISO (2026-03-05) dibaca apa adanya, format lain dianggap hari-bulan-tahun (05/03/2026)."""
    if pd.api.types.is_datetime64_any_dtype(s):
        return s
    teks = s.astype(str).str.strip()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        hasil = pd.to_datetime(teks, errors="coerce", format="ISO8601")
        sisa = hasil.isna() & s.notna()
        if sisa.any():
            try:
                lain = pd.to_datetime(teks[sisa], errors="coerce", dayfirst=True, format="mixed")
            except (TypeError, ValueError):
                lain = pd.to_datetime(teks[sisa], errors="coerce", dayfirst=True)
            hasil = hasil.where(~sisa, lain.reindex(hasil.index))
    return hasil


def ke_angka(s: pd.Series) -> pd.Series:
    """Membaca angka gaya Indonesia (1.250.000,50) maupun gaya Inggris (1,250,000.50)."""
    if pd.api.types.is_numeric_dtype(s):
        return pd.to_numeric(s, errors="coerce")
    t = s.astype(str).str.replace(r"[^0-9,.\-]", "", regex=True)
    titik = t.str.match(r"^-?\d{1,3}(\.\d{3})+(,\d+)?$")
    koma = t.str.match(r"^-?\d{1,3}(,\d{3})+(\.\d+)?$")
    t = t.mask(titik, t.str.replace(".", "", regex=False))
    t = t.mask(koma, t.str.replace(",", "", regex=False))
    t = t.str.replace(",", ".", regex=False)
    return pd.to_numeric(t, errors="coerce")


@st.cache_data(show_spinner=False)
def _siapkan(spek: str, mtime: float) -> pd.DataFrame:
    s = json.loads(spek)
    if s["sumber"] == "simulasi":
        mentah = data_simulasi()
    else:
        p = FOLDER / (s.get("file") or "")
        if not s.get("file") or not p.exists():
            raise FileNotFoundError("Berkas data tidak ditemukan. Unggah ulang lewat panel admin.")
        mentah = baca_file(str(p), mtime)
        mentah.columns = [str(c) for c in mentah.columns]

    k = s["kolom"]
    for peran in ("tanggal", "nilai", "dim1"):
        if k.get(peran) not in mentah.columns:
            raise KeyError(f"Kolom '{k.get(peran)}' tidak ada di data. Periksa pemetaan kolom di panel admin.")

    out = pd.DataFrame(
        {
            "tanggal": ke_tanggal(mentah[k["tanggal"]]).dt.normalize(),
            "nilai": ke_angka(mentah[k["nilai"]]),
            "dim1": mentah[k["dim1"]].astype(str).str.strip(),
        }
    )
    if k.get("dim2") in mentah.columns:
        out["dim2"] = mentah[k["dim2"]].astype(str).str.strip()
    for peran in ("jumlah", "tambahan"):
        if k.get(peran) in mentah.columns:
            out[peran] = ke_angka(mentah[k[peran]])

    out = out.dropna(subset=["tanggal", "nilai"])
    for peran in ("jumlah", "tambahan"):
        if peran in out:
            out[peran] = out[peran].fillna(0)
    if out.empty:
        raise ValueError("Tidak ada baris yang valid. Pastikan kolom tanggal dan nilai terbaca dengan benar.")
    return out.reset_index(drop=True)


def muat_dashboard(d: dict):
    """Mengembalikan (DataFrame, None) bila berhasil atau (None, pesan galat)."""
    try:
        mtime = 0.0
        if d.get("sumber") == "csv" and d.get("file"):
            p = FOLDER / d["file"]
            mtime = p.stat().st_mtime if p.exists() else 0.0
        spek = json.dumps({k: d.get(k) for k in ("sumber", "file", "kolom")}, sort_keys=True)
        return _siapkan(spek, mtime), None
    except Exception as e:  # noqa: BLE001
        return None, f"{type(e).__name__}: {e}"


# ---------------------------------------------------------------------------
# Format angka dan tanggal
# ---------------------------------------------------------------------------
def rp(x: float) -> str:
    if abs(x) >= 1e9:
        return f"Rp {x / 1e9:.2f} M".replace(".", ",")
    if abs(x) >= 1e6:
        return f"Rp {x / 1e6:.1f} jt".replace(".", ",")
    return f"Rp {x:,.0f}".replace(",", ".")


def angka(x: float) -> str:
    return f"{x:,.0f}".replace(",", ".")


def fmt(x: float, jenis: str) -> str:
    return rp(x) if jenis == "rupiah" else angka(x)


def tgl(t: pd.Timestamp) -> str:
    return f"{t.day} {BULAN[t.month - 1]} {t.year}"


def tgl_pendek(t: pd.Timestamp) -> str:
    return f"{HARI[t.dayofweek]}, {t.day} {BULAN[t.month - 1]}"


def perubahan(sekarang: float, sebelum: float):
    return None if sebelum == 0 else (sekarang - sebelum) / sebelum * 100


def rgba(hex_: str, a: float) -> str:
    h = hex_.lstrip("#")
    r, g, b = (int(h[i : i + 2], 16) for i in (0, 2, 4))
    return f"rgba({r},{g},{b},{a})"


# ---------------------------------------------------------------------------
# Komponen tampilan
# ---------------------------------------------------------------------------
def sparkline(seri, warna: str) -> str:
    v = pd.Series(list(seri), dtype=float)
    if len(v) < 3:
        return ""
    v = v.rolling(max(1, len(v) // 15), min_periods=1).mean().tolist()
    lo, hi = min(v), max(v)
    rentang = (hi - lo) or 1.0
    w, h = 120, 34
    titik = " ".join(
        f"{i * w / (len(v) - 1):.1f},{h - 3 - (x - lo) / rentang * (h - 8):.1f}" for i, x in enumerate(v)
    )
    return (
        f'<svg class="spark" viewBox="0 0 {w} {h}" preserveAspectRatio="none">'
        f'<polyline points="{titik}" fill="none" stroke="{warna}" stroke-width="2" '
        f'stroke-linejoin="round" stroke-linecap="round" vector-effect="non-scaling-stroke"/></svg>'
    )


def kartu_kpi(label: str, nilai: str, delta, seri, utama: bool, pal: dict) -> str:
    if delta is None:
        kelas, chip, ket = "datar", "–", "Tidak ada pembanding"
    else:
        kelas = "naik" if delta >= 0 else "turun"
        chip = f"{'▲' if delta >= 0 else '▼'} {abs(delta):.1f}%".replace(".", ",")
        ket = "dibanding periode lalu"
    warna = "#F4FBF9" if utama else pal["terang"]
    return (
        f'<div class="kpi{" utama" if utama else ""}">{sparkline(seri, warna)}'
        f'<div class="label">{esc(label)}</div><div class="nilai">{esc(nilai)}</div>'
        f'<div class="baris"><span class="chip {kelas}">{chip}</span><span class="ket">{ket}</span></div></div>'
    )


def butir_sorot(label: str, nilai: str, ket: str) -> str:
    return (
        f'<div class="butir"><div class="k">{esc(label)}</div><div class="v">{esc(nilai)}</div>'
        f'<div class="ket2">{esc(ket)}</div></div>'
    )


def tata(fig: go.Figure, tinggi: int = 330) -> go.Figure:
    fig.update_layout(
        height=tinggi,
        margin=dict(l=0, r=0, t=6, b=0),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        separators=",.",
        font=dict(family="Plus Jakarta Sans, sans-serif", size=12, color="#B7C5C2"),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0),
        hoverlabel=dict(bgcolor="#1B2928", bordercolor="#35504C", font=dict(size=12, color="#E6EEEC")),
    )
    fig.update_xaxes(showgrid=False, linecolor="#2A3B39", tickfont=dict(color="#93A5A1"))
    fig.update_yaxes(gridcolor="#1F2E2C", zeroline=False, tickfont=dict(color="#93A5A1"))
    return fig


def kartu_grafik(did: str, kunci: str, judul: str, sub: str, fig: go.Figure) -> None:
    with st.container(key=f"kartu_{did}_{kunci}"):
        st.markdown(
            f'<div class="judul-kartu">{esc(judul)}</div><div class="sub-kartu">{esc(sub)}</div>',
            unsafe_allow_html=True,
        )
        st.plotly_chart(fig, width="stretch", config={"displayModeBar": False}, key=f"plot_{did}_{kunci}")


def g_tren(h: pd.Series, hl: pd.Series, ada_lalu: bool, pal: dict, satuan: str) -> go.Figure:
    rata7 = h.rolling(7, min_periods=1).mean()
    fig = go.Figure()
    fig.add_bar(
        x=h.index,
        y=h.values,
        name="Harian",
        marker_color=rgba(pal["terang"], 0.28),
        hovertemplate=f"%{{y:,.1f}} {satuan}<extra>Harian</extra>",
    )
    fig.add_scatter(
        x=h.index,
        y=rata7.values,
        name="Rata-rata 7 hari",
        line=dict(color=pal["terang"], width=3),
        hovertemplate=f"%{{y:,.1f}} {satuan}<extra>Rata-rata 7 hari</extra>",
    )
    if ada_lalu:
        fig.add_scatter(
            x=h.index,
            y=hl.values,
            name="Periode sebelumnya",
            line=dict(color="#7F918D", width=1.8, dash="dot"),
            hovertemplate=f"%{{y:,.1f}} {satuan}<extra>Periode sebelumnya</extra>",
        )
    langkah = max(1, len(h) // 8)
    tv = list(h.index[::langkah])
    fig.update_xaxes(tickvals=tv, ticktext=[f"{t.day} {BULAN[t.month - 1]}" for t in tv], hoverformat="%d/%m/%Y")
    fig.update_layout(hovermode="x unified", bargap=0.2 if len(h) < 120 else 0.05)
    return tata(fig, 330)


def g_peringkat(seri: pd.Series, warna: str, jenis: str) -> go.Figure:
    seri = seri.sort_values().tail(10)
    warna_bar = [rgba(warna, 0.5)] * (len(seri) - 1) + [warna]
    fig = go.Figure(
        go.Bar(
            x=seri.values,
            y=seri.index,
            orientation="h",
            marker_color=warna_bar,
            text=[fmt(v, jenis) for v in seri.values],
            textposition="outside",
            cliponaxis=False,
            hovertemplate="%{y}: %{text}<extra></extra>",
        )
    )
    fig.update_xaxes(visible=False, range=[0, seri.max() * 1.4 if seri.max() > 0 else 1])
    fig.update_yaxes(showgrid=False)
    return tata(fig, 330)


def g_heatmap(now: pd.DataFrame, skala: float, satuan: str, pal: dict) -> go.Figure:
    mat = now.pivot_table(index="dim1", columns="dim2", values="nilai", aggfunc="sum").fillna(0) / skala
    baris = mat.sum(axis=1).sort_values(ascending=False).head(10).index
    kolom = mat.sum(axis=0).sort_values(ascending=False).head(10).index
    mat = mat.loc[baris[::-1], kolom]
    pola = ",.0f" if mat.values.max() >= 100 else ",.1f"
    fig = go.Figure(
        go.Heatmap(
            z=mat.values,
            x=list(mat.columns),
            y=list(mat.index),
            colorscale=[[0, "#1A2B29"], [1, pal["utama"]]],
            showscale=False,
            xgap=3,
            ygap=3,
            texttemplate=f"%{{z:{pola}}}",
            textfont=dict(color="#E6EEEC", size=12),
            hovertemplate=f"%{{y}} dan %{{x}}<br>%{{z:,.1f}} {satuan}<extra></extra>",
        )
    )
    fig.update_xaxes(showgrid=False, side="top")
    fig.update_yaxes(showgrid=False)
    return tata(fig, 330)


def g_pola_hari(h: pd.Series, pal: dict, jenis: str) -> go.Figure:
    rata = h.groupby(h.index.dayofweek).mean().reindex(range(7)).fillna(0)
    puncak = int(rata.values.argmax())
    warna = [pal["terang"] if i == puncak else rgba(pal["terang"], 0.3) for i in range(7)]
    fig = go.Figure(
        go.Bar(
            x=HARI,
            y=rata.values,
            marker_color=warna,
            text=[fmt(v, jenis) for v in rata.values],
            textposition="outside",
            cliponaxis=False,
            hovertemplate="%{x}: %{text}<extra></extra>",
        )
    )
    fig.update_yaxes(visible=False, range=[0, rata.max() * 1.25 if rata.max() > 0 else 1])
    return tata(fig, 250)


def susun_baris(kunci: list[str]) -> list[list[str]]:
    baris, cur, tot = [], [], 0
    for k in kunci:
        if cur and tot + LEBAR[k] > 3:
            baris.append(cur)
            cur, tot = [], 0
        cur.append(k)
        tot += LEBAR[k]
    if cur:
        baris.append(cur)
    return baris


# ---------------------------------------------------------------------------
# Filter sidebar dan penyajian dashboard
# ---------------------------------------------------------------------------
def hitung_awal(preset: str, data_min: pd.Timestamp, data_maks: pd.Timestamp) -> pd.Timestamp:
    hari = {"7 hari terakhir": 6, "30 hari terakhir": 29, "90 hari terakhir": 89}
    if preset in hari:
        awal = data_maks - pd.Timedelta(days=hari[preset])
    elif preset == "Bulan ini":
        awal = data_maks.replace(day=1)
    elif preset == "Tahun ini":
        awal = data_maks.replace(month=1, day=1)
    else:
        awal = data_min
    return max(awal, data_min)


def filter_sidebar(d: dict, df: pd.DataFrame) -> dict:
    did, versi = d["id"], d.get("versi", "0")
    lbl = {**LABEL_BAWAAN, **d.get("label", {})}
    data_min, data_maks = df["tanggal"].min(), df["tanggal"].max()

    st.markdown('<div class="sb-label">Periode</div>', unsafe_allow_html=True)
    preset = st.selectbox("Periode", PRESET, index=1, key=f"preset_{did}", label_visibility="collapsed")
    valid = True
    akhir = data_maks
    if preset == "Kustom":
        awal0 = max(data_min, data_maks - pd.Timedelta(days=29))
        r = st.date_input(
            "Rentang tanggal",
            value=(awal0.date(), data_maks.date()),
            min_value=data_min.date(),
            max_value=data_maks.date(),
            key=f"rentang_{did}_{versi}",
            format="DD/MM/YYYY",
        )
        if isinstance(r, (tuple, list)) and len(r) == 2:
            awal, akhir = pd.Timestamp(r[0]), pd.Timestamp(r[1])
        else:
            awal, valid = data_min, False
    else:
        awal = hitung_awal(preset, data_min, data_maks)

    st.markdown(f'<div class="sb-label">{esc(lbl["dim1"])}</div>', unsafe_allow_html=True)
    opsi1 = sorted(df["dim1"].unique())
    p1 = st.multiselect(lbl["dim1"], opsi1, default=opsi1, key=f"dim1_{did}_{versi}", label_visibility="collapsed")

    p2 = None
    if "dim2" in df.columns:
        st.markdown(f'<div class="sb-label">{esc(lbl["dim2"])}</div>', unsafe_allow_html=True)
        opsi2 = sorted(df["dim2"].unique())
        p2 = st.multiselect(lbl["dim2"], opsi2, default=opsi2, key=f"dim2_{did}_{versi}", label_visibility="collapsed")

    return dict(awal=awal, akhir=akhir, p1=p1, p2=p2, valid=valid, data_min=data_min)


def render_dashboard(d: dict, df: pd.DataFrame, f: dict, pal: dict) -> None:
    did = d["id"]
    lbl = {**LABEL_BAWAAN, **d.get("label", {})}
    jenis = d.get("format_nilai", "rupiah")
    skala, satuan = (1e6, "jt") if jenis == "rupiah" else (1.0, "")
    widget = d.get("widget", list(WIDGET))

    awal, akhir = f["awal"], f["akhir"]
    jumlah_hari = (akhir - awal).days + 1
    awal_lalu = awal - pd.Timedelta(days=jumlah_hari)
    akhir_lalu = awal - pd.Timedelta(days=1)

    dasar = df[df["dim1"].isin(f["p1"])]
    ada_dim2 = "dim2" in df.columns
    if ada_dim2:
        dasar = dasar[dasar["dim2"].isin(f["p2"])]
    now = dasar[(dasar["tanggal"] >= awal) & (dasar["tanggal"] <= akhir)]
    ada_lalu = awal_lalu >= f["data_min"]
    prev = dasar[(dasar["tanggal"] >= awal_lalu) & (dasar["tanggal"] <= akhir_lalu)] if ada_lalu else dasar.iloc[0:0]

    # kepala halaman
    sumber_txt = "Data simulasi" if d.get("sumber") == "simulasi" else f"Berkas {d.get('nama_file') or 'unggahan'}"
    st.markdown(
        f'<div class="kepala"><div><div class="judul">{esc(d.get("ikon", ""))} {esc(d["nama"])}</div>'
        f'<div class="sub">{esc(d.get("deskripsi", ""))}</div></div>'
        f'<div class="meta"><span class="pil aksen">{tgl(awal)} sampai {tgl(akhir)}</span>'
        f'<span class="pil">{jumlah_hari} hari</span><span class="pil">{esc(sumber_txt)}</span></div></div>',
        unsafe_allow_html=True,
    )

    if now.empty:
        st.warning("Tidak ada data untuk filter yang dipilih. Ubah periode atau pilihan filter di sidebar.")
        return

    # KPI
    hari = pd.date_range(awal, akhir)
    hari_lalu = pd.date_range(awal_lalu, akhir_lalu)

    def harian(frame: pd.DataFrame, kolom: str, idx) -> pd.Series:
        return frame.groupby("tanggal")[kolom].sum().reindex(idx, fill_value=0)

    h_nilai = harian(now, "nilai", hari)
    n_now, n_prev = now["nilai"].sum(), prev["nilai"].sum()
    kpi = [(lbl["nilai"], fmt(n_now, jenis), perubahan(n_now, n_prev), h_nilai)]

    if "jumlah" in now.columns:
        h_j = harian(now, "jumlah", hari)
        j_now, j_prev = now["jumlah"].sum(), prev["jumlah"].sum()
        kpi.append((lbl["jumlah"], angka(j_now), perubahan(j_now, j_prev), h_j))
        a_now = n_now / j_now if j_now else 0
        a_prev = n_prev / j_prev if j_prev else 0
        kpi.append(
            (
                f"Rata-rata {lbl['nilai'].lower()} per {lbl['satuan']}",
                fmt(a_now, jenis),
                perubahan(a_now, a_prev),
                (h_nilai / h_j.replace(0, np.nan)).fillna(0),
            )
        )
    if "tambahan" in now.columns:
        t_now, t_prev = now["tambahan"].sum(), prev["tambahan"].sum()
        kpi.append((lbl["tambahan"], angka(t_now), perubahan(t_now, t_prev), harian(now, "tambahan", hari)))

    for kolom, (label, nilai, delta, seri), idx in zip(st.columns(len(kpi)), kpi, range(len(kpi))):
        kolom.markdown(kartu_kpi(label, nilai, delta, seri, idx == 0, pal), unsafe_allow_html=True)

    # sorotan
    if "sorotan" in widget:
        terbaik = h_nilai.idxmax()
        top1 = now.groupby("dim1")["nilai"].sum().sort_values(ascending=False)
        butir = [
            butir_sorot("Hari terbaik", tgl_pendek(terbaik), fmt(h_nilai.max(), jenis)),
            butir_sorot("Rata-rata per hari", fmt(h_nilai.mean(), jenis), f"selama {jumlah_hari} hari"),
            butir_sorot(
                f"{lbl['dim1']} teratas",
                str(top1.index[0]),
                f"{top1.iloc[0] / top1.sum() * 100:.0f}% dari total".replace(".", ","),
            ),
        ]
        if ada_dim2:
            top2 = now.groupby("dim2")["nilai"].sum().sort_values(ascending=False)
            butir.append(
                butir_sorot(
                    f"{lbl['dim2']} teratas",
                    str(top2.index[0]),
                    f"{top2.iloc[0] / top2.sum() * 100:.0f}% dari total".replace(".", ","),
                )
            )
        st.markdown(f'<div class="strip">{"".join(butir)}</div>', unsafe_allow_html=True)

    st.write("")

    # grafik
    satuan_txt = "Dalam juta rupiah" if jenis == "rupiah" else f"Satuan {lbl['nilai'].lower()}"

    def bangun(k: str):
        if k == "tren":
            sub = satuan_txt + (", garis putus-putus adalah periode sebelumnya" if ada_lalu else "")
            return (
                f"Tren {lbl['nilai'].lower()} harian",
                sub,
                g_tren(h_nilai / skala, harian(prev, "nilai", hari_lalu).set_axis(hari) / skala, ada_lalu, pal, satuan),
            )
        if k == "dim2":
            return (
                f"{lbl['nilai']} per {lbl['dim2'].lower()}",
                "Total pada periode terpilih",
                g_peringkat(now.groupby("dim2")["nilai"].sum(), pal["terang"], jenis),
            )
        if k == "dim1":
            return (
                f"{lbl['nilai']} per {lbl['dim1'].lower()}",
                "Total pada periode terpilih",
                g_peringkat(now.groupby("dim1")["nilai"].sum(), "#8FB5AE", jenis),
            )
        if k == "heatmap":
            return (
                f"{lbl['dim1']} dan {lbl['dim2'].lower()}",
                f"{satuan_txt}, warna lebih pekat berarti lebih tinggi",
                g_heatmap(now, skala, satuan, pal),
            )
        return (
            "Pola per hari dalam seminggu",
            f"Rata-rata {lbl['nilai'].lower()} per hari",
            g_pola_hari(h_nilai, pal, jenis),
        )

    def isi_ringkasan() -> None:
        kunci = [k for k in LEBAR if k in widget and (ada_dim2 or k not in ("dim2", "heatmap"))]
        for baris in susun_baris(kunci):
            for kolom, k in zip(st.columns([LEBAR[x] for x in baris]), baris):
                with kolom:
                    kartu_grafik(did, k, *bangun(k))

    def isi_tabel() -> None:
        tabel = now.groupby("dim1").agg(nilai=("nilai", "sum")).reset_index()
        cfg = {
            "dim1": st.column_config.TextColumn(lbl["dim1"]),
            "nilai": st.column_config.NumberColumn(
                lbl["nilai"] + (" (Rp)" if jenis == "rupiah" else ""), format="localized"
            ),
        }
        if "jumlah" in now.columns:
            tabel["jumlah"] = now.groupby("dim1")["jumlah"].sum().reindex(tabel["dim1"]).values
            tabel["rata"] = tabel["nilai"] / tabel["jumlah"].replace(0, np.nan)
            cfg["jumlah"] = st.column_config.NumberColumn(lbl["jumlah"], format="localized")
            cfg["rata"] = st.column_config.NumberColumn(f"Rata-rata per {lbl['satuan']}", format="localized")
        if "tambahan" in now.columns:
            tabel["tambahan"] = now.groupby("dim1")["tambahan"].sum().reindex(tabel["dim1"]).values
            cfg["tambahan"] = st.column_config.NumberColumn(lbl["tambahan"], format="localized")
        tabel["kontribusi"] = tabel["nilai"] / tabel["nilai"].sum() * 100
        cfg["kontribusi"] = st.column_config.ProgressColumn("Kontribusi", format="%.1f%%", min_value=0, max_value=100)
        tabel = tabel.sort_values("nilai", ascending=False)

        st.markdown(f'<div class="judul-kartu">Ringkasan per {esc(lbl["dim1"].lower())}</div>', unsafe_allow_html=True)
        st.dataframe(tabel, hide_index=True, width="stretch", column_config=cfg)

        st.write("")
        st.markdown('<div class="judul-kartu">Data mentah</div>', unsafe_allow_html=True)
        nama_kolom = {
            "tanggal": "Tanggal",
            "dim1": lbl["dim1"],
            "dim2": lbl["dim2"],
            "nilai": lbl["nilai"],
            "jumlah": lbl["jumlah"],
            "tambahan": lbl["tambahan"],
        }
        mentah = now.assign(tanggal=now["tanggal"].dt.date).sort_values("tanggal", ascending=False)
        mentah = mentah.rename(columns=nama_kolom)
        st.dataframe(mentah, hide_index=True, width="stretch", height=320)
        st.download_button(
            "Unduh data (CSV)",
            data=mentah.to_csv(index=False).encode("utf-8"),
            file_name=f"{d['nama'].lower().replace(' ', '_')}.csv",
            mime="text/csv",
            key=f"unduh_{did}",
        )

    if "tabel" in widget:
        tab_ringkas, tab_data = st.tabs(["Ringkasan", "Data rinci"])
        with tab_ringkas:
            isi_ringkasan()
        with tab_data:
            isi_tabel()
    else:
        isi_ringkasan()


# ---------------------------------------------------------------------------
# Dashboard live dari ESP32 (data masuk lewat MQTT)
# ---------------------------------------------------------------------------
class HubMqtt:
    """Satu koneksi MQTT yang hidup selama aplikasi berjalan dan menyimpan data terbaru di memori."""

    def __init__(self, host: str, port: int, user, sandi, tls: bool, transport: str):
        self._kunci = threading.Lock()
        self._baris: dict[str, deque] = {}
        self._keadaan: dict[str, dict] = {}
        self._status_teks: dict[str, str] = {}
        self._pesan_terakhir: dict[str, pd.Timestamp] = {}
        self.terhubung = False
        self.galat = ""
        self.alamat = f"{host}:{port}"

        import paho.mqtt.client as mqtt  # dipasang lewat requirements.txt

        cid = "dashboard-" + uuid.uuid4().hex[:8]
        try:
            klien = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=cid, transport=transport)
        except AttributeError:  # paho-mqtt 1.x
            klien = mqtt.Client(client_id=cid, transport=transport)
        if user:
            klien.username_pw_set(user, sandi or None)
        if tls:
            klien.tls_set()
        if transport == "websockets":
            klien.ws_set_options(path="/mqtt")
        klien.on_connect = self._saat_konek
        klien.on_disconnect = self._saat_putus
        klien.on_message = self._saat_pesan
        klien.reconnect_delay_set(min_delay=1, max_delay=30)
        self._klien = klien
        klien.connect_async(host, port, keepalive=30)
        klien.loop_start()

    def langganan(self, dasar: str) -> None:
        with self._kunci:
            if dasar in self._baris:
                return
            self._baris[dasar] = deque(maxlen=100_000)
            self._keadaan[dasar] = {}
            self._status_teks[dasar] = "-"
        if self.terhubung:
            self._klien.subscribe(f"{dasar}/#")

    def _saat_konek(self, klien, userdata, flags, rc, properties=None) -> None:
        gagal = rc.is_failure if hasattr(rc, "is_failure") else rc != 0
        if gagal:
            self.terhubung = False
            self.galat = f"Ditolak broker ({rc})"
            return
        self.terhubung, self.galat = True, ""
        with self._kunci:
            dasar_semua = list(self._baris)
        for dasar in dasar_semua:
            klien.subscribe(f"{dasar}/#")

    def _saat_putus(self, klien, userdata, *args) -> None:
        self.terhubung = False
        self.galat = "Koneksi ke broker terputus, mencoba menyambung lagi"

    @staticmethod
    def _ubah(nama: str, teks: str) -> float:
        if nama in ("sensor1", "sensor2", "jarak"):
            try:
                v = float(teks)
            except ValueError:
                return np.nan
            return v if v > 0 else np.nan  # -1 = sensor tidak terbaca
        if nama == "servo":
            try:
                return float(teks)
            except ValueError:
                return np.nan
        t = teks.upper()
        if nama == "status":
            if t in ("ON", "AMAN", "HATI-HATI", "BAHAYA", "HIDUP", "1", "TRUE"):
                return 1.0
            if t in ("OFF", "MATI", "0", "FALSE", "DI LUAR JANGKAUAN", "OFFLINE", "DISCONNECTED"):
                return 0.0
            return np.nan
        return 1.0 if t in ("ON", "HIDUP", "1", "TRUE") else (0.0 if t in ("OFF", "MATI", "0", "FALSE") else np.nan)

    def _saat_pesan(self, klien, userdata, pesan) -> None:
        topik = pesan.topic
        with self._kunci:
            dasar = next((d for d in self._baris if topik.startswith(d + "/")), None)
        if dasar is None:
            return
        nama = topik[len(dasar) + 1 :]
        if nama not in KUNCI_LIVE:
            return
        payload_str = pesan.payload.decode("utf-8", "ignore").strip()
        nilai = self._ubah(nama, payload_str)
        target_kunci = "sensor1" if nama == "jarak" else nama
        sekarang = pd.Timestamp.now(tz="Asia/Jakarta").tz_localize(None)
        with self._kunci:
            kead = self._keadaan[dasar]
            kead[target_kunci] = nilai
            if nama == "status" and payload_str:
                self._status_teks[dasar] = payload_str.upper()
            elif not pesan.retain and self._status_teks.get(dasar) in ("OFFLINE", "DISCONNECTED"):
                self._status_teks[dasar] = "-"

            if pesan.retain:  # pesan lama yang disimpan broker, bukan tanda perangkat sedang hidup
                return
            if nama == "status" and payload_str.upper() in ("OFFLINE", "DISCONNECTED"):
                return

            self._pesan_terakhir[dasar] = sekarang
            baris = self._baris[dasar]
            if target_kunci == "sensor1" or not baris:
                baris.append(
                    {
                        "waktu": sekarang,
                        **{k: kead.get(k, np.nan) for k in KUNCI_LIVE},
                        "status_teks": self._status_teks.get(dasar, "-"),
                    }
                )
            else:
                baris[-1][target_kunci] = nilai
                if nama == "status" and payload_str:
                    baris[-1]["status_teks"] = payload_str.upper()

    def ambil(self, dasar: str, menit: int):
        mulai = pd.Timestamp.now(tz="Asia/Jakarta").tz_localize(None) - pd.Timedelta(minutes=menit)
        terpilih: list[dict] = []
        with self._kunci:
            for b in reversed(self._baris.get(dasar, ())):
                if b["waktu"] < mulai:
                    break
                terpilih.append(dict(b))
            kead = dict(self._keadaan.get(dasar, {}))
            status_teks = self._status_teks.get(dasar, "-")
            terakhir = self._pesan_terakhir.get(dasar)
        terpilih.reverse()
        df = pd.DataFrame(terpilih, columns=["waktu", *KUNCI_LIVE, "status_teks"])
        return df, dict(
            terhubung=self.terhubung,
            galat=self.galat,
            alamat=self.alamat,
            terakhir=terakhir,
            keadaan=kead,
            status_teks=status_teks,
        )


@st.cache_resource(show_spinner=False)
def hub_mqtt(host: str, port: int, user, sandi, tls: bool, transport: str) -> HubMqtt:
    return HubMqtt(host, port, user, sandi, tls, transport)


def pengaturan_mqtt() -> dict:
    return dict(
        host=str(rahasia("MQTT_HOST") or "broker.hivemq.com"),
        port=int(rahasia("MQTT_PORT") or 1883),
        user=(str(rahasia("MQTT_USERNAME")) if rahasia("MQTT_USERNAME") else None),
        sandi=(str(rahasia("MQTT_PASSWORD")) if rahasia("MQTT_PASSWORD") else None),
        tls=str(rahasia("MQTT_TLS") or "").lower() in ("1", "true", "ya", "yes"),
        transport="websockets" if str(rahasia("MQTT_TRANSPORT") or "").lower().startswith("web") else "tcp",
    )


def ambil_live(dasar: str, menit: int):
    hub = hub_mqtt(**pengaturan_mqtt())
    hub.langganan(dasar)
    return hub.ambil(dasar, menit)


def umur_teks(detik: float) -> str:
    detik = max(0, int(detik))
    if detik < 60:
        return f"{detik} detik lalu"
    if detik < 3600:
        return f"{detik // 60} menit lalu"
    if detik < 86400:
        return f"{detik // 3600} jam lalu"
    return f"{detik // 86400} hari lalu"


def teks_bool(x, ya: str, tidak: str) -> str:
    return "-" if pd.isna(x) else (ya if x >= 0.5 else tidak)


def ringkas_live(df: pd.DataFrame, menit: int) -> pd.DataFrame:
    if menit <= 60 or df.empty:
        return df
    agg = {"sensor1": "mean", "sensor2": "mean", "servo": "max", "relay": "max", "status": "max"}
    return df.set_index("waktu").resample("1min" if menit <= 360 else "5min").agg(agg).dropna(how="all").reset_index()


def kartu_live(label: str, nilai: str, ket: str, seri: pd.Series, utama: bool, pal: dict) -> str:
    warna = "#F4FBF9" if utama else pal["terang"]
    return (
        f'<div class="kpi{" utama" if utama else ""}">{sparkline(seri.dropna(), warna)}'
        f'<div class="label">{esc(label)}</div><div class="nilai">{esc(nilai)}</div>'
        f'<div class="baris"><span class="ket">{esc(ket)}</span></div></div>'
    )


def g_live_jarak(
    df: pd.DataFrame, l1: str, l2: str, ambang: float, pal: dict, ada_s2: bool = True, online: bool = True
) -> go.Figure:
    fig = go.Figure()
    fig.add_scatter(
        x=df["waktu"],
        y=df["sensor1"],
        name=l1,
        mode="lines",
        connectgaps=False,
        line=dict(color=pal["terang"], width=2.5),
        hovertemplate="%{y:.1f} cm<extra>%{fullData.name}</extra>",
    )
    if ada_s2:
        fig.add_scatter(
            x=df["waktu"],
            y=df["sensor2"],
            name=l2,
            mode="lines",
            connectgaps=False,
            line=dict(color="#8FB5AE", width=2.5),
            hovertemplate="%{y:.1f} cm<extra>%{fullData.name}</extra>",
        )

    # Tampilkan proyeksi garis AI ke depan hanya ketika ESP32 aktif mengirim data
    if online:
        df_pred = prediksi_grafik_ai(df, kolom_waktu="waktu", kolom_nilai="sensor1")
        if not df_pred.empty:
            fig.add_scatter(
                x=df_pred["waktu"],
                y=df_pred["prediksi"],
                name="Prediksi Grafik AI",
                mode="lines+markers",
                line=dict(color="#FBBF24", width=2.5, dash="dot"),
                marker=dict(size=5, color="#FBBF24"),
                hovertemplate="%{y:.1f} cm<extra>Prediksi AI</extra>",
            )
    elif not df.empty:
        waktu_putus = df["waktu"].iloc[-1]
        fig.add_shape(
            type="line",
            x0=waktu_putus,
            x1=waktu_putus,
            y0=0,
            y1=1,
            yref="paper",
            line=dict(color="#F87171", width=1.6, dash="dot"),
        )

    fig.add_hline(
        y=ambang,
        line=dict(color="#7F918D", width=1.5, dash="dash"),
        annotation_text=f"Ambang {ambang:.0f} cm",
        annotation_position="top left",
        annotation_font=dict(color="#93A5A1", size=11),
    )
    fig.update_yaxes(ticksuffix=" cm", rangemode="tozero")
    fig.update_xaxes(tickformat="%H:%M", hoverformat="%d/%m %H:%M:%S")
    fig.update_layout(hovermode="x unified")
    return tata(fig, 330)


def g_live_status(df: pd.DataFrame, pal: dict) -> go.Figure:
    fig = go.Figure()
    seri_list = []
    if df["relay"].notna().any():
        seri_list.append(("relay", "Relay dan LED", pal["terang"], "solid"))
    seri_list.append(("status", "Sistem", "#8FB5AE" if seri_list else pal["terang"], "dot" if seri_list else "solid"))
    for kolom, nama, warna, garis in seri_list:
        fig.add_scatter(
            x=df["waktu"],
            y=df[kolom],
            name=nama,
            mode="lines",
            line=dict(color=warna, width=2.2, shape="hv", dash=garis),
            text=[teks_bool(v, "Aktif", "Nonaktif") for v in df[kolom]],
            hovertemplate="%{text}<extra>%{fullData.name}</extra>",
        )
    fig.update_yaxes(range=[-0.15, 1.15], tickvals=[0, 1], ticktext=["Nonaktif", "Aktif"])
    fig.update_xaxes(tickformat="%H:%M", hoverformat="%d/%m %H:%M:%S")
    fig.update_layout(hovermode="x unified")
    return tata(fig, 330)


def g_live_servo(df: pd.DataFrame, pal: dict) -> go.Figure:
    fig = go.Figure()
    fig.add_scatter(
        x=df["waktu"],
        y=df["servo"],
        name="Servo",
        mode="lines",
        line=dict(color=pal["terang"], width=2.5, shape="hv"),
        hovertemplate="%{y:.0f}°<extra>Servo</extra>",
    )
    fig.update_yaxes(ticksuffix="°", rangemode="tozero")
    fig.update_xaxes(tickformat="%H:%M", hoverformat="%d/%m %H:%M:%S")
    fig.update_layout(hovermode="x unified")
    return tata(fig, 330)


def filter_live(d: dict) -> dict:
    st.markdown('<div class="sb-label">Rentang grafik</div>', unsafe_allow_html=True)
    pilih = st.selectbox(
        "Rentang grafik", list(RENTANG_LIVE), index=1, key=f"rentang_live_{d['id']}", label_visibility="collapsed"
    )
    return dict(menit=RENTANG_LIVE[pilih], valid=True)


def render_live(d: dict, f: dict, pal: dict) -> None:
    cfg = {**LIVE_BAWAAN, **(d.get("live") or {})}
    did, menit = d["id"], f["menit"]
    l1, l2, ambang = cfg["label1"], cfg["label2"], float(cfg["ambang"])
    dasar = str(cfg["topik"]).strip().strip("/")
    paket_ai, _ = muat_model_ai()
    paket_forecast, _ = muat_model_forecast()

    pil_ai = ""
    if paket_ai is not None and paket_forecast is not None:
        pil_ai = '<span class="pil aksen">AI Klasifikasi &amp; Prediksi Grafik Aktif</span>'
    elif paket_ai is not None:
        pil_ai = '<span class="pil aksen">Model AI Aktif</span>'
    elif paket_forecast is not None:
        pil_ai = '<span class="pil aksen">Prediksi Grafik AI Aktif</span>'

    def kepala(pil: str) -> None:
        st.markdown(
            f'<div class="kepala"><div><div class="judul">{esc(d.get("ikon", ""))} {esc(d["nama"])}</div>'
            f'<div class="sub">{esc(d.get("deskripsi", ""))}</div></div><div class="meta">{pil}</div></div>',
            unsafe_allow_html=True,
        )

    def isi() -> None:
        if not dasar:
            kepala('<span class="pil">Topik belum diisi</span>' + pil_ai)
            st.info(
                "Isi topik MQTT dashboard ini di panel admin (Kelola dashboard, Edit). Nilainya harus sama dengan TOPIC_PREFIX di sketch ESP32."
            )
            return
        try:
            df, info = ambil_live(dasar, menit)
        except ImportError:
            kepala('<span class="pil off">Paket belum terpasang</span>')
            st.error("Paket paho-mqtt belum terpasang. Tambahkan baris paho-mqtt ke requirements.txt, lalu deploy ulang.")
            return
        except Exception as e:  # noqa: BLE001
            kepala('<span class="pil off">Gagal terhubung</span>')
            st.error(f"Tidak bisa memulai koneksi MQTT. {type(e).__name__}: {e}")
            return

        broker = (
            '<span class="pil on">Broker terhubung</span>'
            if info["terhubung"]
            else '<span class="pil off">Broker belum terhubung</span>'
        )
        terakhir = info["terakhir"]
        if terakhir is None:
            kepala(broker + '<span class="pil off">Belum ada data</span>' + pil_ai)
            if not info["terhubung"]:
                st.info(f"Sedang menyambung ke broker {info['alamat']}. {info['galat']}")
            else:
                st.info(
                    f"Terhubung ke broker ({info['alamat']}), tetapi belum ada pesan di topik {dasar}/... "
                    "Pastikan ESP32 menyala dan TOPIC_PREFIX di sketch sama persis. "
                    "Riwayat grafik hanya terkumpul selama aplikasi ini berjalan."
                )
            return

        umur = (pd.Timestamp.now(tz="Asia/Jakarta").tz_localize(None) - terakhir).total_seconds()
        status_teks = info.get("status_teks") or "-"
        online = (umur <= float(cfg["offline"])) and (status_teks not in ("OFFLINE", "DISCONNECTED"))

        perangkat = (
            f'<span class="pil on">ESP32 online, {umur_teks(umur)}</span>'
            if online
            else f'<span class="pil off">ESP32 terputus ({umur_teks(umur)})</span>'
        )
        kepala(
            broker
            + perangkat
            + pil_ai
            + f'<span class="pil">{len(df)} data</span>'
            + f'<span class="pil">Segar tiap {int(cfg["refresh"])} detik</span>'
        )
        if df.empty:
            st.info(f"Tidak ada data dalam {menit} menit terakhir. Pilih rentang yang lebih panjang di sidebar.")
            return

        kead = info["keadaan"]
        ada_s2 = df["sensor2"].notna().any()
        ada_relay = df["relay"].notna().any()

        def cm(x) -> str:
            return "-" if x is None or pd.isna(x) else f"{x:.1f} cm"

        def ambang_txt(x) -> str:
            return (
                "sensor tidak terbaca"
                if x is None or pd.isna(x)
                else ("di bawah ambang" if x < ambang else "di atas ambang")
            )

        # Jika ESP32 terputus (offline), langsung reset seluruh kartu indikator & prediksi menjadi "-"
        if not online:
            kosong_seri = pd.Series(dtype=float)
            kpi = [(l1, "-", "ESP32 terputus", kosong_seri)]
            if ada_s2:
                kpi.append((l2, "-", "ESP32 terputus", kosong_seri))
            else:
                kpi.append(("Status ESP32", "-", "ESP32 terputus", kosong_seri))
            if ada_relay:
                kpi.append(("Relay dan LED", "-", "ESP32 terputus", kosong_seri))
            kpi.append(("Servo", "-", "ESP32 terputus", kosong_seri))
            if paket_ai is not None:
                kpi.append(("Prediksi AI", "-", "Menunggu koneksi ESP32", kosong_seri))
            if paket_forecast is not None:
                kpi.append(("Prediksi Grafik (+10 titik)", "-", "Menunggu koneksi ESP32", kosong_seri))
        else:
            s1, s2 = kead.get("sensor1", np.nan), kead.get("sensor2", np.nan)
            sistem = status_teks if status_teks != "-" else teks_bool(kead.get("status", np.nan), "ON", "OFF")
            sudut = kead.get("servo", np.nan)

            kpi = [(l1, cm(s1), ambang_txt(s1), df["sensor1"].tail(60))]
            if ada_s2:
                kpi.append((l2, cm(s2), ambang_txt(s2), df["sensor2"].tail(60)))
            else:
                kpi.append(("Status ESP32", sistem, "dari topik status", df["status"].tail(60)))
            if ada_relay:
                kpi.append(
                    (
                        "Relay dan LED",
                        teks_bool(kead.get("relay", np.nan), "HIDUP", "MATI"),
                        f"Sistem {sistem}",
                        df["relay"].tail(60),
                    )
                )
            kpi.append(("Servo", "-" if pd.isna(sudut) else f"{sudut:.0f}°", f"Status {sistem}", df["servo"].tail(60)))

            if paket_ai is not None:
                jarak_ai = s1 if pd.notna(s1) else s2
                status_ai, yakin_ai = prediksi_ai(jarak_ai)
                ket_ai = f"Keyakinan {yakin_ai:.0f}%" if yakin_ai is not None else "Menunggu bacaan sensor"
                kpi.append(("Prediksi AI", status_ai, ket_ai, pd.Series(dtype=float)))

            if paket_forecast is not None:
                df_forecast = prediksi_grafik_ai(df, kolom_waktu="waktu", kolom_nilai="sensor1")
                if not df_forecast.empty:
                    jarak_masa_depan = float(df_forecast["prediksi"].iloc[-1])
                    selisih_tren = jarak_masa_depan - float(df_forecast["prediksi"].iloc[0])
                    arah = "air naik" if selisih_tren < -0.5 else ("air surut" if selisih_tren > 0.5 else "stabil")
                    kpi.append(
                        (
                            "Prediksi Grafik (+10 titik)",
                            f"{jarak_masa_depan:.1f} cm",
                            f"Tren {arah} ({selisih_tren:+.1f} cm)",
                            df_forecast["prediksi"],
                        )
                    )
                else:
                    kpi.append(("Prediksi Grafik (+10 titik)", "-", "Mengumpulkan pola data", pd.Series(dtype=float)))

        for kolom, (label, nilai, ket, seri), n in zip(st.columns(len(kpi)), kpi, range(len(kpi))):
            kolom.markdown(kartu_live(label, nilai, ket, seri, n == 0, pal), unsafe_allow_html=True)

        st.write("")
        grafik = ringkas_live(df, menit)
        a, b = st.columns([2, 1])
        with a:
            sub_jarak = (
                "Dalam sentimeter, garis kuning titik-titik adalah prediksi AI ke depan"
                if (online and paket_forecast is not None)
                else "Dalam sentimeter, garis putus-putus adalah ambang"
            )
            kartu_grafik(
                did,
                "live_jarak",
                "Jarak sensor",
                sub_jarak,
                g_live_jarak(grafik, l1, l2, ambang, pal, ada_s2=ada_s2, online=online),
            )
        with b:
            kartu_grafik(
                did,
                "live_status",
                "Status sistem" if not ada_relay else "Relay dan sistem",
                "Aktif atau nonaktif dari waktu ke waktu",
                g_live_status(grafik, pal),
            )
        c, e = st.columns([1, 2])
        with c:
            kartu_grafik(did, "live_servo", "Sudut servo", "Posisi servo dalam derajat", g_live_servo(grafik, pal))
        with e:
            with st.container(key=f"kartu_{did}_live_tabel"):
                st.markdown(
                    '<div class="judul-kartu">Data terbaru</div><div class="sub-kartu">20 data terakhir dari ESP32</div>',
                    unsafe_allow_html=True,
                )
                baru = df.tail(20).iloc[::-1]
                data_tabel = {
                    "Waktu": baru["waktu"].dt.strftime("%H:%M:%S"),
                    f"{l1} (cm)": baru["sensor1"].round(1),
                }
                if ada_s2:
                    data_tabel[f"{l2} (cm)"] = baru["sensor2"].round(1)
                data_tabel["Status ESP32"] = baru["status_teks"].fillna("-")
                data_tabel["Servo (°)"] = baru["servo"].round(0)
                if ada_relay:
                    data_tabel["Relay"] = baru["relay"].map(lambda v: teks_bool(v, "Hidup", "Mati"))
                if paket_ai is not None:
                    seri_utama = baru["sensor1"].fillna(baru["sensor2"])
                    data_tabel["Prediksi AI"] = prediksi_ai_seri(seri_utama)
                tabel = pd.DataFrame(data_tabel)
                st.dataframe(tabel, hide_index=True, width="stretch", height=262)

    st.fragment(run_every=int(cfg["refresh"]))(isi)()


# ---------------------------------------------------------------------------
# Dashboard dari berkas log sensor (CSV hasil skrip VS Code)
# ---------------------------------------------------------------------------
LED_NAMA = (("led_m", "merah"), ("led_k", "kuning"), ("led_h", "hijau"))
WARNA_STATUS = (("AMAN", "#5EE0A8"), ("HATI", "#F5C26B"), ("BAHAYA", "#FF9D9D"))


def tebak_kolom(opsi: list[str], kata: list[str], hindari=()) -> str | None:
    for c in opsi:
        n = c.lower()
        if any(x in n for x in kata) and not any(h in n for h in hindari):
            return c
    return None


def bentuk_log(mentah: pd.DataFrame, k: dict) -> pd.DataFrame:
    """Mengubah tabel mentah menjadi kolom baku: waktu, jarak, status, servo, led_m, led_k, led_h, valid."""
    for peran in ("tanggal", "jarak"):
        if k.get(peran) not in mentah.columns:
            raise KeyError(f"Kolom '{k.get(peran)}' tidak ada di berkas. Periksa pemetaan kolom di panel admin.")
    kol_tgl = mentah[k["tanggal"]]
    jam = k.get("jam")
    pakai_jam = bool(jam) and jam != k["tanggal"] and jam in mentah.columns
    if pd.api.types.is_datetime64_any_dtype(kol_tgl) and not pakai_jam:
        waktu = kol_tgl
    else:
        teks = (
            kol_tgl.dt.strftime("%Y-%m-%d")
            if pd.api.types.is_datetime64_any_dtype(kol_tgl)
            else kol_tgl.astype(str).str.strip()
        )
        if pakai_jam:
            teks = teks + " " + mentah[jam].astype(str).str.strip().str.replace(r"[;.]", ":", regex=True)
        waktu = ke_tanggal(teks)

    out = pd.DataFrame({"waktu": waktu, "jarak": ke_angka(mentah[k["jarak"]])})
    out.loc[out["jarak"] <= 0, "jarak"] = np.nan  # -1 atau 0 berarti sensor tidak terbaca
    if k.get("valid") in mentah.columns:
        v = mentah[k["valid"]].astype(str).str.strip().str.upper()
        ok = v.isin(["VALID", "TRUE", "1", "1.0", "OK", "YA", "YES"])
        out.loc[~ok, "jarak"] = np.nan
        out["valid"] = ok & out["jarak"].notna()
    else:
        out["valid"] = out["jarak"].notna()

    if k.get("status") in mentah.columns:
        st_ = mentah[k["status"]].astype(str).str.strip().str.upper()
        out["status"] = st_.where(~st_.isin(["", "NAN", "NONE", "NULL"]))
    else:
        out["status"] = np.nan
    if k.get("servo") in mentah.columns:
        sv = ke_angka(mentah[k["servo"]])
        out["servo"] = sv.where(sv >= 0)  # -1 berarti belum bergerak atau tidak valid
    else:
        out["servo"] = np.nan
    for kunci, _ in LED_NAMA:
        out[kunci] = ke_angka(mentah[k[kunci]]) if k.get(kunci) in mentah.columns else np.nan

    out = out.dropna(subset=["waktu"]).sort_values("waktu", kind="stable").reset_index(drop=True)
    if out.empty:
        raise ValueError("Tidak ada baris dengan waktu yang terbaca. Periksa kolom tanggal dan jam.")
    return out


@st.cache_data(show_spinner=False)
def _siapkan_log(spek: str, mtime: float) -> pd.DataFrame:
    s_ = json.loads(spek)
    p_ = FOLDER / (s_.get("file") or "")
    if not s_.get("file") or not p_.exists():
        raise FileNotFoundError("Berkas log tidak ditemukan. Unggah ulang lewat panel admin (Kelola dashboard, Edit).")
    mentah = baca_file(str(p_), mtime)
    mentah.columns = [str(c) for c in mentah.columns]
    return bentuk_log(mentah, (s_.get("log") or {}).get("kolom", {}))


def muat_log(d: dict):
    try:
        p_ = FOLDER / (d.get("file") or "")
        mtime = p_.stat().st_mtime if d.get("file") and p_.exists() else 0.0
        spek = json.dumps({"file": d.get("file"), "log": d.get("log")}, sort_keys=True)
        return _siapkan_log(spek, mtime), None
    except Exception as e:  # noqa: BLE001
        return None, f"{type(e).__name__}: {e}"


def kurangi(df: pd.DataFrame, maks: int = 3000) -> pd.DataFrame:
    return df if len(df) <= maks else df.iloc[:: int(np.ceil(len(df) / maks))]


def warna_status(nama, pal: dict) -> str:
    n = str(nama).upper()
    for kunci, w in WARNA_STATUS:
        if kunci in n:
            return w
    return pal["terang"]


def led_teks(r) -> str | None:
    for kolom, nama in LED_NAMA:
        if r.get(kolom) == 1:
            return nama
    if any(pd.notna(r.get(k)) for k, _ in LED_NAMA):
        return "semua mati"
    return None


def kepala_html(d: dict, pil: str) -> str:
    return (
        f'<div class="kepala"><div><div class="judul">{esc(d.get("ikon", ""))} {esc(d["nama"])}</div>'
        f'<div class="sub">{esc(d.get("deskripsi", ""))}</div></div><div class="meta">{pil}</div></div>'
    )


def g_log_jarak(df: pd.DataFrame, batas: list[float], pal: dict) -> go.Figure:
    df_plot = kurangi(df)
    fig = go.Figure()
    fig.add_scatter(
        x=df_plot["waktu"],
        y=df_plot["jarak"],
        name="Jarak",
        mode="lines",
        connectgaps=False,
        line=dict(color=pal["terang"], width=2.2),
        hovertemplate="%{y:.1f} cm<extra>Jarak</extra>",
    )
    df_pred = prediksi_grafik_ai(df, kolom_waktu="waktu", kolom_nilai="jarak")
    if not df_pred.empty:
        fig.add_scatter(
            x=df_pred["waktu"],
            y=df_pred["prediksi"],
            name="Prediksi Grafik AI",
            mode="lines+markers",
            line=dict(color="#FBBF24", width=2.2, dash="dot"),
            marker=dict(size=4, color="#FBBF24"),
            hovertemplate="%{y:.1f} cm<extra>Prediksi AI</extra>",
        )
    for b in batas:
        fig.add_hline(
            y=b,
            line=dict(color="#7F918D", width=1.3, dash="dash"),
            annotation_text=f"Batas {b:g} cm",
            annotation_position="top left",
            annotation_font=dict(color="#93A5A1", size=11),
        )
    fig.update_yaxes(ticksuffix=" cm", rangemode="tozero")
    fig.update_xaxes(hoverformat="%d/%m %H:%M:%S")
    fig.update_layout(hovermode="x unified")
    return tata(fig, 330)


def g_log_status(df: pd.DataFrame, pal: dict) -> go.Figure:
    hitung = df["status"].value_counts()
    fig = go.Figure(
        go.Bar(
            x=list(hitung.index),
            y=hitung.values,
            marker_color=[warna_status(n, pal) for n in hitung.index],
            text=hitung.values,
            textposition="outside",
            cliponaxis=False,
            hovertemplate="%{x}: %{y} data<extra></extra>",
        )
    )
    fig.update_yaxes(visible=False, range=[0, float(hitung.max()) * 1.2 if len(hitung) else 1])
    return tata(fig, 330)


def filter_log(d: dict, df: pd.DataFrame) -> dict:
    did, versi = d["id"], d.get("versi", "0")
    opsi = {
        "Semua data": None,
        "5 menit terakhir": 5,
        "15 menit terakhir": 15,
        "1 jam terakhir": 60,
        "6 jam terakhir": 360,
        "24 jam terakhir": 1440,
    }
    st.markdown('<div class="sb-label">Rentang data</div>', unsafe_allow_html=True)
    pilih = st.selectbox("Rentang data", list(opsi), key=f"rentang_log_{did}_{versi}", label_visibility="collapsed")
    status = None
    if df["status"].notna().any():
        st.markdown('<div class="sb-label">Status</div>', unsafe_allow_html=True)
        semua = sorted(df["status"].dropna().unique())
        status = st.multiselect("Status", semua, default=semua, key=f"status_log_{did}_{versi}", label_visibility="collapsed")
    return dict(menit=opsi[pilih], status=status, valid=True)


def render_log(d: dict, df: pd.DataFrame, f: dict, pal: dict) -> None:
    did = d["id"]
    batas = [float(b) for b in (d.get("log") or {}).get("batas", []) if b and float(b) > 0]
    paket_ai, _ = muat_model_ai()
    paket_forecast, _ = muat_model_forecast()
    now = df
    if f["menit"]:
        now = now[now["waktu"] >= df["waktu"].max() - pd.Timedelta(minutes=f["menit"])]
    if f["status"] is not None:
        now = now[now["status"].isin(f["status"]) | now["status"].isna()]

    pil_ai = '<span class="pil aksen">Model AI Aktif</span>' if (paket_ai or paket_forecast) else ""
    pil = (
        f'<span class="pil">Berkas {esc(d.get("nama_file") or "log")}</span>'
        f'<span class="pil">{len(now)} data</span>' + pil_ai
    )
    if not now.empty:
        pil = (
            f'<span class="pil aksen">{tgl(now["waktu"].min())} {now["waktu"].min():%H:%M} sampai '
            f'{now["waktu"].max():%H:%M:%S}</span>'
        ) + pil
    st.markdown(kepala_html(d, pil), unsafe_allow_html=True)
    if now.empty:
        st.warning("Tidak ada data untuk filter yang dipilih. Ubah rentang data atau status di sidebar.")
        return

    akhir = now.iloc[-1]
    ok = now["jarak"].dropna()
    led = led_teks(akhir)
    n_valid = int(now["valid"].sum())
    kpi = [
        (
            "Jarak terakhir",
            "-" if pd.isna(akhir["jarak"]) else f"{akhir['jarak']:.1f} cm",
            f"pukul {akhir['waktu']:%H:%M:%S}",
            now["jarak"].tail(60),
        ),
        (
            "Rata-rata jarak",
            "-" if ok.empty else f"{ok.mean():.1f} cm",
            "-" if ok.empty else f"min {ok.min():.1f}, maks {ok.max():.1f}",
            now["jarak"].tail(60),
        ),
        (
            "Status terakhir",
            akhir["status"] if pd.notna(akhir["status"]) else "-",
            f"LED {led}" if led else "dari kolom status",
            pd.Series(dtype=float),
        ),
        ("Data valid", f"{n_valid / len(now) * 100:.0f}%", f"{n_valid} dari {len(now)} data", now["valid"].astype(float).tail(60)),
    ]
    if paket_ai is not None:
        status_ai, yakin_ai = prediksi_ai(akhir["jarak"])
        ket_ai = f"Keyakinan {yakin_ai:.0f}%" if yakin_ai is not None else "Data tidak valid"
        kpi.append(("Prediksi AI", status_ai, ket_ai, pd.Series(dtype=float)))

    for kolom, (label, nilai, ket, seri), n in zip(st.columns(len(kpi)), kpi, range(len(kpi))):
        kolom.markdown(kartu_live(label, str(nilai), ket, seri, n == 0, pal), unsafe_allow_html=True)

    st.write("")
    ada_status, ada_servo = now["status"].notna().any(), now["servo"].notna().any()
    if ada_status:
        a, b = st.columns([2, 1])
        with a:
            kartu_grafik(
                did,
                "log_jarak",
                "Jarak sensor",
                "Dalam sentimeter, garis putus-putus adalah batas",
                g_log_jarak(now, batas, pal),
            )
        with b:
            kartu_grafik(
                did, "log_status", "Jumlah data per status", "Banyaknya pembacaan di tiap status", g_log_status(now, pal)
            )
    else:
        kartu_grafik(
            did,
            "log_jarak",
            "Jarak sensor",
            "Dalam sentimeter, garis putus-putus adalah batas",
            g_log_jarak(now, batas, pal),
        )

    def kartu_tabel() -> None:
        with st.container(key=f"kartu_{did}_log_tabel"):
            st.markdown(
                '<div class="judul-kartu">Data terbaru</div><div class="sub-kartu">20 pembacaan terakhir pada rentang terpilih</div>',
                unsafe_allow_html=True,
            )
            baru = now.tail(20).iloc[::-1]
            data_tabel = {
                "Waktu": baru["waktu"].dt.strftime("%d/%m %H:%M:%S"),
                "Jarak (cm)": baru["jarak"].round(1),
                "Status": baru["status"],
                "Servo (°)": baru["servo"].round(0),
                "LED": [led_teks(r) for _, r in baru.iterrows()],
                "Valid": baru["valid"].map({True: "Ya", False: "Tidak"}),
            }
            if paket_ai is not None:
                data_tabel["Prediksi AI"] = prediksi_ai_seri(baru["jarak"])
            tabel = pd.DataFrame(data_tabel)
            st.dataframe(tabel, hide_index=True, width="stretch", height=262)
            st.download_button(
                "Unduh data terfilter (CSV)",
                data=now.to_csv(index=False).encode("utf-8"),
                file_name=f"{d['nama'].lower().replace(' ', '_')}_log.csv",
                mime="text/csv",
                key=f"unduh_log_{did}",
            )

    if ada_servo:
        c, e = st.columns([1, 2])
        with c:
            kartu_grafik(did, "log_servo", "Sudut servo", "Posisi servo dalam derajat", g_live_servo(kurangi(now), pal))
        with e:
            kartu_tabel()
    else:
        kartu_tabel()


# ---------------------------------------------------------------------------
# Panel admin: penyimpanan
# ---------------------------------------------------------------------------
def ubah_dashboard(id_: str, **perubahan_: object) -> None:
    k = muat_konfig()
    for d in k["dashboards"]:
        if d["id"] == id_:
            d.update(perubahan_)
    simpan_konfig(k)


def cb_aktif(id_: str) -> None:
    ubah_dashboard(id_, aktif=bool(st.session_state.get(f"aktif_{id_}")))


def cb_pindah(id_: str, arah: int) -> None:
    k = muat_konfig()
    ds = k["dashboards"]
    i = next((n for n, d in enumerate(ds) if d["id"] == id_), None)
    if i is None or not 0 <= i + arah < len(ds):
        return
    ds[i], ds[i + arah] = ds[i + arah], ds[i]
    simpan_konfig(k)


def cb_blokir(email: str, blokir: bool) -> None:
    atur_blokir(email, blokir)
    st.session_state.pesan = f"{email} {'diblokir' if blokir else 'dibuka blokirnya'}."


def cb_edit(id_: str) -> None:
    st.session_state.edit_id = id_
    st.session_state.hapus_id = None


def cb_minta_hapus(id_: str) -> None:
    st.session_state.hapus_id = id_
    st.session_state.edit_id = None


def cb_batal_hapus() -> None:
    st.session_state.hapus_id = None


def cb_hapus(id_: str) -> None:
    k = muat_konfig()
    for d in k["dashboards"]:
        if d["id"] == id_ and d.get("file"):
            (FOLDER / d["file"]).unlink(missing_ok=True)
    k["dashboards"] = [d for d in k["dashboards"] if d["id"] != id_]
    simpan_konfig(k)
    st.session_state.hapus_id = None
    st.session_state.pesan = "Dashboard dihapus."


def simpan_unggahan(did: str, upload) -> str:
    FOLDER_UNGGAH.mkdir(parents=True, exist_ok=True)
    nama = f"{did}{Path(upload.name).suffix.lower()}"
    (FOLDER_UNGGAH / nama).write_bytes(upload.getvalue())
    return f"unggahan/{nama}"


def simpan_baru(v: dict) -> None:
    k = muat_konfig()
    did = uuid.uuid4().hex[:8]
    d = {
        "id": did,
        "nama": v["nama"].strip(),
        "ikon": v["ikon"] or "📊",
        "deskripsi": v["deskripsi"].strip(),
        "aktif": True,
        "warna": v["warna"],
        "sumber": v["sumber"],
        "file": None,
        "nama_file": None,
        "versi": uuid.uuid4().hex[:6],
        "kolom": v["kolom"],
        "label": v["label"],
        "format_nilai": v["format_nilai"],
        "widget": v["widget"],
    }
    if v["sumber"] == "live":
        d["live"] = v.get("live")
    if v["sumber"] == "log":
        d["log"] = v.get("log")
    if v["sumber"] in ("csv", "log") and v["upload"] is not None:
        d["file"] = simpan_unggahan(did, v["upload"])
        d["nama_file"] = v["upload"].name
    k["dashboards"].append(d)
    simpan_konfig(k)


def simpan_edit(id_: str, v: dict) -> None:
    k = muat_konfig()
    d = next(x for x in k["dashboards"] if x["id"] == id_)
    d.update(
        nama=v["nama"].strip(),
        ikon=v["ikon"] or "📊",
        deskripsi=v["deskripsi"].strip(),
        warna=v["warna"],
        kolom=v["kolom"],
        label=v["label"],
        format_nilai=v["format_nilai"],
        widget=v["widget"],
        versi=uuid.uuid4().hex[:6],
    )
    if v.get("live"):
        d["live"] = v["live"]
    if v.get("log"):
        d["log"] = v["log"]
    if v["upload"] is not None:
        lama = d.get("file")
        d["file"] = simpan_unggahan(id_, v["upload"])
        d["nama_file"] = v["upload"].name
        if lama and lama != d["file"]:
            (FOLDER / lama).unlink(missing_ok=True)
    simpan_konfig(k)


# ---------------------------------------------------------------------------
# Panel admin: formulir
# ---------------------------------------------------------------------------
def baca_pratinjau(sumber) -> pd.DataFrame:
    nama = str(getattr(sumber, "name", sumber)).lower()
    if nama.endswith((".xlsx", ".xls")):
        df = pd.read_excel(sumber, nrows=500)
    else:
        df = pd.read_csv(sumber, sep=None, engine="python", nrows=500, encoding_errors="replace")
    if hasattr(sumber, "seek"):
        sumber.seek(0)
    df.columns = [str(c) for c in df.columns]
    return df


def indeks_awal(opsi: list[str], saat, kata: list[str], wajib: bool, ada_konfig: bool) -> int:
    if saat in opsi:
        pos = opsi.index(saat)
    elif ada_konfig:
        pos = None
    else:
        pos = next((i for i, c in enumerate(opsi) if any(x in c.lower() for x in kata)), None)
    if wajib:
        return pos or 0
    return 0 if pos is None else pos + 1


def periksa_kolom(pr: pd.DataFrame, kolom: dict) -> list[str]:
    pesan = []
    if ke_tanggal(pr[kolom["tanggal"]]).notna().mean() < 0.5:
        pesan.append(f"Sebagian besar isi kolom '{kolom['tanggal']}' tidak terbaca sebagai tanggal.")
    if ke_angka(pr[kolom["nilai"]]).notna().mean() < 0.5:
        pesan.append(f"Sebagian besar isi kolom '{kolom['nilai']}' tidak terbaca sebagai angka.")
    return pesan


def form_live(prefix: str, d: dict, nama: str, ikon: str, deskripsi: str, warna: str) -> dict:
    cfg = {**LIVE_BAWAAN, **(d.get("live") or {})}
    mq = pengaturan_mqtt()
    st.caption(
        f"Dashboard membaca data dari broker MQTT {mq['host']}:{mq['port']}. Broker diatur lewat Secrets "
        "(MQTT_HOST, MQTT_PORT, dan bila perlu MQTT_USERNAME, MQTT_PASSWORD, MQTT_TLS)."
    )
    st.markdown("**Topik dan sensor**")
    topik = st.text_input(
        "Topik dasar MQTT",
        cfg["topik"],
        key=f"{prefix}_topik",
        placeholder="contoh: hydro123",
        help="Harus sama persis dengan TOPIC_PREFIX di sketch ESP32, tanpa garis miring di akhir.",
    )
    k1, k2 = st.columns(2)
    label1 = k1.text_input("Nama sensor ultrasonik 1", cfg["label1"], key=f"{prefix}_label1")
    label2 = k2.text_input("Nama sensor ultrasonik 2 (opsional)", cfg["label2"], key=f"{prefix}_label2")
    r1, r2, r3 = st.columns(3)
    ambang = r1.number_input(
        "Ambang jarak (cm)",
        min_value=1.0,
        value=float(cfg["ambang"]),
        step=1.0,
        key=f"{prefix}_ambang",
        help="Sama dengan JARAK_AMAN di sketch. Dipakai untuk garis batas di grafik.",
    )
    refresh = r2.number_input(
        "Segarkan setiap (detik)", min_value=1, max_value=60, value=int(cfg["refresh"]), step=1, key=f"{prefix}_refresh"
    )
    offline = r3.number_input(
        "Terputus setelah (detik)",
        min_value=3,
        max_value=3600,
        value=int(cfg["offline"]),
        step=1,
        key=f"{prefix}_offline",
        help="Jika ESP32 tidak mengirim data selama ini, semua indikator langsung direset menjadi '-'.",
    )
    galat: list[str] = []
    if not nama.strip():
        galat.append("Nama dashboard wajib diisi.")
    t = topik.strip().strip("/")
    if not t:
        galat.append("Topik dasar MQTT wajib diisi.")
    elif any(c in t for c in "#+"):
        galat.append("Topik tidak boleh mengandung tanda # atau +.")
    for g in galat:
        st.warning(g)
    live = {
        "topik": t,
        "label1": label1.strip() or LIVE_BAWAAN["label1"],
        "label2": label2.strip() or LIVE_BAWAAN["label2"],
        "ambang": float(ambang),
        "refresh": int(refresh),
        "offline": int(offline),
    }
    return dict(
        nama=nama,
        ikon=ikon.strip(),
        deskripsi=deskripsi,
        warna=warna,
        sumber="live",
        upload=None,
        kolom={},
        label=dict(LABEL_BAWAAN),
        format_nilai="angka",
        widget=[],
        live=live,
        valid=not galat,
    )


def form_log(prefix: str, d: dict, baru: bool, nama: str, ikon: str, deskripsi: str, warna: str) -> dict:
    cfg = d.get("log") or {}
    kolom_lama = dict(cfg.get("kolom") or {})
    st.markdown("**Berkas log dari VS Code**")
    st.caption("Unggah CSV hasil dataset.py (mis. Hydro_Real_Data/hydro_real_data.csv). Tiap baris adalah satu pembacaan sensor.")
    upload = st.file_uploader(
        "Berkas CSV" if baru else "Ganti berkas CSV (opsional)", type=["csv", "xlsx", "xls"], key=f"{prefix}_file"
    )
    pratinjau = None
    try:
        if upload is not None:
            pratinjau = baca_pratinjau(upload)
        elif not baru and d.get("file") and (FOLDER / d["file"]).exists():
            pratinjau = baca_pratinjau(FOLDER / d["file"])
    except Exception as e:  # noqa: BLE001
        st.error(f"Berkas tidak bisa dibaca: {e}")

    galat: list[str] = []
    kolom: dict = {}
    batas = list(cfg.get("batas") or [50.0, 30.0, 20.0])
    if pratinjau is None:
        if baru:
            st.info("Unggah berkas CSV untuk memilih kolom. Baris pertama harus berisi nama kolom.")
        galat.append("Berkas data belum tersedia.")
    else:
        st.dataframe(pratinjau.head(5), hide_index=True, width="stretch")
        opsi = list(pratinjau.columns)
        sfx = zlib.crc32("|".join(opsi).encode())

        def indeks(dasar: list[str], peran: str, kata: list[str], wajib: bool, hindari=()) -> int:
            if peran in kolom_lama:
                pos = dasar.index(kolom_lama[peran]) if kolom_lama[peran] in dasar else None
            else:
                t = tebak_kolom(dasar, kata, hindari)
                pos = dasar.index(t) if t else None
            return (pos or 0) if wajib else (0 if pos is None else pos + 1)

        def pilih(
            wadah, label: str, peran: str, kata: list[str], wajib: bool = False, hindari=(), dasar=None, tambah=""
        ) -> str | None:
            dasar = opsi if dasar is None else dasar
            daftar = dasar if wajib else ["(tidak ada)"] + dasar
            hasil = wadah.selectbox(
                label, daftar, index=indeks(dasar, peran, kata, wajib, hindari), key=f"{prefix}_k_{peran}_{sfx}{tambah}"
            )
            return None if hasil == "(tidak ada)" else hasil

        st.markdown("**Pemetaan kolom**")
        c1, c2 = st.columns(2)
        tanggal = pilih(
            c1, "Kolom tanggal atau waktu", "tanggal", ["date", "tanggal", "datetime", "waktu"], True
        )
        opsi_jam = [c for c in opsi if c != tanggal]
        jam = pilih(
            c2,
            "Kolom jam (kosongkan bila sudah menyatu dengan tanggal)",
            "jam",
            ["timestamp", "jam", "time"],
            False,
            dasar=opsi_jam,
            tambah=f"_{zlib.crc32(str(tanggal).encode())}",
        )
        c3, c4 = st.columns(2)
        jarak = pilih(c3, "Kolom jarak (cm)", "jarak", ["jarak", "distance", "dist"], True)
        status = pilih(
            c4,
            "Kolom status (mis. AMAN)",
            "status",
            ["status", "kondisi", "level", "kategori"],
            False,
            hindari=("sensor", "valid", "code", "kode"),
        )
        c5, c6 = st.columns(2)
        servo = pilih(c5, "Kolom servo (derajat)", "servo", ["servo", "sudut", "angle"])
        valid = pilih(c6, "Kolom validitas sensor (mis. VALID)", "valid", ["sensor_status", "valid", "sensor"])
        c7, c8, c9 = st.columns(3)
        led_m = pilih(c7, "Kolom LED merah", "led_m", ["merah", "red"])
        led_k = pilih(c8, "Kolom LED kuning", "led_k", ["kuning", "yellow"])
        led_h = pilih(c9, "Kolom LED hijau", "led_h", ["hijau", "green"])
        kolom = {
            "tanggal": tanggal,
            "jam": jam,
            "jarak": jarak,
            "status": status,
            "servo": servo,
            "valid": valid,
            "led_m": led_m,
            "led_k": led_k,
            "led_h": led_h,
        }
        try:
            uji = bentuk_log(pratinjau, kolom)
            if len(uji) < len(pratinjau) * 0.5:
                galat.append("Sebagian besar isi kolom tanggal dan jam tidak terbaca sebagai waktu.")
            if ke_angka(pratinjau[jarak]).notna().mean() < 0.5:
                galat.append(f"Sebagian besar isi kolom '{jarak}' tidak terbaca sebagai angka.")
        except Exception as e:  # noqa: BLE001
            galat.append(f"Pemetaan kolom bermasalah: {e}")

    st.markdown("**Garis batas pada grafik jarak (cm)**")
    st.caption("Isi 0 untuk menyembunyikan. Nilai awal sama dengan konstanta di skrip.")
    b1, b2, b3 = st.columns(3)
    nilai_batas = [
        b1.number_input(
            "Batas 1", min_value=0.0, value=float(batas[0]) if len(batas) > 0 else 0.0, step=1.0, key=f"{prefix}_b1"
        ),
        b2.number_input(
            "Batas 2", min_value=0.0, value=float(batas[1]) if len(batas) > 1 else 0.0, step=1.0, key=f"{prefix}_b2"
        ),
        b3.number_input(
            "Batas 3", min_value=0.0, value=float(batas[2]) if len(batas) > 2 else 0.0, step=1.0, key=f"{prefix}_b3"
        ),
    ]
    if not nama.strip():
        galat.append("Nama dashboard wajib diisi.")
    for g in galat:
        if g != "Berkas data belum tersedia." or not baru:
            st.warning(g)
    return dict(
        nama=nama,
        ikon=ikon.strip(),
        deskripsi=deskripsi,
        warna=warna,
        sumber="log",
        upload=upload,
        kolom={},
        label=dict(LABEL_BAWAAN),
        format_nilai="angka",
        widget=[],
        log={"kolom": kolom, "batas": [float(b) for b in nilai_batas]},
        valid=not galat,
    )


def form_dashboard(prefix: str, d: dict | None = None) -> dict:
    """Menampilkan formulir dashboard dan mengembalikan nilai isian serta status valid."""
    baru = d is None
    d = d or {
        "nama": "",
        "ikon": "🌊",
        "deskripsi": "",
        "warna": "Teal",
        "sumber": "live",
        "kolom": {},
        "label": dict(LABEL_BAWAAN),
        "format_nilai": "rupiah",
        "widget": list(WIDGET),
    }
    lbl = {**LABEL_BAWAAN, **d.get("label", {})}
    galat: list[str] = []

    st.markdown("**Identitas**")
    c1, c2 = st.columns([3, 1])
    nama = c1.text_input("Nama dashboard", d["nama"], key=f"{prefix}_nama", placeholder="Contoh: Monitoring HydroFlow Live")
    ikon = c2.text_input("Ikon (emoji)", d.get("ikon", "🌊"), key=f"{prefix}_ikon", max_chars=4)
    deskripsi = st.text_input("Deskripsi singkat", d.get("deskripsi", ""), key=f"{prefix}_desk")
    warna = st.radio(
        "Warna tema",
        list(PALET),
        index=list(PALET).index(d.get("warna", "Teal")) if d.get("warna", "Teal") in PALET else 0,
        horizontal=True,
        key=f"{prefix}_warna",
    )

    st.markdown("**Sumber data**")
    sumber = d.get("sumber", "live")
    if baru:
        pilih = st.radio(
            "Sumber",
            [
                "Live dari ESP32 (MQTT)",
                "Log sensor dari VS Code (CSV)",
                "Unggah berkas CSV atau Excel",
                "Data simulasi (demo)",
            ],
            horizontal=True,
            key=f"{prefix}_sumber",
            label_visibility="collapsed",
        )
        sumber = (
            "live"
            if pilih.startswith("Live")
            else "log"
            if pilih.startswith("Log")
            else "csv"
            if pilih.startswith("Unggah")
            else "simulasi"
        )

    if sumber == "live":
        return form_live(prefix, d, nama, ikon, deskripsi, warna)
    if sumber == "log":
        return form_log(prefix, d, baru, nama, ikon, deskripsi, warna)

    upload, kolom = None, dict(d.get("kolom", {}))
    if sumber == "simulasi":
        kolom = dashboard_bawaan()["kolom"] if baru else kolom
        st.caption("Data simulasi memakai kolom bawaan: tanggal, wilayah, kategori, pendapatan, order, pelanggan baru.")
    else:
        upload = st.file_uploader(
            "Berkas data" if baru else "Ganti berkas data (opsional)", type=["csv", "xlsx", "xls"], key=f"{prefix}_file"
        )
        pratinjau = None
        try:
            if upload is not None:
                pratinjau = baca_pratinjau(upload)
            elif not baru and d.get("file") and (FOLDER / d["file"]).exists():
                pratinjau = baca_pratinjau(FOLDER / d["file"])
        except Exception as e:  # noqa: BLE001
            st.error(f"Berkas tidak bisa dibaca: {e}")

        if pratinjau is None:
            if baru:
                st.info("Unggah berkas untuk memilih kolom. Baris pertama harus berisi nama kolom.")
            galat.append("Berkas data belum tersedia.")
        else:
            st.dataframe(pratinjau.head(5), hide_index=True, width="stretch")
            opsi = list(pratinjau.columns)
            sfx = zlib.crc32("|".join(opsi).encode())
            ada = bool(kolom)
            peran = [
                ("tanggal", "Kolom tanggal", ["tanggal", "date", "tgl", "waktu", "time"], True),
                (
                    "nilai",
                    "Kolom nilai utama (angka)",
                    ["pendapatan", "revenue", "omzet", "penjualan", "sales", "amount", "total", "nilai"],
                    True,
                ),
                ("dim1", "Kolom dimensi 1 (mis. wilayah)", ["wilayah", "region", "kota", "cabang", "area", "provinsi"], True),
                ("dim2", "Kolom dimensi 2 (opsional)", ["kategori", "category", "produk", "product", "jenis", "tipe"], False),
                ("jumlah", "Kolom jumlah transaksi (opsional)", ["order", "transaksi", "qty", "jumlah", "kuantitas"], False),
                ("tambahan", "Kolom metrik ketiga (opsional)", ["pelanggan", "customer", "baru", "new"], False),
            ]
            kolom_baru: dict = {}
            kiri, kanan = st.columns(2)
            for n, (kunci, teks, kata, wajib) in enumerate(peran):
                daftar = opsi if wajib else ["(tidak ada)"] + opsi
                i = indeks_awal(opsi, kolom.get(kunci), kata, wajib, ada)
                pilihan = (kiri if n % 2 == 0 else kanan).selectbox(
                    teks, daftar, index=i, key=f"{prefix}_k_{kunci}_{sfx}"
                )
                kolom_baru[kunci] = None if pilihan == "(tidak ada)" else pilihan
            kolom = kolom_baru
            try:
                galat += periksa_kolom(pratinjau, kolom)
            except Exception as e:  # noqa: BLE001
                galat.append(f"Pemetaan kolom bermasalah: {e}")

    st.markdown("**Tampilan**")
    a, b = st.columns([2, 1])
    l_nilai = a.text_input("Nama metrik utama", lbl["nilai"], key=f"{prefix}_l_nilai")
    fmt_pilih = b.selectbox(
        "Format nilai",
        ["Rupiah", "Angka biasa"],
        index=0 if d.get("format_nilai", "rupiah") == "rupiah" else 1,
        key=f"{prefix}_fmt",
    )
    l_dim1 = l_dim2 = l_jumlah = l_satuan = l_tambahan = None
    cols = st.columns(3)
    l_dim1 = cols[0].text_input("Sebutan dimensi 1", lbl["dim1"], key=f"{prefix}_l_dim1")
    if sumber == "simulasi" or kolom.get("dim2"):
        l_dim2 = cols[1].text_input("Sebutan dimensi 2", lbl["dim2"], key=f"{prefix}_l_dim2")
    if sumber == "simulasi" or kolom.get("jumlah"):
        l_jumlah = cols[2].text_input("Nama metrik jumlah", lbl["jumlah"], key=f"{prefix}_l_jumlah")
        l_satuan = cols[0].text_input("Sebutan satu transaksi", lbl["satuan"], key=f"{prefix}_l_satuan")
    if sumber == "simulasi" or kolom.get("tambahan"):
        l_tambahan = cols[1].text_input("Nama metrik ketiga", lbl["tambahan"], key=f"{prefix}_l_tambahan")

    label = {
        "nilai": l_nilai or LABEL_BAWAAN["nilai"],
        "dim1": l_dim1 or LABEL_BAWAAN["dim1"],
        "dim2": l_dim2 or LABEL_BAWAAN["dim2"],
        "jumlah": l_jumlah or LABEL_BAWAAN["jumlah"],
        "satuan": l_satuan or LABEL_BAWAAN["satuan"],
        "tambahan": l_tambahan or LABEL_BAWAAN["tambahan"],
    }

    st.markdown("**Bagian yang ditampilkan**")
    widget_awal = [w for w in d.get("widget", list(WIDGET)) if w in WIDGET]
    widget = st.multiselect(
        "Bagian",
        list(WIDGET),
        default=widget_awal,
        format_func=WIDGET.get,
        key=f"{prefix}_widget",
        label_visibility="collapsed",
    )

    if not nama.strip():
        galat.append("Nama dashboard wajib diisi.")
    for g in galat:
        if g not in ("Berkas data belum tersedia.",) or not baru:
            st.warning(g)

    return dict(
        nama=nama,
        ikon=ikon.strip(),
        deskripsi=deskripsi,
        warna=warna,
        sumber=sumber,
        upload=upload,
        kolom=kolom,
        label=label,
        format_nilai="rupiah" if fmt_pilih == "Rupiah" else "angka",
        widget=widget,
        valid=not galat,
    )


# ---------------------------------------------------------------------------
# Panel admin: halaman
# ---------------------------------------------------------------------------
def ambil_pin() -> str:
    try:
        pin = st.secrets.get("ADMIN_PIN")
    except Exception:  # noqa: BLE001
        pin = None
    return str(pin or os.environ.get("ADMIN_PIN") or PIN_BAWAAN)


def form_login() -> None:
    email = st.session_state.email_masuk
    _, tengah, _ = st.columns([1, 1.2, 1])
    with tengah:
        st.write("")
        st.write("")
        with st.container(key="kartu_login"):
            st.markdown(
                '<div class="judul-kartu">Panel admin</div>'
                '<div class="sub-kartu">Masukkan PIN untuk mengelola dashboard.</div>',
                unsafe_allow_html=True,
            )
            with st.form("form_login", border=False):
                pin = st.text_input("PIN", type="password", placeholder="PIN admin", label_visibility="collapsed")
                kirim = st.form_submit_button("Masuk", type="primary", width="stretch")
            if kirim:
                if hmac.compare_digest(pin.encode(), ambil_pin().encode()):
                    catat_pin_benar(email)
                    st.session_state.admin_ok = True
                    st.rerun()
                rec = catat_pin_salah(email)
                if rec.get("diblokir"):
                    st.rerun()
                st.error("PIN salah.")
            rec = baca_akun().get(email, {})
            sisa = max(0, MAKS_GAGAL - int(rec.get("gagal", 0)))
            st.caption(f"Sisa percobaan: {sisa} dari {MAKS_GAGAL}. Jika habis, akun {email} akan diblokir.")


def tutup_admin() -> None:
    st.session_state.admin_terbuka = False


def kunci_admin() -> None:
    st.session_state.admin_ok = False
    st.session_state.admin_terbuka = False


def halaman_admin() -> None:
    if not st.session_state.admin_ok:
        form_login()
        return

    pesan = st.session_state.pop("pesan", None)
    if pesan:
        st.toast(pesan, icon="✅")

    st.markdown(
        '<div class="adm-bar"><div class="t">Panel admin</div>'
        '<div class="s">Tambah, ubah, dan atur dashboard. Tekan <kbd>Ctrl</kbd> + <kbd>Alt</kbd> + <kbd>K</kbd> untuk menutup.</div></div>',
        unsafe_allow_html=True,
    )
    b1, b2, _ = st.columns([1.2, 1.2, 6])
    b1.button("Tutup panel", on_click=tutup_admin, type="primary", width="stretch")
    b2.button("Kunci panel", on_click=kunci_admin, width="stretch")

    if ambil_pin() == PIN_BAWAAN:
        st.warning(
            "PIN masih bawaan (admin123). Ganti lewat ADMIN_PIN di .streamlit/secrets.toml atau variabel lingkungan."
        )

    daftar = muat_konfig()["dashboards"]
    n_aktif = sum(1 for d in daftar if d.get("aktif"))
    st.markdown(
        '<div class="strip" style="margin:6px 0 14px">'
        + butir_sorot("Total dashboard", str(len(daftar)), "terdaftar")
        + butir_sorot("Aktif", str(n_aktif), "tampil untuk pengunjung")
        + butir_sorot("Nonaktif", str(len(daftar) - n_aktif), "disembunyikan")
        + "</div>",
        unsafe_allow_html=True,
    )

    t1, t2, t3, t4 = st.tabs(["Kelola dashboard", "Tambah dashboard", "Pengaturan", "Akun"])

    with t1:
        hapus = next((d for d in daftar if d["id"] == st.session_state.hapus_id), None)
        if hapus:
            with st.container(key="kartu_hapus"):
                st.markdown(
                    f"Hapus dashboard **{esc(hapus['nama'])}**? Berkas data yang diunggah ikut terhapus dan tindakan ini tidak bisa dibatalkan."
                )
                x1, x2, _ = st.columns([1.3, 1, 5])
                x1.button("Ya, hapus", type="primary", on_click=cb_hapus, args=(hapus["id"],), key="hapus_ya")
                x2.button("Batal", on_click=cb_batal_hapus, key="hapus_batal")
            st.write("")

        ubah = next((d for d in daftar if d["id"] == st.session_state.edit_id), None)
        if ubah:
            with st.container(key="kartu_edit"):
                st.markdown(f'<div class="judul-kartu">Edit {esc(ubah["nama"])}</div>', unsafe_allow_html=True)
                v = form_dashboard(f"edit_{ubah['id']}", ubah)
                y1, y2, _ = st.columns([1.5, 1, 4])
                if y1.button("Simpan perubahan", type="primary", disabled=not v["valid"], key="edit_simpan"):
                    simpan_edit(ubah["id"], v)
                    st.session_state.edit_id = None
                    st.session_state.pesan = "Perubahan disimpan."
                    st.rerun()
                if y2.button("Batal", key="edit_batal"):
                    st.session_state.edit_id = None
                    st.rerun()
            st.write("")

        if not daftar:
            st.markdown(
                '<div class="kosong" style="padding:44px 20px"><div class="h">Belum ada dashboard</div>'
                "Buka tab Tambah dashboard untuk membuat yang pertama, atau pulihkan dashboard demo di tab Pengaturan.</div>",
                unsafe_allow_html=True,
            )
        for i, d in enumerate(daftar):
            with st.container(key=f"kartu_adm_{d['id']}"):
                c = st.columns([5, 1.1, 0.7, 0.7, 0.9, 1], vertical_alignment="center")
                status = (
                    '<span class="status on">Aktif</span>'
                    if d.get("aktif")
                    else '<span class="status off">Nonaktif</span>'
                )
                if d.get("sumber") == "simulasi":
                    asal = "Data simulasi"
                elif d.get("sumber") == "live":
                    asal = f"Live MQTT ({(d.get('live') or {}).get('topik', '')})"
                elif d.get("sumber") == "log":
                    asal = f"Log sensor ({d.get('nama_file') or 'unggahan'})"
                else:
                    asal = f"Berkas {d.get('nama_file') or 'unggahan'}"
                bagian = "" if d.get("sumber") in ("live", "log") else f", {len(d.get('widget', []))} bagian"
                c[0].markdown(
                    f'<div class="adm-nama">{esc(d.get("ikon", ""))} {esc(d["nama"])}{status}</div>'
                    f'<div class="adm-sub">{esc(asal)}{bagian}, tema {esc(d.get("warna", "Teal"))}</div>',
                    unsafe_allow_html=True,
                )
                c[1].toggle("Aktif", value=bool(d.get("aktif")), key=f"aktif_{d['id']}", on_change=cb_aktif, args=(d["id"],))
                c[2].button(
                    "↑", key=f"naik_{d['id']}", on_click=cb_pindah, args=(d["id"], -1), disabled=i == 0, help="Naikkan urutan"
                )
                c[3].button(
                    "↓",
                    key=f"turun_{d['id']}",
                    on_click=cb_pindah,
                    args=(d["id"], 1),
                    disabled=i == len(daftar) - 1,
                    help="Turunkan urutan",
                )
                c[4].button("Edit", key=f"edit_{d['id']}", on_click=cb_edit, args=(d["id"],), width="stretch")
                c[5].button("Hapus", key=f"hapus_{d['id']}", on_click=cb_minta_hapus, args=(d["id"],), width="stretch")

    with t2:
        n = st.session_state.tambah_n
        with st.container(key="kartu_tambah"):
            v = form_dashboard(f"baru{n}")
            if st.button("Simpan dashboard", type="primary", disabled=not v["valid"], key=f"simpan_baru{n}"):
                simpan_baru(v)
                st.session_state.tambah_n += 1
                st.session_state.pesan = f"Dashboard {v['nama'].strip()} ditambahkan."
                st.rerun()

    with t3:
        with st.container(key="kartu_pengaturan"):
            st.markdown("**Nama aplikasi**")
            nama_app = st.text_input(
                "Nama aplikasi", KONFIG["aplikasi"].get("nama", ""), key="set_nama", label_visibility="collapsed"
            )
            if st.button("Simpan nama", key="set_simpan"):
                k = muat_konfig()
                k["aplikasi"]["nama"] = nama_app.strip() or "Dashboard HydroFlow"
                simpan_konfig(k)
                st.session_state.pesan = "Nama aplikasi disimpan."
                st.rerun()
            st.write("")
            st.markdown("**Dashboard demo**")
            ada_demo = any(d["id"] == "penjualan-demo" for d in daftar)
            if st.button("Tambahkan kembali dashboard demo", disabled=ada_demo, key="set_demo"):
                k = muat_konfig()
                k["dashboards"].append(dashboard_bawaan())
                simpan_konfig(k)
                st.session_state.pesan = "Dashboard demo ditambahkan."
                st.rerun()
            st.write("")
            st.markdown("**Status Model AI (.pkl)**")
            paket_ai, galat_ai = muat_model_ai()
            if paket_ai is not None:
                akurasi = paket_ai.get("accuracy")
                ket_acc = f" (akurasi training {akurasi * 100:.1f}%)" if isinstance(akurasi, (int, float)) else ""
                st.success(f"Model Klasifikasi aktif: {paket_ai.get('_path', 'hydro_model.pkl')}{ket_acc}.")
            else:
                st.warning(f"Model Klasifikasi belum aktif: {galat_ai}")

            paket_fc, galat_fc = muat_model_forecast()
            if paket_fc is not None:
                mae = paket_fc.get("mae_cm")
                ket_mae = f" (MAE ±{mae:.2f} cm)" if isinstance(mae, (int, float)) else ""
                st.success(f"Model Prediksi Grafik aktif: {paket_fc.get('_path', 'hydro_forecast.pkl')}{ket_mae}.")
            else:
                st.info(f"Model Prediksi Grafik belum aktif: {galat_fc}")

            st.caption(f"Konfigurasi tersimpan di {FILE_KONFIG.name} dalam folder {FOLDER.name}/ di samping app.py.")

    with t4:
        akun = baca_akun()
        if not akun:
            st.markdown(
                '<div class="kosong" style="padding:44px 20px"><div class="h">Belum ada akun tercatat</div>'
                "Akun muncul di sini setelah pengunjung masuk dengan Google.</div>",
                unsafe_allow_html=True,
            )
        for n, (em, rec) in enumerate(sorted(akun.items(), key=lambda x: x[1].get("terakhir_masuk", ""), reverse=True)):
            with st.container(key=f"kartu_akun_{n}"):
                c = st.columns([5, 1.4], vertical_alignment="center")
                blok = bool(rec.get("diblokir"))
                status = '<span class="status blok">Diblokir</span>' if blok else '<span class="status on">Aktif</span>'
                rinci = f"PIN salah {int(rec.get('gagal', 0))} dari {MAKS_GAGAL}, terakhir masuk {esc(rec.get('terakhir_masuk') or '-')} WIB"
                if blok:
                    rinci += f", {esc(rec.get('alasan') or '')} ({esc(rec.get('waktu_blokir') or '')} WIB)"
                c[0].markdown(
                    f'<div class="adm-nama">{esc(rec.get("nama") or em)}{status}</div>'
                    f'<div class="adm-sub">{esc(em)}</div><div class="adm-sub">{rinci}</div>',
                    unsafe_allow_html=True,
                )
                if em == st.session_state.email_masuk:
                    c[1].caption("Akun kamu")
                else:
                    c[1].button(
                        "Buka blokir" if blok else "Blokir",
                        key=f"blok_{n}",
                        on_click=cb_blokir,
                        args=(em, not blok),
                        width="stretch",
                    )


# ---------------------------------------------------------------------------
# Alur utama
# ---------------------------------------------------------------------------
for _k, _v in {
    "admin_terbuka": False,
    "admin_ok": False,
    "akun_dicatat": None,
    "email_masuk": "",
    "edit_id": None,
    "hapus_id": None,
    "tambah_n": 0,
}.items():
    st.session_state.setdefault(_k, _v)

# Semua pengunjung wajib login Google dan tidak boleh diblokir
suntik_css(PALET["Teal"])
EMAIL, NAMA = gerbang()
st.session_state.email_masuk = EMAIL

# Tombol tersembunyi yang diklik oleh pintasan Ctrl + Alt + K
if st.button("toggle_admin", key="toggle_admin") and boleh_admin(EMAIL):
    st.session_state.admin_terbuka = not st.session_state.admin_terbuka
components.html(HOTKEY_JS, height=0)

admin = st.session_state.admin_terbuka
aktif = [d for d in KONFIG["dashboards"] if d.get("aktif")]
dash = df = galat = filt = None
nama_app = KONFIG["aplikasi"].get("nama", "Dashboard HydroFlow")

with st.sidebar:
    st.markdown(
        f'<div class="brand"><div class="logo">{esc(nama_app[:1].upper())}</div>'
        f'<div><div class="nama">{esc(nama_app)}</div><div class="tag">Pantauan sistem & bisnis harian</div></div></div>',
        unsafe_allow_html=True,
    )
    if admin:
        st.markdown(
            '<div class="sb-label">Mode admin</div><div class="sb-info">Panel admin sedang terbuka. '
            'Tekan <kbd>Ctrl</kbd> + <kbd>Alt</kbd> + <kbd>K</kbd> (atau ketuk logo 5 kali di HP) untuk kembali ke dashboard.</div>',
            unsafe_allow_html=True,
        )
    elif aktif:
        ids = [d["id"] for d in aktif]
        if st.session_state.get("dash_terpilih") not in ids:
            st.session_state["dash_terpilih"] = ids[0]
        peta = {d["id"]: d for d in aktif}
        st.markdown('<div class="sb-label">Dashboard</div>', unsafe_allow_html=True)
        st.radio(
            "Dashboard",
            ids,
            key="dash_terpilih",
            label_visibility="collapsed",
            format_func=lambda i: f'{peta[i].get("ikon", "")}  {peta[i]["nama"]}'.strip(),
        )
        dash = peta[st.session_state["dash_terpilih"]]
        if dash.get("sumber") == "live":
            filt = filter_live(dash)
        elif dash.get("sumber") == "log":
            df, galat = muat_log(dash)
            if df is not None:
                filt = filter_log(dash, df)
        else:
            df, galat = muat_dashboard(dash)
            if df is not None:
                filt = filter_sidebar(dash, df)

    st.markdown('<div style="height:18px"></div>', unsafe_allow_html=True)
    st.markdown(
        f'<div class="akun"><div class="av">{esc((NAMA or EMAIL)[:1].upper())}</div>'
        f'<div class="info"><div class="n">{esc(NAMA)}</div><div class="e">{esc(EMAIL)}</div></div></div>',
        unsafe_allow_html=True,
    )
    st.button("Keluar", on_click=keluar, key="btn_keluar", width="stretch")

pal = PALET.get((dash or {}).get("warna"), PALET["Teal"])
suntik_css(pal)

if admin:
    halaman_admin()
elif not aktif:
    st.markdown(
        '<div class="kosong"><div class="h">Belum ada dashboard yang aktif</div>'
        'Hubungi admin untuk menambahkan atau mengaktifkan dashboard.</div>',
        unsafe_allow_html=True,
    )
elif dash.get("sumber") == "live":
    render_live(dash, filt, pal)
elif galat:
    st.error(f"Data untuk dashboard ini tidak bisa dimuat. {galat}")
elif dash.get("sumber") == "log":
    render_log(dash, df, filt, pal)
elif filt is None or not filt["valid"]:
    st.info("Pilih tanggal mulai dan tanggal akhir pada kotak Rentang tanggal di sidebar.")
else:
    render_dashboard(dash, df, filt, pal)
