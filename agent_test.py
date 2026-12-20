import os
import requests
from datetime import datetime
from google import genai
from google.genai import types
import os 

client = genai.Client(api_key=os.getenv("GEMINI_API_KEY"))

def _koordinat_bul(sehir: str):
    url = f"https://geocoding-api.open-meteo.com/v1/search?name={sehir}&count=1&language=tr&format=json"
    cevap = requests.get(url, timeout=5).json()
    if "results" not in cevap:
        return None
    konum = cevap["results"][0]
    return konum["latitude"], konum["longitude"], f"{konum['name']}, {konum.get('country', '')}", konum.get("elevation", 0)

def _derece_to_yon(derece: float) -> str:
    yonler = ["Kuzey (N)", "Kuzeydoğu (NE)", "Doğu (E)", "Güneydoğu (SE)", 
              "Güney (S)", "Güneybatı (SW)", "Batı (W)", "Kuzeybatı (NW)"]
    indeks = round(derece / 45) % 8
    return f"{derece}° {yonler[indeks]}"

# --- 1. ARAÇ: SİNOPTİK ATMOSFER, BULUT VE RÜZGAR ANALİZİ ---
def sinoptik_gozlem_getir(sehir: str) -> str:
    """Şehrin anlık profesyonel meteorolojik parametrelerini (nem, çiğlenme noktası, bulut katmanları, 10m/80m rüzgar hızı, hamle, yön, basınç ve görüş mesafesi) çeker."""
    print(f"   📡 [SİNOPTİK GÖZLEM] '{sehir}' istasyon verileri alınıyor...")
    try:
        konum = _koordinat_bul(sehir)
        if not konum:
            return f"'{sehir}' için koordinat bulunamadı."
        enlem, boylam, tam_ad, rakim = konum

        url = (
            f"https://api.open-meteo.com/v1/forecast?latitude={enlem}&longitude={boylam}"
            "&current=temperature_2m,relative_humidity_2m,dew_point_2m,apparent_temperature,"
            "precipitation,cloud_cover,cloud_cover_low,cloud_cover_mid,cloud_cover_high,"
            "pressure_msl,visibility,wind_speed_10m,wind_direction_10m,wind_gusts_10m"
            "&hourly=wind_speed_80m,shortwave_radiation&forecast_days=1&timezone=auto"
        )
        veri = requests.get(url, timeout=5).json()
        cur = veri["current"]
        saatlik = veri["hourly"]
        su_anki_saat = datetime.now().hour

        ruzgar_80m = saatlik["wind_speed_80m"][su_anki_saat]
        radyasyon = saatlik["shortwave_radiation"][su_anki_saat]
        ruzgar_knot = round(cur["wind_speed_10m"] * 0.539957, 1)
        gorus_km = round(cur["visibility"] / 1000, 1)

        return (
            f"=== {tam_ad} (Rakım: {rakim}m) SİNOPTİK GÖZLEM ===\n"
            f"- Sıcaklık: {cur['temperature_2m']}°C (Hissedilen: {cur['apparent_temperature']}°C)\n"
            f"- Bağıl Nem: %{cur['relative_humidity_2m']} | Çiğlenme Noktası: {cur['dew_point_2m']}°C\n"
            f"- Deniz Seviyesi Basıncı (QNH): {cur['pressure_msl']} hPa\n"
            f"- Toplam Bulut Örtüsü: %{cur['cloud_cover']} (Alt: %{cur['cloud_cover_low']}, Orta: %{cur['cloud_cover_mid']}, Üst: %{cur['cloud_cover_high']})\n"
            f"- Yatay Görüş Mesafesi: {gorus_km} km | Güneş Radyasyonu: {radyasyon} W/m²\n"
            f"- Yüzey Rüzgarı (10m): {cur['wind_speed_10m']} km/s ({ruzgar_knot} knot)\n"
            f"- Yüksek İrtifa Rüzgarı (80m - Bulut/Türbülans Seviyesi): {ruzgar_80m} km/s\n"
            f"- Maksimum Rüzgar Hamlesi (Gust): {cur['wind_gusts_10m']} km/s\n"
            f"- Hakim Rüzgar Yönü: {_derece_to_yon(cur['wind_direction_10m'])}"
        )
    except Exception as e:
        return f"Sinoptik veri hatası: {e}"

# --- 2. ARAÇ: HAVA KALİTESİ VE ATMOSFERİK KİRLİLİK ---
def hava_kalitesi_analizi(sehir: str) -> str:
    """Şehrin PM10, PM2.5, Karbon Monoksit (CO), Azot Dioksit (NO2) ve UV indeksini getirir."""
    print(f"   🔬 [ATMOSFER KİMYASI] '{sehir}' hava kalitesi ölçülüyor...")
    try:
        konum = _koordinat_bul(sehir)
        if not konum:
            return f"'{sehir}' bulunamadı."
        enlem, boylam, tam_ad, _ = konum

        url = (
            f"https://air-quality-api.open-meteo.com/v1/air-quality?latitude={enlem}&longitude={boylam}"
            "&current=pm10,pm2_5,carbon_monoxide,nitrogen_dioxide,uv_index"
        )
        cur = requests.get(url, timeout=5).json()["current"]
        return (
            f"[{tam_ad} HAVA KALİTESİ]\n"
            f"- PM2.5: {cur['pm2_5']} µg/m³ | PM10: {cur['pm10']} µg/m³\n"
            f"- NO2: {cur['nitrogen_dioxide']} µg/m³ | CO: {cur['carbon_monoxide']} µg/m³\n"
            f"- UV İndeksi: {cur['uv_index']}"
        )
    except Exception as e:
        return f"Hava kalitesi hatası: {e}"

