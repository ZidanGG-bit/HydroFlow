"""Dashboard filtrasi air untuk Wistara Dashboard."""
import base64, hashlib, hmac, json, time
from collections import deque
from datetime import datetime, timedelta, timezone

import pandas as pd
import plotly.graph_objects as go
import paho.mqtt.client as mqtt
import streamlit as st

from bahasa import t

BROKER = "broker.emqx.io"
BASE = "hydroflow-wistara/filter"
WIB = timezone(timedelta(hours=7))


def bawaan():
    return {"id": "filtrasi-air", "nama": "Filtrasi Air", "ikon": "💧", "aktif": True,
            "deskripsi": "Aliran air lewat Turbidity 1, filter, dan Turbidity 2", "warna": "Biru",
            "sumber": "filtrasi", "versi": "1", "file": None, "nama_file": None, "kolom": {}}


def pastikan(konfig):
    """Tambahkan dashboard filtrasi sekali saja ke konfigurasi lama."""
    if konfig["aplikasi"].get("filtrasi_dipasang"):
        return False
    konfig["aplikasi"]["filtrasi_dipasang"] = True
    if not any(d.get("sumber") == "filtrasi" for d in konfig["dashboards"]):
        konfig["dashboards"].append(bawaan())
    return True


@st.cache_resource
def pusat():
    s = {"data": None, "waktu": 0.0, "status": "offline", "broker": False,
         "riwayat": deque(maxlen=300), "kejadian": deque(maxlen=50)}

    def on_connect(c, u, f, rc, p):
        s["broker"] = not rc.is_failure
        c.subscribe([(f"{BASE}/data", 0), (f"{BASE}/status", 1)])

    def on_disconnect(c, u, f, rc, p):
        s["broker"] = False

    def on_message(c, u, m):
        if m.topic.endswith("/status"):
            s["status"] = m.payload.decode(errors="ignore")
            return
        try:
            j = json.loads(m.payload)
            d = {"t1": float(j["t1"]), "t2": float(j["t2"]), "mode": str(j["mode"]),
                 "batas": int(j.get("batas", 80)), "manual": str(j.get("manual", "AUTO"))}
        except (ValueError, KeyError, TypeError, AttributeError):
            return
        lama, s["data"] = s["data"], d
        if m.retain:
            return
        s["waktu"], jam = time.time(), datetime.now(WIB)
        s["riwayat"].append({"Jam": jam, "Turb 1": d["t1"], "Turb 2": d["t2"], "Mode": d["mode"]})
        if lama and lama["mode"] != d["mode"]:
            s["kejadian"].appendleft(f'{jam:%H:%M:%S}  {lama["mode"]} ke {d["mode"]} (T1 {d["t1"]:.0f}%)')

    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    c.on_connect, c.on_disconnect, c.on_message = on_connect, on_disconnect, on_message
    c.connect_async(BROKER, 1883, 30)
    c.loop_start()
    s["client"] = c
    return s


def kirim(kunci, manual, batas):
    isi = f"{int(time.time())}|{manual}|{batas}"
    ttd = hmac.new(kunci.encode(), isi.encode(), hashlib.sha256).hexdigest()
    return pusat()["client"].publish(f"{BASE}/cmd", f"{isi}|{ttd}", qos=1).rc == 0


def air(p):
    f = max(0, min(p, 100)) / 100
    return "#%02x%02x%02x" % tuple(int(a + (b - a) * f) for a, b in zip((158, 108, 52), (38, 160, 218)))


def diagram(d, live, aksen):
    gelap = st.session_state.get("pref_dasar") == "Gelap"
    panel, teks, garis = ("#1E272E", "#E8EEF2", "#56656E") if gelap else ("#FFFFFF", "#1F2A30", "#9AA7AD")
    mode, t1, t2 = d["mode"], d["t1"], d["t2"]
    lsg, flt = mode == "LANGSUNG", mode == "FILTER"

    def pipa(jalur, aktif, p):
        o = f'<path d="{jalur}" stroke="{garis}" stroke-width="16"/><path d="{jalur}" stroke="{panel}" stroke-width="12"/>'
        if aktif:
            o += f'<path d="{jalur}" stroke="{air(p)}" stroke-width="12"/>'
            if live:
                o += f'<path d="{jalur}" class="g"/>'
        return o

    def tangki(x, p, nama):
        return (f'<rect x="{x}" y="150" width="90" height="100" fill="{panel}" stroke="{teks}" stroke-width="2"/>'
                f'<rect x="{x+2}" y="172" width="86" height="76" fill="{air(p)}"/>'
                f'<text x="{x+45}" y="272">{nama}</text>')

    def sensor(x, y, tag, v, pakai):
        return (f'<circle cx="{x}" cy="{y}" r="33" fill="{panel}" stroke="{teks}" stroke-width="2"/>'
                f'<path d="M{x-33} {y}h66" stroke="{teks}"/><text x="{x}" y="{y-9}">{tag}</text>'
                f'<text x="{x}" y="{y+20}" class="n">{f"{v:.0f}%" if pakai else "-"}</text>')

    def katup(x, y, nama, buka):
        isi = aksen if buka else panel
        return (f'<path d="M{x-18} {y-13}L{x+18} {y+13}V{y-13}L{x-18} {y+13}Z" fill="{isi}" stroke="{teks}" stroke-width="2"/>'
                f'<text x="{x}" y="{y-22}">{nama} {t("buka" if buka else "tutup")}</text>')

    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 900 400">
