from datetime import timedelta

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

# ---------------------------------------------------------------------------
# Pengaturan dasar
# ---------------------------------------------------------------------------
st.set_page_config(page_title="Dashboard Penjualan", layout="wide")

PRIMER = "#0F766E"
NETRAL = "#94A3B8"
TEKS = "#0F172A"

st.markdown(
    """
    <style>
    @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap');
    html, body, [class*="css"] { font-family: 'Inter', sans-serif; }
    .block-container { padding-top: 2.2rem; max-width: 1280px; }
    #MainMenu, footer { visibility: hidden; }

    .judul-halaman { font-size: 26px; font-weight: 700; color: #0F172A; margin: 0; }
    .sub-halaman { font-size: 14px; color: #64748B; margin: 2px 0 18px 0; }

    .kpi { background: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 12px;
           padding: 16px 20px; }
    .kpi .label { font-size: 13px; font-weight: 500; color: #64748B; }
    .kpi .nilai { font-size: 28px; font-weight: 700; color: #0F172A; margin-top: 4px;
                  letter-spacing: -0.5px; }
    .kpi .delta { font-size: 12.5px; font-weight: 500; margin-top: 6px; }
    .naik { color: #047857; }
    .turun { color: #B91C1C; }
    .datar { color: #64748B; }

    .judul-kartu { font-size: 15px; font-weight: 600; color: #0F172A; }
    .sub-kartu { font-size: 12.5px; color: #64748B; margin-bottom: 4px; }
    </style>
    """,
    unsafe_allow_html=True,
)


# ---------------------------------------------------------------------------
# Data
# Ganti isi fungsi ini dengan data aslimu, misalnya:
#   df = pd.read_csv("data.csv", parse_dates=["tanggal"])
# Kolom yang dipakai: tanggal, wilayah, kategori, order, pendapatan, pelanggan_baru
# ---------------------------------------------------------------------------
@st.cache_data
def muat_data() -> pd.DataFrame:
    rng = np.random.default_rng(42)
    tanggal = pd.date_range("2026-01-01", "2026-11-30", freq="D")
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

    return pd.DataFrame(
        baris, columns=["tanggal", "wilayah", "kategori", "order", "pendapatan", "pelanggan_baru"]
    )


df = muat_data()


# ---------------------------------------------------------------------------
# Fungsi bantu
# ---------------------------------------------------------------------------
def rp(x: float) -> str:
    if x >= 1e9:
        return f"Rp {x / 1e9:.2f} M".replace(".", ",")
    if x >= 1e6:
        return f"Rp {x / 1e6:.1f} jt".replace(".", ",")
    return f"Rp {x:,.0f}".replace(",", ".")


def angka(x: float) -> str:
    return f"{x:,.0f}".replace(",", ".")


def perubahan(sekarang: float, sebelum: float):
    return None if sebelum == 0 else (sekarang - sebelum) / sebelum * 100


def kartu_kpi(label: str, nilai: str, delta) -> str:
    if delta is None:
        kelas, teks = "datar", "Tidak ada pembanding"
    else:
        kelas = "naik" if delta >= 0 else "turun"
        panah = "▲" if delta >= 0 else "▼"
        teks = f"{panah} {abs(delta):.1f}% dibanding periode lalu".replace(".", ",")
    return (
        f'<div class="kpi"><div class="label">{label}</div>'
        f'<div class="nilai">{nilai}</div>'
        f'<div class="delta {kelas}">{teks}</div></div>'
    )


def rapikan(fig: go.Figure, tinggi: int = 340) -> go.Figure:
    fig.update_layout(
        height=tinggi,
        margin=dict(l=0, r=0, t=8, b=0),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family="Inter, sans-serif", size=12, color="#334155"),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0),
    )
    fig.update_xaxes(showgrid=False, linecolor="#CBD5E1")
    fig.update_yaxes(gridcolor="#E2E8F0", zeroline=False)
    return fig


def tampil(fig: go.Figure) -> None:
    st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})


# ---------------------------------------------------------------------------
# Filter di sidebar
# ---------------------------------------------------------------------------
data_min = df["tanggal"].min().date()
data_maks = df["tanggal"].max().date()

with st.sidebar:
    st.markdown("### Filter")
    rentang = st.date_input(
        "Periode",
        value=(data_maks - timedelta(days=29), data_maks),
        min_value=data_min,
        max_value=data_maks,
    )
    pilih_wilayah = st.multiselect(
        "Wilayah", sorted(df["wilayah"].unique()), default=sorted(df["wilayah"].unique())
    )
    pilih_kategori = st.multiselect(
        "Kategori", sorted(df["kategori"].unique()), default=sorted(df["kategori"].unique())
    )

