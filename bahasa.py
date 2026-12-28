"""Teks empat bahasa. Kunci = teks Indonesia, nilai = (Inggris, Rumania, Swedia)."""
import streamlit as st

BAHASA = ["Bahasa Indonesia", "English", "Română", "Svenska"]
_T = """Filtrasi Air|Water Filtration|Filtrarea apei|Vattenfiltrering
Perjalanan air dari masuk, diperiksa, disaring, sampai tangki bersih|Water from inlet, checks and filter to the clean tank|Traseul apei de la intrare, verificări și filtru până la rezervor|Vattnets väg från inlopp, kontroll och filter till rentanken
Mode simulasi (tanpa alat)|Simulation mode (no device)|Mod simulare (fără aparat)|Simuleringsläge (utan enhet)
Simulasi, bukan data alat|Simulation, not device data|Simulare, nu date reale|Simulering, inte riktiga data
Alat online|Device online|Aparat online|Enheten online
Data tidak live|Data not live|Date neactualizate|Data är inte live
Menunggu data pertama dari ESP32.|Waiting for the first data from the ESP32.|Se așteaptă primele date de la ESP32.|Väntar på första data från ESP32.
Air masuk|Water inlet|Intrare apă|Vatteninlopp
Pemeriksaan pertama|First check|Prima verificare|Första kontrollen
Penyaringan|Filtering|Filtrare|Filtrering
Pemeriksaan kedua|Second check|A doua verificare|Andra kontrollen
Tangki bersih|Clean tank|Rezervor curat|Rentank
Mengalir|Flowing|Curge|Rinner
Berhenti|Stopped|Oprit|Stoppad
Menyaring|Filtering now|Se filtrează|Filtrerar
Dilewati|Skipped|Omis|Hoppas över
Jernih|Clear|Limpede|Klart
Agak keruh|Slightly cloudy|Ușor tulbure|Lite grumligt
Keruh|Cloudy|Tulbure|Grumligt
Menerima air|Receiving water|Primește apă|Tar emot vatten
Belum terisi|Not receiving|Nu primește apă|Tar inte emot
kejernihan|clarity|claritate|klarhet
batas jernih|clear threshold|prag de limpezime|gräns för klart
tidak dipakai|not used|nefolosit|används inte
Air baku|Raw water|Apă brută|Råvatten
Air bersih|Clean water|Apă curată|Rent vatten
Pompa|Pump|Pompă|Pump
Filter|Filter|Filtru|Filter
buka|open|deschis|öppen
tutup|closed|închis|stängd
Ini data terakhir yang diterima, bukan kondisi sekarang.|This is the last data received, not the current state.|Acestea sunt ultimele date primite, nu starea actuală.|Detta är senast mottagna data, inte nuläget.
Hasil filter masih keruh. Periksa atau bersihkan filter.|Filtered water is still cloudy. Check or clean the filter.|Apa filtrată este încă tulbure. Verificați filtrul.|Det filtrerade vattnet är grumligt. Kontrollera filtret.
Riwayat kejernihan|Clarity history|Istoricul clarității|Klarhetshistorik
Sebelum filter|Before filter|Înainte de filtru|Före filtret
Sesudah filter|After filter|După filtru|Efter filtret
Unduh data (CSV)|Download data (CSV)|Descarcă date (CSV)|Ladda ner data (CSV)
Cara kerja alat|How it works|Cum funcționează|Så fungerar det
LOGIKA|Water passes sensor 1. If clear, it goes straight to the tank. If not, it is filtered and checked by sensor 2. If still cloudy after 15 s, the pump pauses for 60 s.|Apa trece prin senzorul 1. Dacă e limpede, ajunge direct în rezervor. Altfel e filtrată și verificată de senzorul 2. Dacă rămâne tulbure 15 s, pompa se oprește 60 s.|Vattnet passerar sensor 1. Är det klart går det direkt till tanken. Annars filtreras det och kontrolleras av sensor 2. Är det grumligt efter 15 s pausar pumpen i 60 s.
Gaya tema|Theme style|Stil temă|Temastil
Dasar tampilan|Appearance|Aspect|Utseende
Terang|Light|Luminos|Ljust
Gelap|Dark|Întunecat|Mörkt
Akun|Account|Cont|Konto
Tampilan|Display|Afișare|Visning
Preferensi|Preferences|Preferințe|Inställningar
Tanya AI|Ask AI|Întreabă AI|Fråga AI"""
KAMUS = {b.split("|")[0]: b.split("|")[1:] for b in _T.splitlines()}


def t(teks):
    i = BAHASA.index(st.session_state.get("pref_bahasa", BAHASA[0]))
    if i == 0:
        return "Air melewati sensor 1. Jika jernih, langsung ke tangki. Jika belum, disaring lalu diperiksa sensor 2. Jika 15 detik masih keruh, pompa berhenti 60 detik." if teks == "LOGIKA" else teks
    return KAMUS[teks][i - 1] if teks in KAMUS else teks