<style>text{{font:17px sans-serif;text-anchor:middle;fill:{teks}}}.n{{font-weight:bold;font-size:17px}}path{{fill:none}}
.g{{stroke:#fff;stroke-width:3;stroke-dasharray:8 20;animation:f 1s linear infinite}}@keyframes f{{to{{stroke-dashoffset:-28}}}}
@media(prefers-reduced-motion:reduce){{.g{{animation:none}}}}</style>
{pipa("M110 200H390", mode != "TAHAN", t1)}{pipa("M390 200V75H805V150", lsg, t1)}
{pipa("M390 200V310H570", flt, t1)}{pipa("M570 310H805V250", flt, t2)}
{tangki(20, 8, t("Air baku"))}{tangki(760, 100, t("Air bersih"))}
<circle cx="170" cy="200" r="25" fill="{aksen if live and mode != "TAHAN" else panel}" stroke="{teks}" stroke-width="2"/>
<path d="M162 188L184 200L162 212Z" stroke="{"#FFFFFF" if live and mode != "TAHAN" else teks}" stroke-width="2"/><text x="170" y="248">{t("Pompa")} P-01</text>
{sensor(290, 200, "AT-01", t1, True)}{katup(520, 75, "XV-01", lsg)}{katup(460, 310, "XV-02", flt)}
<rect x="535" y="278" width="70" height="64" fill="{panel}" stroke="{teks}" stroke-width="2"/>
<path d="M535 278L605 342" stroke="{teks}" stroke-dasharray="5 4"/><text x="570" y="366">{t(t("Filter"))}</text>
{sensor(685, 310, "AT-02", t2, flt)}</svg>'''
    b64 = base64.b64encode(svg.encode()).decode()
    st.markdown(f'<img alt="Diagram instalasi" style="width:100%" src="data:image/svg+xml;base64,{b64}">',
                unsafe_allow_html=True)


def panel_kendali(rahasia, pin_aman):
    s = pusat()
    kunci = str(rahasia("kunci") or "")
    if not pin_aman:
        st.warning("Ganti ADMIN_PIN di Secrets dulu. PIN bawaan tidak boleh mengendalikan alat.")
        return
    if not kunci:
        st.warning('Isi "kunci" di Secrets, sama dengan KUNCI di filtrasi.ino.')
        return
    pilihan = {"AUTO": "Otomatis", "LANGSUNG": "Paksa langsung",
               "FILTER": "Paksa lewat filter", "STOP": "Hentikan pompa"}
    with st.form("kendali_filtrasi"):
        manual = st.radio("Kendali alat", list(pilihan), format_func=pilihan.get)
        batas = st.slider("Batas bersih (%)", 50, 95, (s["data"] or {}).get("batas", 80))
        if st.form_submit_button("Kirim ke alat"):
            if s["status"] == "online" and kirim(kunci, manual, batas):
                st.success("Perintah terkirim. Cek status di dashboard.")
            else:
                st.error("Alat belum online, perintah tidak dikirim.")


def simulasi(detik):
    """Data contoh 40 detik per siklus, untuk presentasi tanpa alat."""
    fase = int(detik) % 40
    t1 = 92.0 if fase >= 28 else 35.0 + fase
    mode = "LANGSUNG" if t1 >= 80 else "FILTER"
    return {"t1": t1, "t2": min(96.0, t1 + 45), "mode": mode, "batas": 80, "manual": "AUTO"}


def tampil(d_app, pal, kepala_html, kartu_grafik, butir, tata, tombol_excel, bunyi):
    did = d_app["id"]
    d_app = {**d_app, "nama": t(d_app["nama"]),
             "deskripsi": t("Perjalanan air dari masuk, diperiksa, disaring, sampai tangki bersih")}
    demo = st.toggle(t("Mode simulasi (tanpa alat)"), key=f"demo_{did}")

    def isi():
        s = pusat()
        d = simulasi(time.time()) if demo else s["data"]
        live = demo or (s["broker"] and s["status"] == "online" and time.time() - s["waktu"] < 8)
        status = "Simulasi, bukan data alat" if demo else "Alat online" if live else "Data tidak live"
        st.markdown(kepala_html(d_app, f'<span class="pil">{t(status)}</span>'), unsafe_allow_html=True)
        if not d:
            st.session_state[f"konteks_{did}"] = "Belum ada data dari alat filtrasi."
            st.info(t("Menunggu data pertama dari ESP32."))
            return
        mode, batas, t1, t2 = d["mode"], d["batas"], d["t1"], d["t2"]
        saring, tahan = mode == "FILTER", mode == "TAHAN"
        aktif = "aktif" if live and not tahan else ""
        belum = tahan or (saring and t2 < batas)
        st.session_state[f"konteks_{did}"] = (
            f'{"DATA SIMULASI. " if demo else ""}{"Live" if live else "Tidak live"}. Mode {mode}, '
            f'Turbidity 1 {t1:.0f}%, Turbidity 2 {t2:.0f}%, batas {batas}%.')

        def sebut(v):
            return t("Jernih" if v >= batas else "Agak keruh" if v >= batas - 30 else "Keruh")

        def kotak(no, judul, hasil, ket, kelas):
            return f'<div class="{kelas}">{no}. {t(judul)}<b>{hasil}</b><small>{ket}</small></div>'

        st.markdown(
            '<div class="tahap">'
            + kotak(1, "Air masuk", t("Berhenti" if tahan else "Mengalir"), t("Air baku"), aktif)
            + kotak(2, "Pemeriksaan pertama", sebut(t1), f'{t("kejernihan")} {t1:.0f}%', aktif)
            + kotak(3, "Penyaringan", t("Menyaring" if saring else "Dilewati" if mode == "LANGSUNG" else "Berhenti"),
                    t("Filter"), aktif if saring else "masalah" if tahan else "")
            + kotak(4, "Pemeriksaan kedua", sebut(t2) if saring else "-",
                    f'{t("kejernihan")} {t2:.0f}%' if saring else t("tidak dipakai"), aktif if saring else "")
            + kotak(5, "Tangki bersih", t("Belum terisi" if belum else "Menerima air"),
                    f'{t("batas jernih")} {batas}%', "masalah" if belum else aktif)
            + "</div>", unsafe_allow_html=True)
        if not live:
            st.caption(t("Ini data terakhir yang diterima, bukan kondisi sekarang."))
        macet = live and tahan and d["manual"] != "STOP"
        if macet:
            st.markdown(f'<div class="alarm bahaya">{t("Hasil filter masih keruh. Periksa atau bersihkan filter.")}</div>',
                        unsafe_allow_html=True)
            if not st.session_state.get("filtrasi_macet") and st.session_state.get("pref_suara"):
                bunyi()
        st.session_state["filtrasi_macet"] = macet
        with st.container(key=f"kartu_{did}_pipa"):
            diagram(d, live, pal["terang"])
        if s["riwayat"] and not demo:
            df = pd.DataFrame(list(s["riwayat"]))
            df["Jam"] = df["Jam"].dt.tz_localize(None)
            fig = go.Figure()
            fig.add_scatter(x=df["Jam"], y=df["Turb 1"], name=t("Sebelum filter"), line=dict(color="#B07D48"))
            fig.add_scatter(x=df["Jam"], y=df["Turb 2"], name=t("Sesudah filter"), line=dict(color=pal["terang"]))
            fig.update_yaxes(range=[0, 105], ticksuffix="%")
            kartu_grafik(did, "riwayat", t("Riwayat kejernihan"), "", tata(fig, 280))
            st.download_button(t("Unduh data (CSV)"), df.to_csv(index=False), "filtrasi.csv", "text/csv", key=f"csv_{did}")
            tombol_excel("Excel", {"Filtrasi": df}, "filtrasi.xlsx", f"xlsx_{did}")

    st.fragment(run_every=2)(isi)()
    with st.expander(t("Cara kerja alat")):
        st.write(t("LOGIKA"))