if not isinstance(rentang, (tuple, list)) or len(rentang) != 2:
    st.info("Pilih tanggal mulai dan tanggal akhir pada kotak Periode.")
    st.stop()

awal, akhir = pd.Timestamp(rentang[0]), pd.Timestamp(rentang[1])
jumlah_hari = (akhir - awal).days + 1
awal_lalu = awal - pd.Timedelta(days=jumlah_hari)
akhir_lalu = awal - pd.Timedelta(days=1)

dasar = df[df["wilayah"].isin(pilih_wilayah) & df["kategori"].isin(pilih_kategori)]
now = dasar[(dasar["tanggal"] >= awal) & (dasar["tanggal"] <= akhir)]
prev = dasar[(dasar["tanggal"] >= awal_lalu) & (dasar["tanggal"] <= akhir_lalu)]

if now.empty:
    st.warning("Tidak ada data untuk filter yang dipilih.")
    st.stop()


# ---------------------------------------------------------------------------
# Header
# ---------------------------------------------------------------------------
st.markdown('<p class="judul-halaman">Ringkasan Penjualan</p>', unsafe_allow_html=True)
st.markdown(
    f'<p class="sub-halaman">{awal:%d %b %Y} sampai {akhir:%d %b %Y} '
    f"({jumlah_hari} hari) · data simulasi</p>",
    unsafe_allow_html=True,
)

# ---------------------------------------------------------------------------
# KPI
# ---------------------------------------------------------------------------
pend_now, pend_prev = now["pendapatan"].sum(), prev["pendapatan"].sum()
ord_now, ord_prev = now["order"].sum(), prev["order"].sum()
avg_now = pend_now / ord_now if ord_now else 0
avg_prev = pend_prev / ord_prev if ord_prev else 0
baru_now, baru_prev = now["pelanggan_baru"].sum(), prev["pelanggan_baru"].sum()

k1, k2, k3, k4 = st.columns(4)
k1.markdown(kartu_kpi("Pendapatan", rp(pend_now), perubahan(pend_now, pend_prev)), unsafe_allow_html=True)
k2.markdown(kartu_kpi("Jumlah order", angka(ord_now), perubahan(ord_now, ord_prev)), unsafe_allow_html=True)
k3.markdown(kartu_kpi("Rata-rata nilai order", rp(avg_now), perubahan(avg_now, avg_prev)), unsafe_allow_html=True)
k4.markdown(kartu_kpi("Pelanggan baru", angka(baru_now), perubahan(baru_now, baru_prev)), unsafe_allow_html=True)

st.write("")

tab_ringkas, tab_data = st.tabs(["Ringkasan", "Data rinci"])