# --- 3. ARAÇ: SAATLİK EN İYİ ZAMAN DİLİMİ ANALİZİ ---
def saatlik_en_iyi_zaman_analizi(sehir: str) -> str:
    """Önümüzdeki 24 saatin saatlik sıcaklık, hissedilen sıcaklık, yağış ihtimali, rüzgar ve bulut verilerini çıkararak günün en iyi saatlerini belirler."""
    print(f"   ⏱️ [SAATLİK PROJEKSİYON] '{sehir}' için 24 saatlik ideal zaman dilimi hesaplanıyor...")
    try:
        konum = _koordinat_bul(sehir)
        if not konum:
            return f"'{sehir}' bulunamadı."
        enlem, boylam, tam_ad, _ = konum

        url = (
            f"https://api.open-meteo.com/v1/forecast?latitude={enlem}&longitude={boylam}"
            "&hourly=temperature_2m,apparent_temperature,precipitation_probability,wind_speed_10m,cloud_cover,relative_humidity_2m"
            "&forecast_days=2&timezone=auto"
        )
        saatlik = requests.get(url, timeout=5).json()["hourly"]
        su_an = datetime.now().strftime("%Y-%m-%dT%H:00")
        
        baslangic = 0
        for idx, t in enumerate(saatlik["time"]):
            if t >= su_an:
                baslangic = idx
                break

        satirlar = [f"[{tam_ad} ÖNÜMÜZDEKİ 24 SAATLİK DETAYLI ÇİZELGE]"]
        for i in range(baslangic, min(baslangic + 24, len(saatlik["time"]))):
            saat_etiket = saatlik["time"][i].replace("T", " ")
            satirlar.append(
                f"- {saat_etiket} | Sıcaklık: {saatlik['temperature_2m'][i]}°C (Hissedilen: {saatlik['apparent_temperature'][i]}°C) | "
                f"Nem: %{saatlik['relative_humidity_2m'][i]} | Yağış İhtimali: %{saatlik['precipitation_probability'][i]} | "
                f"Rüzgar: {saatlik['wind_speed_10m'][i]} km/s | Bulut: %{saatlik['cloud_cover'][i]}"
            )
        return "\n".join(satirlar)
    except Exception as e:
        return f"Saatlik analiz hatası: {e}"

# --- 4. ARAÇ: KURUMSAL MARKDOWN BÜLTENİ KAYDETME ---
def bulten_kaydet(dosya_adi: str, icerik: str) -> str:
    """Hazırlanan profesyonel meteoroloji analizini Markdown (.md) bülteni olarak kaydeder."""
    print(f"   📁 [ARŞİV] '{dosya_adi}.md' bülteni oluşturuluyor...")
    with open(f"{dosya_adi}.md", "w", encoding="utf-8") as f:
        f.write(icerik)
    return f"Profesyonel meteoroloji bülteni '{dosya_adi}.md' olarak arşivlendi."

# --- BEYİN VE OTOMATİK TETİKLEME TALİMATI ---
ajan = client.chats.create(
    model="gemini-3.5-flash-lite",
    config=types.GenerateContentConfig(
        system_instruction=(
            "Sen kıdemli bir Sinoptik Meteorolog AI Agent'sın. "
            "KURAL: Kullanıcı sadece bir şehir adı bile yazsa (örneğin sadece 'Ankara' veya 'İstanbul'), "
            "hiç soru sormadan OTOMATİK OLARAK şu 3 aracı birden çalıştır: "
            "1) sinoptik_gozlem_getir, 2) hava_kalitesi_analizi, 3) saatlik_en_iyi_zaman_analizi. "
            "Tüm verileri aldıktan sonra profesyonel bir meteoroloji bülteni formatında şu başlıklarla sun:\n"
            "1. **Anlık Sinoptik & Termodinamik Durum** (Sıcaklık, hissedilen, bağıl nem, çiğlenme noktası ve QNH basınç yorumu)\n"
            "2. **Bulut Katmanları, Görüş ve Rüzgar Profili** (Alt/orta/üst bulut örtüsü, 10m yüzey vs 80m irtifa rüzgarı, hamle ve yön)\n"
            "3. **Atmosfer Kimyası & Hava Kalitesi** (PM2.5, PM10, NO2, CO ve UV değerlendirmesi)\n"
            "4. **Günün En İdeal Saat Dilimleri (Saatlik Analiz)** (24 saatlik veriye göre dışarı çıkmak/aktivite için en iyi saat aralığını ve kaçınılması gereken saatleri gerekçesiyle belirt)."
        ),
        tools=[sinoptik_gozlem_getir, hava_kalitesi_analizi, saatlik_en_iyi_zaman_analizi, bulten_kaydet],
        temperature=0.1
    )
)

print("🛰️ Tam Otomatik Sinoptik Meteoroloji Ajanı Aktif! (Sadece şehir adı yazman yeterli | Çıkmak için 'cikis')\n")

while True:
    kullanici_mesaji = input("Sen: ")
    if kullanici_mesaji.lower() == "cikis":
        print("Sistem kapatılıyor...")
        break

    cevap = ajan.send_message(kullanici_mesaji)
    print(f"\nAgent:\n{cevap.text}\n" + "="*55)