# ---------------------------------------------------------------------------
# Tab 1: Ringkasan
# ---------------------------------------------------------------------------
with tab_ringkas:
    kiri, kanan = st.columns([2, 1])

    with kiri:
        with st.container(border=True):
            st.markdown('<div class="judul-kartu">Tren pendapatan harian</div>', unsafe_allow_html=True)
            st.markdown('<div class="sub-kartu">Dalam juta rupiah, dibanding periode sebelumnya</div>', unsafe_allow_html=True)

            hari_ini = pd.date_range(awal, akhir)
            harian = now.groupby("tanggal")["pendapatan"].sum().reindex(hari_ini, fill_value=0) / 1e6
            harian_lalu = (
                prev.groupby("tanggal")["pendapatan"].sum().reindex(pd.date_range(awal_lalu, akhir_lalu), fill_value=0)
                / 1e6
            )
            rata7 = harian.rolling(7, min_periods=1).mean()

            fig = go.Figure()
            fig.add_bar(x=harian.index, y=harian.values, name="Harian", marker_color="#CCE7E3",
                        hovertemplate="%{y:.1f} jt<extra>Harian</extra>")
            fig.add_scatter(x=harian.index, y=rata7.values, name="Rata-rata 7 hari",
                            line=dict(color=PRIMER, width=3),
                            hovertemplate="%{y:.1f} jt<extra>Rata-rata 7 hari</extra>")
            fig.add_scatter(x=harian.index, y=harian_lalu.values, name="Periode sebelumnya",
                            line=dict(color=NETRAL, width=1.8, dash="dot"),
                            hovertemplate="%{y:.1f} jt<extra>Periode sebelumnya</extra>")
            fig.update_layout(hovermode="x unified", bargap=0.25)
            tampil(rapikan(fig, 360))

    with kanan:
        with st.container(border=True):
            st.markdown('<div class="judul-kartu">Pendapatan per kategori</div>', unsafe_allow_html=True)
            st.markdown('<div class="sub-kartu">Total pada periode terpilih</div>', unsafe_allow_html=True)

            per_kat = now.groupby("kategori")["pendapatan"].sum().sort_values()
            fig = go.Figure(
                go.Bar(
                    x=per_kat.values, y=per_kat.index, orientation="h", marker_color=PRIMER,
                    text=[rp(v) for v in per_kat.values], textposition="outside", cliponaxis=False,
                    hovertemplate="%{y}: %{text}<extra></extra>",
                )
            )
            fig.update_xaxes(visible=False, range=[0, per_kat.max() * 1.35])
            fig.update_yaxes(showgrid=False)
            tampil(rapikan(fig, 360))

    kiri2, kanan2 = st.columns([1, 2])

    with kiri2:
        with st.container(border=True):
            st.markdown('<div class="judul-kartu">Pendapatan per wilayah</div>', unsafe_allow_html=True)
            st.markdown('<div class="sub-kartu">Total pada periode terpilih</div>', unsafe_allow_html=True)

            per_wil = now.groupby("wilayah")["pendapatan"].sum().sort_values()
            fig = go.Figure(
                go.Bar(
                    x=per_wil.values, y=per_wil.index, orientation="h", marker_color="#334155",
                    text=[rp(v) for v in per_wil.values], textposition="outside", cliponaxis=False,
                    hovertemplate="%{y}: %{text}<extra></extra>",
                )
            )
            fig.update_xaxes(visible=False, range=[0, per_wil.max() * 1.35])
            fig.update_yaxes(showgrid=False)
            tampil(rapikan(fig, 320))

    with kanan2:
        with st.container(border=True):
            st.markdown('<div class="judul-kartu">Wilayah dan kategori</div>', unsafe_allow_html=True)
            st.markdown('<div class="sub-kartu">Pendapatan dalam juta rupiah, warna lebih pekat berarti lebih tinggi</div>', unsafe_allow_html=True)

            matriks = (
                now.pivot_table(index="wilayah", columns="kategori", values="pendapatan", aggfunc="sum")
                .fillna(0) / 1e6
            )
            matriks = matriks.loc[matriks.sum(axis=1).sort_values().index, matriks.sum().sort_values(ascending=False).index]
            fig = go.Figure(
                go.Heatmap(
                    z=matriks.values, x=matriks.columns, y=matriks.index,
                    colorscale=[[0, "#F0FDFA"], [1, "#2DD4BF"]], showscale=False,
                    xgap=3, ygap=3, texttemplate="%{z:,.0f}",
                    textfont=dict(color=TEKS, size=12),
                    hovertemplate="%{y} · %{x}<br>%{z:,.1f} jt<extra></extra>",
                )
            )
            fig.update_xaxes(showgrid=False, side="top")
            fig.update_yaxes(showgrid=False)
            tampil(rapikan(fig, 320))

# ---------------------------------------------------------------------------
# Tab 2: Data rinci
# ---------------------------------------------------------------------------
with tab_data:
    tabel = (
        now.groupby("wilayah")
        .agg(pendapatan=("pendapatan", "sum"), order=("order", "sum"), pelanggan_baru=("pelanggan_baru", "sum"))
        .reset_index()
    )
    tabel["rata_order"] = tabel["pendapatan"] / tabel["order"]
    tabel["kontribusi"] = tabel["pendapatan"] / tabel["pendapatan"].sum() * 100
    tabel = tabel.sort_values("pendapatan", ascending=False)

    st.markdown('<div class="judul-kartu">Ringkasan per wilayah</div>', unsafe_allow_html=True)
    st.dataframe(
        tabel,
        hide_index=True,
        width="stretch",
        column_config={
            "wilayah": st.column_config.TextColumn("Wilayah"),
            "pendapatan": st.column_config.NumberColumn("Pendapatan", format="Rp %,.0f"),
            "order": st.column_config.NumberColumn("Order", format="%,d"),
            "pelanggan_baru": st.column_config.NumberColumn("Pelanggan baru", format="%,d"),
            "rata_order": st.column_config.NumberColumn("Rata-rata order", format="Rp %,.0f"),
            "kontribusi": st.column_config.ProgressColumn(
                "Kontribusi", format="%.1f%%", min_value=0, max_value=100
            ),
        },
    )

    st.write("")
    st.markdown('<div class="judul-kartu">Data mentah</div>', unsafe_allow_html=True)
    st.dataframe(now.sort_values("tanggal", ascending=False), hide_index=True, width="stretch", height=320)
    st.download_button(
        "Unduh data (CSV)",
        data=now.to_csv(index=False).encode("utf-8"),
        file_name="data_penjualan.csv",
        mime="text/csv",
    )
