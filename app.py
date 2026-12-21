import os
import io
import wave
import logging
import math
import re
import json
import time
import base64
import random
import hashlib
import urllib.parse
import unicodedata
import requests
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import streamlit as st
import streamlit.components.v1 as components
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from concurrent.futures import ThreadPoolExecutor
from threading import Lock
from html import escape
from streamlit_autorefresh import st_autorefresh
from google import genai
from google.genai import types
from google.genai.errors import ServerError, APIError

# --- SAYFA AYARLARI ---
st.set_page_config(
    page_title="Atmos",
    page_icon="🌤️",
    layout="wide",
    initial_sidebar_state="collapsed"
)

OTOMATIK_YENILEME_SAYACI = st_autorefresh(interval=10 * 60 * 1000, key="weather_day_night_refresh")

_LOCATION_SEARCH = components.declare_component(
    "atmos_location_search",
    path=os.path.join(os.path.dirname(__file__), "location_search_component")
)
_MAP_PICKER = components.declare_component(
    "atmos_map_picker",
    path=os.path.join(os.path.dirname(__file__), "map_picker_component")
)
_VOICE_CALL = components.declare_component(
    "atmos_voice_call",
    path=os.path.join(os.path.dirname(__file__), "voice_call_component")
)
_NOMINATIM_LOCK = Lock()
_NOMINATIM_LAST_REQUEST = 0.0

# --- GÜVENLİ API ANAHTARI OKUMA ---
try:
    API_KEY = st.secrets["GEMINI_API_KEY"]
except Exception:
    API_KEY = os.environ.get("GEMINI_API_KEY", "")

client = genai.Client(api_key=API_KEY)
logger = logging.getLogger(__name__)
tts_client = genai.Client(
    api_key=API_KEY,
    http_options={"api_version": "v1beta"}
)
MODELLER = ["gemini-3.5-flash-lite", "gemini-3.5-flash"]
TTS_MODELLER = [
    "gemini-3.8-flash-tts",
    "gemini-3.8-flash-lite-tts",
    "gemini-3.1-flash-tts",
    "gemini-2.5-flash-preview-tts",
    "gemini-2.5-flash-tts",
]

# --- TEMEL DİL SÖZLÜĞÜ + TÜM DÜNYA DİLLERİ ---
TEMEL_DIL_PAKETLERI = {
    "Türkçe": {
        "api_dil": "tr",
        "prompt_dil": "Turkish",
        "arama_placeholder": "Bölge veya şehir adını giriniz",
        "ara_buton": "Ara",
        "yukleniyor": "{sehir} atmosfer verileri alınıyor...",
        "hatali_bolge": "Bölge adını doğru giriniz. '{sehir}' için tam eşleşen bir şehir veya bölge bulunamadı.",
        "canli_telemetri": "Canlı Uydu Telemetrisi",
        "yerel_saat_etiket": "Yerel Saat",
        "durum": {"sun": "Güneşli", "night": "Gece açık", "cloud": "Bulutlu", "rain": "Yağmurlu", "snow": "Karlı"},
        "durum_detay": {"sun": "Açık / Güneşli", "night": "Açık gece", "cloud": "Çok Bulutlu", "rain": "Yağışlı", "snow": "Kar Yağışlı"},
        "en_yuksek_dusuk": "En yüksek {hi}° · En düşük {lo}° · Basınç {basinc} hPa",
        "hissedilen": "Hissedilen",
        "ruzgar": "Rüzgar",
        "nem": "Nem Oranı",
        "hava_kalitesi": "Hava Kalitesi (PM2.5)",
        "saatlik_serit_baslik": "Saatlik Atmosfer Akışı (Yerel Saate Göre)",
        "gunluk_tablo_baslik": "7 Günlük Hava Tahmini",
        "kolon_gun": "Gün",
        "kolon_durum": "Durum",
        "kolon_min": "Min",
        "kolon_maks": "Maks",
        "kolon_yagis": "Yağış",
        "kolon_ruzgar": "Rüzgar",
        "bugun": "Bugün",
        "gunler": ["Pzt", "Sal", "Çar", "Per", "Cum", "Cts", "Paz"],
        "saatlik_tablo_baslik": "Saatlik Detaylı Telemetri Değerleri",
        "kolon_saat": "Saat",
        "kolon_hava": "Hava",
        "kolon_sic": "Sıc.",
        "kolon_his": "His.",
        "brifing_baslik": "Atmos Sinoptik Brifing",
        "harita_baslik": "İstasyon Uydu Konumu",
        "sekme_18s": "📈 18 Saatlik Analiz",
        "sekme_7g": "📊 7 Günlük Analiz",
        "grafik_ruzgar": "Rüzgar (km/h)",
        "grafik_sic": "Sıcaklık (°C)",
        "grafik_his": "Hissedilen (°C)",
        "grafik_maks": "Maks (°C)",
        "grafik_min": "Min (°C)",
        "grafik_yagis": "Yağış (%)",
        "api_yok": "GEMINI_API_KEY tanımlı değil. Lütfen Streamlit Secrets veya ortam değişkenini kontrol edin.",
        "servis_yogun": "Canlı meteoroloji telemetrisi aktif; yapay zeka yorum servisi şu an yoğun.",
    },
    "English": {
        "api_dil": "en",
        "prompt_dil": "English",
        "arama_placeholder": "Enter region or city name",
        "ara_buton": "Search",
        "yukleniyor": "Fetching atmospheric data for {sehir}...",
        "hatali_bolge": "Please enter the region name correctly. No exact city or region match was found for '{sehir}'.",
        "canli_telemetri": "Live Satellite Telemetry",
        "yerel_saat_etiket": "Local Time",
        "durum": {"sun": "Sunny", "night": "Clear night", "cloud": "Cloudy", "rain": "Rainy", "snow": "Snowy"},
        "durum_detay": {"sun": "Clear / Sunny", "night": "Clear night", "cloud": "Overcast", "rain": "Rainy", "snow": "Snowfall"},
        "en_yuksek_dusuk": "High {hi}° · Low {lo}° · Pressure {basinc} hPa",
        "hissedilen": "Feels Like",
        "ruzgar": "Wind",
        "nem": "Humidity",
        "hava_kalitesi": "Air Quality (PM2.5)",
        "saatlik_serit_baslik": "Hourly Atmospheric Flow (Local Time)",
        "gunluk_tablo_baslik": "7-Day Weather Forecast",
        "kolon_gun": "Day",
        "kolon_durum": "Condition",
        "kolon_min": "Min",
        "kolon_maks": "Max",
        "kolon_yagis": "Precip.",
        "kolon_ruzgar": "Wind",
        "bugun": "Today",
        "gunler": ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
        "saatlik_tablo_baslik": "Hourly Detailed Telemetry",
        "kolon_saat": "Hour",
        "kolon_hava": "Wx",
        "kolon_sic": "Temp.",
        "kolon_his": "Feels",
        "brifing_baslik": "Atmos Synoptic Briefing",
        "harita_baslik": "Station Satellite Location",
        "sekme_18s": "📈 18-Hour Analysis",
        "sekme_7g": "📊 7-Day Analysis",
        "grafik_ruzgar": "Wind (km/h)",
        "grafik_sic": "Temperature (°C)",
        "grafik_his": "Feels Like (°C)",
        "grafik_maks": "Max (°C)",
        "grafik_min": "Min (°C)",
        "grafik_yagis": "Precipitation (%)",
        "api_yok": "GEMINI_API_KEY is missing. Please check Streamlit Secrets or environment variables.",
        "servis_yogun": "Live meteorological telemetry is active; AI commentary service is currently busy.",
    },
    "العربية": {
        "api_dil": "ar",
        "prompt_dil": "Arabic",
        "arama_placeholder": "أدخل اسم المنطقة أو المدينة",
        "ara_buton": "بحث",
        "yukleniyor": "جاري جلب بيانات الغلاف الجوي لـ {sehir}...",
        "hatali_bolge": "يرجى إدخال اسم المنطقة بشكل صحيح. لم يتم العثور على تطابق دقيق لـ '{sehir}'.",
        "canli_telemetri": "البيانات الفضائية المباشرة",
        "yerel_saat_etiket": "الوقت المحلي",
        "durum": {"sun": "مشمس", "night": "سماء صافية ليلاً", "cloud": "غائم", "rain": "ممطر", "snow": "مثلج"},
        "durum_detay": {"sun": "صافٍ / مشمس", "night": "سماء صافية ليلاً", "cloud": "غائم جزئياً/كلياً", "rain": "هطول مطري", "snow": "تساقط ثلوج"},
        "en_yuksek_dusuk": "العظمى {hi}° · الصغرى {lo}° · الضغط {basinc} hPa",
        "hissedilen": "المحسوسة",
        "ruzgar": "الرياح",
        "nem": "الرطوبة",
        "hava_kalitesi": "جودة الهواء (PM2.5)",
        "saatlik_serit_baslik": "التدفق الجوي بالساعة (حسب التوقيت المحلي)",
        "gunluk_tablo_baslik": "توقعات الطقس لـ 7 أيام",
        "kolon_gun": "اليوم",
        "kolon_durum": "الحالة",
        "kolon_min": "الصغرى",
        "kolon_maks": "العظمى",
        "kolon_yagis": "الأمطار",
        "kolon_ruzgar": "الرياح",
        "bugun": "اليوم",
        "gunler": ["الإثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد"],
        "saatlik_tablo_baslik": "تفاصيل القياسات بالساعة",
        "kolon_saat": "الساعة",
        "kolon_hava": "الجو",
        "kolon_sic": "الحرارة",
        "kolon_his": "المحسوسة",
        "brifing_baslik": "تقرير Atmos السينوبتيكي",
        "harita_baslik": "موقع المحطة الفضائي",
        "sekme_18s": "📈 تحليل 18 ساعة",
        "sekme_7g": "📊 تحليل 7 أيام",
        "grafik_ruzgar": "الرياح (كم/س)",
        "grafik_sic": "الحرارة (°C)",
        "grafik_his": "المحسوسة (°C)",
        "grafik_maks": "العظمى (°C)",
        "grafik_min": "الصغرى (°C)",
        "grafik_yagis": "الأمطار (%)",
        "api_yok": "مفتاح GEMINI_API_KEY غير متوفر. يرجى التحقق من إعدادات Secrets.",
        "servis_yogun": "بيانات الأرصاد المباشرة نشطة؛ خدمة التحليل بالذكاء الاصطناعي مشغولة حالياً.",
    },
    "Italiano": {
        "api_dil": "it",
        "prompt_dil": "Italian",
        "arama_placeholder": "Inserisci regione o città",
        "ara_buton": "Cerca",
        "yukleniyor": "Recupero dati atmosferici per {sehir}...",
        "hatali_bolge": "Inserisci correttamente il nome della regione. Nessuna corrispondenza esatta trovata per '{sehir}'.",
        "canli_telemetri": "Telemetria Satellitare in Tempo Reale",
        "yerel_saat_etiket": "Ora Locale",
        "durum": {"sun": "Soleggiato", "night": "Sereno di notte", "cloud": "Nuvoloso", "rain": "Piovoso", "snow": "Nevoso"},
        "durum_detay": {"sun": "Sereno / Soleggiato", "night": "Sereno di notte", "cloud": "Molto Nuvoloso", "rain": "Pioggia", "snow": "Neve"},
        "en_yuksek_dusuk": "Max {hi}° · Min {lo}° · Pressione {basinc} hPa",
        "hissedilen": "Percepita",
        "ruzgar": "Vento",
        "nem": "Umidità",
        "hava_kalitesi": "Qualità Aria (PM2.5)",
        "saatlik_serit_baslik": "Flusso Atmosferico Orario (Ora Locale)",
        "gunluk_tablo_baslik": "Previsioni Meteo Dettagliate a 7 Giorni",
        "kolon_gun": "Giorno",
        "kolon_durum": "Condizioni",
        "kolon_min": "Min",
        "kolon_maks": "Max",
        "kolon_yagis": "Pioggia",
        "kolon_ruzgar": "Vento",
        "bugun": "Oggi",
        "gunler": ["Lun", "Mar", "Mer", "Gio", "Ven", "Sab", "Dom"],
        "saatlik_tablo_baslik": "Telemetria Dettagliata Oraria",
        "kolon_saat": "Ora",
        "kolon_hava": "Meteo",
        "kolon_sic": "Temp.",
        "kolon_his": "Perc.",
        "brifing_baslik": "Briefing Sinottico Atmos",
        "harita_baslik": "Posizione Satellitare Stazione",
        "sekme_18s": "📈 Analisi 18 Ore",
        "sekme_7g": "📊 Analisi 7 Giorni",
        "grafik_ruzgar": "Vento (km/h)",
        "grafik_sic": "Temperatura (°C)",
        "grafik_his": "Percepita (°C)",
        "grafik_maks": "Max (°C)",
        "grafik_min": "Min (°C)",
        "grafik_yagis": "Precipitazioni (%)",
        "api_yok": "GEMINI_API_KEY mancante. Controlla Streamlit Secrets o le variabili d'ambiente.",
        "servis_yogun": "La telemetria meteo in tempo reale è attiva; il servizio AI è attualmente occupato.",
    },
}

EK_DILLER = {
    "Deutsch": ("de", "German"),
    "Français": ("fr", "French"),
    "Español": ("es", "Spanish"),
    "Português": ("pt", "Portuguese"),
    "Русский": ("ru", "Russian"),
    "中文 (简体)": ("zh", "Simplified Chinese"),
    "中文 (繁體)": ("zh", "Traditional Chinese"),
    "日本語": ("ja", "Japanese"),
    "한국어": ("ko", "Korean"),
    "Kurdî (Kurmancî)": ("ku", "Kurdish (Kurmanji)"),
    "کوردی (سۆرانی)": ("ku", "Kurdish (Sorani)"),
    "فارسی": ("fa", "Persian (Farsi)"),
    "Azərbaycan dili": ("az", "Azerbaijani"),
    "Oʻzbekcha": ("uz", "Uzbek"),
    "Қазақша": ("kk", "Kazakh"),
    "Кыргызча": ("ky", "Kyrgyz"),
    "Türkmençe": ("tk", "Turkmen"),
    "ئۇيغۇرچە": ("ug", "Uyghur"),
    "हिन्दी": ("hi", "Hindi"),
    "اردو": ("ur", "Urdu"),
    "বাংলা": ("bn", "Bengali"),
    "ਪੰਜਾਬੀ": ("pa", "Punjabi"),
    "தமிழ்": ("ta", "Tamil"),
    "తెలుగు": ("te", "Telugu"),
    "മലയാളം": ("ml", "Malayalam"),
    "मराठी": ("mr", "Marathi"),
    "ગુજરાતી": ("gu", "Gujarati"),
    "ಕನ್ನಡ": ("kn", "Kannada"),
    "नेपाली": ("ne", "Nepali"),
    "සිංහල": ("si", "Sinhala"),
    "Bahasa Indonesia": ("id", "Indonesian"),
    "Bahasa Melayu": ("ms", "Malay"),
    "ไทย": ("th", "Thai"),
    "Tiếng Việt": ("vi", "Vietnamese"),
    "Filipino": ("tl", "Filipino (Tagalog)"),
    "Nederlands": ("nl", "Dutch"),
    "Polski": ("pl", "Polish"),
    "Українська": ("uk", "Ukrainian"),
    "Čeština": ("cs", "Czech"),
    "Slovenčina": ("sk", "Slovak"),
    "Română": ("ro", "Romanian"),
    "Български": ("bg", "Bulgarian"),
    "Magyar": ("hu", "Hungarian"),
    "Ελληνικά": ("el", "Greek"),
    "Svenska": ("sv", "Swedish"),
    "Norsk": ("no", "Norwegian"),
    "Dansk": ("da", "Danish"),
    "Suomi": ("fi", "Finnish"),
    "Íslenska": ("is", "Icelandic"),
    "עברית": ("he", "Hebrew"),
    "Kiswahili": ("sw", "Swahili"),
    "አማርኛ": ("am", "Amharic"),
    "Soomaali": ("so", "Somali"),
    "Hausa": ("ha", "Hausa"),
    "Yorùbá": ("yo", "Yoruba"),
    "Afrikaans": ("af", "Afrikaans"),
    "Català": ("ca", "Catalan"),
    "Hrvatski": ("hr", "Croatian"),
    "Српски": ("sr", "Serbian"),
    "Bosanski": ("bs", "Bosnian"),
    "Slovenščina": ("sl", "Slovenian"),
    "Shqip": ("sq", "Albanian"),
    "Македонски": ("mk", "Macedonian"),
    "ქართული": ("ka", "Georgian"),
    "Հայերեն": ("hy", "Armenian"),
    "Lietuvių": ("lt", "Lithuanian"),
    "Latviešu": ("lv", "Latvian"),
    "Eesti": ("et", "Estonian"),
    "پښتو": ("ps", "Pashto"),
    "Malti": ("mt", "Maltese"),
}

RTL_DILLER = {"العربية", "فارسی", "اردو", "کوردی (سۆرانی)", "پښتو", "ئۇيغۇرچە", "עברית"}


def _dil_paketi_getir(dil_adi: str) -> dict:
    if dil_adi in TEMEL_DIL_PAKETLERI:
        return TEMEL_DIL_PAKETLERI[dil_adi]
    baz = dict(TEMEL_DIL_PAKETLERI["English"])
    api_kod, prompt_adi = EK_DILLER.get(dil_adi, ("en", dil_adi))
    baz["api_dil"] = api_kod
    baz["prompt_dil"] = prompt_adi
    return baz


def _sicaklik_birim(deger: float, birim_sistemi: str = "metric") -> int:
    sicaklik = float(deger)
    return round(sicaklik if birim_sistemi == "metric" else sicaklik * 9 / 5 + 32)


def _ruzgar_birim(deger: float, birim_sistemi: str = "metric") -> int:
    hiz = float(deger)
    return round(hiz if birim_sistemi == "metric" else hiz * 0.621371)


def _metin_rapor_birimlendir(metin: str, birim_sistemi: str = "metric") -> str:
    if birim_sistemi == "metric":
        return metin

    metin = re.sub(
        r"(-?\d+(?:\.\d+)?)°C",
        lambda eslesme: f"{_sicaklik_birim(float(eslesme.group(1)), birim_sistemi)}°F",
        metin,
    )
    return re.sub(
        r"(-?\d+(?:\.\d+)?) km/h",
        lambda eslesme: f"{_ruzgar_birim(float(eslesme.group(1)), birim_sistemi)} mph",
        metin,
    )


def _uv_risk_anahtari(deger: object) -> str:
    if deger is None:
        return ""
    try:
        uv = float(deger)
    except (TypeError, ValueError):
        return ""
    if not math.isfinite(uv) or uv < 0:
        return ""
    if uv <= 2:
        return "uv_low"
    if uv <= 5:
        return "uv_moderate"
    if uv <= 7:
        return "uv_high"
    if uv <= 10:
        return "uv_very_high"
    return "uv_extreme"


TUM_DILLER = list(TEMEL_DIL_PAKETLERI.keys()) + list(EK_DILLER.keys())

OZELLIK_METINLERI = {
    "Türkçe": {
        "source": "Veri kaynağı",
        "updated": "Son güncelleme",
        "personal_settings": "Kişisel ayarlar",
        "unit_system": "Birim sistemi",
        "metric_units": "Metrik (°C, km/h)",
        "imperial_units": "İngiliz (°F, mph)",
        "route_weather": "Rota boyunca hava",
        "route_help": "Rota OSRM/OpenStreetMap ile, hava tahmini Open-Meteo ile alınır. Başlangıç/varış ve rota noktalarının koordinatları bu servislere gönderilir. Harita verisi: © OpenStreetMap katkıda bulunanlar.",
        "route_start": "Başlangıç şehri",
        "route_destination": "Varış şehri",
        "route_depart_now": "Şimdi yola çık",
        "route_depart_date": "Çıkış tarihi (başlangıç şehrinin yerel saati)",
        "route_depart_time": "Çıkış saati",
        "route_search": "Rotayı ve hava durumunu bul",
        "route_location_error": "Başlangıç veya varış şehri bulunamadı. Şehir adını yazın; gerekirse bölgeyi veya ülkeyi virgülden sonra ekleyin.",
        "route_error": "Rota ya da yol üzerindeki tahmin alınamadı. Biraz sonra tekrar deneyin.",
        "route_road_error": "Araç rotası servisine erişilemedi. Biraz sonra tekrar deneyin.",
        "route_forecast_error": "Rota bulundu ancak hava tahmini servislerine ulaşılamadı. Lütfen tekrar deneyin.",
        "route_fallback_notice": "Open-Meteo yanıt vermedi; MET Norway yedek tahmini kullanılıyor. Saatler çıkış şehrinin yerel saatine göredir.",
        "route_distance": "Rota mesafesi",
        "route_duration": "Tahmini sürüş",
        "route_departure": "Çıkış",
        "route_weather_at": "Tahmini hava",
        "route_point": "Rota noktası",
        "route_eta": "Tahmini varış",
        "route_point_start": "Başlangıç",
        "route_point_one": "Yolun üçte biri",
        "route_point_two": "Yolun üçte ikisi",
        "route_point_end": "Varış",
        "uv_index": "UV indeksi",
        "uv_low": "Düşük",
        "uv_moderate": "Orta",
        "uv_high": "Yüksek",
        "uv_very_high": "Çok yüksek",
        "uv_extreme": "Aşırı",
        "air_unavailable": "PM2.5/UV verisi alınamadı; bu, havanın temiz olduğu anlamına gelmez.",
        "pm25_unavailable": "PM2.5 verisi şu an alınamıyor; bu, havanın temiz olduğu anlamına gelmez.",
        "uv_unavailable": "UV indeksi şu an alınamıyor.",
        "pm25_explanation": "PM2.5, ince parçacıklı madde yoğunluğudur (µg/m³); değer yükseldikçe parçacık kirliliği artar. Bu anlık model verisidir, resmi AQI değildir.",
        "uv_explanation": "UV indeksi güneş kaynaklı UV riskini gösterir: 0–2 düşük, 3–5 orta, 6–7 yüksek, 8–10 çok yüksek, 11+ aşırı.",
        "forecast_fallback": "Ana tahmin kaynağı kullanılamıyor; yedek tahmin gösteriliyor.",
        "crosscheck_unavailable": "Ek model karşılaştırması şu an alınamıyor.",
        "forecast_note": "Bu değerler tahmindir; doğrulanmış yer gözlemi değildir.",
        "data_age": "Veri alınalı {minutes} dk.",
        "favorite_add": "☆ Favorilere ekle",
        "favorite_remove": "★ Favorilerden çıkar",
        "saved_locations": "Favoriler ve son konumlar",
        "choose_location": "Konum seç",
        "open_location": "Konumu aç",
        "no_saved": "Henüz kaydedilmiş konum yok.",
        "compare": "Şehirleri karşılaştır",
        "compare_help": "Karşılaştırmak için en fazla 3 konum seç.",
        "rain_alert": "Yağmur uyarısı",
        "snow_alert": "Kar uyarısı",
        "now": "Şimdi",
        "location_unknown": "Yerleşim adı bulunamadı; hava durumu seçilen koordinata göre gösteriliyor.",
        "map": "Haritadan konum seç",
        "map_help": "Haritaya tıklayarak hava durumunu görmek istediğin noktayı seç.",
        "temperature": "Sıcaklık",
        "location": "Konum",
        "minimum": "En düşük",
        "maximum": "En yüksek",
        "precipitation": "Yağış (mm)",
        "weather_code": "Hava kodu",
        "error": "Hata",
        "humidity": "Nem",
        "wind": "Rüzgar",
        "condition": "Durum",
        "no_alert": "Önümüzdeki saatler için belirgin yağmur veya kar uyarısı yok.",
        "today_report": "Bugün için hava durumu raporu",
        "today": "BUGÜN",
        "tomorrow_report": "Yarın için hava durumu raporu",
        "tomorrow": "YARIN",
        "temperature_range": "Günlük sıcaklık",
        "precipitation_chance": "Yağış olasılığı",
        "report_location_hint": "Rapor, ekranda seçili konum için hazırlanır. Şehir değiştirmek için aramayı veya haritayı kullan.",
        "report_delivery_hint": "Rapor uygulama açıkken görünür; uygulama kapalıyken bildirim gönderilmez.",
        "best_hours": "Dışarı çıkmak için en uygun saatler",
        "outdoor_advice": "Ben olsam {hours} arasında çıkardım. Yağış ihtimali yaklaşık %{rain}, rüzgâr en fazla {wind} km/h görünüyor. Yine de çıkmadan önce son tahmine göz at.",
        "caution_advice": "Bu gün için çok rahat bir aralık görünmüyor; en sakin seçenek {hours}. Yağış ihtimali yaklaşık %{rain}, rüzgâr en fazla {wind} km/h. Mümkünse planını esnek tut ve çıkmadan önce tahmini kontrol et.",
        "umbrella_tip": " Şemsiyeni yanına al derim.",
        "wind_tip": " Açık alanlarda rüzgâra dikkat et.",
        "cold_tip": " Üşümemek için kat kat giyin.",
        "heat_tip": " Su almayı ve gölgede mola vermeyi unutma.",
        "mild_tip": " Hava dışarı çıkmak için fena görünmüyor.",
        "advice_unavailable": "Saatlik tahmin şu an alınamadı; en iyi saat aralığını güvenilir biçimde seçemiyorum.",
        "voice_call": "Sesli Ara",
        "voice_assistant_title": "Atmos Sesli Asistan",
        "voice_assistant_sub": "74 dil · Sesle sor veya özet dinle",
        "voice_listen": "Dinle",
        "voice_stop": "Durdur",
        "voice_hangup": "Kapat",
        "voice_mute": "Sessiz",
        "voice_unmute": "Aç",
        "voice_muted": "Mikrofon kapalı",
        "voice_replay": "Tekrar",
        "voice_listening": "Dinliyor...",
        "voice_thinking": "Bakıyorum...",
        "voice_speaking": "Konuşuyor...",
        "voice_tap_speak": "Konuşmak için dokun",
        "voice_mic_blocked": "Mikrofon kullanılamıyor",
        "voice_greeting": "Merhaba! Ben Atmos sesli hava asistanınız. {sehir} için hava durumunu anlatabilirim ya da başka bir şehir sorabilirsiniz. Sizi dinliyorum.",
        "voice_no_speech": "Sizi duyamadım, tekrar söyleyebilir misiniz?",
        "voice_transcription_error": "Ses kaydı metne çevrilemedi. Mikrofon iznini, internet bağlantısını ve GEMINI_API_KEY ayarını kontrol edin.",
        "voice_mic_error": "Mikrofon izni kapalı. Tarayıcıdan mikrofon iznini açın veya aşağıdaki yedek ses kaydını kullanın.",
        "voice_unsupported": "Bu tarayıcı canlı ses tanımayı desteklemiyor. Aşağıdaki mikrofon kaydı ile konuşabilirsiniz.",
        "voice_fallback_title": "Mikrofonla sesli soru sor (yedek)",
        "voice_fallback_help": "Canlı arama çalışmazsa mikrofona basıp konuşun; asistan sizi dinleyip sesli cevap verir.",
        "voice_city_not_found": "Maalesef {sehir} şehrini bulamadım. Şehir adını tekrar söyleyebilir misiniz?",
        "voice_busy": "Şu an yapay zeka yanıt veremiyor ama canlı hava durumunu hemen anlatayım.",
        "geo_button": "Konumumu kullan",
        "geo_error": "Konum alınamadı. Tarayıcı konum iznini kontrol edin.",
        "empty_suggestions": "Eşleşen konum bulunamadı",
        "sunrise": "Gün doğumu",
        "sunset": "Gün batımı",
        "visibility": "Görüş / Bulut",
        "cloud_cover": "Bulut",
        "dew_point": "Çiğ noktası",
        "wind_gust": "Hamle",
        "compare_add_placeholder": "Karşılaştırmak için şehir ekle (ör. İstanbul)",
        "compare_add_button": "Ekle",
        "compare_add_error": "'{sehir}' bulunamadı. Başka bir şehir adı deneyin.",
        "text_ask_title": "Yazarak sor (sesli asistana alternatif)",
        "text_ask_placeholder": "Örn: Yarın şemsiye almalı mıyım? veya İzmir'de hava nasıl?",
        "text_ask_button": "Sor",
        "footer_disclaimer": "Atmos hava durumu tahminlerini Open-Meteo, MET Norway ve OpenStreetMap / OSRM verileriyle sunar. Değerler tahmindir; kritik kararlar için resmi meteoroloji uyarılarını takip edin.",
        "map_layer_satellite": "Uydu",
        "map_layer_dark": "Koyu",
        "map_layer_street": "Sokak",
        "fallback_tag": "yedek",
    },
    "English": {
        "source": "Data source",
        "updated": "Last updated",
        "personal_settings": "Personal settings",
        "unit_system": "Unit system",
        "metric_units": "Metric (°C, km/h)",
        "imperial_units": "Imperial (°F, mph)",
        "route_weather": "Weather along route",
        "route_help": "Routes use OSRM/OpenStreetMap and forecasts use Open-Meteo. Start, destination and route-point coordinates are sent to these services. Map data: © OpenStreetMap contributors.",
        "route_start": "Starting city",
        "route_destination": "Destination city",
        "route_depart_now": "Leave now",
        "route_depart_date": "Departure date (origin local time)",
        "route_depart_time": "Departure time",
        "route_search": "Get route and weather",
        "route_location_error": "Could not find the start or destination. Enter a city; add its region or country after a comma to disambiguate.",
        "route_error": "Could not load the route or along-route forecast. Please try again.",
        "route_road_error": "Could not reach the driving-route service. Please try again shortly.",
        "route_forecast_error": "The route was found, but weather forecast services could not be reached. Please try again.",
        "route_fallback_notice": "Open-Meteo did not respond; using the MET Norway fallback. Times are shown in the origin city's local time.",
        "route_distance": "Route distance",
        "route_duration": "Estimated drive",
        "route_departure": "Departure",
        "route_weather_at": "Forecast",
        "route_point": "Route point",
        "route_eta": "Estimated time",
        "route_point_start": "Start",
        "route_point_one": "One-third along",
        "route_point_two": "Two-thirds along",
        "route_point_end": "Destination",
        "uv_index": "UV index",
        "uv_low": "Low",
        "uv_moderate": "Moderate",
        "uv_high": "High",
        "uv_very_high": "Very high",
        "uv_extreme": "Extreme",
        "air_unavailable": "PM2.5/UV data is unavailable; this does not mean the air is clean.",
        "pm25_unavailable": "PM2.5 data is currently unavailable; this does not mean the air is clean.",
        "uv_unavailable": "The UV index is currently unavailable.",
        "pm25_explanation": "PM2.5 is fine-particle concentration (µg/m³); higher values mean more particle pollution. This is a current model estimate, not an official AQI.",
        "uv_explanation": "The UV index estimates sun-related UV risk: 0–2 low, 3–5 moderate, 6–7 high, 8–10 very high, 11+ extreme.",
        "forecast_fallback": "The primary forecast source is unavailable; showing a fallback forecast.",
        "crosscheck_unavailable": "Secondary model checks are currently unavailable.",
        "forecast_note": "These values are forecasts, not verified ground observations.",
        "data_age": "Fetched {minutes} min ago.",
        "favorite_add": "☆ Add to favorites",
        "favorite_remove": "★ Remove from favorites",
        "saved_locations": "Favorites and recent locations",
        "choose_location": "Choose a location",
        "open_location": "Open location",
        "no_saved": "No saved locations yet.",
        "compare": "Compare cities",
        "compare_help": "Choose up to 3 locations to compare.",
        "rain_alert": "Rain alert",
        "snow_alert": "Snow alert",
        "now": "Now",
        "location_unknown": "No nearby place name found; weather is shown for the selected coordinates.",
        "map": "Choose location on map",
        "map_help": "Click the map to get weather for a point.",
        "temperature": "Temperature",
        "location": "Location",
        "minimum": "Low",
        "maximum": "High",
        "precipitation": "Precipitation (mm)",
        "weather_code": "Weather code",
        "error": "Error",
        "humidity": "Humidity",
        "wind": "Wind",
        "condition": "Condition",
        "no_alert": "No notable rain or snow alerts in the coming hours.",
        "today_report": "Today's weather report",
        "today": "TODAY",
        "tomorrow_report": "Tomorrow's weather report",
        "tomorrow": "TOMORROW",
        "temperature_range": "Temperature range",
        "precipitation_chance": "Precipitation chance",
        "report_location_hint": "This report uses the currently selected location. Search for another city or choose one on the map to change it.",
        "report_delivery_hint": "The report appears while the app is open; no notification is sent while it is closed.",
        "best_hours": "Best time to go outside",
        "outdoor_advice": "If it were me, I'd head out between {hours}. Rain chance is about {rain}%, with winds up to {wind} km/h. Still, check the latest forecast before you go.",
        "caution_advice": "There isn't a particularly comfortable stretch; {hours} looks like the calmest option. Rain chance is about {rain}%, with winds up to {wind} km/h. Keep plans flexible and check the forecast before heading out.",
        "umbrella_tip": " I'd bring an umbrella.",
        "wind_tip": " Take care in exposed areas; it may be windy.",
        "cold_tip": " Dress in layers to stay warm.",
        "heat_tip": " Bring water and take breaks in the shade.",
        "mild_tip": " The weather looks fairly comfortable for being outside.",
        "advice_unavailable": "The hourly forecast is unavailable, so I can't reliably pick the best time.",
        "voice_call": "Voice Call",
        "voice_assistant_title": "Atmos Voice Assistant",
        "voice_assistant_sub": "74 languages · Speak or listen",
        "voice_listen": "Listen",
        "voice_stop": "Stop",
        "voice_hangup": "Hang Up",
        "voice_mute": "Mute",
        "voice_unmute": "Unmute",
        "voice_muted": "Microphone muted",
        "voice_replay": "Replay",
        "voice_listening": "Listening...",
        "voice_thinking": "Checking...",
        "voice_speaking": "Speaking...",
        "voice_tap_speak": "Tap to speak",
        "voice_mic_blocked": "Microphone unavailable",
        "voice_greeting": "Hello! I am Atmos, your voice weather assistant. I can tell you the weather for {sehir}, or you can ask about another city. I am listening.",
        "voice_no_speech": "I could not hear you. Could you say that again?",
        "voice_transcription_error": "The recording could not be transcribed. Check microphone permission, internet access, and GEMINI_API_KEY.",
        "voice_mic_error": "Microphone permission is blocked. Allow microphone access or use the backup voice recorder below.",
        "voice_unsupported": "This browser does not support live speech recognition. You can use the voice recorder below to talk.",
        "voice_fallback_title": "Ask by voice recording (backup)",
        "voice_fallback_help": "If live calling does not work in your browser, record your question here and the assistant will answer aloud.",
        "voice_city_not_found": "Sorry, I could not find {sehir}. Could you say the city name again?",
        "voice_busy": "The AI service is busy right now, so let me read you the live weather summary.",
        "geo_button": "Use my location",
        "geo_error": "Could not detect your location. Please check browser location permissions.",
        "empty_suggestions": "No matching locations found",
        "sunrise": "Sunrise",
        "sunset": "Sunset",
        "visibility": "Visibility / Cloud",
        "cloud_cover": "Cloud",
        "dew_point": "Dew point",
        "wind_gust": "Gust",
        "compare_add_placeholder": "Add a city to compare (e.g. London)",
        "compare_add_button": "Add",
        "compare_add_error": "Could not find '{sehir}'. Try another city name.",
        "text_ask_title": "Ask by text (alternative to voice)",
        "text_ask_placeholder": "e.g. Do I need an umbrella tomorrow? or How is Tokyo?",
        "text_ask_button": "Ask",
        "footer_disclaimer": "Atmos combines forecasts from Open-Meteo, MET Norway, and OpenStreetMap / OSRM. Values are model forecasts; follow official advisories for critical decisions.",
        "map_layer_satellite": "Satellite",
        "map_layer_dark": "Dark",
        "map_layer_street": "Street",
        "fallback_tag": "fallback",
    },
    "العربية": {
        "source": "مصدر البيانات",
        "updated": "آخر تحديث",
        "personal_settings": "الإعدادات الشخصية",
        "unit_system": "نظام الوحدات",
        "metric_units": "متري (°C، كم/س)",
        "imperial_units": "إنجليزي (°F، ميل/س)",
        "route_weather": "الطقس على الطريق",
        "route_help": "يُحسب الطريق عبر OSRM/OpenStreetMap والتوقعات عبر Open-Meteo. تُرسل إحداثيات البداية والوجهة ونقاط الطريق إلى هذه الخدمات. بيانات الخريطة: © مساهمو OpenStreetMap.",
        "route_start": "مدينة الانطلاق",
        "route_destination": "مدينة الوصول",
        "route_depart_now": "انطلق الآن",
        "route_depart_date": "تاريخ الانطلاق (بالتوقيت المحلي لمدينة البداية)",
        "route_depart_time": "وقت الانطلاق",
        "route_search": "اعرض الطريق والطقس",
        "route_location_error": "لم نعثر على مدينة الانطلاق أو الوصول. اكتب اسم المدينة، وأضف المنطقة أو البلد بعد فاصلة لتحديدها.",
        "route_error": "تعذر تحميل الطريق أو توقعات الطقس عليه. حاول مرة أخرى لاحقاً.",
        "route_road_error": "تعذر الوصول إلى خدمة الطرق. حاول مرة أخرى بعد قليل.",
        "route_forecast_error": "تم العثور على الطريق، لكن تعذر الوصول إلى خدمات توقعات الطقس. حاول مرة أخرى.",
        "route_fallback_notice": "لم يستجب Open-Meteo؛ يتم استخدام توقع MET Norway البديل. الأوقات حسب التوقيت المحلي لمدينة الانطلاق.",
        "route_distance": "مسافة الطريق",
        "route_duration": "مدة القيادة التقريبية",
        "route_departure": "الانطلاق",
        "route_weather_at": "التوقع",
        "route_point": "نقطة الطريق",
        "route_eta": "الوقت المتوقع",
        "route_point_start": "البداية",
        "route_point_one": "ثلث الطريق",
        "route_point_two": "ثلثا الطريق",
        "route_point_end": "الوصول",
        "uv_index": "مؤشر UV",
        "uv_low": "منخفض",
        "uv_moderate": "متوسط",
        "uv_high": "مرتفع",
        "uv_very_high": "مرتفع جداً",
        "uv_extreme": "شديد",
        "air_unavailable": "بيانات PM2.5 أو UV غير متاحة؛ وهذا لا يعني أن الهواء نظيف.",
        "pm25_unavailable": "بيانات PM2.5 غير متاحة حالياً؛ وهذا لا يعني أن الهواء نظيف.",
        "uv_unavailable": "مؤشر UV غير متاح حالياً.",
        "pm25_explanation": "يقيس PM2.5 تركيز الجسيمات الدقيقة (µg/m³)؛ وكلما ارتفعت القيمة زاد تلوث الجسيمات. هذه قيمة نموذجية حالية وليست مؤشر AQI رسمياً.",
        "uv_explanation": "يقدّر مؤشر UV خطر الأشعة فوق البنفسجية: 0–2 منخفض، 3–5 متوسط، 6–7 مرتفع، 8–10 مرتفع جداً، و11+ شديد.",
        "forecast_fallback": "مصدر التوقع الأساسي غير متاح؛ يتم عرض توقع بديل.",
        "crosscheck_unavailable": "مقارنة نماذج الطقس الإضافية غير متاحة حالياً.",
        "forecast_note": "هذه القيم توقعات وليست قياسات مؤكدة من الأرض.",
        "data_age": "منذ جلب البيانات: {minutes} دقيقة.",
        "favorite_add": "☆ أضف إلى المفضلة",
        "favorite_remove": "★ إزالة من المفضلة",
        "saved_locations": "المفضلة والمواقع الأخيرة",
        "choose_location": "اختر موقعاً",
        "open_location": "افتح الموقع",
        "no_saved": "لا توجد مواقع محفوظة بعد.",
        "compare": "مقارنة المدن",
        "compare_help": "اختر حتى 3 مواقع للمقارنة.",
        "rain_alert": "تنبيه المطر",
        "snow_alert": "تنبيه الثلوج",
        "now": "الآن",
        "location_unknown": "لم يتم العثور على اسم مكان قريب؛ يتم عرض الطقس للإحداثيات المحددة.",
        "map": "اختر موقعاً على الخريطة",
        "map_help": "انقر على الخريطة لمعرفة الطقس في الموقع.",
        "temperature": "درجة الحرارة",
        "location": "الموقع",
        "minimum": "الصغرى",
        "maximum": "العظمى",
        "precipitation": "الأمطار (مم)",
        "weather_code": "رمز الطقس",
        "error": "خطأ",
        "humidity": "الرطوبة",
        "wind": "الرياح",
        "condition": "الحالة",
        "no_alert": "لا توجد تنبيهات مهمة للمطر أو الثلج في الساعات القادمة.",
        "today_report": "تقرير الطقس لليوم",
        "today": "اليوم",
        "tomorrow_report": "تقرير الطقس ليوم غد",
        "tomorrow": "غداً",
        "temperature_range": "نطاق الحرارة",
        "precipitation_chance": "احتمال هطول الأمطار",
        "report_location_hint": "يستخدم هذا التقرير الموقع المحدد حالياً. ابحث عن مدينة أخرى أو اختر موقعاً على الخريطة لتغييره.",
        "report_delivery_hint": "يظهر التقرير عند فتح التطبيق؛ لا يتم إرسال إشعار عند إغلاقه.",
        "best_hours": "أفضل وقت للخروج",
        "outdoor_advice": "لو كنت مكانك، سأخرج بين {hours}. احتمال المطر نحو %{rain} والرياح تصل إلى {wind} كم/س. تحقق من آخر تحديث قبل الخروج.",
        "caution_advice": "لا توجد فترة مريحة جداً؛ تبدو {hours} الأهدأ. احتمال المطر نحو %{rain} والرياح تصل إلى {wind} كم/س. اجعل خطتك مرنة وتحقق من التوقعات قبل الخروج.",
        "umbrella_tip": " خذ مظلة معك.",
        "wind_tip": " انتبه للرياح في الأماكن المكشوفة.",
        "cold_tip": " ارتدِ طبقات ملابس لتبقى دافئاً.",
        "heat_tip": " خذ الماء واسترح في الظل.",
        "mild_tip": " يبدو الطقس مناسباً إلى حد ما للخروج.",
        "advice_unavailable": "التوقعات الساعية غير متاحة، لذلك لا أستطيع تحديد أفضل وقت بثقة.",
        "voice_call": "اتصال صوتي",
        "voice_assistant_title": "مساعد Atmos الصوتي",
        "voice_assistant_sub": "74 لغة · تحدث أو استمع للملخص",
        "voice_listen": "استماع",
        "voice_stop": "إيقاف",
        "voice_hangup": "إنهاء",
        "voice_mute": "كتم",
        "voice_unmute": "تفعيل",
        "voice_muted": "الميكروفون مكتوم",
        "voice_replay": "إعادة",
        "voice_listening": "أستمع...",
        "voice_thinking": "أتحقق...",
        "voice_speaking": "أتحدث...",
        "voice_tap_speak": "اضغط للتحدث",
        "voice_mic_blocked": "الميكروفون غير متاح",
        "voice_greeting": "مرحباً! أنا أتموس، مساعد الطقس الصوتي. يمكنني إخبارك عن طقس {sehir} أو أي مدينة أخرى. تفضل، أنا أستمع.",
        "voice_no_speech": "لم أسمعك، هل يمكنك الإعادة؟",
        "voice_transcription_error": "ما قدرنا نحوّل التسجيل لنص. تأكد من إذن الميكروفون والإنترنت وإعداد GEMINI_API_KEY.",
        "voice_mic_error": "إذن الميكروفون مغلق. اسمح به في المتصفح أو استخدم التسجيل الصوتي بالأسفل.",
        "voice_unsupported": "هذا المتصفح لا يدعم التعرف المباشر على الصوت. يمكنك التحدث باستخدام التسجيل الصوتي بالأسفل.",
        "voice_fallback_title": "اسأل بالتسجيل الصوتي (بديل)",
        "voice_fallback_help": "إذا لم يعمل الاتصال المباشر، اضغط على الميكروفون وتحدث وسيجيبك المساعد بصوت مسموع.",
        "voice_city_not_found": "عذراً، لم أجد مدينة {sehir}. هل يمكنك إعادة اسم المدينة؟",
        "voice_busy": "خدمة الذكاء الاصطناعي مشغولة الآن، سأقرأ لك ملخص الطقس المباشر.",
        "geo_button": "استخدم موقعي",
        "geo_error": "تعذر تحديد موقعك. يرجى التحقق من إذن الموقع في المتصفح.",
        "empty_suggestions": "لم يتم العثور على مواقع مطابقة",
        "sunrise": "الشروق",
        "sunset": "الغروب",
        "visibility": "الرؤية / الغيوم",
        "cloud_cover": "الغيوم",
        "dew_point": "نقطة الندى",
        "wind_gust": "الهبّات",
        "compare_add_placeholder": "أضف مدينة للمقارنة (مثال: إسطنبول)",
        "compare_add_button": "إضافة",
        "compare_add_error": "تعذر العثور على '{sehir}'. جرّب اسماً آخر.",
        "text_ask_title": "اسأل كتابياً (بديل الصوت)",
        "text_ask_placeholder": "مثال: هل أحتاج مظلة غداً؟ أو كيف الطقس في دبي؟",
        "text_ask_button": "اسأل",
        "footer_disclaimer": "يعرض Atmos التوقعات اعتماداً على Open-Meteo وMET Norway وOpenStreetMap / OSRM. القيم توقعات نموذجية وليست رصداً رسمياً.",
        "map_layer_satellite": "قمر صناعي",
        "map_layer_dark": "داكن",
        "map_layer_street": "خريطة",
        "fallback_tag": "بديل",
    },
    "Italiano": {
        "source": "Fonte dei dati",
        "updated": "Ultimo aggiornamento",
        "favorite_add": "☆ Aggiungi ai preferiti",
        "favorite_remove": "★ Rimuovi dai preferiti",
        "saved_locations": "Preferiti e località recenti",
        "choose_location": "Scegli una località",
        "open_location": "Apri località",
        "no_saved": "Nessuna località salvata.",
        "compare": "Confronta città",
        "compare_help": "Scegli fino a 3 località da confrontare.",
        "rain_alert": "Allerta pioggia",
        "snow_alert": "Allerta neve",
        "now": "Adesso",
        "location_unknown": "Nessuna località vicina trovata; il meteo è mostrato per le coordinate selezionate.",
        "map": "Scegli una località sulla mappa",
        "map_help": "Fai clic sulla mappa per vedere il meteo del punto.",
        "temperature": "Temperatura",
        "location": "Località",
        "minimum": "Minima",
        "maximum": "Massima",
        "precipitation": "Precipitazioni (mm)",
        "weather_code": "Codice meteo",
        "error": "Errore",
        "humidity": "Umidità",
        "wind": "Vento",
        "condition": "Condizione",
        "no_alert": "Nessuna allerta significativa per pioggia o neve nelle prossime ore.",
        "today_report": "Previsioni meteo per oggi",
        "today": "OGGI",
        "tomorrow_report": "Previsioni meteo per domani",
        "tomorrow": "DOMANI",
        "temperature_range": "Intervallo di temperatura",
        "precipitation_chance": "Probabilità di precipitazioni",
        "report_location_hint": "Il rapporto usa la località selezionata. Cerca un'altra città o scegline una sulla mappa per cambiarla.",
        "report_delivery_hint": "Il rapporto è visibile quando l'app è aperta; non vengono inviate notifiche quando è chiusa.",
        "best_hours": "Orario migliore per uscire",
        "outdoor_advice": "Io uscirei tra le {hours}. Probabilità di pioggia circa {rain}%, vento fino a {wind} km/h. Dai comunque un'occhiata alle ultime previsioni prima di partire.",
        "caution_advice": "Non sembra esserci una fascia molto favorevole; {hours} pare la più tranquilla. Pioggia circa {rain}%, vento fino a {wind} km/h. Tieni il programma flessibile e controlla le previsioni prima di uscire.",
        "umbrella_tip": " Porterei un ombrello.",
        "wind_tip": " Fai attenzione al vento nelle zone esposte.",
        "cold_tip": " Vestiti a strati per stare al caldo.",
        "heat_tip": " Porta dell'acqua e fai pause all'ombra.",
        "mild_tip": " Il tempo sembra abbastanza adatto per stare all'aperto.",
        "advice_unavailable": "Le previsioni orarie non sono disponibili, quindi non posso indicare con affidabilità l'orario migliore.",
        "voice_call": "Chiama",
        "voice_assistant_title": "Assistente Vocale Atmos",
        "voice_assistant_sub": "74 lingue · Parla o ascolta",
        "voice_listen": "Ascolta",
        "voice_stop": "Ferma",
        "voice_hangup": "Chiudi",
        "voice_mute": "Muto",
        "voice_unmute": "Attiva",
        "voice_muted": "Microfono disattivato",
        "voice_replay": "Ripeti",
        "voice_listening": "In ascolto...",
        "voice_thinking": "Controllo...",
        "voice_speaking": "Parlo...",
        "voice_tap_speak": "Tocca per parlare",
        "voice_mic_blocked": "Microfono non disponibile",
        "voice_greeting": "Ciao! Sono Atmos, il tuo assistente vocale meteo. Posso dirti il meteo di {sehir} oppure puoi chiedere un'altra città. Ti ascolto.",
        "voice_no_speech": "Non ti ho sentito, puoi ripetere?",
        "voice_mic_error": "Il microfono è bloccato. Consenti l'accesso o usa la registrazione vocale qui sotto.",
        "voice_unsupported": "Questo browser non supporta il riconoscimento vocale in diretta. Usa la registrazione vocale qui sotto.",
        "voice_fallback_title": "Chiedi con un messaggio vocale (alternativa)",
        "voice_fallback_help": "Se la chiamata diretta non funziona, registra la domanda qui e l'assistente risponderà a voce.",
        "voice_city_not_found": "Mi dispiace, non ho trovato {sehir}. Puoi ripetere il nome della città?",
        "voice_busy": "Il servizio AI è occupato ora, ti leggo subito il riepilogo meteo.",
        "geo_button": "Usa la mia posizione",
        "geo_error": "Impossibile rilevare la posizione. Controlla i permessi del browser.",
        "empty_suggestions": "Nessuna località trovata",
        "sunrise": "Alba",
        "sunset": "Tramonto",
        "visibility": "Visibilità / Nubi",
        "cloud_cover": "Nubi",
        "dew_point": "Punto di rugiada",
        "wind_gust": "Raffiche",
        "compare_add_placeholder": "Aggiungi una città (es. Roma)",
        "compare_add_button": "Aggiungi",
        "compare_add_error": "Impossibile trovare '{sehir}'. Prova un altro nome.",
        "text_ask_title": "Chiedi per iscritto (alternativa alla voce)",
        "text_ask_placeholder": "Es: Mi serve l'ombrello domani? o Com'è il meteo a Milano?",
        "text_ask_button": "Chiedi",
        "footer_disclaimer": "Atmos mostra previsioni da Open-Meteo, MET Norway e OpenStreetMap / OSRM. I valori sono stime modellistiche.",
        "map_layer_satellite": "Satellite",
        "map_layer_dark": "Scura",
        "map_layer_street": "Strade",
        "fallback_tag": "riserva",
    },
}

# --- YARDIMCI FONKSİYONLAR ---
_ARAPCA_HARF_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF]")
_ARAPCA_VARYANT_TABLOSU = str.maketrans({
    "أ": "ا",
    "إ": "ا",
    "آ": "ا",
    "ٱ": "ا",
    "ى": "ي",
    "ة": "ه",
    "ؤ": "و",
    "ئ": "ي",
    "ک": "ك",
    "ی": "ي",
    "\u0640": "",
})


def _html_temizle(html: str) -> str:
    return "\n".join(line.strip() for line in html.splitlines() if line.strip())


def _metin_arapca_mi(metin: str) -> bool:
    return bool(_ARAPCA_HARF_RE.search(metin or ""))


def _metin_normalize(metin: str) -> str:
    if not metin:
        return ""
    tr_map = str.maketrans("çğıöşüÇĞİÖŞÜ", "cgiosuCGIOSU")
    temiz = str(metin).strip().translate(tr_map).lower()
    temiz = unicodedata.normalize("NFKD", temiz)
    temiz = "".join(ch for ch in temiz if unicodedata.category(ch) != "Mn")
    temiz = temiz.translate(_ARAPCA_VARYANT_TABLOSU)
    temiz = re.sub(r"[^\w\s]", " ", temiz)
    return " ".join(temiz.split())


def _ar_al_kirp(norm: str) -> str:
    if len(norm) > 3 and norm.startswith("ال"):
        return norm[2:]
    return norm


def _metin_eslesir_mi(sorgu_norm: str, aday_norm: str) -> bool:
    if not sorgu_norm or not aday_norm:
        return False
    if sorgu_norm == aday_norm:
        return True
    return _ar_al_kirp(sorgu_norm) == _ar_al_kirp(aday_norm)


def _metin_baslar_mi(sorgu_norm: str, aday_norm: str) -> bool:
    if not sorgu_norm or not aday_norm:
        return False
    if aday_norm.startswith(sorgu_norm):
        return True
    s_k = _ar_al_kirp(sorgu_norm)
    a_k = _ar_al_kirp(aday_norm)
    return bool(s_k and a_k.startswith(s_k))

def _konum_etiketi_olustur(item: dict) -> str:
    parcalar = [item.get("name", "")]
    for alan in ("admin1", "country"):
        deger = item.get(alan)
        if deger and deger not in parcalar:
            parcalar.append(deger)
    return ", ".join([p for p in parcalar if p])

def _konum_anahtari(konum: dict) -> tuple:
    return (
        round(float(konum["latitude"]), 3),
        round(float(konum["longitude"]), 3),
    )

def _konumu_listeye_ekle(konum: dict, liste: list, limit: int) -> list:
    anahtar = _konum_anahtari(konum)
    temiz_liste = [kayit for kayit in liste if _konum_anahtari(kayit) != anahtar]
    temiz_liste.insert(0, dict(konum))
    return temiz_liste[:limit]

@st.cache_data(ttl=86400, show_spinner=False)
def _harita_konum_adini_bul(enlem: float, boylam: float, dil: str) -> dict:
    global _NOMINATIM_LAST_REQUEST
    url = "https://nominatim.openstreetmap.org/reverse"
    try:
        with _NOMINATIM_LOCK:
            bekleme = 1.0 - (time.monotonic() - _NOMINATIM_LAST_REQUEST)
            if bekleme > 0:
                time.sleep(bekleme)
            _NOMINATIM_LAST_REQUEST = time.monotonic()
            yanit = requests.get(
                url,
                params={
                    "format": "jsonv2",
                    "lat": enlem,
                    "lon": boylam,
                    "zoom": 10,
                    "addressdetails": 1,
                },
                headers={
                    "User-Agent": "Atmos-weather-app/1.0",
                    "Accept-Language": dil,
                },
                timeout=8,
            )
        yanit.raise_for_status()
        address = yanit.json().get("address", {})
    except (requests.RequestException, ValueError):
        return {}

    yerlesim = next((
        address.get(key)
        for key in ("city", "town", "village", "municipality", "suburb", "county", "state")
        if address.get(key)
    ), None)
    if not yerlesim:
        return {}

    bolge = address.get("state") or address.get("county")
    ulke = address.get("country")
    etiket = ", ".join(dict.fromkeys(value for value in (yerlesim, bolge, ulke) if value))
    return {
        "name": yerlesim,
        "etiket": etiket,
        "country_code": (address.get("country_code") or "").upper(),
    }

_BASLANGIC_KONUM_ONERILERI = [
    ("Adana", "Adana", "Türkiye", "TR", 36.9914, 35.3308),
    ("Artvin", "Artvin", "Türkiye", "TR", 41.1828, 41.8183),
    ("Ankara", "Ankara", "Türkiye", "TR", 39.9334, 32.8597),
    ("Antalya", "Antalya", "Türkiye", "TR", 36.8969, 30.7133),
    ("Avrupa", "Temsili merkez", "Avrupa", "", 50.0755, 14.4378),
    ("Azerbaycan", "Bakü", "Azerbaycan", "AZ", 40.4093, 49.8671),
    ("Almanya", "Berlin", "Almanya", "DE", 52.52, 13.405),
    ("Avustralya", "Canberra", "Avustralya", "AU", -35.2809, 149.13),
    ("Berlin", "Berlin", "Almanya", "DE", 52.52, 13.405),
    ("Bursa", "Bursa", "Türkiye", "TR", 40.1885, 29.061),
    ("Diyarbakır", "Diyarbakır", "Türkiye", "TR", 37.9144, 40.2306),
    ("Edirne", "Edirne", "Türkiye", "TR", 41.6771, 26.5557),
    ("Erzurum", "Erzurum", "Türkiye", "TR", 39.9055, 41.2658),
    ("Gaziantep", "Gaziantep", "Türkiye", "TR", 37.0662, 37.3833),
    ("İstanbul", "İstanbul", "Türkiye", "TR", 41.0082, 28.9784),
    ("İzmir", "İzmir", "Türkiye", "TR", 38.4237, 27.1428),
    ("Kiruna", "Norrbotten", "İsveç", "SE", 67.8558, 20.2253),
    ("Konya", "Konya", "Türkiye", "TR", 37.8746, 32.4932),
    ("Moskova", "Moskova", "Rusya", "RU", 55.7558, 37.6173),
    ("Norveç", "Oslo", "Norveç", "NO", 59.9139, 10.7522),
    ("Oslo", "Oslo", "Norveç", "NO", 59.9139, 10.7522),
    ("Paris", "Île-de-France", "Fransa", "FR", 48.8566, 2.3522),
    ("Rovaniemi", "Lapland", "Finlandiya", "FI", 66.5039, 25.7294),
    ("Stockholm", "Stockholm", "İsveç", "SE", 59.3293, 18.0686),
    ("Tokyo", "Tokyo", "Japonya", "JP", 35.6762, 139.6503),
    ("Van", "Van", "Türkiye", "TR", 38.4891, 43.4089),
]

_ARAPCA_KONUM_ONERILERI = [
    ("إسطنبول", "إسطنبول", "تركيا", "TR", 41.0082, 28.9784, "Europe/Istanbul"),
    ("أنقرة", "أنقرة", "تركيا", "TR", 39.9334, 32.8597, "Europe/Istanbul"),
    ("إزمير", "إزمير", "تركيا", "TR", 38.4237, 27.1428, "Europe/Istanbul"),
    ("أنطاليا", "أنطاليا", "تركيا", "TR", 36.8969, 30.7133, "Europe/Istanbul"),
    ("بورصة", "بورصة", "تركيا", "TR", 40.1885, 29.0610, "Europe/Istanbul"),
    ("أضنة", "أضنة", "تركيا", "TR", 36.9914, 35.3308, "Europe/Istanbul"),
    ("غازي عنتاب", "غازي عنتاب", "تركيا", "TR", 37.0662, 37.3833, "Europe/Istanbul"),
    ("ديار بكر", "ديار بكر", "تركيا", "TR", 37.9144, 40.2306, "Europe/Istanbul"),
    ("الرياض", "الرياض", "السعودية", "SA", 24.7136, 46.6753, "Asia/Riyadh"),
    ("جدة", "مكة المكرمة", "السعودية", "SA", 21.4858, 39.1925, "Asia/Riyadh"),
    ("مكة", "مكة المكرمة", "السعودية", "SA", 21.3891, 39.8579, "Asia/Riyadh"),
    ("المدينة المنورة", "المدينة المنورة", "السعودية", "SA", 24.5247, 39.5692, "Asia/Riyadh"),
    ("الدمام", "المنطقة الشرقية", "السعودية", "SA", 26.4207, 50.0888, "Asia/Riyadh"),
    ("دبي", "دبي", "الإمارات", "AE", 25.2048, 55.2708, "Asia/Dubai"),
    ("أبوظبي", "أبوظبي", "الإمارات", "AE", 24.4539, 54.3773, "Asia/Dubai"),
    ("الشارقة", "الشارقة", "الإمارات", "AE", 25.3463, 55.4209, "Asia/Dubai"),
    ("الدوحة", "الدوحة", "قطر", "QA", 25.2854, 51.5310, "Asia/Qatar"),
    ("الكويت", "العاصمة", "الكويت", "KW", 29.3759, 47.9774, "Asia/Kuwait"),
    ("المنامة", "العاصمة", "البحرين", "BH", 26.2285, 50.5860, "Asia/Bahrain"),
    ("مسقط", "مسقط", "عُمان", "OM", 23.5880, 58.3829, "Asia/Muscat"),
    ("القاهرة", "القاهرة", "مصر", "EG", 30.0444, 31.2357, "Africa/Cairo"),
    ("الإسكندرية", "الإسكندرية", "مصر", "EG", 31.2001, 29.9187, "Africa/Cairo"),
    ("دمشق", "دمشق", "سوريا", "SY", 33.5138, 36.2765, "Asia/Damascus"),
    ("حلب", "حلب", "سوريا", "SY", 36.2021, 37.1343, "Asia/Damascus"),
    ("حمص", "حمص", "سوريا", "SY", 34.7324, 36.7137, "Asia/Damascus"),
    ("اللاذقية", "اللاذقية", "سوريا", "SY", 35.5317, 35.7901, "Asia/Damascus"),
    ("بغداد", "بغداد", "العراق", "IQ", 33.3152, 44.3661, "Asia/Baghdad"),
    ("أربيل", "أربيل", "العراق", "IQ", 36.1911, 44.0092, "Asia/Baghdad"),
    ("البصرة", "البصرة", "العراق", "IQ", 30.5085, 47.7804, "Asia/Baghdad"),
    ("عمان", "عمان", "الأردن", "JO", 31.9454, 35.9284, "Asia/Amman"),
    ("إربد", "إربد", "الأردن", "JO", 32.5568, 35.8469, "Asia/Amman"),
    ("بيروت", "بيروت", "لبنان", "LB", 33.8938, 35.5018, "Asia/Beirut"),
    ("طرابلس", "طرابلس", "ليبيا", "LY", 32.8872, 13.1913, "Africa/Tripoli"),
    ("القدس", "القدس", "فلسطين", "PS", 31.7683, 35.2137, "Asia/Jerusalem"),
    ("غزة", "غزة", "فلسطين", "PS", 31.5017, 34.4668, "Asia/Gaza"),
    ("صنعاء", "صنعاء", "اليمن", "YE", 15.3694, 44.1910, "Asia/Aden"),
    ("تونس", "تونس", "تونس", "TN", 36.8065, 10.1815, "Africa/Tunis"),
    ("الجزائر", "الجزائر", "الجزائر", "DZ", 36.7538, 3.0588, "Africa/Algiers"),
    ("الرباط", "الرباط", "المغرب", "MA", 34.0209, -6.8416, "Africa/Casablanca"),
    ("الدار البيضاء", "الدار البيضاء", "المغرب", "MA", 33.5731, -7.5898, "Africa/Casablanca"),
    ("لندن", "إنجلترا", "المملكة المتحدة", "GB", 51.5072, -0.1276, "Europe/London"),
    ("باريس", "إيل دو فرانس", "فرنسا", "FR", 48.8566, 2.3522, "Europe/Paris"),
    ("برلين", "برلين", "ألمانيا", "DE", 52.5200, 13.4050, "Europe/Berlin"),
    ("موسكو", "موسكو", "روسيا", "RU", 55.7558, 37.6173, "Europe/Moscow"),
    ("طوكيو", "طوكيو", "اليابان", "JP", 35.6762, 139.6503, "Asia/Tokyo"),
    ("نيويورك", "نيويورك", "الولايات المتحدة", "US", 40.7128, -74.0060, "America/New_York"),
]


def _yerel_konum_onerileri(sorgu: str) -> list:
    norm = _metin_normalize(sorgu)
    if not norm:
        return []
    oneriler = []
    for ad, bolge, ulke, ulke_kodu, enlem, boylam in _BASLANGIC_KONUM_ONERILERI:
        if not _metin_baslar_mi(norm, _metin_normalize(ad)):
            continue
        oneriler.append({
            "name": ad,
            "admin1": bolge,
            "country": ulke,
            "country_code": ulke_kodu,
            "latitude": enlem,
            "longitude": boylam,
            "elevation": 0,
            "etiket": f"{ad} ({bolge})" if ad != bolge else f"{ad}, {ulke}",
            "population": 0,
        })
    for ad, bolge, ulke, ulke_kodu, enlem, boylam, tz_name in _ARAPCA_KONUM_ONERILERI:
        if not _metin_baslar_mi(norm, _metin_normalize(ad)):
            continue
        oneriler.append({
            "name": ad,
            "admin1": bolge,
            "country": ulke,
            "country_code": ulke_kodu,
            "latitude": enlem,
            "longitude": boylam,
            "elevation": 0,
            "timezone": tz_name,
            "etiket": f"{ad}، {ulke}" if ad == bolge else f"{ad}، {bolge}، {ulke}",
            "population": 0,
        })
    return oneriler


@st.cache_data(ttl=3600, show_spinner=False)
def _nominatim_konum_ara(sorgu: str, api_dil: str = "tr") -> list:
    global _NOMINATIM_LAST_REQUEST
    temiz = (sorgu or "").strip()
    if not temiz:
        return []
    accept_lang = f"ar,{api_dil},en" if _metin_arapca_mi(temiz) else f"{api_dil},en"
    url = "https://nominatim.openstreetmap.org/search"
    try:
        with _NOMINATIM_LOCK:
            bekleme = 1.0 - (time.monotonic() - _NOMINATIM_LAST_REQUEST)
            if bekleme > 0:
                time.sleep(bekleme)
            _NOMINATIM_LAST_REQUEST = time.monotonic()
            yanit = requests.get(
                url,
                params={
                    "format": "jsonv2",
                    "q": temiz,
                    "limit": 6,
                    "addressdetails": 1,
                },
                headers={
                    "User-Agent": "Atmos-weather-app/1.0 github.com/rawaddrawad2005/atmos-aii",
                    "Accept-Language": accept_lang,
                },
                timeout=8,
            )
        yanit.raise_for_status()
        sonuclar = yanit.json()
    except (requests.RequestException, ValueError):
        return []

    bulunan = []
    gorulen = set()
    for item in sonuclar if isinstance(sonuclar, list) else []:
        try:
            lat = float(item["lat"])
            lon = float(item["lon"])
        except (KeyError, TypeError, ValueError):
            continue
        anahtar = (round(lat, 2), round(lon, 2))
        if anahtar in gorulen:
            continue
        gorulen.add(anahtar)
        addr = item.get("address") or {}
        ad = (
            addr.get("city")
            or addr.get("town")
            or addr.get("village")
            or addr.get("municipality")
            or addr.get("state")
            or item.get("name")
            or str(item.get("display_name", "")).split(",")[0].strip()
        )
        bolge = addr.get("state") or addr.get("county") or ""
        ulke = addr.get("country") or ""
        parcalar = list(dict.fromkeys(p for p in (ad, bolge, ulke) if p))
        bulunan.append({
            "name": ad,
            "admin1": bolge,
            "country": ulke,
            "country_code": (addr.get("country_code") or "").upper(),
            "latitude": lat,
            "longitude": lon,
            "elevation": 0,
            "etiket": ", ".join(parcalar),
            "population": int(float(item.get("importance") or 0) * 100000),
        })
    return bulunan


@st.cache_data(ttl=3600, show_spinner=False)
def _konum_onerileri(sorgu: str, api_dil: str = "tr") -> list:
    sorgu = (sorgu or "").strip()
    if not sorgu:
        return []

    arapca = _metin_arapca_mi(sorgu)
    oneriler = _yerel_konum_onerileri(sorgu)
    if len(sorgu) >= 2:
        diller = list(dict.fromkeys(["ar", api_dil] if arapca else [api_dil]))
        for dil_kodu in diller:
            url = (
                "https://geocoding-api.open-meteo.com/v1/search"
                f"?name={urllib.parse.quote(sorgu)}&count=12&language={dil_kodu}&format=json"
            )
            try:
                cevap = requests.get(url, headers={"User-Agent": "Atmos/1.0"}, timeout=6)
                cevap.raise_for_status()
                for item in (cevap.json().get("results") or []):
                    item["etiket"] = _konum_etiketi_olustur(item)
                    oneriler.append(item)
            except requests.RequestException:
                continue
            if len(oneriler) >= 6:
                break

        if len(oneriler) < 3:
            oneriler.extend(_nominatim_konum_ara(sorgu, "ar" if arapca else api_dil))

    gorulen = set()
    benzersiz = []
    for item in oneriler:
        anahtar = (
            round(float(item.get("latitude", 0.0)), 2),
            round(float(item.get("longitude", 0.0)), 2),
        )
        if anahtar in gorulen:
            continue
        gorulen.add(anahtar)
        benzersiz.append(item)

    norm = _metin_normalize(sorgu)
    return sorted(
        benzersiz,
        key=lambda item: (
            not _metin_baslar_mi(norm, _metin_normalize(item.get("name", ""))),
            -(item.get("population") or 0),
        ),
    )[:8]


@st.cache_data(ttl=3600, show_spinner=False)
def _strict_konum_bul(sehir: str, api_dil: str = "tr") -> list:
    sehir = (sehir or "").strip()
    if not sehir:
        return []

    arapca = _metin_arapca_mi(sehir)
    norm = _metin_normalize(sehir)
    diller_to_check = (
        list(dict.fromkeys(["ar", api_dil, "en", "tr"]))
        if arapca
        else list(dict.fromkeys([api_dil, "tr", "en"]))
    )
    exact_matches = []
    alias_matches = []
    gorulen_exact = set()
    gorulen_alias = set()

    for yer in _yerel_konum_onerileri(sehir):
        if _metin_eslesir_mi(norm, _metin_normalize(yer.get("name", ""))):
            anahtar = (round(float(yer["latitude"]), 2), round(float(yer["longitude"]), 2))
            if anahtar not in gorulen_exact:
                gorulen_exact.add(anahtar)
                exact_matches.append(dict(yer))

    for dil_kodu in diller_to_check:
        url = (
            f"https://geocoding-api.open-meteo.com/v1/search"
            f"?name={urllib.parse.quote(sehir)}&count=25&language={dil_kodu}&format=json"
        )
        try:
            cevap = requests.get(url, headers={"User-Agent": "Atmos/1.0"}, timeout=6).json()
        except Exception:
            continue

        for item in (cevap.get("results") or []):
            kopya = dict(item)
            kopya["etiket"] = _konum_etiketi_olustur(item)
            anahtar = (
                round(float(item.get("latitude", 0.0)), 2),
                round(float(item.get("longitude", 0.0)), 2),
            )
            ad_norm = _metin_normalize(item.get("name", ""))
            admin1_norm = _metin_normalize(item.get("admin1", ""))
            if _metin_eslesir_mi(norm, ad_norm) or _metin_eslesir_mi(norm, admin1_norm):
                if anahtar not in gorulen_exact:
                    gorulen_exact.add(anahtar)
                    exact_matches.append(kopya)
            elif anahtar not in gorulen_alias:
                gorulen_alias.add(anahtar)
                alias_matches.append(kopya)

    if exact_matches:
        return sorted(exact_matches, key=lambda x: -(x.get("population") or 0))
    if alias_matches:
        return sorted(alias_matches, key=lambda x: -(x.get("population") or 0))[:5]
    return _nominatim_konum_ara(sehir, "ar" if arapca else api_dil)


@st.cache_data(ttl=3600, show_spinner=False)
def _yol_rotasi_al(baslangic_enlem: float, baslangic_boylam: float, varis_enlem: float, varis_boylam: float) -> dict:
    koordinatlar = f"{baslangic_boylam},{baslangic_enlem};{varis_boylam},{varis_enlem}"
    url = f"https://router.project-osrm.org/route/v1/driving/{koordinatlar}?overview=full&geometries=geojson&steps=false"
    response = requests.get(
        url,
        headers={"User-Agent": "Atmos/1.0"},
        timeout=12,
    )
    response.raise_for_status()
    payload = response.json()
    rotalar = payload.get("routes") or []
    if payload.get("code") != "Ok" or not rotalar:
        raise ValueError("A road route could not be found for these locations.")

    rota = rotalar[0]
    geometri = rota.get("geometry", {}).get("coordinates", [])
    if len(geometri) < 2:
        raise ValueError("The route provider returned no usable route geometry.")
    return {
        "distance_km": float(rota["distance"]) / 1000,
        "duration_seconds": int(rota["duration"]),
        "coordinates": geometri,
    }


def _rota_konum_adaylari_bul(sorgu: str, api_dil: str) -> list:
    bolumler = [bolum.strip() for bolum in sorgu.split(",") if bolum.strip()]
    if not bolumler:
        return []
    sehir_norm = _metin_normalize(bolumler[0])
    niteleyici = _metin_normalize(" ".join(bolumler[1:]))
    sakarya_merkezi = (
        sehir_norm == "sakarya"
        and (
            not niteleyici
            or "turkiye" in niteleyici
            or "turkey" in niteleyici
            or niteleyici == "sakarya"
        )
    )
    arama_sehri = "Adapazarı" if sakarya_merkezi else bolumler[0]
    adaylar = _strict_konum_bul(arama_sehri, api_dil)
    if sakarya_merkezi:
        adaylar = [
            aday for aday in adaylar
            if _metin_normalize(aday.get("admin1", "")) == "sakarya"
        ]
    if len(bolumler) == 1:
        return adaylar

    uygunlar = [
        aday for aday in adaylar
        if niteleyici in _metin_normalize(
            " ".join((aday.get("admin1", ""), aday.get("admin2", ""), aday.get("country", "")))
        )
    ]
    return uygunlar


def _rota_ornek_noktalari(koordinatlar: list) -> tuple:
    noktalar = [(float(lon), float(lat)) for lon, lat in koordinatlar]
    if len(noktalar) < 2:
        raise ValueError("The route needs at least two coordinates.")

    yaricap_km = 6371.0
    toplam_mesafeler = [0.0]
    for (lon1, lat1), (lon2, lat2) in zip(noktalar, noktalar[1:]):
        lat_farki = math.radians(lat2 - lat1)
        lon_farki = math.radians(lon2 - lon1)
        a = (
            math.sin(lat_farki / 2) ** 2
            + math.cos(math.radians(lat1))
            * math.cos(math.radians(lat2))
            * math.sin(lon_farki / 2) ** 2
        )
        a = min(1.0, max(0.0, a))
        toplam_mesafeler.append(
            toplam_mesafeler[-1] + 2 * yaricap_km * math.asin(math.sqrt(a))
        )

    toplam_mesafe = toplam_mesafeler[-1]
    if toplam_mesafe <= 0:
        raise ValueError("The route has no measurable distance.")
    ornekler = []
    for oran in (0.0, 1 / 3, 2 / 3, 1.0):
        hedef_mesafe = toplam_mesafe * oran
        sonraki = next(
            (i for i, mesafe in enumerate(toplam_mesafeler) if mesafe >= hedef_mesafe),
            len(noktalar) - 1,
        )
        onceki = max(0, sonraki - 1)
        aralik = toplam_mesafeler[sonraki] - toplam_mesafeler[onceki]
        pay = 0.0 if aralik == 0 else (hedef_mesafe - toplam_mesafeler[onceki]) / aralik
        lon = noktalar[onceki][0] + (noktalar[sonraki][0] - noktalar[onceki][0]) * pay
        lat = noktalar[onceki][1] + (noktalar[sonraki][1] - noktalar[onceki][1]) * pay
        ornekler.append((oran, lon, lat))
    return tuple(ornekler)


@st.cache_data(ttl=540, show_spinner=False)
def _rota_hava_verilerini_al(
    rota_noktalari: tuple,
    rota_suresi_saniye: int,
    cikis_yerel_iso: str,
    hemen_cik: bool,
    baslangic_zaman_dilimi: str = "UTC",
) -> list:
    open_meteo_error = None
    try:
        enlemler = ",".join(f"{nokta[2]:.5f}" for nokta in rota_noktalari)
        boylamlar = ",".join(f"{nokta[1]:.5f}" for nokta in rota_noktalari)
        url = (
            "https://api.open-meteo.com/v1/forecast"
            f"?latitude={enlemler}&longitude={boylamlar}"
            "&hourly=temperature_2m,precipitation_probability,wind_speed_10m,weather_code"
            "&forecast_days=7&timezone=auto"
        )
        response = requests.get(url, timeout=12)
        response.raise_for_status()
        payload = response.json()
        forecasts = payload if isinstance(payload, list) else [payload]
        if len(forecasts) != len(rota_noktalari):
            raise ValueError("Open-Meteo returned an unexpected number of route locations.")

        if hemen_cik:
            cikis_utc = datetime.now(timezone.utc)
        else:
            cikis_yerel = datetime.fromisoformat(cikis_yerel_iso)
            baslangic_offset = int(forecasts[0].get("utc_offset_seconds", 0))
            cikis_yerel = cikis_yerel.replace(
                tzinfo=timezone(timedelta(seconds=baslangic_offset))
            )
            cikis_utc = cikis_yerel.astimezone(timezone.utc)

        sonuc = []
        for nokta, forecast in zip(rota_noktalari, forecasts):
            hourly = forecast.get("hourly") or {}
            zamanlar = hourly.get("time") or []
            if not zamanlar:
                raise ValueError("Hourly weather data is unavailable for one route location.")

            eta_utc = cikis_utc + timedelta(seconds=rota_suresi_saniye * nokta[0])
            yerel_offset = int(forecast.get("utc_offset_seconds", 0))
            eta_yerel = (eta_utc + timedelta(seconds=yerel_offset)).replace(tzinfo=None)
            en_yakin = min(
                range(len(zamanlar)),
                key=lambda index: abs(datetime.fromisoformat(zamanlar[index]) - eta_yerel),
            )
            if abs(datetime.fromisoformat(zamanlar[en_yakin]) - eta_yerel) > timedelta(hours=1):
                raise ValueError("The selected departure time is outside the available forecast window.")

            sonuc.append({
                "fraction": nokta[0],
                "latitude": nokta[2],
                "longitude": nokta[1],
                "eta": eta_yerel.strftime("%H:%M"),
                "temperature_c": hourly["temperature_2m"][en_yakin],
                "precipitation_probability": hourly["precipitation_probability"][en_yakin],
                "wind_speed_kmh": hourly["wind_speed_10m"][en_yakin],
                "weather_code": hourly["weather_code"][en_yakin],
                "source": "Open-Meteo",
            })
        return sonuc
    except (requests.RequestException, ValueError, KeyError, IndexError, TypeError) as exc:
        open_meteo_error = exc
        logger.warning("Open-Meteo route forecast failed; trying MET Norway: %s", open_meteo_error)

    try:
        origin_timezone = ZoneInfo(baslangic_zaman_dilimi)
        if hemen_cik:
            cikis_utc = datetime.now(timezone.utc)
        else:
            cikis_yerel = datetime.fromisoformat(cikis_yerel_iso).replace(tzinfo=origin_timezone)
            cikis_utc = cikis_yerel.astimezone(timezone.utc)

        def _rota_noktasi_metno_al(nokta: tuple) -> list:
            url = (
                "https://api.met.no/weatherapi/locationforecast/2.0/compact"
                f"?lat={nokta[2]:.5f}&lon={nokta[1]:.5f}"
            )
            response = requests.get(
                url,
                headers={"User-Agent": "Atmos/1.0 github.com/rawaddrawad2005/atmos-aii"},
                timeout=10,
            )
            response.raise_for_status()
            return response.json().get("properties", {}).get("timeseries", [])

        with ThreadPoolExecutor(max_workers=min(4, len(rota_noktalari))) as executor:
            zaman_serileri = list(executor.map(_rota_noktasi_metno_al, rota_noktalari))

        sonuc = []
        for nokta, zaman_serisi in zip(rota_noktalari, zaman_serileri):
            if not zaman_serisi:
                raise ValueError("MET Norway returned no hourly route forecast.")
            eta_utc = cikis_utc + timedelta(seconds=rota_suresi_saniye * nokta[0])
            satirlar = [
                (datetime.fromisoformat(satir["time"].replace("Z", "+00:00")), satir)
                for satir in zaman_serisi
            ]
            eta_en_yakin, satir = min(
                satirlar,
                key=lambda item: abs(item[0] - eta_utc),
            )
            if abs(eta_en_yakin - eta_utc) > timedelta(hours=1):
                raise ValueError("The selected departure time is outside MET Norway's forecast window.")

            details = satir.get("data", {}).get("instant", {}).get("details", {})
            sonraki = satir.get("data", {}).get("next_1_hours")
            if not sonraki:
                sonraki = satir.get("data", {}).get("next_6_hours", {})
            sembol = (
                sonraki.get("summary", {}).get("symbol_code", "").lower()
                if sonraki else ""
            )
            if "thunder" in sembol:
                weather_code = 95
            elif "snow" in sembol or "sleet" in sembol:
                weather_code = 71
            elif "rain" in sembol or "drizzle" in sembol:
                weather_code = 61
            elif "fog" in sembol:
                weather_code = 45
            elif "cloudy" in sembol or "partly" in sembol:
                weather_code = 2 if "partly" in sembol else 3
            elif "fair" in sembol:
                weather_code = 1
            else:
                weather_code = 0

            precipitation = (
                sonraki.get("details", {}).get("probability_of_precipitation")
                if sonraki else None
            )
            sonuc.append({
                "fraction": nokta[0],
                "latitude": nokta[2],
                "longitude": nokta[1],
                "eta": eta_utc.astimezone(origin_timezone).strftime("%H:%M"),
                "temperature_c": details.get("air_temperature"),
                "precipitation_probability": precipitation,
                "wind_speed_kmh": (
                    round(float(details["wind_speed"]) * 3.6, 1)
                    if details.get("wind_speed") is not None else None
                ),
                "weather_code": weather_code,
                "source": "MET Norway",
            })
        return sonuc
    except (requests.RequestException, ValueError, KeyError, IndexError, TypeError) as met_norway_error:
        logger.error(
            "Both route forecast providers failed. Open-Meteo: %s; MET Norway: %s",
            open_meteo_error,
            met_norway_error,
        )
        raise ValueError("Both Open-Meteo and MET Norway route forecasts failed.") from met_norway_error


def _derece_to_yon(derece: float, dil_adi: str = "Türkçe") -> str:
    if dil_adi == "Türkçe":
        yonler = ["K", "KD", "D", "GD", "G", "GB", "B", "KB"]
    elif dil_adi == "العربية":
        yonler = ["شمال", "ش.شرق", "شرق", "ج.شرق", "جنوب", "ج.غرب", "غرب", "ش.غرب"]
    else:
        yonler = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]
    return f"{round(float(derece))}° {yonler[round(float(derece) / 45) % 8]}"

def _wmo_to_tema(code: int, bulut: float = 0, yagis: float = 0, sicaklik: float = None, kar_yagisi: float = 0) -> str:
    try:
        code = int(code or 0)
    except (TypeError, ValueError):
        code = 0
    try:
        bulut = float(bulut or 0)
    except (TypeError, ValueError):
        bulut = 0
    try:
        yagis = float(yagis or 0)
    except (TypeError, ValueError):
        yagis = 0
    try:
        kar_yagisi = float(kar_yagisi or 0)
    except (TypeError, ValueError):
        kar_yagisi = 0
    try:
        sicaklik = float(sicaklik) if sicaklik is not None else None
    except (TypeError, ValueError):
        sicaklik = None
    # Kar kodları: hafif, orta, yoğun ve sağanak kar
    if code in {71, 73, 75, 77, 85, 86}:
        return "snow"
    # Olculen kar yagisi varsa kar temasini kullan
    if kar_yagisi > 0:
        return "snow"
    # Yağmur, çiseleme, sağanak ve fırtına kodları
    if code in {51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82, 95, 96, 99}:
        if sicaklik is not None and sicaklik <= 1:
            return "snow"
        return "rain"
    # Olculen yagis varsa yagmur temasini kullan
    if yagis > 0:
        if sicaklik is not None and sicaklik <= 1:
            return "snow"
        return "rain"
    # Sis ve bulut kodları
    if code in {1, 2, 3, 45, 48} or bulut >= 35:
        return "cloud"
    return "sun"

def _gunduz_gece_temasi(tema: str, is_day: bool) -> str:
    return "night" if tema == "sun" and not is_day else tema

def _saatlik_uyarilar(saatlik_liste: list, aktif_tema: str = "") -> dict:
    yagmur_kodlari = {51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82, 95, 96, 99}
    kar_kodlari = {71, 73, 75, 77, 85, 86}
    return {
        "rain_now": aktif_tema == "rain",
        "snow_now": aktif_tema == "snow",
        "rain": [
            item["saat"] for item in saatlik_liste[:12]
            if item["weather_code"] in yagmur_kodlari and (item["yagis"] or 0) >= 50
        ],
        "snow": [
            item["saat"] for item in saatlik_liste[:12]
            if item["weather_code"] in kar_kodlari or (item["kar_yagisi"] or 0) > 0
        ],
    }

def _en_iyi_disari_penceresi(saatlik_veri: list) -> dict:
    gunduz = []
    for item in saatlik_veri:
        try:
            saat = datetime.strptime(item["saat"], "%H:%M").hour
        except (KeyError, TypeError, ValueError):
            continue
        if 8 <= saat < 20:
            gunduz.append(item)

    en_iyi = None
    for baslangic in range(max(0, len(gunduz) - 2)):
        pencere = gunduz[baslangic:baslangic + 3]
        if len(pencere) != 3:
            continue
        saatler = [datetime.strptime(item["saat"], "%H:%M") for item in pencere]
        if any((sonra - once).total_seconds() != 3600 for once, sonra in zip(saatler, saatler[1:])):
            continue

        puanlar = []
        for item in pencere:
            yagis = float(item.get("yagis", 0) or 0)
            ruzgar = float(item.get("ruzgar", 0) or 0)
            hissedilen = float(item.get("hissedilen", 0) or 0)
            puan = 4 if yagis <= 10 else 3 if yagis <= 25 else 1 if yagis <= 40 else -1 if yagis <= 60 else -4
            puan += 2 if ruzgar <= 15 else 1 if ruzgar <= 25 else -1 if ruzgar <= 35 else -3
            puan += 2 if 12 <= hissedilen <= 25 else 1 if 7 <= hissedilen < 12 or 25 < hissedilen <= 30 else -2 if hissedilen <= 0 or hissedilen > 35 else 0
            if item.get("tema") == "snow":
                puan -= 3
            elif item.get("tema") == "rain":
                puan -= 2
            puanlar.append(puan)

        ortalama_puan = sum(puanlar) / len(puanlar)
        if en_iyi is None or ortalama_puan > en_iyi["puan"]:
            en_iyi = {
                "baslangic": pencere[0]["saat"],
                "bitis": pencere[-1]["saat"],
                "yagis": round(sum(float(item.get("yagis", 0) or 0) for item in pencere) / len(pencere)),
                "ruzgar": round(max(float(item.get("ruzgar", 0) or 0) for item in pencere)),
                "hissedilen": round(sum(float(item.get("hissedilen", 0) or 0) for item in pencere) / len(pencere)),
                "puan": ortalama_puan,
            }

    if en_iyi is not None:
        en_iyi["uygun"] = en_iyi["puan"] > 0
    return en_iyi

def _tema_etiket_dil(tema: str, dil_paketi: dict) -> str:
    return dil_paketi["durum_detay"].get(tema, dil_paketi["durum"].get(tema, "Açık"))

def _tema_ikon_svg(tema: str, boyut: int = 32) -> str:
    renkler = {"sun": "#d97706", "cloud": "#475569", "rain": "#38bdf8", "snow": "#0284c7"}
    c = renkler.get(tema, "#d97706")
    if tema == "sun":
        return f'<svg width="{boyut}" height="{boyut}" viewBox="0 0 48 48" fill="none"><circle cx="24" cy="24" r="9" fill="{c}"/><g stroke="{c}" stroke-width="3.2" stroke-linecap="round"><path d="M24 4v6M24 38v6M4 24h6M38 24h6M9.9 9.9l4.2 4.2M33.9 33.9l4.2 4.2M9.9 38.1l4.2-4.2M33.9 14.1l4.2-4.2"/></g></svg>'
    if tema == "night":
        return f'<svg width="{boyut}" height="{boyut}" viewBox="0 0 48 48" fill="none"><path d="M36.2 29.5A16.2 16.2 0 0 1 18.5 11.8 17.5 17.5 0 1 0 36.2 29.5Z" fill="#fbbf24"/></svg>'
    if tema == "cloud":
        return f'<svg width="{boyut}" height="{boyut}" viewBox="0 0 48 48" fill="none"><path d="M14 36h22a8 8 0 0 0 0-16 11 11 0 0 0-21-2A9 9 0 0 0 14 36z" fill="{c}"/></svg>'
    if tema == "rain":
        return f'<svg width="{boyut}" height="{boyut}" viewBox="0 0 48 48" fill="none"><path d="M14 30h22a8 8 0 0 0 0-16 11 11 0 0 0-21-2A9 9 0 0 0 14 30z" fill="{c}"/><g stroke="{c}" stroke-width="3" stroke-linecap="round"><path d="M18 36l-2 6M26 36l-2 6M34 36l-2 6"/></g></svg>'
    return f'<svg width="{boyut}" height="{boyut}" viewBox="0 0 48 48" fill="none"><path d="M14 30h22a8 8 0 0 0 0-16 11 11 0 0 0-21-2A9 9 0 0 0 14 30z" fill="{c}"/><g fill="{c}"><circle cx="18" cy="38" r="2.5"/><circle cx="26" cy="41" r="2.5"/><circle cx="34" cy="38" r="2.5"/></g></svg>'

@st.cache_data(ttl=900, show_spinner=False)
def _met_norway_verisi(enlem: float, boylam: float) -> dict:
    url = f"https://api.met.no/weatherapi/locationforecast/2.0/compact?lat={enlem}&lon={boylam}"
    try:
        yanit = requests.get(
            url,
            headers={"User-Agent": "Atmos/1.0"},
            timeout=8
        )
        yanit.raise_for_status()
        veri = yanit.json()
        zamanlar = veri.get("properties", {}).get("timeseries", [])
        if not zamanlar:
            return {"kaynak": "MET Norway", "durum": "Veri yok"}

        anlik = zamanlar[0].get("data", {}).get("instant", {}).get("details", {})
        sonraki = zamanlar[0].get("data", {}).get("next_1_hours", {})
        sembol = sonraki.get("summary", {}).get("symbol_code", "")
        return {
            "kaynak": "MET Norway",
            "durum": "Resmi Norveç hava tahmini",
            "sicaklik": anlik.get("air_temperature"),
            "nem": anlik.get("relative_humidity"),
            "ruzgar": anlik.get("wind_speed"),
            "sembol": sembol
        }
    except Exception as exc:
        return {
            "kaynak": "MET Norway",
            "durum": f"Baglanti hatasi: {exc}"
        }

@st.cache_data(ttl=540, show_spinner=False)
def _global_ecmwf_carpraz_kontrol(enlem: float, boylam: float) -> dict:
    url = (
        "https://api.open-meteo.com/v1/forecast"
        f"?latitude={enlem}&longitude={boylam}"
        "&current=temperature_2m,apparent_temperature,precipitation,weather_code,cloud_cover,"
        "wind_speed_10m&models=ecmwf_ifs025&timezone=auto"
    )
    try:
        yanit = requests.get(url, timeout=8)
        yanit.raise_for_status()
        cur = yanit.json().get("current", {})
        if not cur:
            return {"kaynak": "ECMWF IFS", "durum": "Veri yok"}
        return {
            "kaynak": "ECMWF IFS",
            "durum": "Global model tahmini",
            "sicaklik": cur.get("temperature_2m"),
            "hissedilen": cur.get("apparent_temperature"),
            "yagis": cur.get("precipitation"),
            "weather_code": cur.get("weather_code"),
            "bulut": cur.get("cloud_cover"),
            "ruzgar": cur.get("wind_speed_10m")
        }
    except Exception as exc:
        return {
            "kaynak": "ECMWF IFS",
            "durum": f"Baglanti hatasi: {exc}"
        }
@st.cache_data(ttl=1800, show_spinner=False)
def _met_norway_yedek_veri(enlem, boylam, tz_name: str = ""):
    headers = {"User-Agent": "Atmos/1.0 github.com/rawaddrawad2005/atmos-aii"}
    payload = None
    for endpoint in ("complete", "compact"):
        url = f"https://api.met.no/weatherapi/locationforecast/2.0/{endpoint}?lat={float(enlem):.4f}&lon={float(boylam):.4f}"
        try:
            r = requests.get(url, headers=headers, timeout=10)
            r.raise_for_status()
            payload = r.json()
            break
        except (requests.RequestException, ValueError):
            continue
    if not payload:
        raise ValueError("MET Norway locationforecast endpoints did not respond.")
    ts = payload["properties"]["timeseries"]

    local_tz = None
    if tz_name:
        try:
            local_tz = ZoneInfo(tz_name)
        except Exception:
            local_tz = None
    if local_tz is None:
        offset_hours = max(-12, min(14, round(float(boylam) / 15.0)))
        local_tz = timezone(timedelta(hours=offset_hours))

    def _wmo(sym):
        s = (sym or "").lower()
        if "thunder" in s:
            return 95
        if "snow" in s or "sleet" in s:
            return 71
        if "rain" in s or "drizzle" in s:
            return 61
        if "fog" in s:
            return 45
        if "cloudy" in s or "partly" in s:
            return 3 if "partly" not in s else 2
        if "fair" in s:
            return 1
        return 0

    def _to_local(iso_str: str) -> datetime:
        return datetime.fromisoformat(iso_str.replace("Z", "+00:00")).astimezone(local_tz)

    def _is_day_for(local_dt: datetime, sym_code: str) -> int:
        s = (sym_code or "").lower()
        if "_night" in s or "night" in s:
            return 0
        if "_day" in s or "day" in s:
            return 1
        return 1 if 6 <= local_dt.hour < 18 else 0

    def _pop_for(next_block: dict, precip_mm: float, sym_code: str) -> int:
        details = (next_block or {}).get("details", {})
        raw_pop = details.get("probability_of_precipitation")
        if raw_pop is not None:
            return max(0, min(100, round(float(raw_pop))))
        s = (sym_code or "").lower()
        if precip_mm >= 1.0:
            return 75
        if precip_mm >= 0.2:
            return 45
        if precip_mm > 0:
            return 25
        if any(k in s for k in ("rain", "snow", "sleet", "drizzle", "thunder")):
            return 20
        return 0

    def _non_precip_code(codes: list) -> int:
        non_precip = [c for c in codes if c < 51]
        if non_precip:
            return max(non_precip)
        return 3

    ilk = ts[0]["data"]
    det = ilk["instant"]["details"]
    n1_0 = ilk.get("next_1_hours") or ilk.get("next_6_hours") or {}
    sym0 = n1_0.get("summary", {}).get("symbol_code", "clearsky")
    wmo0 = _wmo(sym0)
    local_dt0 = _to_local(ts[0]["time"])
    precip0 = float(n1_0.get("details", {}).get("precipitation_amount") or 0.0)
    if wmo0 >= 51 and precip0 <= 0.0:
        wmo0 = 3

    times, temps, app_temps, winds, gusts, pops, precips, codes, hums, clouds, is_days = (
        [], [], [], [], [], [], [], [], [], [], []
    )
    gun_map = {}
    for row in ts[:24 * 7]:
        local_dt = _to_local(row["time"])
        t = local_dt.strftime("%Y-%m-%dT%H:%M")
        d = row["data"]["instant"]["details"]
        n1 = row["data"].get("next_1_hours") or row["data"].get("next_6_hours") or {}
        sym = n1.get("summary", {}).get("symbol_code", "clearsky")
        temp = d.get("air_temperature", 0)
        wind = round((d.get("wind_speed") or 0) * 3.6, 1)
        gust = round(float(d["wind_speed_of_gust"]) * 3.6, 1) if d.get("wind_speed_of_gust") is not None else None
        hum = d.get("relative_humidity", 50)
        cloud = d.get("cloud_area_fraction", 0)
        precip_mm = float(n1.get("details", {}).get("precipitation_amount") or 0.0)
        pop = _pop_for(n1, precip_mm, sym)
        code = _wmo(sym)
        if code >= 51 and precip_mm == 0.0 and pop == 0:
            code = 3
        is_day_val = _is_day_for(local_dt, sym)

        times.append(t)
        temps.append(temp)
        app_temps.append(temp)
        winds.append(wind)
        gusts.append(gust)
        pops.append(pop)
        precips.append(precip_mm)
        codes.append(code)
        hums.append(hum)
        clouds.append(cloud)
        is_days.append(is_day_val)

        gun = t[:10]
        if gun not in gun_map:
            gun_map[gun] = {"temps": [], "codes": [], "pops": [], "precips": [], "winds": []}
        gun_map[gun]["temps"].append(temp)
        gun_map[gun]["codes"].append(code)
        gun_map[gun]["pops"].append(pop)
        gun_map[gun]["precips"].append(precip_mm)
        gun_map[gun]["winds"].append(wind)

    gun_keys = list(gun_map.keys())[:7]
    gun_codes = []
    gun_pops = []
    gun_precips = []
    for g in gun_keys:
        p_sum = round(sum(gun_map[g]["precips"]), 1)
        p_max = max(gun_map[g]["pops"]) if gun_map[g]["pops"] else 0
        c_list = gun_map[g]["codes"]
        if p_sum >= 0.2 or p_max >= 30:
            g_code = max(c_list)
        else:
            g_code = _non_precip_code(c_list)
        gun_codes.append(g_code)
        gun_pops.append(p_max)
        gun_precips.append(p_sum)

    uv_fallback = det.get("ultraviolet_index_clear_sky")
    return {
        "uv_fallback": uv_fallback,
        "current": {
            "time": local_dt0.strftime("%Y-%m-%dT%H:%M"),
            "temperature_2m": det.get("air_temperature", 0),
            "apparent_temperature": det.get("air_temperature", 0),
            "relative_humidity_2m": det.get("relative_humidity", 50),
            "dew_point_2m": det.get("dew_point_temperature"),
            "cloud_cover": det.get("cloud_area_fraction", 0),
            "precipitation": precip0,
            "wind_speed_10m": round((det.get("wind_speed") or 0) * 3.6, 1),
            "wind_gusts_10m": (
                round(float(det["wind_speed_of_gust"]) * 3.6, 1)
                if det.get("wind_speed_of_gust") is not None else None
            ),
            "wind_direction_10m": det.get("wind_from_direction", 0),
            "weather_code": wmo0,
            "is_day": _is_day_for(local_dt0, sym0),
            "pressure_msl": det.get("air_pressure_at_sea_level", 1013),
        },
        "hourly": {
            "time": times,
            "temperature_2m": temps,
            "apparent_temperature": app_temps,
            "wind_speed_10m": winds,
            "wind_gusts_10m": gusts,
            "precipitation_probability": pops,
            "precipitation": precips,
            "cloud_cover": clouds,
            "weather_code": codes,
            "relative_humidity_2m": hums,
            "is_day": is_days,
        },
        "daily": {
            "time": gun_keys,
            "weather_code": gun_codes,
            "temperature_2m_max": [max(gun_map[g]["temps"]) for g in gun_keys],
            "temperature_2m_min": [min(gun_map[g]["temps"]) for g in gun_keys],
            "precipitation_sum": gun_precips,
            "precipitation_probability_max": gun_pops,
            "wind_speed_10m_max": [max(gun_map[g]["winds"]) for g in gun_keys],
        },
    }


@st.cache_data(ttl=900, show_spinner=False)
def _open_meteo_json_get(url: str, timeout: int = 8) -> dict:
    headers = {"User-Agent": "Atmos/1.0 github.com/rawaddrawad2005/atmos-aii"}
    last_exc = None
    for attempt in range(2):
        try:
            response = requests.get(url, headers=headers, timeout=timeout)
            if response.status_code == 429 and attempt == 0:
                time.sleep(0.8)
                continue
            try:
                payload = response.json()
            except ValueError:
                response.raise_for_status()
                raise
            if not isinstance(payload, dict):
                return {"error": True, "reason": "Open-Meteo returned an invalid response."}
            if payload.get("error"):
                return payload
            response.raise_for_status()
            return payload
        except requests.Timeout as exc:
            last_exc = exc
            if attempt == 0:
                time.sleep(0.5)
                continue
        except (requests.RequestException, ValueError) as exc:
            return {"error": True, "reason": str(exc)}
    return {"error": True, "reason": str(last_exc)}


@st.cache_data(ttl=900, show_spinner=False)
def _paralel_veri_cek_koordinat(
    enlem: float,
    boylam: float,
    tam_ad: str,
    rakim: float,
    dil_adi: str,
    country_code: str = "",
    tz_name: str = "",
):
    dp = _dil_paketi_getir(dil_adi)

    forecast_url = (
        f"https://api.open-meteo.com/v1/forecast?latitude={enlem}&longitude={boylam}"
        "&current=temperature_2m,relative_humidity_2m,dew_point_2m,apparent_temperature,precipitation,snowfall,weather_code,cloud_cover,pressure_msl,visibility,wind_speed_10m,wind_gusts_10m,wind_direction_10m,is_day"
        "&hourly=temperature_2m,apparent_temperature,precipitation_probability,wind_speed_10m,wind_speed_80m,weather_code,cloud_cover,precipitation,snowfall,is_day"
        "&daily=weather_code,temperature_2m_max,temperature_2m_min,precipitation_sum,snowfall_sum,precipitation_probability_max,wind_speed_10m_max,sunrise,sunset,uv_index_max"
        "&forecast_days=7&timezone=auto"
    )
    air_url = (
        f"https://air-quality-api.open-meteo.com/v1/air-quality?latitude={enlem}&longitude={boylam}"
        "&current=pm10,pm2_5,uv_index&timezone=auto"
    )

    with ThreadPoolExecutor(max_workers=4) as executor:
        f_weather = executor.submit(_open_meteo_json_get, forecast_url, 8)
        f_air = executor.submit(_open_meteo_json_get, air_url, 8)
        f_ecmwf = executor.submit(_global_ecmwf_carpraz_kontrol, enlem, boylam)
        f_met = executor.submit(_met_norway_verisi, enlem, boylam) if country_code == "NO" else None
        try:
            veri = f_weather.result()
            if veri.get("error") or "current" not in veri:
                open_meteo_hatasi = str(veri.get("reason") or "Open-Meteo omitted current weather data.")
                veri = None
            else:
                open_meteo_hatasi = ""
        except (requests.RequestException, ValueError, TypeError) as exc:
            veri = None
            open_meteo_hatasi = str(exc)
        try:
            hava_yaniti = f_air.result()
            hava_veri = {} if hava_yaniti.get("error") else hava_yaniti.get("current", {})
            hava_servis_hatasi = bool(hava_yaniti.get("error"))
        except (requests.RequestException, ValueError, TypeError):
            hava_veri = {}
            hava_servis_hatasi = True
        ecmwf_veri = f_ecmwf.result()
        met_veri = f_met.result() if f_met is not None else None

    yedek_kaynak_kullanildi = veri is None
    if yedek_kaynak_kullanildi:
        try:
            veri = _met_norway_yedek_veri(enlem, boylam, tz_name)
        except (requests.RequestException, ValueError, KeyError, IndexError, TypeError) as exc:
            st.error(
                "Hava durumu verisi alınamadı. "
                f"Open-Meteo: {open_meteo_hatasi} "
                f"Yedek kaynak: {exc}"
            )
            st.stop()

    fallback_etiketi = (
        OZELLIK_METINLERI.get(dil_adi, OZELLIK_METINLERI["English"]).get("fallback_tag", "fallback")
    )
    hava_kaynagi = f"MET Norway ({fallback_etiketi})" if yedek_kaynak_kullanildi else "Open-Meteo forecast"
    cur = veri["current"]
    saatlik = veri["hourly"]
    gunluk = veri["daily"]

    sehir_yerel_saat = cur["time"][:13] + ":00"
    baslangic = next((idx for idx, t in enumerate(saatlik["time"]) if t >= sehir_yerel_saat), 0)

    saatlik_liste = []
    bugun_saatlik = []
    saatlik_metin = []
    for i in range(baslangic, min(baslangic + 18, len(saatlik["time"]))):
        zaman = saatlik["time"][i]
        saat = zaman.split("T")[1]
        sic = round(saatlik["temperature_2m"][i])
        his = round(saatlik["apparent_temperature"][i])
        ruz = round(saatlik["wind_speed_10m"][i])
        yag = saatlik["precipitation_probability"][i]
        yag_mm = saatlik.get("precipitation", [0] * len(saatlik["time"]))[i]
        kar_cm = saatlik.get("snowfall", [0] * len(saatlik["time"]))[i]
        bul_s = saatlik.get("cloud_cover", [0] * len(saatlik["time"]))[i]
        kod = saatlik["weather_code"][i]
        saatlik_tema = _gunduz_gece_temasi(
            _wmo_to_tema(kod, bul_s, yag_mm, sic, kar_cm),
            bool(saatlik.get("is_day", [1] * len(saatlik["time"]))[i])
        )
        saatlik_veri = {
            "saat": saat,
            "sicaklik": sic,
            "hissedilen": his,
            "ruzgar": ruz,
            "yagis": yag,
            "yagis_mm": yag_mm,
            "kar_yagisi": kar_cm,
            "weather_code": kod,
            "tema": saatlik_tema
        }
        saatlik_liste.append(saatlik_veri)
        if zaman[:10] == cur["time"][:10]:
            bugun_saatlik.append(saatlik_veri)
        saatlik_metin.append(f"{saat}: {sic}°C (Feels {his}°C), Precip {yag}%, Wind {ruz} km/h")

    yarin_tarihi = (
        datetime.strptime(cur["time"][:10], "%Y-%m-%d") + timedelta(days=1)
    ).strftime("%Y-%m-%d")
    yarin_saatlik = []
    for i, zaman in enumerate(saatlik["time"]):
        if zaman[:10] != yarin_tarihi:
            continue
        sic = round(saatlik["temperature_2m"][i])
        his = round(saatlik["apparent_temperature"][i])
        ruz = round(saatlik["wind_speed_10m"][i])
        yag = saatlik["precipitation_probability"][i]
        yag_mm = saatlik.get("precipitation", [0] * len(saatlik["time"]))[i]
        kar_cm = saatlik.get("snowfall", [0] * len(saatlik["time"]))[i]
        bulut = saatlik.get("cloud_cover", [0] * len(saatlik["time"]))[i]
        kod = saatlik["weather_code"][i]
        saatlik_tema = _gunduz_gece_temasi(
            _wmo_to_tema(kod, bulut, yag_mm, sic, kar_cm),
            bool(saatlik.get("is_day", [1] * len(saatlik["time"]))[i])
        )
        yarin_saatlik.append({
            "saat": zaman.split("T")[1],
            "sicaklik": sic,
            "hissedilen": his,
            "ruzgar": ruz,
            "yagis": yag,
            "yagis_mm": yag_mm,
            "kar_yagisi": kar_cm,
            "weather_code": kod,
            "tema": saatlik_tema,
        })

    gun_isimleri = dp["gunler"]
    gunluk_liste = []
    gunluk_metin = []
    for i in range(len(gunluk["time"])):
        dt_obj = datetime.strptime(gunluk["time"][i], "%Y-%m-%d")
        gun_ad = dp["bugun"] if i == 0 else gun_isimleri[dt_obj.weekday()]
        tarih_kisa = dt_obj.strftime("%d.%m")
        t_min = round(gunluk["temperature_2m_min"][i])
        t_max = round(gunluk["temperature_2m_max"][i])
        yag_max = gunluk["precipitation_probability_max"][i]
        yag_mm = gunluk.get("precipitation_sum", [0] * len(gunluk["time"]))[i]
        kar_cm = gunluk.get("snowfall_sum", [0] * len(gunluk["time"]))[i]
        ruz_max = round(gunluk["wind_speed_10m_max"][i])
        g_tema = _wmo_to_tema(
            gunluk["weather_code"][i],
            0,
            yag_mm,
            t_max,
            kar_cm
        )
        if g_tema in {"rain", "snow"} and (yag_max or 0) == 0 and (yag_mm or 0) == 0 and (kar_cm or 0) == 0:
            g_tema = "cloud"
        g_durum = _tema_etiket_dil(g_tema, dp)
        gunluk_liste.append({
            "gun": gun_ad,
            "tarih": tarih_kisa,
            "min": t_min,
            "max": t_max,
            "yagis": yag_max,
            "yagis_mm": round(float(yag_mm or 0), 1),
            "ruzgar": ruz_max,
            "tema": g_tema,
            "durum": g_durum
        })
        gunluk_metin.append(
            f"{gunluk['time'][i]} ({gun_ad}): {g_durum}, Min {t_min}°C / Max {t_max}°C, Precip {yag_max}%, Wind {ruz_max} km/h"
        )

    tema = _wmo_to_tema(
        cur.get("weather_code", 0),
        cur.get("cloud_cover", 0),
        cur.get("precipitation", 0),
        cur.get("temperature_2m"),
        cur.get("snowfall", 0)
    )
    kaynaklar = [hava_kaynagi]
    if ecmwf_veri.get("sicaklik") is not None:
        kaynaklar.append("ECMWF IFS cross-check")
    if (
        not yedek_kaynak_kullanildi
        and met_veri
        and met_veri.get("sicaklik") is not None
    ):
        kaynaklar.append("MET Norway cross-check")
    veri_kaynagi = " + ".join(kaynaklar)
    ecmwf_durumu = "available" if ecmwf_veri.get("sicaklik") is not None else "unavailable"
    met_durumu = (
        "available" if met_veri and met_veri.get("sicaklik") is not None else "unavailable"
    )
    pm25_degeri = hava_veri.get("pm2_5")
    pm10_degeri = hava_veri.get("pm10")
    uv_degeri = hava_veri.get("uv_index")
    if uv_degeri is None:
        uv_degeri = veri.get("uv_fallback")
    if uv_degeri is None and gunluk.get("uv_index_max"):
        uv_degeri = gunluk["uv_index_max"][0]
    hava_verisi_var = any(val is not None for val in (pm25_degeri, uv_degeri))
    hava_kalite_durumu = (
        "available" if hava_verisi_var
        else "service_unavailable" if hava_servis_hatasi
        else "no_data"
    )
    sunrise_list = gunluk.get("sunrise") or []
    sunset_list = gunluk.get("sunset") or []
    gun_dogumu = sunrise_list[0].split("T")[1][:5] if sunrise_list and "T" in str(sunrise_list[0]) else None
    gun_batimi = sunset_list[0].split("T")[1][:5] if sunset_list and "T" in str(sunset_list[0]) else None
    visibility_raw = cur.get("visibility")
    gorunurluk_km = round(float(visibility_raw) / 1000.0, 1) if visibility_raw is not None else None
    bulutluluk = round(float(cur["cloud_cover"])) if cur.get("cloud_cover") is not None else None
    cig_noktasi = round(float(cur["dew_point_2m"])) if cur.get("dew_point_2m") is not None else None
    ruzgar_hamlesi = round(float(cur["wind_gusts_10m"])) if cur.get("wind_gusts_10m") is not None else None

    pm25_rapor = round(float(pm25_degeri), 1) if pm25_degeri is not None else "unavailable"
    uv_rapor = round(float(uv_degeri), 1) if uv_degeri is not None else "unavailable"
    sic_r = round(cur["temperature_2m"])
    his_r = round(cur["apparent_temperature"])
    ruz_r = round(cur["wind_speed_10m"])
    basinc_r = round(cur["pressure_msl"])
    bugun_en_iyi = _en_iyi_disari_penceresi(bugun_saatlik)
    yarin_en_iyi = _en_iyi_disari_penceresi(yarin_saatlik)
    aktif_uyari = _saatlik_uyarilar(saatlik_liste, tema)
    uyari_parcalari = []
    if aktif_uyari.get("rain_now") or aktif_uyari.get("rain"):
        uyari_parcalari.append(f"Rain ({', '.join((['now'] if aktif_uyari['rain_now'] else []) + aktif_uyari['rain'])})")
    if aktif_uyari.get("snow_now") or aktif_uyari.get("snow"):
        uyari_parcalari.append(f"Snow ({', '.join((['now'] if aktif_uyari['snow_now'] else []) + aktif_uyari['snow'])})")
    ek_detaylar = []
    if ruzgar_hamlesi is not None:
        ek_detaylar.append(f"Gusts {ruzgar_hamlesi} km/h")
    if cig_noktasi is not None:
        ek_detaylar.append(f"Dew point {cig_noktasi}°C")
    if gorunurluk_km is not None:
        ek_detaylar.append(f"Visibility {gorunurluk_km} km")
    if bulutluluk is not None:
        ek_detaylar.append(f"Cloud cover {bulutluluk}%")
    metin_rapor = (
        f"LOCATION: {tam_ad} (Local Time: {cur['time'].split('T')[1]}, Elevation: {rakim}m)\n"
        f"CURRENT: Temp {sic_r}°C, Feels Like {his_r}°C, Humidity {cur['relative_humidity_2m']}%, "
        f"Pressure {basinc_r} hPa, Wind {ruz_r} km/h ({_derece_to_yon(cur['wind_direction_10m'], dil_adi)}), "
        f"PM2.5: {pm25_rapor} µg/m³, UV index: {uv_rapor}\n"
        + (f"EXTRA: {', '.join(ek_detaylar)}\n" if ek_detaylar else "")
        + (f"SUN: Sunrise {gun_dogumu}, Sunset {gun_batimi}\n" if gun_dogumu and gun_batimi else "")
        + (f"ALERTS (next 12h): {'; '.join(uyari_parcalari)}\n" if uyari_parcalari else "ALERTS (next 12h): None\n")
        + (f"BEST OUTDOOR WINDOW TODAY: {bugun_en_iyi['baslangic']}-{bugun_en_iyi['bitis']} (rain {bugun_en_iyi['yagis']}%, max wind {bugun_en_iyi['ruzgar']} km/h, feels {bugun_en_iyi['hissedilen']}°C)\n" if bugun_en_iyi else "")
        + (f"BEST OUTDOOR WINDOW TOMORROW: {yarin_en_iyi['baslangic']}-{yarin_en_iyi['bitis']} (rain {yarin_en_iyi['yagis']}%, max wind {yarin_en_iyi['ruzgar']} km/h, feels {yarin_en_iyi['hissedilen']}°C)\n" if yarin_en_iyi else "")
        + (f"ECMWF IFS Temp: {round(ecmwf_veri['sicaklik'])}°C\n" if ecmwf_durumu == "available" else "")
        + (f"MET Norway Temp: {round(met_veri['sicaklik'])}°C\n" if met_durumu == "available" else "")
        + "HOURLY:\n"
        + "\n".join(saatlik_metin[:12])
        + "\n7-DAY:\n"
        + "\n".join(gunluk_metin)
    )

    return {
        "tam_ad": tam_ad,
        "yerel_saat": cur["time"].split("T")[1],
        "yerel_tarih": datetime.strptime(cur["time"][:10], "%Y-%m-%d").strftime("%d.%m.%Y"),
        "enlem": enlem,
        "boylam": boylam,
        "rakim": rakim,
        "sicaklik": sic_r,
        "hissedilen": his_r,
        "nem": round(float(cur["relative_humidity_2m"])),
        "ruzgar": ruz_r,
        "ruzgar_hamlesi": ruzgar_hamlesi,
        "ruzgar_yon": _derece_to_yon(cur["wind_direction_10m"], dil_adi),
        "basinc": basinc_r,
        "gorunurluk_km": gorunurluk_km,
        "bulutluluk": bulutluluk,
        "cig_noktasi": cig_noktasi,
        "gun_dogumu": gun_dogumu,
        "gun_batimi": gun_batimi,
        "pm25": pm25_degeri,
        "pm10": pm10_degeri,
        "uv": uv_degeri,
        "hava_kalite_durumu": hava_kalite_durumu,
        "pm25_available": pm25_degeri is not None,
        "uv_available": uv_degeri is not None,
        "hi": gunluk_liste[0]["max"],
        "lo": gunluk_liste[0]["min"],
        "tema": tema,
        "is_day": bool(cur.get("is_day", 1)),
        "saatlik": saatlik_liste,
        "bugun_saatlik": bugun_saatlik,
        "yarin_saatlik": yarin_saatlik,
        "gunluk": gunluk_liste,
        "metin_rapor": metin_rapor,
        "met_veri": met_veri,
        "ecmwf_veri": ecmwf_veri,
        "veri_kaynagi": veri_kaynagi,
        "yedek_kaynak_kullanildi": yedek_kaynak_kullanildi,
        "ecmwf_crosscheck_available": ecmwf_durumu == "available",
        "met_crosscheck_available": met_durumu == "available",
        "met_crosscheck_applicable": country_code == "NO",
        "guncelleme_zamani": datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S %Z"),
        "veri_zamani_epoch": time.time(),
        "dil_adi": dil_adi
    }

@st.cache_data(ttl=900, show_spinner=False)
def _karsilastirma_verisi(konumlar: tuple) -> list:
    def veri_cek(konum):
        etiket, enlem, boylam = konum
        url = (
            "https://api.open-meteo.com/v1/forecast"
            f"?latitude={enlem}&longitude={boylam}"
            "&current=temperature_2m,relative_humidity_2m,precipitation,weather_code,wind_speed_10m"
            "&daily=temperature_2m_max,temperature_2m_min&forecast_days=1&timezone=auto"
        )
        try:
            yanit = requests.get(url, headers={"User-Agent": "Atmos/1.0"}, timeout=8)
            yanit.raise_for_status()
            veri = yanit.json()
            cur = veri["current"]
            return {
                "location": etiket,
                "temperature": cur["temperature_2m"],
                "minimum": veri["daily"]["temperature_2m_min"][0],
                "maximum": veri["daily"]["temperature_2m_max"][0],
                "humidity": cur["relative_humidity_2m"],
                "wind": cur["wind_speed_10m"],
                "precipitation": cur["precipitation"],
                "weather_code": cur["weather_code"],
            }
        except (requests.RequestException, KeyError, IndexError, ValueError) as exc:
            try:
                yedek = _met_norway_yedek_veri(enlem, boylam)
                cur = yedek["current"]
                return {
                    "location": etiket,
                    "temperature": cur["temperature_2m"],
                    "minimum": yedek["daily"]["temperature_2m_min"][0],
                    "maximum": yedek["daily"]["temperature_2m_max"][0],
                    "humidity": cur["relative_humidity_2m"],
                    "wind": cur["wind_speed_10m"],
                    "precipitation": cur.get("precipitation", 0),
                    "weather_code": cur["weather_code"],
                }
            except Exception:
                return {"location": etiket, "error": str(exc)}

    with ThreadPoolExecutor(max_workers=min(len(konumlar), 3)) as executor:
        return list(executor.map(veri_cek, konumlar))

def _gercekci_bulut_data_uri(koyu: bool = False) -> str:
    ust = "#64748b" if koyu else "#ffffff"
    orta = "#334155" if koyu else "#e2e8f0"
    alt = "#1e293b" if koyu else "#94a3b8"
    svg_raw = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 320">'
        f'<defs>'
        f'<filter id="f" x="-25%" y="-25%" width="150%" height="150%">'
        f'<feTurbulence type="fractalNoise" baseFrequency="0.012" numOctaves="5" seed="9" result="n"/>'
        f'<feDisplacementMap in="SourceGraphic" in2="n" scale="88" xChannelSelector="R" yChannelSelector="G" result="d"/>'
        f'<feGaussianBlur in="displaced" stdDeviation="5"/>'
        f'</filter>'
        f'<linearGradient id="g" x1="0%" y1="0%" x2="0%" y2="100%">'
        f'<stop offset="0%" stop-color="{ust}" stop-opacity="0.98"/>'
        f'<stop offset="55%" stop-color="{orta}" stop-opacity="0.88"/>'
        f'<stop offset="100%" stop-color="{alt}" stop-opacity="0.72"/>'
        f'</linearGradient>'
        f'</defs>'
        f'<g filter="url(#f)" fill="url(#g)">'
        f'<ellipse cx="250" cy="185" rx="145" ry="60"/>'
        f'<ellipse cx="395" cy="148" rx="170" ry="82"/>'
        f'<ellipse cx="545" cy="175" rx="145" ry="66"/>'
        f'<ellipse cx="330" cy="205" rx="195" ry="48"/>'
        f'<ellipse cx="480" cy="200" rx="175" ry="46"/>'
        f'</g></svg>'
    )
    return "data:image/svg+xml," + urllib.parse.quote(svg_raw)

def _gercekci_kar_kristali_data_uri() -> str:
    svg_raw = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
        '<g stroke="#ffffff" stroke-width="2.6" stroke-linecap="round" fill="none">'
        '<line x1="32" y1="4" x2="32" y2="60"/>'
        '<line x1="7.8" y1="18" x2="56.2" y2="46"/>'
        '<line x1="56.2" y1="18" x2="7.8" y2="46"/>'
        '<polyline points="25,12 32,19 39,12"/>'
        '<polyline points="25,52 32,45 39,52"/>'
        '<polyline points="12,27 21,25 18,16"/>'
        '<polyline points="46,48 43,39 52,37"/>'
        '<polyline points="46,16 43,25 52,27"/>'
        '<polyline points="12,37 21,39 18,48"/>'
        '</g>'
        '<circle cx="32" cy="32" r="3" fill="#ffffff"/>'
        '</svg>'
    )
    return "data:image/svg+xml," + urllib.parse.quote(svg_raw)

def _tema_paleti_getir(tema: str, is_day: bool = True) -> dict:
    paletler = {
        "sun": {
            "bg": "radial-gradient(circle at 88% 8%, rgba(255, 253, 232, 0.98) 0%, rgba(255, 230, 148, 0.78) 20%, transparent 48%), linear-gradient(168deg, #fff8e6 0%, #ffda85 55%, #ffb347 100%)",
            "ink": "#291d12",
            "muted": "rgba(41, 29, 18, 0.74)",
            "card": "rgba(255, 255, 255, 0.68)",
            "card_strong": "rgba(255, 255, 255, 0.88)",
            "input_bg": "rgba(255, 255, 255, 0.92)",
            "line": "rgba(41, 29, 18, 0.14)",
            "pri": "#291d12",
            "pri_ink": "#ffffff",
            "badge_hi": "#c2410c",
            "badge_lo": "#0369a1",
            "dark": False,
        },
        "cloud": {
            "bg": "linear-gradient(170deg, #b8cce0 0%, #8ea8c3 48%, #67829e 100%)",
            "ink": "#0f172a",
            "muted": "rgba(15, 23, 42, 0.78)",
            "card": "rgba(255, 255, 255, 0.72)",
            "card_strong": "rgba(255, 255, 255, 0.88)",
            "input_bg": "rgba(255, 255, 255, 0.92)",
            "line": "rgba(15, 23, 42, 0.14)",
            "pri": "#0f172a",
            "pri_ink": "#ffffff",
            "badge_hi": "#b91c1c",
            "badge_lo": "#1d4ed8",
            "dark": False,
        },
        "rain": {
            "bg": "radial-gradient(ellipse 80% 40% at 50% 0%, rgba(56, 189, 248, 0.24), transparent 70%), linear-gradient(168deg, #2b4054 0%, #15212d 58%, #0a1018 100%)",
            "ink": "#f8fafc",
            "muted": "rgba(248, 250, 252, 0.76)",
            "card": "rgba(15, 23, 42, 0.68)",
            "card_strong": "rgba(15, 23, 42, 0.90)",
            "input_bg": "rgba(15, 23, 42, 0.88)",
            "line": "rgba(255, 255, 255, 0.18)",
            "pri": "#38bdf8",
            "pri_ink": "#090d16",
            "badge_hi": "#fbbf24",
            "badge_lo": "#7dd3fc",
            "dark": True,
        },
        "snow": {
            "bg": "radial-gradient(ellipse 75% 40% at 50% 0%, rgba(255, 255, 255, 0.98), transparent 70%), linear-gradient(168deg, #dce8f5 0%, #b5cde3 58%, #8eaec9 100%)",
            "ink": "#0f2336",
            "muted": "rgba(15, 35, 54, 0.74)",
            "card": "rgba(255, 255, 255, 0.76)",
            "card_strong": "rgba(255, 255, 255, 0.92)",
            "input_bg": "rgba(255, 255, 255, 0.94)",
            "line": "rgba(15, 35, 54, 0.14)",
            "pri": "#0f2336",
            "pri_ink": "#ffffff",
            "badge_hi": "#b91c1c",
            "badge_lo": "#0369a1",
            "dark": False,
        },
        "night": {
            "bg": "radial-gradient(ellipse 70% 45% at 82% 0%, rgba(71, 85, 105, 0.46), transparent 68%), linear-gradient(168deg, #17243b 0%, #101a2d 58%, #090f1d 100%)",
            "ink": "#f1f5f9",
            "muted": "rgba(226, 232, 240, 0.78)",
            "card": "rgba(30, 41, 59, 0.82)",
            "card_strong": "rgba(15, 23, 42, 0.92)",
            "input_bg": "rgba(15, 23, 42, 0.92)",
            "line": "rgba(226, 232, 240, 0.2)",
            "pri": "#fbbf24",
            "pri_ink": "#172033",
            "badge_hi": "#fbbf24",
            "badge_lo": "#7dd3fc",
            "dark": True,
        },
    }
    return paletler["night"] if not is_day else paletler.get(tema, paletler["sun"])


def _editorial_atmosfer_uygula(tema: str, rtl: bool = False, is_day: bool = True):
    p = _tema_paleti_getir(tema, is_day)
    cloud_uri = _gercekci_bulut_data_uri(koyu=p["dark"])
    snow_uri = _gercekci_kar_kristali_data_uri()
    cloud_opacity = "0.48" if not is_day else ("0.55" if tema == "rain" else "0.94")
    select_arrow_filter = "brightness(0) invert(1)" if p["dark"] else "none"
    popover_bg = "#0f172a" if p["dark"] else "#ffffff"
    popover_hover = "#1e293b" if p["dark"] else "#f1f5f9"
    rec_bg = "rgba(16, 185, 129, 0.16)" if p["dark"] else "#ecfdf5"
    rec_border = "rgba(52, 211, 153, 0.42)" if p["dark"] else "#a7f3d0"
    rec_title = "#6ee7b7" if p["dark"] else "#475569"
    rec_time = "#6ee7b7" if p["dark"] else "#065f46"
    rec_text = "#e2e8f0" if p["dark"] else "#1e293b"
    rec_caution_bg = "rgba(245, 158, 11, 0.15)" if p["dark"] else "#fff7ed"
    rec_caution_border = "rgba(251, 191, 36, 0.42)" if p["dark"] else "#fed7aa"
    rec_caution_time = "#fcd34d" if p["dark"] else "#9a3412"
    dir_val = "rtl" if rtl else "ltr"
    align_start = "right" if rtl else "left"

    bulut_divleri = (
        '<div class="real-cloud rc-1"></div>'
        '<div class="real-cloud rc-2"></div>'
        '<div class="real-cloud rc-3"></div>'
        '<div class="real-cloud rc-4"></div>'
    )

    if tema == "rain":
        yagmur = "".join([
            f'<div class="ed-drop" style="left:{random.randint(0, 100)}vw; animation-duration:{random.uniform(0.45, 0.9):.2f}s; animation-delay:-{random.uniform(0, 2):.2f}s;"></div>'
            for _ in range(75)
        ])
        fx_html = f'<div class="ed-lightning"></div>{bulut_divleri}<div class="ed-wind-line w1"></div><div class="ed-wind-line w2"></div>{yagmur}'
    elif tema == "snow":
        kar_kristalleri = "".join([
            f'<div class="real-snowflake" style="left:{random.randint(0, 100)}vw; width:{random.randint(14, 26)}px; height:{random.randint(14, 26)}px; opacity:{random.uniform(0.65, 0.98):.2f}; animation-duration:{random.uniform(5.5, 11.5):.2f}s; animation-delay:-{random.uniform(0, 10):.2f}s;"></div>'
            for _ in range(55)
        ])
        fx_html = f'{bulut_divleri}<div class="ed-wind-line w1"></div>{kar_kristalleri}'
    elif tema == "cloud":
        fx_html = f'{bulut_divleri}<div class="ed-wind-line w1"></div><div class="ed-wind-line w2"></div><div class="ed-wind-line w3"></div>'
    elif not is_day:
        yildizlar = "".join([
            f'<span class="ed-night-star" style="left:{random.randint(2, 98)}vw;top:{random.randint(3, 92)}vh;animation-delay:-{random.uniform(0, 3):.1f}s;"></span>'
            for _ in range(45)
        ])
        fx_html = f'<div class="ed-night-moon">{_tema_ikon_svg("night", 112)}</div><div class="ed-night-stars">{yildizlar}</div>'
    else:
        fx_html = (
            '<div class="ed-sun-core"></div>'
            '<div class="ed-sun-beams"></div>'
            '<div class="ed-sun-flare f1"></div>'
            '<div class="ed-sun-flare f2"></div>'
            '<div class="ed-wind-line w-gold w1"></div>'
            '<div class="ed-wind-line w-gold w2"></div>'
        )

    st.markdown(f"""<style>
@import url('https://fonts.googleapis.com/css2?family=Montserrat:wght@500;600;700;800&family=Open+Sans:wght@400;600&display=swap');
html, body, [class*="css"] {{ font-family: 'Open Sans', system-ui, sans-serif; direction: {dir_val}; }}
html, body, .stApp, [data-testid="stAppViewContainer"], section.main, .block-container {{
    max-width: 100vw !important;
    overflow-x: hidden !important;
    direction: {dir_val} !important;
}}
[data-testid="stElementContainer"],
[data-testid="stMarkdown"],
[data-testid="stMarkdownContainer"],
[data-testid="stCaptionContainer"],
[data-testid="stMarkdownContainer"] h1,
[data-testid="stMarkdownContainer"] h2,
[data-testid="stMarkdownContainer"] h3,
[data-testid="stMarkdownContainer"] h4,
[data-testid="stMarkdownContainer"] p,
[data-testid="stMarkdownContainer"] li,
[data-testid="stMarkdownContainer"] ul,
[data-testid="stMarkdownContainer"] ol {{
    direction: {dir_val} !important;
    text-align: {align_start} !important;
}}
.ed-num {{
    direction: ltr !important;
    unicode-bidi: isolate !important;
    display: inline-block;
}}
.ed-brand {{
    font: 800 22px 'Montserrat', sans-serif;
    padding-top: 8px;
    letter-spacing: -0.02em;
    text-align: {align_start};
    width: 100%;
    color: {p['ink']};
}}

.stApp,
[data-testid="stAppViewContainer"],
[data-testid="stAppViewContainer"] > div,
section.main {{
    background: {p['bg']} !important;
    color: {p['ink']} !important;
    transition: background 0.8s ease, color 0.8s ease;
    overflow-x: hidden;
}}

.block-container {{
    background: transparent !important;
    position: relative !important;
    z-index: 0 !important;
    isolation: isolate;
}}
[data-testid="stVerticalBlock"] {{
    background: transparent !important;
    position: relative !important;
}}

header[data-testid="stHeader"] {{ background: transparent !important; z-index: 20 !important; }}
#MainMenu, footer {{ visibility: hidden; }}

h1, h2, h3, h4, h5, p, li, label, span {{
    color: {p['ink']};
}}

/* ARKA PLAN CANLI HAREKET KATMANI */
.ed-fx {{
    position: fixed;
    inset: 0;
    pointer-events: none;
    overflow: hidden;
    z-index: -1 !important;
    direction: ltr;
}}
.ed-night-moon {{
    position: absolute;
    top: 8vh;
    right: 13vw;
    filter: drop-shadow(0 0 24px rgba(251, 191, 36, 0.38));
}}
.ed-night-star {{
    position: absolute;
    width: 3px;
    height: 3px;
    border-radius: 50%;
    background: #f8fafc;
    box-shadow: 0 0 8px rgba(248, 250, 252, 0.82);
    animation: edTwinkle 2.8s ease-in-out infinite alternate;
}}
@keyframes edTwinkle {{
    from {{ opacity: 0.35; transform: scale(0.75); }}
    to {{ opacity: 0.95; transform: scale(1.2); }}
}}

/* GERÇEKÇİ FRAKTAL BULUT KATMANLARI */
.real-cloud {{
    position: absolute;
    background-image: url("{cloud_uri}");
    background-size: contain;
    background-repeat: no-repeat;
    opacity: {cloud_opacity};
    pointer-events: none;
    will-change: transform;
}}
.rc-1 {{ top: 10px; left: -820px; width: 820px; height: 330px; animation: edRealCloud 42s linear infinite; }}
.rc-2 {{ top: 155px; left: -960px; width: 960px; height: 385px; animation: edRealCloud 58s linear infinite -16s; }}
.rc-3 {{ top: 345px; left: -760px; width: 760px; height: 305px; animation: edRealCloud 48s linear infinite -29s; }}
.rc-4 {{ top: 535px; left: -900px; width: 900px; height: 360px; animation: edRealCloud 54s linear infinite -8s; }}

@keyframes edRealCloud {{
    0% {{ transform: translateX(0); }}
    100% {{ transform: translateX(calc(100vw + 1100px)); }}
}}

/* HAREKETLİ RÜZGAR AKIM ÇİZGİLERİ */
.ed-wind-line {{
    position: absolute;
    left: -400px;
    height: 2.5px;
    border-radius: 999px;
    background: linear-gradient(90deg, transparent, rgba(255, 255, 255, 0.78), transparent);
    opacity: 0;
}}
.w-gold {{
    height: 3px;
    background: linear-gradient(90deg, transparent, rgba(255, 251, 235, 0.85), rgba(253, 224, 71, 0.65), transparent);
}}
.w1 {{ top: 135px; width: 380px; animation: edWind 4.4s ease-in-out infinite 0.2s; }}
.w2 {{ top: 325px; width: 450px; animation: edWind 5.3s ease-in-out infinite 1.7s; }}
.w3 {{ top: 530px; width: 360px; animation: edWind 4.8s ease-in-out infinite 2.8s; }}

@keyframes edWind {{
    0% {{ transform: translateX(0) translateY(0); opacity: 0; }}
    20% {{ opacity: 0.20; }}
    50% {{ transform: translateX(55vw) translateY(-8px); opacity: 0.22; }}
    80% {{ opacity: 0.16; }}
    100% {{ transform: translateX(calc(100vw + 480px)) translateY(4px); opacity: 0; }}
}}

/* YAĞMUR & ŞİMŞEK */
.ed-drop {{
    position: absolute;
    top: -110px;
    width: 2.2px;
    height: 90px;
    background: linear-gradient(transparent, rgba(186, 230, 253, 0.85));
    transform: rotate(11deg);
    animation: edRainFall linear infinite;
}}
@keyframes edRainFall {{
    to {{ transform: translateY(calc(100vh + 140px)) translateX(-85px) rotate(11deg); }}
}}
.ed-lightning {{
    position: absolute;
    inset: 0;
    background: rgba(224, 242, 254, 0.18);
    opacity: 0;
    animation: edFlash 9s infinite;
}}
@keyframes edFlash {{
    0%, 94%, 96%, 100% {{ opacity: 0; }}
    95%, 97% {{ opacity: 1; }}
}}

/* GERÇEK KRİSTAL KAR TANELERİ */
.real-snowflake {{
    position: absolute;
    top: -35px;
    background-image: url("{snow_uri}");
    background-size: contain;
    background-repeat: no-repeat;
    filter: drop-shadow(0 2px 5px rgba(15, 35, 54, 0.22));
    animation: edRealSnow linear infinite;
}}
@keyframes edRealSnow {{
    0% {{ transform: translateY(-35px) translateX(0) rotate(0deg); }}
    50% {{ transform: translateY(50vh) translateX(42px) rotate(180deg); }}
    100% {{ transform: translateY(calc(100vh + 45px)) translateX(-28px) rotate(360deg); }}
}}

/* GÜNEŞLİ HAVA IŞIK HUZMELERİ */
.ed-sun-core {{
    position: absolute;
    top: -120px;
    right: -100px;
    width: 540px;
    height: 540px;
    border-radius: 50%;
    background: radial-gradient(circle, rgba(255, 254, 240, 0.96) 0%, rgba(253, 224, 71, 0.55) 38%, rgba(251, 146, 60, 0.15) 65%, transparent 75%);
    animation: edSunPulse 5s ease-in-out infinite alternate;
}}
.ed-sun-beams {{
    position: absolute;
    top: -380px;
    right: -360px;
    width: 1100px;
    height: 1100px;
    border-radius: 50%;
    background: repeating-conic-gradient(from 0deg, rgba(255, 255, 255, 0.26) 0deg 8deg, transparent 8deg 24deg);
    mask-image: radial-gradient(circle, rgba(0,0,0,1) 15%, rgba(0,0,0,0.45) 48%, transparent 72%);
    -webkit-mask-image: radial-gradient(circle, rgba(0,0,0,1) 15%, rgba(0,0,0,0.45) 48%, transparent 72%);
    animation: edSunBeamsSpin 65s linear infinite;
}}
.ed-sun-flare {{
    position: absolute;
    border-radius: 50%;
    background: radial-gradient(circle, rgba(255, 255, 255, 0.45) 0%, rgba(253, 224, 71, 0.18) 50%, transparent 75%);
    animation: edFlareDrift 8s ease-in-out infinite alternate;
}}
.f1 {{ top: 180px; right: 240px; width: 140px; height: 140px; }}
.f2 {{ top: 310px; right: 410px; width: 85px; height: 85px; animation-delay: -3s; }}

@keyframes edSunPulse {{ 0% {{ transform: scale(0.95); }} 100% {{ transform: scale(1.06); }} }}
@keyframes edSunBeamsSpin {{ to {{ transform: rotate(360deg); }} }}
@keyframes edFlareDrift {{ 0% {{ transform: translate(0, 0) scale(0.95); opacity: 0.55; }} 100% {{ transform: translate(-25px, 18px) scale(1.08); opacity: 0.85; }} }}

/* HERO & TİPOGRAFİ */
.ed-city {{ font: 700 22px 'Montserrat', sans-serif; letter-spacing: -0.01em; color: {p['ink']}; text-align: {align_start}; }}
.ed-date {{ color: {p['muted']}; font-size: 14px; margin-top: 2px; text-align: {align_start}; }}
.ed-temp {{ font: 800 132px/0.92 'Montserrat', sans-serif; letter-spacing: -0.05em; margin: 14px 0 10px; color: {p['ink']}; text-align: {align_start}; }}
.ed-temp .deg {{ font-size: 0.42em; vertical-align: top; margin-inline-start: 4px; }}
.ed-cond {{ display: flex; align-items: center; gap: 10px; font: 600 21px 'Montserrat', sans-serif; color: {p['ink']}; text-align: {align_start}; }}
.ed-hilo {{ color: {p['muted']}; font-size: 15px; margin-top: 6px; text-align: {align_start}; }}

/* CAM KARTLAR */
.ed-metric {{
    background: {p['card']};
    border: 1px solid {p['line']};
    backdrop-filter: blur(14px);
    border-radius: 20px;
    padding: 16px 18px;
    margin-bottom: 12px;
    min-height: 92px;
    box-sizing: border-box;
    text-align: {align_start};
}}
.ed-metric .k {{ font: 600 10.5px 'Montserrat', sans-serif; color: {p['muted']}; text-transform: uppercase; letter-spacing: 0.08em; text-align: {align_start}; }}
.ed-metric .v {{ font: 700 24px 'Montserrat', sans-serif; margin-top: 6px; letter-spacing: -0.02em; color: {p['ink']}; white-space: nowrap; text-align: {align_start}; }}
.ed-metric .sub {{ font: 600 11.5px 'Open Sans', sans-serif; color: {p['muted']}; margin-top: 3px; text-align: {align_start}; }}

.ed-panel {{
    background: {p['card']};
    border: 1px solid {p['line']};
    backdrop-filter: blur(14px);
    border-radius: 26px;
    padding: 20px 22px;
    margin-top: 14px;
    max-width: 100%;
    box-sizing: border-box;
    overflow-x: auto;
    text-align: {align_start};
}}
.ed-footer {{
    margin-top: 28px;
    padding: 18px 4px 10px;
    border-top: 1px solid {p['line']};
    color: {p['muted']};
    font-size: 12px;
    line-height: 1.6;
    text-align: center !important;
}}
.ed-panel-title {{
    font: 700 12px 'Montserrat', sans-serif;
    text-transform: uppercase;
    letter-spacing: 0.12em;
    color: {p['muted']};
    margin-bottom: 14px;
    text-align: {align_start} !important;
    width: 100%;
}}
.ed-tomorrow-report {{
    position: relative;
    z-index: 11;
    background: {p['input_bg']};
    color: {p['ink']};
    border: 1px solid {p['line']};
    border-radius: 22px;
    padding: 20px 24px;
    margin: 16px 0 20px;
    box-shadow: 0 10px 28px rgba(15, 23, 42, 0.12);
    text-align: {align_start};
}}
.ed-report-head {{
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 16px;
    padding-bottom: 16px;
    border-bottom: 1px solid {p['line']};
}}
.ed-report-eyebrow {{
    color: {p['muted']};
    font: 700 11px 'Montserrat', sans-serif;
    letter-spacing: 0.1em;
    text-transform: uppercase;
    text-align: {align_start};
}}
.ed-report-location {{
    color: {p['ink']};
    font: 700 20px 'Montserrat', sans-serif;
    margin-top: 5px;
    text-align: {align_start};
}}
.ed-report-date {{
    display: flex;
    flex-direction: column;
    align-items: flex-end;
    gap: 3px;
    color: {p['ink']};
    font: 700 16px 'Montserrat', sans-serif;
    white-space: nowrap;
}}
.ed-report-date small {{
    color: {p['muted']};
    font: 700 10px 'Montserrat', sans-serif;
    letter-spacing: 0.08em;
}}
.ed-report-main {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 20px;
    padding: 18px 0;
}}
.ed-report-condition {{
    display: flex;
    align-items: center;
    gap: 12px;
    color: {p['ink']};
    font: 700 17px 'Montserrat', sans-serif;
}}
.ed-report-temperature {{
    text-align: {align_start};
}}
.ed-report-label {{
    display: block;
    color: {p['muted']};
    font-size: 12px;
    font-weight: 600;
    margin-bottom: 4px;
}}
.ed-report-temps {{
    display: grid;
    grid-template-columns: repeat(2, minmax(112px, 1fr));
    gap: 9px;
}}
.ed-report-temp-card {{
    background: {p['card']};
    border: 1px solid {p['line']};
    border-radius: 14px;
    min-width: 112px;
    padding: 10px 13px;
}}
.ed-report-temp-label {{
    color: {p['muted']};
    display: block;
    font-size: 11px;
    font-weight: 700;
}}
.ed-report-temp-value {{
    color: {p['ink']};
    display: block;
    font: 800 23px 'Montserrat', sans-serif;
    margin-top: 4px;
    white-space: nowrap;
}}
.ed-report-temp-value.low {{
    color: {p['badge_lo']};
}}
.ed-report-temp-value.high {{
    color: {p['badge_hi']};
}}
.ed-report-metrics {{
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 10px;
}}
.ed-report-metric {{
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 12px;
    background: {p['card']};
    border: 1px solid {p['line']};
    border-radius: 13px;
    padding: 11px 14px;
}}
.ed-report-metric span {{
    color: {p['muted']};
    font-size: 12px;
    font-weight: 600;
}}
.ed-report-metric strong {{
    color: {p['ink']};
    font: 700 15px 'Montserrat', sans-serif;
    white-space: nowrap;
}}
.ed-report-recommendation {{
    background: {rec_bg};
    border: 1px solid {rec_border};
    border-radius: 15px;
    margin-top: 12px;
    padding: 14px 16px;
    text-align: {align_start};
}}
.ed-report-recommendation.caution {{
    background: {rec_caution_bg};
    border-color: {rec_caution_border};
}}
.ed-report-recommendation-title {{
    color: {rec_title};
    font: 700 10px 'Montserrat', sans-serif;
    letter-spacing: 0.09em;
    text-transform: uppercase;
    text-align: {align_start};
}}
.ed-report-recommendation-time {{
    color: {rec_time};
    font: 800 20px 'Montserrat', sans-serif;
    margin-top: 4px;
    text-align: {align_start};
}}
.ed-report-recommendation.caution .ed-report-recommendation-time {{
    color: {rec_caution_time};
}}
.ed-report-recommendation-text {{
    color: {rec_text};
    font-size: 13px;
    line-height: 1.55;
    margin-top: 6px;
    text-align: {align_start};
}}
.ed-report-footnote {{
    color: {p['muted']};
    font-size: 11px;
    margin-top: 12px;
    text-align: {align_start};
}}
@media (max-width: 640px) {{
    .ed-tomorrow-report {{ padding: 16px; }}
    .ed-report-location {{ font-size: 17px; }}
    .ed-report-main {{ align-items: flex-start; flex-direction: column; }}
    .ed-report-temperature {{ text-align: {align_start}; width: 100%; }}
    .ed-report-temps {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
    .ed-report-temp-card {{ min-width: 0; }}
    .ed-report-metrics {{ grid-template-columns: 1fr; width: 100%; }}
}}

/* YATAY SAATLİK ŞERİT */
.ed-hours {{ display: flex; gap: 10px; overflow-x: auto; padding-bottom: 6px; -webkit-overflow-scrolling: touch; }}
.ed-hr {{
    min-width: 78px;
    text-align: center;
    padding: 14px 8px;
    border-radius: 18px;
    background: rgba(255, 255, 255, 0.18);
    border: 1px solid {p['line']};
}}
.ed-hr .h {{ font-size: 12px; color: {p['muted']}; font-weight: 600; }}
.ed-hr .t {{ font: 700 18px 'Montserrat', sans-serif; margin-top: 8px; color: {p['ink']}; }}

/* 7 GÜNLÜK NET DEĞER TABLOSU */
.ed-d7-header {{
    display: grid;
    grid-template-columns: minmax(56px, 0.9fr) minmax(88px, 1.35fr) minmax(42px, 0.62fr) minmax(44px, 0.62fr) minmax(38px, 0.55fr) minmax(58px, 0.85fr);
    gap: 6px;
    padding-bottom: 8px;
    font: 700 10.5px 'Montserrat', sans-serif;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    color: {p['muted']};
    border-bottom: 1px solid {p['line']};
    align-items: center;
}}
.ed-d7-row {{
    display: grid;
    grid-template-columns: minmax(56px, 0.9fr) minmax(88px, 1.35fr) minmax(42px, 0.62fr) minmax(44px, 0.62fr) minmax(38px, 0.55fr) minmax(58px, 0.85fr);
    align-items: center;
    gap: 6px;
    padding: 9px 0;
    font-size: 13px;
    color: {p['ink']};
    border-bottom: 1px solid {p['line']};
}}
.ed-d7-header > span, .ed-d7-row > span, .ed-d7-row > div {{ min-width: 0; }}
.ed-d7-row > span {{ white-space: nowrap; }}
.ed-d7-row:last-child {{ border-bottom: 0; }}
.ed-d7-day {{ font-weight: 700; white-space: nowrap; }}
.ed-d7-date {{ font-size: 11px; color: {p['muted']}; font-weight: 400; }}
.ed-d7-cond {{ display: flex; align-items: center; gap: 5px; font-size: 12px; min-width: 0; }}
.ed-d7-cond span {{ overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }}
.ed-d7-cond svg {{ flex-shrink: 0; }}
.ed-hi-val {{ font: 700 13.5px 'Montserrat', sans-serif; color: {p['badge_hi']} !important; }}
.ed-lo-val {{ font: 600 13.5px 'Montserrat', sans-serif; color: {p['badge_lo']} !important; }}

/* SAATLİK DETAYLI TELEMETRİ TABLOSU */
.ed-val-header {{
    display: grid;
    grid-template-columns: minmax(44px, 0.78fr) minmax(26px, 0.45fr) minmax(44px, 0.75fr) minmax(44px, 0.75fr) minmax(38px, 0.65fr) minmax(60px, 0.95fr);
    gap: 6px;
    padding-bottom: 8px;
    font: 700 10.5px 'Montserrat', sans-serif;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    color: {p['muted']};
    border-bottom: 1px solid {p['line']};
    align-items: center;
}}
.ed-val-row {{
    display: grid;
    grid-template-columns: minmax(44px, 0.78fr) minmax(26px, 0.45fr) minmax(44px, 0.75fr) minmax(44px, 0.75fr) minmax(38px, 0.65fr) minmax(60px, 0.95fr);
    align-items: center;
    gap: 6px;
    padding: 9px 0;
    font-size: 13px;
    color: {p['ink']};
    border-bottom: 1px solid {p['line']};
}}
.ed-val-header > span, .ed-val-row > span {{ min-width: 0; white-space: nowrap; }}
.ed-val-row:last-child {{ border-bottom: 0; }}
.ed-val-bold {{ font: 700 13.5px 'Montserrat', sans-serif; }}

/* MOBİL TELEFON EKRAN OPTİMİZASYONU (<= 768px) */
@media (max-width: 768px) {{
    .block-container {{ padding: 0.85rem 0.75rem 2rem !important; max-width: 100vw !important; overflow-x: hidden !important; }}
    .ed-city {{ font-size: 19px; }}
    .ed-date {{ font-size: 12px; }}
    .ed-temp {{ font-size: 80px; margin: 8px 0 6px; }}
    .ed-cond {{ font-size: 18px; }}
    .ed-hilo {{ font-size: 13px; }}
    .ed-metric {{ padding: 13px 14px; border-radius: 16px; margin-bottom: 8px; min-height: 76px; }}
    .ed-metric .v {{ font-size: 20px; margin-top: 4px; }}
    .ed-panel {{ padding: 14px 12px; border-radius: 20px; }}
    .ed-hr {{ min-width: 66px; padding: 10px 6px; }}

    .ed-d7-header, .ed-d7-row {{
        min-width: 360px;
        grid-template-columns: 54px minmax(72px, 1fr) 46px 46px 42px 62px;
        font-size: 11px;
        gap: 4px;
    }}
    .ed-val-header, .ed-val-row {{
        min-width: 350px;
        grid-template-columns: 44px 28px 50px 54px 44px 66px;
        font-size: 11px;
        gap: 4px;
    }}
    .ed-hi-val, .ed-lo-val, .ed-val-bold {{ font-size: 12px !important; }}
    .real-cloud {{ width: 460px !important; height: 190px !important; }}
    .ed-sun-core {{ width: 320px; height: 320px; top: -80px; right: -80px; }}
}}

/* EXPANDER, FORM, INPUT, SELECT, MULTISELECT, DATE/TIME, CHECKBOX, KART ÇERÇEVESİ & UYARI KUTULARI */
[data-testid="stExpander"] {{
    background: {p['card']} !important;
    border: 1px solid {p['line']} !important;
    border-radius: 16px !important;
    backdrop-filter: blur(12px);
    overflow: hidden !important;
    margin-bottom: 10px !important;
}}
[data-testid="stExpander"] details {{
    background: transparent !important;
    border: 0 !important;
}}
[data-testid="stExpander"] summary,
[data-testid="stExpander"] details[open] > summary,
[data-testid="stExpander"] summary:hover,
[data-testid="stExpander"] summary:focus {{
    background: {p['card']} !important;
    color: {p['ink']} !important;
    border: 0 !important;
    padding: 12px 16px !important;
}}
[data-testid="stExpander"] summary *,
[data-testid="stExpander"] summary p,
[data-testid="stExpander"] summary span {{
    color: {p['ink']} !important;
    -webkit-text-fill-color: {p['ink']} !important;
    font-weight: 600 !important;
}}
[data-testid="stExpander"] summary svg {{
    fill: {p['ink']} !important;
    color: {p['ink']} !important;
}}
[data-testid="stExpanderDetails"] {{
    background: transparent !important;
    border-top: 1px solid {p['line']} !important;
    padding: 14px 16px !important;
}}
[data-testid="stVerticalBlockBorderWrapper"] {{
    background: {p['card']} !important;
    border: 1px solid {p['line']} !important;
    backdrop-filter: blur(14px);
    border-radius: 26px !important;
    padding: 20px 22px !important;
    margin-top: 14px !important;
    box-sizing: border-box !important;
}}
[data-testid="stVerticalBlockBorderWrapper"] > div {{
    background: transparent !important;
}}
[data-testid="stCheckbox"] label span,
[data-testid="stRadio"] label span,
[data-testid="stCaptionContainer"] p {{
    color: {p['muted']} !important;
}}
[data-testid="stCheckbox"] label p,
[data-testid="stRadio"] label p {{
    color: {p['ink']} !important;
}}
[data-testid="stForm"] {{
    border: 0 !important;
    padding: 0 !important;
    background: transparent !important;
}}
div[data-testid="stDateInput"] [data-baseweb="input"],
div[data-testid="stTimeInput"] [data-baseweb="input"],
div[data-testid="stDateInput"] [data-baseweb="base-input"],
div[data-testid="stTimeInput"] [data-baseweb="base-input"] {{
    background: {p['input_bg']} !important;
    border: 1px solid {p['line']} !important;
    border-radius: 14px !important;
    color: {p['ink']} !important;
}}
div[data-testid="stTextInput"] input,
div[data-testid="stDateInput"] input,
div[data-testid="stTimeInput"] input {{
    background: {p['input_bg']} !important;
    color: {p['ink']} !important;
    -webkit-text-fill-color: {p['ink']} !important;
    border: 1px solid {p['line']} !important;
    border-radius: 14px !important;
    height: 46px !important;
    padding: 0 16px !important;
    font-size: 15px !important;
    text-align: {align_start};
}}
div[data-testid="stTextInput"] input:disabled,
div[data-testid="stDateInput"] input:disabled,
div[data-testid="stTimeInput"] input:disabled {{
    background: {p['card']} !important;
    color: {p['muted']} !important;
    -webkit-text-fill-color: {p['muted']} !important;
    opacity: 0.72 !important;
}}
div[data-testid="stTextInput"] input::placeholder {{
    color: {p['muted']} !important;
}}
div[data-testid="stSelectbox"] > div > div,
div[data-testid="stMultiSelect"] > div > div {{
    background: {p['input_bg']} !important;
    color: {p['ink']} !important;
    border: 1px solid {p['line']} !important;
    border-radius: 14px !important;
    min-height: 46px !important;
}}
div[data-testid="stSelectbox"] [data-baseweb="select"] > div,
div[data-testid="stMultiSelect"] [data-baseweb="select"] > div {{
    background: {p['input_bg']} !important;
    color: {p['ink']} !important;
    border-color: {p['line']} !important;
}}
div[data-testid="stSelectbox"] [data-baseweb="select"] *,
div[data-testid="stSelectbox"] [role="combobox"],
div[data-testid="stMultiSelect"] [data-baseweb="select"] input,
div[data-testid="stMultiSelect"] [role="combobox"] {{
    color: {p['ink']} !important;
    -webkit-text-fill-color: {p['ink']} !important;
    font-weight: 600 !important;
}}
div[data-testid="stSelectbox"] [data-baseweb="select"] svg,
div[data-testid="stMultiSelect"] [data-baseweb="select"] svg,
div[data-testid="stDateInput"] svg,
div[data-testid="stTimeInput"] svg {{
    filter: {select_arrow_filter} !important;
}}
div[data-baseweb="popover"] > div,
div[data-baseweb="popover"] ul,
ul[role="listbox"] {{
    background: {popover_bg} !important;
    color: {p['ink']} !important;
    border: 1px solid {p['line']} !important;
}}
div[data-baseweb="popover"] li,
ul[role="listbox"] li,
div[data-testid="stSelectbox"] [data-baseweb="popover"] *,
div[data-testid="stSelectbox"] [role="listbox"] *,
div[data-testid="stMultiSelect"] [data-baseweb="popover"] *,
div[data-testid="stMultiSelect"] [role="listbox"] * {{
    color: {p['ink']} !important;
    background: transparent !important;
}}
ul[role="listbox"] li:hover {{
    background: {popover_hover} !important;
}}
div[data-testid="stAlert"] {{
    background: {p['card']} !important;
    border: 1px solid {p['line']} !important;
    border-radius: 14px !important;
    padding: 12px 16px !important;
}}
div[data-testid="stAlert"] > div,
div[data-testid="stAlert"] [data-testid^="stAlertContent"] {{
    background: transparent !important;
    border: 0 !important;
    padding: 0 !important;
    color: {p['ink']} !important;
}}
div[data-testid="stAlert"] [data-testid="stMarkdownContainer"] p {{
    color: {p['ink']} !important;
    font-weight: 600 !important;
    margin: 0 !important;
}}
div.stButton > button,
div[data-testid="stFormSubmitButton"] > button {{
    background: {p['pri']} !important;
    color: {p['pri_ink']} !important;
    border: 0 !important;
    border-radius: 14px !important;
    height: 46px !important;
    font: 700 15px 'Montserrat', sans-serif !important;
}}
div.stButton > button *,
div[data-testid="stFormSubmitButton"] > button * {{
    color: {p['pri_ink']} !important;
}}
button[data-baseweb="tab"] {{
    background: {p['card']} !important;
    border-radius: 12px 12px 0 0 !important;
    padding: 8px 12px !important;
    margin-inline-end: 4px !important;
}}
button[data-baseweb="tab"] p {{
    color: {p['ink']} !important;
    font-weight: 700 !important;
    font-size: 12.5px !important;
}}
div[data-testid="stPlotlyChart"] {{
    border-radius: 22px !important;
    overflow: hidden !important;
    border: 1px solid {p['line']} !important;
    box-shadow: 0 10px 30px rgba(0, 0, 0, 0.08) !important;
}}
div[data-testid="stAlert"] {{
    background: {p['card']} !important;
    border: 1px solid {p['line']} !important;
    border-radius: 14px !important;
    padding: 12px 16px !important;
}}
div[data-testid="stAlert"] > div,
div[data-testid="stAlert"] [data-testid^="stAlertContent"] {{
    background: transparent !important;
    border: 0 !important;
    padding: 0 !important;
    color: {p['ink']} !important;
}}
div[data-testid="stAlert"] [data-testid="stMarkdownContainer"] p {{
    color: {p['ink']} !important;
    font-weight: 600 !important;
    margin: 0 !important;
}}
.ed-weather-alert {{
    display: flex;
    align-items: center;
    gap: 8px;
    width: 100%;
    box-sizing: border-box;
    position: relative;
    z-index: 11;
    padding: 14px 18px;
    border: 1px solid;
    border-radius: 14px;
    font-size: 15px;
    font-weight: 700;
    line-height: 1.5;
}}
.ed-weather-alert-rain {{
    color: #7c2d12;
    background: #fff7ed;
    border-color: #fdba74;
}}
.ed-weather-alert-snow {{
    color: #1e3a8a;
    background: #eff6ff;
    border-color: #93c5fd;
}}
table {{ width: 100%; border-collapse: collapse; margin: 12px 0; font-size: 0.92rem; }}
th {{ background: {p['pri']} !important; color: {p['pri_ink']} !important; padding: 10px 12px !important; text-align: {align_start} !important; }}
td {{ background: {p['card']} !important; color: {p['ink']} !important; padding: 9px 12px !important; border-bottom: 1px solid {p['line']} !important; text-align: {align_start} !important; }}
</style>
<div class="ed-fx">{fx_html}</div>""", unsafe_allow_html=True)

def _saatlik_analiz_grafigi(
    saatlik_liste: list,
    tema: str,
    dp: dict,
    is_day: bool = True,
    birim_sistemi: str = "metric",
):
    df = pd.DataFrame(saatlik_liste)
    if df.empty:
        return go.Figure()

    koyu_tema = tema == "rain" or not is_day
    kart_bg = "rgba(15, 23, 42, 0.92)" if koyu_tema else "rgba(255, 255, 255, 0.94)"
    plot_bg = "rgba(30, 41, 59, 0.62)" if koyu_tema else "rgba(241, 245, 249, 0.72)"
    yazi_rengi = "#f8fafc" if koyu_tema else "#0f172a"
    grid_rengi = "rgba(255,255,255,0.12)" if koyu_tema else "rgba(15,23,42,0.10)"
    sic_renk = "#fbbf24" if koyu_tema else "#c2410c"
    his_renk = "#38bdf8" if koyu_tema else "#0369a1"
    wind_fill = "rgba(56,189,248,0.38)" if koyu_tema else "rgba(2,132,199,0.26)"
    sicakliklar = pd.to_numeric(df["sicaklik"], errors="coerce").map(
        lambda value: _sicaklik_birim(value, birim_sistemi) if pd.notna(value) else value
    )
    hissedilenler = pd.to_numeric(df["hissedilen"], errors="coerce").map(
        lambda value: _sicaklik_birim(value, birim_sistemi) if pd.notna(value) else value
    )
    sic_birim = "°F" if birim_sistemi == "imperial" else "°C"
    ruzgar_birim = "mph" if birim_sistemi == "imperial" else "km/h"
    grafik_dp = {
        key: value.replace("°C", sic_birim).replace("km/h", ruzgar_birim)
        for key, value in dp.items()
        if isinstance(value, str)
    }
    min_sicaklik = min(float(sicakliklar.min()), float(hissedilenler.min()))
    max_sicaklik = max(float(sicakliklar.max()), float(hissedilenler.max()))
    sicaklik_pay = max(2.0, (max_sicaklik - min_sicaklik) * 0.12)
    saatler = df["saat"].astype(str).tolist()
    saat_tiklari = saatler[::3]
    if saatler[-1] not in saat_tiklari:
        saat_tiklari.append(saatler[-1])

    fig = make_subplots(
        rows=2,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.07,
        row_heights=[0.72, 0.28],
    )
    fig.add_trace(
        go.Scatter(
            x=saatler,
            y=sicakliklar,
            name=grafik_dp["grafik_sic"],
            mode="lines+markers+text",
            text=[f"{deger:.0f}°" if i % 4 == 0 else "" for i, deger in enumerate(sicakliklar)],
            textposition="top center",
            textfont=dict(size=10, color=yazi_rengi),
            line=dict(color=sic_renk, width=3, shape="spline"),
            marker=dict(size=6, color=sic_renk, line=dict(width=1, color=kart_bg)),
            hovertemplate=f"%{{x}}<br>%{{y:.1f}}{sic_birim}<extra>" + grafik_dp["grafik_sic"] + "</extra>",
        ),
        row=1,
        col=1,
    )
    fig.add_trace(
        go.Scatter(
            x=saatler,
            y=hissedilenler,
            name=grafik_dp["grafik_his"],
            mode="lines",
            line=dict(color=his_renk, width=2, dash="dot", shape="spline"),
            hovertemplate=f"%{{x}}<br>%{{y:.1f}}{sic_birim}<extra>" + grafik_dp["grafik_his"] + "</extra>",
        ),
        row=1,
        col=1,
    )
    fig.add_trace(
        go.Bar(
            x=saatler,
            y=pd.to_numeric(df["ruzgar"], errors="coerce").map(
                lambda value: _ruzgar_birim(value, birim_sistemi) if pd.notna(value) else value
            ),
            name=grafik_dp["grafik_ruzgar"],
            marker_color=wind_fill,
            marker_line_width=0,
            hovertemplate=f"%{{x}}<br>%{{y:.0f}} {ruzgar_birim}<extra>" + grafik_dp["grafik_ruzgar"] + "</extra>",
        ),
        row=2,
        col=1,
    )
    fig.update_layout(
        paper_bgcolor=kart_bg,
        plot_bgcolor=plot_bg,
        font=dict(color=yazi_rengi, family="Montserrat", size=11),
        height=390,
        margin=dict(l=14, r=14, t=58, b=12),
        legend=dict(
            orientation="h",
            yanchor="bottom",
            y=1.04,
            xanchor="left",
            x=0,
            font=dict(color=yazi_rengi, size=11),
        ),
        hovermode="x unified",
        hoverlabel=dict(bgcolor=kart_bg, font_color=yazi_rengi),
        bargap=0.35,
    )
    fig.update_xaxes(
        categoryorder="array",
        categoryarray=saatler,
        showgrid=False,
        tickfont=dict(color=yazi_rengi),
    )
    fig.update_xaxes(
        row=1,
        col=1,
        showticklabels=False,
        tickmode="array",
        tickvals=saat_tiklari,
    )
    fig.update_xaxes(
        row=2,
        col=1,
        tickmode="array",
        tickvals=saat_tiklari,
        tickangle=0,
    )
    fig.update_yaxes(
        title_text=sic_birim,
        title_font=dict(color=yazi_rengi),
        tickfont=dict(color=yazi_rengi),
        range=[min_sicaklik - sicaklik_pay, max_sicaklik + sicaklik_pay],
        showgrid=True,
        gridcolor=grid_rengi,
        zeroline=False,
        row=1,
        col=1,
    )
    fig.update_yaxes(
        title_text=ruzgar_birim,
        title_font=dict(color=yazi_rengi),
        tickfont=dict(color=yazi_rengi),
        rangemode="tozero",
        showgrid=True,
        gridcolor=grid_rengi,
        zeroline=False,
        row=2,
        col=1,
    )
    return fig


def _haftalik_analiz_grafigi(
    gunluk_liste: list,
    tema: str,
    dp: dict,
    is_day: bool = True,
    birim_sistemi: str = "metric",
):
    df = pd.DataFrame(gunluk_liste)
    if df.empty:
        return go.Figure()

    koyu_tema = tema == "rain" or not is_day
    kart_bg = "rgba(15, 23, 42, 0.92)" if koyu_tema else "rgba(255, 255, 255, 0.94)"
    plot_bg = "rgba(30, 41, 59, 0.62)" if koyu_tema else "rgba(241, 245, 249, 0.72)"
    yazi_rengi = "#f8fafc" if koyu_tema else "#0f172a"
    grid_rengi = "rgba(255,255,255,0.12)" if koyu_tema else "rgba(15,23,42,0.10)"
    max_renk = "#fbbf24" if koyu_tema else "#c2410c"
    min_renk = "#38bdf8" if koyu_tema else "#0369a1"
    yagis_renk = "rgba(167,139,250,0.72)" if koyu_tema else "rgba(79,70,229,0.55)"
    gunler = df["gun"].astype(str).tolist()
    minimumlar = pd.to_numeric(df["min"], errors="coerce").map(
        lambda value: _sicaklik_birim(value, birim_sistemi) if pd.notna(value) else value
    )
    maksimumlar = pd.to_numeric(df["max"], errors="coerce").map(
        lambda value: _sicaklik_birim(value, birim_sistemi) if pd.notna(value) else value
    )
    sic_birim = "°F" if birim_sistemi == "imperial" else "°C"
    grafik_dp = {
        key: value.replace("°C", sic_birim)
        for key, value in dp.items()
        if isinstance(value, str)
    }
    alt_sicaklik = min(float(minimumlar.min()), float(maksimumlar.min()))
    ust_sicaklik = max(float(minimumlar.max()), float(maksimumlar.max()))
    sicaklik_pay = max(2.0, (ust_sicaklik - alt_sicaklik) * 0.12)

    fig = make_subplots(
        rows=2,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.08,
        row_heights=[0.70, 0.30],
    )
    fig.add_trace(
        go.Scatter(
            x=gunler,
            y=maksimumlar,
            name=grafik_dp["grafik_maks"],
            mode="lines+markers",
            line=dict(color=max_renk, width=3, shape="spline"),
            marker=dict(size=8, color=max_renk, line=dict(width=1, color=kart_bg)),
            hovertemplate=f"%{{x}}<br>%{{y:.1f}}{sic_birim}<extra>" + grafik_dp["grafik_maks"] + "</extra>",
        ),
        row=1,
        col=1,
    )
    fig.add_trace(
        go.Scatter(
            x=gunler,
            y=minimumlar,
            name=grafik_dp["grafik_min"],
            mode="lines+markers",
            line=dict(color=min_renk, width=2.5, shape="spline"),
            marker=dict(size=7, color=min_renk, line=dict(width=1, color=kart_bg)),
            fill="tonexty",
            fillcolor="rgba(56,189,248,0.12)" if koyu_tema else "rgba(14,116,144,0.10)",
            hovertemplate=f"%{{x}}<br>%{{y:.1f}}{sic_birim}<extra>" + grafik_dp["grafik_min"] + "</extra>",
        ),
        row=1,
        col=1,
    )
    fig.add_trace(
        go.Bar(
            x=gunler,
            y=pd.to_numeric(df["yagis"], errors="coerce"),
            name=dp["grafik_yagis"],
            marker_color=yagis_renk,
            marker_line_width=0,
            hovertemplate="%{x}<br>%{y:.0f}%<extra>" + dp["grafik_yagis"] + "</extra>",
        ),
        row=2,
        col=1,
    )
    fig.update_layout(
        paper_bgcolor=kart_bg,
        plot_bgcolor=plot_bg,
        font=dict(color=yazi_rengi, family="Montserrat", size=11),
        height=370,
        margin=dict(l=14, r=14, t=58, b=12),
        legend=dict(
            orientation="h",
            yanchor="bottom",
            y=1.04,
            xanchor="left",
            x=0,
            font=dict(color=yazi_rengi, size=11),
        ),
        hovermode="x unified",
        hoverlabel=dict(bgcolor=kart_bg, font_color=yazi_rengi),
        bargap=0.42,
    )
    fig.update_xaxes(
        categoryorder="array",
        categoryarray=gunler,
        showgrid=False,
        tickfont=dict(color=yazi_rengi),
    )
    fig.update_xaxes(row=1, col=1, showticklabels=False)
    fig.update_xaxes(row=2, col=1, tickangle=0)
    fig.update_yaxes(
        title_text=sic_birim,
        title_font=dict(color=yazi_rengi),
        tickfont=dict(color=yazi_rengi),
        range=[alt_sicaklik - sicaklik_pay, ust_sicaklik + sicaklik_pay],
        showgrid=True,
        gridcolor=grid_rengi,
        zeroline=False,
        row=1,
        col=1,
    )
    fig.update_yaxes(
        title_text="%",
        title_font=dict(color=yazi_rengi),
        tickfont=dict(color=yazi_rengi),
        range=[0, 100],
        showgrid=True,
        gridcolor=grid_rengi,
        zeroline=False,
        row=2,
        col=1,
    )
    return fig

def _yapay_zeka_sinoptik_brifing(ham_veri: str, sehir: str, yer_tutucu, dp: dict):
    if not API_KEY:
        return dp["api_yok"]

    prompt_dil = dp["prompt_dil"]
    prompt = (
        f"Location: {sehir}\n"
        f"Telemetry Data:\n{ham_veri}\n\n"
        "TASK: Use only the telemetry provided. Do not search the internet, invent observations, or claim 100% certainty. "
        "Match the rounded numbers and 7-day forecast conditions exactly—do not contradict them. "
        "Do NOT mention internal model names, API provider failures, or missing secondary cross-checks; "
        "only mention a cross-check difference if two available sources actually disagree.\n"
        f"Write a clear, refined, and fluent synoptic meteorological analysis strictly in {prompt_dil} "
        f"as a senior atmospheric scientist. Do not use greetings or filler. Present with 3 concise markdown subheadings "
        f"(formatted strictly as '### Heading' on their own lines, translated naturally into {prompt_dil}: "
        f"Atmospheric Summary & Thermal Comfort, Critical Time Windows & Weekly Trend, Outdoor & Air Quality Guidance). "
        f"Keep numbers and units natural in {prompt_dil} (for Arabic, write e.g. '15 درجة مئوية' or '15°م' consistently and never mix 'C°15'; proofread spacing carefully around colons and conjunctions)."
    )
    for deneme in range(4):
        model_adi = MODELLER[deneme % len(MODELLER)]
        tam_yanit = ""
        try:
            st.session_state.aktif_model = model_adi
            for parca in client.models.generate_content_stream(
                model=model_adi,
                contents=prompt,
                config=types.GenerateContentConfig(temperature=0.15)
            ):
                if parca.text:
                    tam_yanit += parca.text
                    yer_tutucu.markdown(tam_yanit + "▌")
            yer_tutucu.markdown(tam_yanit)
            return tam_yanit
        except (ServerError, APIError) as e:
            if "404" in str(e) and len(MODELLER) > 1:
                MODELLER.remove(model_adi)
                continue
            if deneme < 3:
                time.sleep(1.2)
                continue
            return dp["servis_yogun"]
        except Exception as e:
            return tam_yanit if tam_yanit else f"{dp['servis_yogun']} ({e})"

SES_DILLERI = {
    "Türkçe": "tr-TR",
    "English": "en-US",
    "العربية": "ar-SA",
    "Italiano": "it-IT",
    "Deutsch": "de-DE",
    "Français": "fr-FR",
    "Español": "es-ES",
    "Português": "pt-PT",
    "Русский": "ru-RU",
    "中文 (简体)": "zh-CN",
    "中文 (繁體)": "zh-TW",
    "日本語": "ja-JP",
    "한국어": "ko-KR",
    "Kurdî (Kurmancî)": "ku-TR",
    "کوردی (سۆرانی)": "ckb-IQ",
    "فارسی": "fa-IR",
    "Azərbaycan dili": "az-AZ",
    "Oʻzbekcha": "uz-UZ",
    "Қазақша": "kk-KZ",
    "Кыргызча": "ky-KG",
    "Türkmençe": "tk-TM",
    "ئۇيغۇرچە": "ug-CN",
    "हिन्दी": "hi-IN",
    "اردو": "ur-PK",
    "বাংলা": "bn-BD",
    "ਪੰਜਾਬੀ": "pa-IN",
    "தமிழ்": "ta-IN",
    "తెలుగు": "te-IN",
    "മലയാളം": "ml-IN",
    "मराठी": "mr-IN",
    "ગુજરાતી": "gu-IN",
    "ಕನ್ನಡ": "kn-IN",
    "नेपाली": "ne-NP",
    "සිංහල": "si-LK",
    "Bahasa Indonesia": "id-ID",
    "Bahasa Melayu": "ms-MY",
    "ไทย": "th-TH",
    "Tiếng Việt": "vi-VN",
    "Filipino": "fil-PH",
    "Nederlands": "nl-NL",
    "Polski": "pl-PL",
    "Українська": "uk-UA",
    "Čeština": "cs-CZ",
    "Slovenčina": "sk-SK",
    "Română": "ro-RO",
    "Български": "bg-BG",
    "Magyar": "hu-HU",
    "Ελληνικά": "el-GR",
    "Svenska": "sv-SE",
    "Norsk": "nb-NO",
    "Dansk": "da-DK",
    "Suomi": "fi-FI",
    "Íslenska": "is-IS",
    "עברית": "he-IL",
    "Kiswahili": "sw-KE",
    "አማርኛ": "am-ET",
    "Soomaali": "so-SO",
    "Hausa": "ha-NG",
    "Yorùbá": "yo-NG",
    "Afrikaans": "af-ZA",
    "Català": "ca-ES",
    "Hrvatski": "hr-HR",
    "Српски": "sr-RS",
    "Bosanski": "bs-BA",
    "Slovenščina": "sl-SI",
    "Shqip": "sq-AL",
    "Македонски": "mk-MK",
    "ქართული": "ka-GE",
    "Հայերեն": "hy-AM",
    "Lietuvių": "lt-LT",
    "Latviešu": "lv-LV",
    "Eesti": "et-EE",
    "پښتو": "ps-AF",
    "Malti": "mt-MT",
}

_YEREL_SELAM_SABLONLARI = {
    "Türkçe": "Merhaba! Ben Atmos sesli hava asistanınız. {sehir} için hava durumunu anlatabilirim ya da başka bir şehir sorabilirsiniz. Hangi dilde konuşursanız o dilde cevap veririm. Sizi dinliyorum.",
    "English": "Hello! I am Atmos, your voice weather assistant. I can tell you the weather for {sehir}, or you can ask about any city in any language. I am listening.",
    "العربية": "أهلين! أنا أتموس، مساعدك للطقس. فيني خبرك عن الجو بـ{sehir} أو بأي مدينة تانية. احكيلي شو بدك تعرف، أنا سامعك.",
    "Italiano": "Ciao! Sono Atmos, il tuo assistente vocale meteo. Posso dirti il meteo di {sehir} oppure puoi chiedere un'altra città nella lingua che preferisci. Ti ascolto.",
    "Deutsch": "Hallo! Ich bin Atmos, dein Sprachassistent für das Wetter. Ich kann dir das Wetter für {sehir} vorlesen oder du kannst nach einer anderen Stadt fragen. Ich höre zu.",
    "Français": "Bonjour! Je suis Atmos, votre assistant météo vocal. Je peux vous donner la météo de {sehir} ou d'une autre ville dans la langue de votre choix. Je vous écoute.",
    "Español": "Hola, soy Atmos, tu asistente de voz del clima. Puedo decirte el clima de {sehir} o de cualquier otra ciudad en el idioma que prefieras. Te escucho.",
    "Русский": "Здравствуйте! Я Атмос, ваш голосовой помощник по погоде. Я могу рассказать о погоде в городе {sehir} или любом другом городе на любом языке. Я слушаю.",
}


def _ses_dili_kodu(dil_adi: str) -> str:
    return SES_DILLERI.get(dil_adi, "en-US")


def _bcp47_dil_adi(bcp47: str, varsayilan: str) -> str:
    if not bcp47:
        return varsayilan
    norm = bcp47.strip().lower()
    prefix = norm.split("-")[0]
    for ad, kod in SES_DILLERI.items():
        if kod.lower() == norm:
            return ad
    for ad, kod in SES_DILLERI.items():
        if kod.lower().split("-")[0] == prefix:
            return ad
    return varsayilan


@st.cache_data(ttl=3600, show_spinner=False)
def _sesli_metin_cevir(kaynak_metin: str, prompt_dil: str) -> str:
    if not kaynak_metin or not API_KEY or prompt_dil == "English":
        return kaynak_metin
    prompt = (
        f"Translate this short friendly spoken weather assistant text naturally into {prompt_dil}. "
        "Keep it concise and easy to listen to, with NO markdown, NO quotes, NO symbols like °C or km/h or %. "
        "Return ONLY the translated text.\n\n"
        f"{kaynak_metin}"
    )
    for model_adi in list(MODELLER):
        try:
            yanit = client.models.generate_content(
                model=model_adi,
                contents=prompt,
                config=types.GenerateContentConfig(temperature=0.1)
            )
            ceviri = (yanit.text or "").strip()
            if ceviri:
                return ceviri
        except Exception:
            continue
    return kaynak_metin


def _sesli_selam_olustur(sehir: str, dil_adi: str, dp: dict) -> str:
    if dil_adi in _YEREL_SELAM_SABLONLARI:
        return _YEREL_SELAM_SABLONLARI[dil_adi].format(sehir=sehir)
    baz = _YEREL_SELAM_SABLONLARI["English"].format(sehir=sehir)
    return _sesli_metin_hazirla(_sesli_metin_cevir(baz, dp["prompt_dil"]), dil_adi)


def _ensure_wav_bytes(audio_bytes: bytes, mime_type: str = "") -> tuple:
    if not audio_bytes:
        return (b"", "audio/wav")
    if audio_bytes.startswith(b"RIFF"):
        return (audio_bytes, "audio/wav")
    if audio_bytes.startswith(b"ID3") or audio_bytes[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"):
        return (audio_bytes, "audio/mpeg")
    if audio_bytes.startswith(b"OggS"):
        return (audio_bytes, "audio/ogg")
    if audio_bytes.startswith(b"\x1a\x45\xdf\xa3"):
        return (audio_bytes, "audio/webm")
    rate_match = re.search(r"rate=(\d+)", str(mime_type or ""))
    sample_rate = int(rate_match.group(1)) if rate_match else 24000
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(audio_bytes)
    return (buf.getvalue(), "audio/wav")


@st.cache_data(ttl=1800, show_spinner=False)
def _ses_sentezle_gemini(metin: str, prompt_dil: str = "") -> tuple:
    temiz = (metin or "").strip()
    if not API_KEY or not temiz:
        return ("", "")
    if len(temiz) > 900:
        temiz = temiz[:900]
    if prompt_dil.strip().lower() == "arabic":
        speech_style = (
            "Speak in natural everyday colloquial Arabic, not stiff Modern Standard Arabic. "
            "Keep the exact dialect and wording present in the text. "
            "Use a warm, friendly, human voice at a relaxed conversational pace with natural pauses."
        )
    else:
        speech_style = (
            f"Speak naturally in {prompt_dil or 'the language of the transcript'} with a warm, "
            "friendly, human conversational tone, natural rhythm, clear pronunciation, and short gentle pauses. "
            "Preserve the exact wording; do not translate or add words."
        )
    last_tts_error = None
    # 1) Prefer interactions.create with explicit speech_metadata style guidance
    for model_adi in list(TTS_MODELLER):
        try:
            yanit = tts_client.interactions.create(
                model=model_adi,
                input=[{
                    "type": "user_input",
                    "content": [{
                        "type": "text",
                        "text": temiz,
                        "annotations": [{
                            "type": "speech_metadata",
                            "style": speech_style,
                        }],
                    }],
                }],
                response_format={"type": "audio"},
                generation_config={"speech_config": [{"voice": "Sulafat"}]},
            )
            audio_output = getattr(yanit, "output_audio", None)
            audio_data = getattr(audio_output, "data", None)
            audio_mime = getattr(audio_output, "mime_type", "") or ""
            if audio_data:
                raw_bytes = base64.b64decode(audio_data) if isinstance(audio_data, str) else bytes(audio_data)
                wav_bytes, final_mime = _ensure_wav_bytes(raw_bytes, audio_mime)
                return (base64.b64encode(wav_bytes).decode("ascii"), final_mime)
            last_tts_error = ValueError(f"{model_adi} interactions returned no audio data")
        except (ServerError, APIError, AttributeError, TypeError, ValueError) as e:
            last_tts_error = e
            continue

    # 2) Standard official Gemini generate_content AUDIO endpoint fallback
    for model_adi in list(TTS_MODELLER):
        for voice_name in ("Aoede", "Kore", "Sulafat"):
            try:
                yanit = client.models.generate_content(
                    model=model_adi,
                    contents=temiz,
                    config=types.GenerateContentConfig(
                        response_modalities=["AUDIO"],
                        speech_config=types.SpeechConfig(
                            voice_config=types.VoiceConfig(
                                prebuilt_voice_config=types.PrebuiltVoiceConfig(
                                    voice_name=voice_name
                                )
                            )
                        ),
                    ),
                )
                for cand in (getattr(yanit, "candidates", None) or []):
                    content = getattr(cand, "content", None)
                    for part in (getattr(content, "parts", None) or []):
                        inline = getattr(part, "inline_data", None)
                        data = getattr(inline, "data", None) if inline else None
                        mime = getattr(inline, "mime_type", "") if inline else ""
                        if data:
                            raw_bytes = base64.b64decode(data) if isinstance(data, str) else bytes(data)
                            wav_bytes, final_mime = _ensure_wav_bytes(raw_bytes, mime)
                            return (base64.b64encode(wav_bytes).decode("ascii"), final_mime)
            except (ServerError, APIError, AttributeError, TypeError, ValueError) as e:
                last_tts_error = e
                hata_str = str(e).lower()
                if any(k in hata_str for k in ("404", "not_found", "not found", "not supported")):
                    break
                continue

    if last_tts_error:
        logger.warning("Gemini TTS failed for all configured models: %s", last_tts_error)
    return ("", "")


def _sesli_metin_hazirla(metin: str, dil_adi: str = "Türkçe") -> str:
    if not metin:
        return ""
    temiz = re.sub(r"[*_`#>]+", " ", str(metin))
    temiz = re.sub(r"\[([^\]]+)\]\([^\)]+\)", r"\1", temiz)
    if dil_adi == "Türkçe":
        temiz = temiz.replace("°C", " derece").replace("°F", " fahrenhayt").replace("°", " derece")
        temiz = temiz.replace("km/s", " kilometre").replace("km/h", " kilometre")
        temiz = temiz.replace("hPa", " hektopaskal").replace("µg/m³", "")
        temiz = re.sub(r"%(\d+)", r"yüzde \1", temiz)
        temiz = temiz.replace("%", "yüzde ")
    elif dil_adi == "العربية":
        temiz = temiz.replace("°C", " درجة").replace("°F", " فهرنهايت").replace("°", " درجة")
        temiz = temiz.replace("km/s", " كيلومتر").replace("km/h", " كيلومتر")
        temiz = temiz.replace("µg/m³", "").replace("hPa", " هيكتوباسكال")
        temiz = re.sub(r"%(\d+)", r"\1 بالمية", temiz)
        temiz = re.sub(r"(\d+)%", r"\1 بالمية", temiz)
    else:
        temiz = temiz.replace("µg/m³", "")
    temiz = re.sub(r"\s+", " ", temiz).strip()
    return temiz


def _hava_ozet_sesli(
    v: dict,
    dp: dict,
    ui: dict,
    dil_adi: str,
    birim_sistemi: str = "metric",
) -> str:
    if not v:
        return _sesli_selam_olustur("...", dil_adi, dp)
    ikon_temasi = _gunduz_gece_temasi(v.get("tema", "sun"), bool(v.get("is_day", True)))
    durum = dp["durum"].get(ikon_temasi, "")
    sehir_kisa = str(v["tam_ad"]).split(",")[0].split("،")[0].strip()
    uyarilar = _saatlik_uyarilar(v.get("saatlik", []), v.get("tema", ""))
    yarin = v["gunluk"][1] if len(v.get("gunluk", [])) > 1 else None
    en_iyi = _en_iyi_disari_penceresi(v.get("yarin_saatlik", [])) if yarin else None
    sicaklik = _sicaklik_birim(v["sicaklik"], birim_sistemi)
    hissedilen = _sicaklik_birim(v["hissedilen"], birim_sistemi)
    ruzgar = _ruzgar_birim(v["ruzgar"], birim_sistemi)
    sic_birim_soz = "Fahrenhayt" if birim_sistemi == "imperial" else "derece"
    ruz_birim_soz = "mil" if birim_sistemi == "imperial" else "kilometre"

    if dil_adi == "Türkçe":
        if hissedilen == sicaklik:
            ilk_cumle = f"{sehir_kisa} için hava şu an {durum.lower()}, sıcaklık {sicaklik} {sic_birim_soz} ve hissedilen de aynı."
        else:
            ilk_cumle = f"{sehir_kisa} için hava şu an {durum.lower()}, sıcaklık {sicaklik} {sic_birim_soz}, hissedilen ise {hissedilen} {sic_birim_soz}."
        ruz_yorum = "rüzgâr hafif esiyor" if v["ruzgar"] < 15 else "rüzgâr orta şiddette" if v["ruzgar"] < 30 else "rüzgâr oldukça sert"
        parcalar = [ilk_cumle, f"Saatte {ruzgar} {ruz_birim_soz} ile {ruz_yorum}."]
        if uyarilar["rain_now"] or uyarilar["rain"]:
            parcalar.append("Önümüzdeki saatlerde yağmur bekleniyor, çıkarken şemsiye alman iyi olur.")
        elif uyarilar["snow_now"] or uyarilar["snow"]:
            parcalar.append("Önümüzdeki saatlerde kar görünüyor, sıkı giyinmeni öneririm.")
        if yarin:
            min_s = _sicaklik_birim(yarin["min"], birim_sistemi)
            max_s = _sicaklik_birim(yarin["max"], birim_sistemi)
            parcalar.append(f"Yarın {min_s} ile {max_s} {sic_birim_soz} arasında, yağış ihtimali yüzde {yarin['yagis']}.")
            if en_iyi:
                parcalar.append(f"Dışarı çıkmak için en keyifli aralık {en_iyi['baslangic']} ile {en_iyi['bitis']} arası.")
        return _sesli_metin_hazirla(" ".join(parcalar), dil_adi)

    if dil_adi == "العربية":
        sic_ar = "فهرنهايت" if birim_sistemi == "imperial" else "درجة"
        ruz_ar = "ميل بالساعة" if birim_sistemi == "imperial" else "كيلومتر بالساعة"
        if hissedilen == sicaklik:
            ilk_ar = f"هلأ بـ{sehir_kisa} الجو {durum}، الحرارة {sicaklik} {sic_ar} والمحسوسة نفسها."
        else:
            ilk_ar = f"هلأ بـ{sehir_kisa} الجو {durum}، الحرارة {sicaklik} {sic_ar} بس المحسوسة {hissedilen}."
        ruz_yorum_ar = "الهوا خفيف" if v["ruzgar"] < 15 else "الهوا متوسط" if v["ruzgar"] < 30 else "الهوا قوي شوي"
        parcalar = [ilk_ar, f"{ruz_yorum_ar}، سرعته حوالي {ruzgar} {ruz_ar}."]
        if uyarilar["rain_now"] or uyarilar["rain"]:
            parcalar.append("ممكن تمطر بالساعات الجاية، خذ معك شمسية احتياط.")
        elif uyarilar["snow_now"] or uyarilar["snow"]:
            parcalar.append("مبين في تلج قريب، ادّفى منيح.")
        if yarin:
            min_s = _sicaklik_birim(yarin["min"], birim_sistemi)
            max_s = _sicaklik_birim(yarin["max"], birim_sistemi)
            parcalar.append(f"بكرا الحرارة بين {min_s} و{max_s} {sic_ar}، واحتمال المطر {yarin['yagis']} بالمية.")
            if en_iyi:
                parcalar.append(f"أريح وقت تطلع فيه من {en_iyi['baslangic']} لـ{en_iyi['bitis']}.")
        return _sesli_metin_hazirla(" ".join(parcalar), dil_adi)

    sic_en = "degrees Fahrenheit" if birim_sistemi == "imperial" else "degrees"
    ruz_en = "miles per hour" if birim_sistemi == "imperial" else "kilometers per hour"
    en_parcalar = [
        f"Right now in {sehir_kisa}, it is {durum.lower()} and {sicaklik} {sic_en}, feeling like {hissedilen}.",
        f"Winds are around {ruzgar} {ruz_en}.",
    ]
    if uyarilar["rain_now"] or uyarilar["rain"]:
        en_parcalar.append("Rain is possible in the coming hours, so grab an umbrella.")
    elif uyarilar["snow_now"] or uyarilar["snow"]:
        en_parcalar.append("Snow is expected soon, so bundle up.")
    if yarin:
        min_s = _sicaklik_birim(yarin["min"], birim_sistemi)
        max_s = _sicaklik_birim(yarin["max"], birim_sistemi)
        en_parcalar.append(f"Tomorrow ranges from {min_s} to {max_s} {sic_en} with a {yarin['yagis']} percent chance of rain.")
        if en_iyi:
            en_parcalar.append(f"The nicest time to head out is between {en_iyi['baslangic']} and {en_iyi['bitis']}.")
    ingilizce_ozet = " ".join(en_parcalar)
    if dil_adi == "English":
        return _sesli_metin_hazirla(ingilizce_ozet, dil_adi)
    return _sesli_metin_hazirla(_sesli_metin_cevir(ingilizce_ozet, dp["prompt_dil"]), dil_adi)


def _ses_yanit_json_ayikla(ham_metin: str) -> dict:
    if not ham_metin:
        return {}
    temiz = ham_metin.strip()
    temiz = re.sub(r"^```(?:json)?\s*", "", temiz)
    temiz = re.sub(r"\s*```$", "", temiz)
    try:
        veri = json.loads(temiz)
        return veri if isinstance(veri, dict) else {}
    except Exception:
        eslesme = re.search(r"\{.*\}", temiz, re.DOTALL)
        if eslesme:
            try:
                veri = json.loads(eslesme.group(0))
                return veri if isinstance(veri, dict) else {}
            except Exception:
                pass
    return {"city_to_lookup": None, "end_call": False, "reply": temiz}


def _ses_kaydini_metne_cevir(
    ses_bayt: bytes,
    dil_adi: str,
    dp: dict,
    mime_type: str = "audio/wav",
) -> str:
    if not API_KEY or not ses_bayt:
        return ""
    prompt = (
        "Transcribe the spoken audio accurately in whatever language the speaker uses "
        f"(it may be {dp['prompt_dil']}, Arabic, English, Turkish, Kurdish, Persian, or any other world language). "
        "Keep the original spoken language script. Return ONLY the plain transcript text with no quotes or notes."
    )
    last_error = None
    mime_type = str(mime_type or "").lower()
    if not mime_type.startswith("audio/"):
        mime_type = "audio/wav"
    for deneme in range(len(MODELLER)):
        model_adi = MODELLER[deneme % len(MODELLER)]
        try:
            yanit = client.models.generate_content(
                model=model_adi,
                contents=[
                    types.Part.from_bytes(data=ses_bayt, mime_type=mime_type),
                    prompt
                ],
                config=types.GenerateContentConfig(temperature=0.0)
            )
            return (yanit.text or "").strip()
        except (ServerError, APIError, TypeError, ValueError) as exc:
            last_error = exc
            continue
    if last_error:
        logger.warning("Voice recording transcription failed: %s", last_error)
    return ""


def _sesli_ajan_yanitla(
    kullanici_metni: str,
    mevcut_veri: dict,
    gecmis: list,
    dil_adi: str,
    dp: dict,
    ui: dict,
    aktif_bcp47: str = "",
    birim_sistemi: str = "metric",
    skip_tts: bool = False,
) -> dict:
    kullanici_metni = (kullanici_metni or "").strip()
    varsayilan_kod = aktif_bcp47 or _ses_dili_kodu(dil_adi)
    if not kullanici_metni:
        return {"reply": ui["voice_no_speech"], "end_call": False, "new_data": None, "new_location": None, "reply_lang": varsayilan_kod, "audio_b64": "", "audio_mime": "audio/wav"}

    if not API_KEY:
        ozet = _hava_ozet_sesli(mevcut_veri, dp, ui, dil_adi, birim_sistemi)
        return {
            "reply": ozet,
            "end_call": False,
            "new_data": None,
            "new_location": None,
            "reply_lang": varsayilan_kod,
            "audio_b64": "",
            "audio_mime": "audio/wav"
        }

    def _model_cagir(veri_dict: dict, sehir_arandi: bool = False) -> dict:
        rapor = (
            _metin_rapor_birimlendir(veri_dict["metin_rapor"], birim_sistemi)
            if veri_dict else "No city loaded yet."
        )
        sehir_adi = veri_dict["tam_ad"] if veri_dict else "None"
        son_gecmis = "\n".join([f"{m['role']}: {m['text']}" for m in (gecmis or [])[-6:]])
        prompt = (
            "You are Atmos, a warm, smart, natural-sounding multilingual voice weather assistant on a phone call.\n"
            "You speak ALL languages fluently (Turkish, Arabic, English, Kurdish, Persian, Italian, German, French, Spanish, Russian, and more).\n"
            "Talk like a thoughtful, helpful friend—not a robotic weather bulletin.\n"
            f"DEFAULT LANGUAGE (if caller language is ambiguous): {dp['prompt_dil']} ({varsayilan_kod}).\n"
            "LANGUAGE RULES:\n"
            "- Always reply strictly in the SAME language the caller used.\n"
            "- If the caller asks to switch languages (e.g. 'Arapça konuş', 'speak English', 'احكي عربي', 'Türkçe konuş'), switch immediately.\n"
            "- Set reply_lang to the exact BCP-47 speech code (e.g. tr-TR, ar-SA, en-US, de-DE, fr-FR, etc.).\n"
            "CONVERSATION & NATURAL SPEECH RULES:\n"
            "1. Answer the caller's exact question in the VERY FIRST sentence (e.g., umbrella yes/no, what to wear, best time to go outside, driving wind/visibility, weekend outlook, sunrise/sunset).\n"
            "2. Keep replies warm, concise, and natural to hear aloud: 2 to 3 smooth spoken sentences.\n"
            "3. NEVER use markdown, bullet points, emojis, asterisks, parentheses, slashes, or symbols like °C, km/h, %, hPa, PM2.5. Say numbers and units naturally.\n"
            "   - In Turkish: say '3 derece', 'saatte 6 kilometre', 'yüzde 20' — NEVER stiff phrases like 'derece Santigrat' or 'kilometre saatte'.\n"
            "   - In Arabic: use natural everyday colloquial Arabic (matching caller's dialect if clear, otherwise warm Levantine Arabic) — NEVER stiff news-anchor Modern Standard Arabic.\n"
            "4. Use ONLY the live weather telemetry below. Never invent numbers, and match the rounded values exactly.\n"
            "5. Voice transcripts can have minor spelling mistakes (especially city names in Arabic or Turkish). Smartly infer the intended city or question instead of giving up.\n"
            "6. If the caller asks about a DIFFERENT city than CURRENT LOADED CITY, put only that city name in city_to_lookup (use standard Arabic or local spelling) and set reply to ''.\n"
            "   " + ("City lookup was ALREADY performed for this turn, so set city_to_lookup to null and answer directly now.\n" if sehir_arandi else "") +
            "7. If the caller says goodbye / wants to hang up ('kapat', 'görüşürüz', 'bye', 'مع السلامة', 'يعطيك العافية سلام'), set end_call to true and give a warm brief goodbye.\n"
            "8. Never mention API providers, internal errors, or model names.\n"
            "9. Return ONLY valid JSON with keys: city_to_lookup (string or null), reply_lang (string BCP-47 code), reply_lang_name (string), end_call (boolean), reply (string).\n\n"
            f"MEASUREMENT SYSTEM: {'Fahrenheit and miles per hour' if birim_sistemi == 'imperial' else 'Celsius and kilometers per hour'}.\n"
            f"CURRENT LOADED CITY: {sehir_adi}\n"
            f"TELEMETRY:\n{rapor}\n\n"
            f"RECENT CALL HISTORY:\n{son_gecmis}\n\n"
            f"CALLER SAID: {kullanici_metni}"
        )
        for deneme in range(len(MODELLER)):
            model_adi = MODELLER[deneme % len(MODELLER)]
            try:
                yanit = client.models.generate_content(
                    model=model_adi,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        temperature=0.25,
                        response_mime_type="application/json"
                    )
                )
                ayik = _ses_yanit_json_ayikla(yanit.text or "")
                if ayik:
                    return ayik
            except (ServerError, APIError):
                time.sleep(0.5)
                continue
            except Exception:
                continue
        return {}

    ilk = _model_cagir(mevcut_veri, sehir_arandi=False)
    if not ilk:
        ozet = ui["voice_busy"] + " " + _hava_ozet_sesli(
            mevcut_veri, dp, ui, dil_adi, birim_sistemi
        )
        audio_b64, audio_mime = ("", "") if skip_tts else _ses_sentezle_gemini(ozet, dp["prompt_dil"])
        return {
            "reply": ozet,
            "end_call": False,
            "new_data": None,
            "new_location": None,
            "reply_lang": varsayilan_kod,
            "audio_b64": audio_b64,
            "audio_mime": audio_mime or "audio/wav"
        }

    hedef_sehir = (ilk.get("city_to_lookup") or "").strip() if ilk.get("city_to_lookup") else ""
    if hedef_sehir:
        adaylar = _strict_konum_bul(hedef_sehir, dp["api_dil"])
        if adaylar:
            en_uygun = adaylar[0]
            yeni_veri = _paralel_veri_cek_koordinat(
                float(en_uygun["latitude"]),
                float(en_uygun["longitude"]),
                en_uygun["etiket"],
                float(en_uygun.get("elevation", 0)),
                dil_adi,
                en_uygun.get("country_code", ""),
                en_uygun.get("timezone", ""),
            )
            ikinci = _model_cagir(yeni_veri, sehir_arandi=True)
            yanit_lang = (ikinci.get("reply_lang") or ilk.get("reply_lang") or varsayilan_kod).strip()
            yanit_lang_ad = (ikinci.get("reply_lang_name") or ilk.get("reply_lang_name") or dp["prompt_dil"]).strip()
            hedef_dil_adi = _bcp47_dil_adi(yanit_lang, dil_adi)
            yanit_metni = _sesli_metin_hazirla(ikinci.get("reply", ""), hedef_dil_adi)
            if not yanit_metni:
                yanit_metni = _hava_ozet_sesli(
                    yeni_veri, _dil_paketi_getir(hedef_dil_adi), ui, hedef_dil_adi, birim_sistemi
                )
            audio_b64, audio_mime = ("", "") if skip_tts else _ses_sentezle_gemini(yanit_metni, yanit_lang_ad)
            return {
                "reply": yanit_metni,
                "end_call": bool(ikinci.get("end_call", False)),
                "new_data": yeni_veri,
                "new_location": en_uygun,
                "reply_lang": yanit_lang,
                "audio_b64": audio_b64,
                "audio_mime": audio_mime or "audio/wav"
            }
        else:
            yanit_lang = (ilk.get("reply_lang") or varsayilan_kod).strip()
            yanit_lang_ad = (ilk.get("reply_lang_name") or dp["prompt_dil"]).strip()
            hedef_dil_adi = _bcp47_dil_adi(yanit_lang, dil_adi)
            hedef_ui = {**OZELLIK_METINLERI["English"], **OZELLIK_METINLERI.get(hedef_dil_adi, {})}
            bulunamadi = _sesli_metin_hazirla(
                hedef_ui["voice_city_not_found"].format(sehir=hedef_sehir), hedef_dil_adi
            )
            audio_b64, audio_mime = ("", "") if skip_tts else _ses_sentezle_gemini(bulunamadi, yanit_lang_ad)
            return {
                "reply": bulunamadi,
                "end_call": False,
                "new_data": None,
                "new_location": None,
                "reply_lang": yanit_lang,
                "audio_b64": audio_b64,
                "audio_mime": audio_mime or "audio/wav"
            }

    yanit_lang = (ilk.get("reply_lang") or varsayilan_kod).strip()
    yanit_lang_ad = (ilk.get("reply_lang_name") or dp["prompt_dil"]).strip()
    hedef_dil_adi = _bcp47_dil_adi(yanit_lang, dil_adi)
    yanit_metni = _sesli_metin_hazirla(ilk.get("reply", ""), hedef_dil_adi)
    if not yanit_metni:
        yanit_metni = _hava_ozet_sesli(
            mevcut_veri, _dil_paketi_getir(hedef_dil_adi), ui, hedef_dil_adi, birim_sistemi
        )
    audio_b64, audio_mime = ("", "") if skip_tts else _ses_sentezle_gemini(yanit_metni, yanit_lang_ad)
    return {
        "reply": yanit_metni,
        "end_call": bool(ilk.get("end_call", False)),
        "new_data": None,
        "new_location": None,
        "reply_lang": yanit_lang,
        "audio_b64": audio_b64,
        "audio_mime": audio_mime or "audio/wav"
    }

# --- SESSION STATE ---
if "aktif_model" not in st.session_state:
    st.session_state.aktif_model = MODELLER[0]
if "son_veri" not in st.session_state:
    st.session_state.son_veri = None
elif st.session_state.son_veri and "is_day" not in st.session_state.son_veri:
    st.session_state.son_veri = None
if "son_analiz" not in st.session_state:
    st.session_state.son_analiz = ""
if "son_sorgu" not in st.session_state:
    st.session_state.son_sorgu = "Ankara"
if "son_dil" not in st.session_state:
    qp_lang = st.query_params.get("lang", "")
    st.session_state.son_dil = qp_lang if qp_lang in TUM_DILLER else "Türkçe"
if "url_city_init" not in st.session_state:
    qp_city = str(st.query_params.get("city", "") or "").strip()
    st.session_state.url_city_init = qp_city
if "karsilastirma_ek_konumlar" not in st.session_state:
    st.session_state.karsilastirma_ek_konumlar = []
if "metin_sohbet_son_yanit" not in st.session_state:
    st.session_state.metin_sohbet_son_yanit = ""
if "metin_sohbet_son_soru" not in st.session_state:
    st.session_state.metin_sohbet_son_soru = ""
if "birim_sistemi" not in st.session_state:
    st.session_state.birim_sistemi = "metric"
if "son_birim_sistemi" not in st.session_state:
    st.session_state.son_birim_sistemi = st.session_state.birim_sistemi
if "rota_sonucu" not in st.session_state:
    st.session_state.rota_sonucu = None
if "aktif_konum_bilgi" not in st.session_state:
    st.session_state.aktif_konum_bilgi = None
if "son_arama_olayi_id" not in st.session_state:
    st.session_state.son_arama_olayi_id = None
if "son_harita_olayi_id" not in st.session_state:
    st.session_state.son_harita_olayi_id = None
if "favori_konumlar" not in st.session_state:
    st.session_state.favori_konumlar = []
if "son_konumlar" not in st.session_state:
    st.session_state.son_konumlar = []
if "son_otomatik_yenileme_sayaci" not in st.session_state:
    st.session_state.son_otomatik_yenileme_sayaci = OTOMATIK_YENILEME_SAYACI
if "son_ses_olayi_id" not in st.session_state:
    st.session_state.son_ses_olayi_id = None
if "ses_yanit_id" not in st.session_state:
    st.session_state.ses_yanit_id = ""
if "ses_yanit_metni" not in st.session_state:
    st.session_state.ses_yanit_metni = ""
if "ses_yanit_audio_b64" not in st.session_state:
    st.session_state.ses_yanit_audio_b64 = ""
if "ses_yanit_audio_mime" not in st.session_state:
    st.session_state.ses_yanit_audio_mime = "audio/wav"
if "ses_yanit_lang" not in st.session_state:
    st.session_state.ses_yanit_lang = ""
if "aktif_ses_dili" not in st.session_state:
    st.session_state.aktif_ses_dili = _ses_dili_kodu(st.session_state.son_dil)
if "ses_yanit_call_id" not in st.session_state:
    st.session_state.ses_yanit_call_id = ""
if "ses_yanit_request_id" not in st.session_state:
    st.session_state.ses_yanit_request_id = ""
if "ses_yanit_end_call" not in st.session_state:
    st.session_state.ses_yanit_end_call = False
if "ses_disarida_oku" not in st.session_state:
    st.session_state.ses_disarida_oku = False
if "ses_gecmisi" not in st.session_state:
    st.session_state.ses_gecmisi = []
if "ses_yedek_ac" not in st.session_state:
    st.session_state.ses_yedek_ac = False
if "son_ses_kayit_hash" not in st.session_state:
    st.session_state.son_ses_kayit_hash = None
# --- ARAPÇA ARAMADA OTOMATİK DİL GEÇİŞİ ---
arama_olayi = st.session_state.get("weather_location_search")
_oto_dil_kaynagi = ""
if (
    arama_olayi
    and arama_olayi.get("id") != st.session_state.son_arama_olayi_id
    and arama_olayi.get("kind") in {"select", "submit"}
):
    _secilen_loc = arama_olayi.get("location") or {}
    _oto_dil_kaynagi = (
        _secilen_loc.get("etiket")
        or _secilen_loc.get("name")
        or arama_olayi.get("query")
        or ""
    )
elif (
    st.session_state.son_veri is None
    and not st.query_params.get("lang")
    and _metin_arapca_mi(st.session_state.url_city_init)
):
    _oto_dil_kaynagi = st.session_state.url_city_init

if _metin_arapca_mi(_oto_dil_kaynagi) and st.session_state.son_dil != "العربية":
    st.session_state.son_dil = "العربية"
    st.session_state.dil_secici = "العربية"
    st.session_state.son_analiz = ""
    st.session_state.aktif_ses_dili = _ses_dili_kodu("العربية")
    st.session_state.ses_yanit_lang = _ses_dili_kodu("العربية")
    st.session_state.ses_yanit_metni = ""
    st.session_state.ses_yanit_audio_b64 = ""
    st.session_state.ses_gecmisi = []
    try:
        st.query_params["lang"] = "العربية"
    except Exception:
        pass

# --- ÜST HEADER, DİL SEÇİCİ & FORM ARAMA ---
h_col1, h_col2, h_col3 = st.columns([1.4, 3.4, 1.3])
with h_col1:
    st.markdown('<div class="ed-brand">Atmos</div>', unsafe_allow_html=True)
with h_col3:
    secili_dil = st.selectbox(
        "Dil / Language",
        options=TUM_DILLER,
        index=TUM_DILLER.index(st.session_state.son_dil) if st.session_state.son_dil in TUM_DILLER else 0,
        label_visibility="collapsed",
        key="dil_secici"
    )

dp = _dil_paketi_getir(secili_dil)
ui = {**OZELLIK_METINLERI["English"], **OZELLIK_METINLERI.get(secili_dil, {})}

with st.expander(ui["personal_settings"], expanded=False):
    st.radio(
        ui["unit_system"],
        options=("metric", "imperial"),
        format_func=lambda value: ui["metric_units"] if value == "metric" else ui["imperial_units"],
        horizontal=True,
        key="birim_sistemi",
    )
if st.session_state.son_birim_sistemi != st.session_state.birim_sistemi:
    st.session_state.son_birim_sistemi = st.session_state.birim_sistemi
    st.session_state.son_analiz = ""

with st.expander(ui["saved_locations"], expanded=False):
    kayitli_konumlar = []
    kayitli_anahtarlar = set()
    for konum in st.session_state.favori_konumlar + st.session_state.son_konumlar:
        anahtar = _konum_anahtari(konum)
        if anahtar not in kayitli_anahtarlar:
            kayitli_anahtarlar.add(anahtar)
            kayitli_konumlar.append(konum)
    if kayitli_konumlar:
        secili_kayit_index = st.selectbox(
            ui["choose_location"],
            options=list(range(len(kayitli_konumlar))),
            format_func=lambda i: kayitli_konumlar[i]["etiket"],
            label_visibility="collapsed",
            key="kayitli_konum_secimi"
        )
        kayit_acildi = st.button(ui["open_location"], key="kayitli_konumu_ac")
        secili_kayit = kayitli_konumlar[secili_kayit_index] if kayit_acildi else None
    else:
        st.caption(ui["no_saved"])
        secili_kayit = None

aktif_konum = st.session_state.aktif_konum_bilgi or {
    "latitude": 39.9334,
    "longitude": 32.8597
}
on_palet = _tema_paleti_getir(
    st.session_state.son_veri["tema"] if st.session_state.son_veri else "sun",
    bool(st.session_state.son_veri.get("is_day", True)) if st.session_state.son_veri else True,
)
with st.expander(ui["map"], expanded=False):
    st.caption(ui["map_help"])
    harita_olayi = _MAP_PICKER(
        latitude=aktif_konum["latitude"],
        longitude=aktif_konum["longitude"],
        dark=on_palet["dark"],
        key="weather_map_picker"
    )

with st.expander(ui["route_weather"], expanded=False):
    with st.form("road_route_form"):
        route_col_start, route_col_end = st.columns(2)
        with route_col_start:
            rota_baslangic = st.text_input(ui["route_start"], key="rota_baslangic_girdisi")
        with route_col_end:
            rota_varis = st.text_input(ui["route_destination"], key="rota_varis_girdisi")
        rota_hemen_cik = st.checkbox(ui["route_depart_now"], value=True)
        rota_tarih_col, rota_saat_col = st.columns(2)
        with rota_tarih_col:
            rota_cikis_tarihi = st.date_input(
                ui["route_depart_date"],
                value=datetime.now().date(),
                disabled=rota_hemen_cik,
            )
        with rota_saat_col:
            rota_cikis_saati = st.time_input(
                ui["route_depart_time"],
                value=datetime.now().replace(second=0, microsecond=0).time(),
                disabled=rota_hemen_cik,
            )
        rota_gonderildi = st.form_submit_button(ui["route_search"])
    st.caption(ui["route_help"])

arama_yeni_olay = bool(
    arama_olayi
    and arama_olayi.get("id") != st.session_state.son_arama_olayi_id
)
if arama_yeni_olay:
    st.session_state.son_arama_olayi_id = arama_olayi["id"]

arama_olayi_turu = arama_olayi.get("kind") if arama_yeni_olay else ""
form_gonderildi = arama_yeni_olay and arama_olayi_turu in {"select", "submit"}
girilen_sehir = arama_olayi.get("query", "") if arama_olayi else ""
secilen_aday = arama_olayi.get("location") if form_gonderildi and arama_olayi_turu == "select" else None

harita_adi_bulunamadi = False
if arama_yeni_olay and arama_olayi_turu == "geolocate":
    geo_lat = float(arama_olayi["latitude"])
    geo_lon = float(arama_olayi["longitude"])
    with st.spinner(dp["yukleniyor"].format(sehir=ui["geo_button"])):
        yer_etiketi = _harita_konum_adini_bul(geo_lat, geo_lon, dp["api_dil"])
    harita_adi_bulunamadi = not bool(yer_etiketi)
    konum_adi = yer_etiketi.get("name", f"{geo_lat:.2f}, {geo_lon:.2f}")
    secilen_aday = {
        "name": konum_adi,
        "etiket": yer_etiketi.get("etiket", konum_adi),
        "latitude": geo_lat,
        "longitude": geo_lon,
        "elevation": 0,
        "country_code": yer_etiketi.get("country_code", ""),
    }
    girilen_sehir = secilen_aday["etiket"]
    form_gonderildi = True

harita_yeni_olay = bool(
    harita_olayi
    and harita_olayi.get("id") != st.session_state.son_harita_olayi_id
)
if harita_yeni_olay:
    st.session_state.son_harita_olayi_id = harita_olayi["id"]
    with st.spinner(dp["yukleniyor"].format(sehir=ui["map"])):
        yer_etiketi = _harita_konum_adini_bul(
            float(harita_olayi["latitude"]),
            float(harita_olayi["longitude"]),
            dp["api_dil"]
        )
    harita_adi_bulunamadi = not bool(yer_etiketi)
    konum_adi = yer_etiketi.get("name", "Haritada seçilen yer")
    secilen_aday = {
        "name": konum_adi,
        "etiket": yer_etiketi.get("etiket", konum_adi),
        "latitude": harita_olayi["latitude"],
        "longitude": harita_olayi["longitude"],
        "elevation": 0,
        "country_code": yer_etiketi.get("country_code", "")
    }
    girilen_sehir = secilen_aday["etiket"]
    form_gonderildi = True
elif secili_kayit:
    secilen_aday = secili_kayit
    girilen_sehir = secilen_aday["name"]
    form_gonderildi = True

dil_degisti = (secili_dil != st.session_state.son_dil)
if dil_degisti:
    st.session_state.son_dil = secili_dil
    st.session_state.son_analiz = ""
    st.session_state.aktif_ses_dili = _ses_dili_kodu(secili_dil)
    st.session_state.ses_yanit_lang = _ses_dili_kodu(secili_dil)
    st.session_state.ses_yanit_metni = ""
    st.session_state.ses_yanit_audio_b64 = ""
    st.session_state.ses_gecmisi = []
    try:
        st.query_params["lang"] = secili_dil
    except Exception:
        pass

# --- ARAMA & STRICT DOĞRULAMA AKIŞI ---
hata_mesaji = None
hedef_sorgu = None

if form_gonderildi and secilen_aday:
    hedef_sorgu = secilen_aday["name"]
elif form_gonderildi and (girilen_sehir or "").strip():
    hedef_sorgu = re.split(r"[,،]", girilen_sehir)[0].strip()
elif (
    st.session_state.son_veri is None
    and st.session_state.aktif_konum_bilgi
    and not (arama_olayi and arama_olayi.get("kind") == "typing")
):
    hedef_sorgu = "__DIL_YENILE__"
elif (
    st.session_state.son_veri is None
    and not hata_mesaji
    and not (arama_olayi and arama_olayi.get("kind") == "typing")
):
    hedef_sorgu = st.session_state.url_city_init or "Ankara"
    st.session_state.url_city_init = ""
elif dil_degisti and st.session_state.aktif_konum_bilgi:
    hedef_sorgu = "__DIL_YENILE__"

if hedef_sorgu == "__DIL_YENILE__" and st.session_state.aktif_konum_bilgi:
    ak = st.session_state.aktif_konum_bilgi
    with st.spinner(dp["yukleniyor"].format(sehir=ak["etiket"])):
        st.session_state.son_veri = _paralel_veri_cek_koordinat(
            ak["latitude"], ak["longitude"], ak["etiket"], ak["elevation"], secili_dil,
            ak.get("country_code", ""), ak.get("timezone", "")
        )
elif hedef_sorgu:
    with st.spinner(dp["yukleniyor"].format(sehir=hedef_sorgu)):
        adaylar = [secilen_aday] if secilen_aday else _strict_konum_bul(hedef_sorgu, dp["api_dil"])
        if adaylar:
            en_uygun = adaylar[0]
            st.session_state.aktif_konum_bilgi = en_uygun
            st.session_state.son_sorgu = hedef_sorgu
            st.session_state.son_analiz = ""
            st.session_state.son_veri = _paralel_veri_cek_koordinat(
                float(en_uygun["latitude"]),
                float(en_uygun["longitude"]),
                en_uygun["etiket"],
                float(en_uygun.get("elevation", 0)),
                secili_dil,
                en_uygun.get("country_code", ""),
                en_uygun.get("timezone", "")
            )
            st.session_state.son_konumlar = _konumu_listeye_ekle(
                en_uygun,
                st.session_state.son_konumlar,
                6
            )
            try:
                st.query_params["city"] = en_uygun["name"]
            except Exception:
                pass
            hata_mesaji = None
        else:
            st.session_state.son_veri = None
            st.session_state.son_analiz = ""
            hata_mesaji = dp["hatali_bolge"].format(sehir=hedef_sorgu)

if OTOMATIK_YENILEME_SAYACI > st.session_state.son_otomatik_yenileme_sayaci:
    st.session_state.son_otomatik_yenileme_sayaci = OTOMATIK_YENILEME_SAYACI
    ak = st.session_state.aktif_konum_bilgi
    if ak and not hedef_sorgu and not (arama_olayi and arama_olayi.get("kind") == "typing"):
        with st.spinner(dp["yukleniyor"].format(sehir=ak["etiket"])):
            st.session_state.son_analiz = ""
            st.session_state.son_veri = _paralel_veri_cek_koordinat(
                ak["latitude"], ak["longitude"], ak["etiket"], ak["elevation"], secili_dil,
                ak.get("country_code", ""), ak.get("timezone", "")
            )

if rota_gonderildi:
    if not rota_baslangic.strip() or not rota_varis.strip():
        st.session_state.rota_sonucu = None
        st.warning(ui["route_location_error"])
    else:
        rota_asamasi = "road"
        try:
            with st.spinner(dp["yukleniyor"].format(sehir=ui["route_weather"])):
                baslangic_adaylari = _rota_konum_adaylari_bul(
                    rota_baslangic.strip(), dp["api_dil"]
                )
                varis_adaylari = _rota_konum_adaylari_bul(
                    rota_varis.strip(), dp["api_dil"]
                )
                if not baslangic_adaylari or not varis_adaylari:
                    st.session_state.rota_sonucu = None
                    st.warning(ui["route_location_error"])
                else:
                    baslangic_konumu = baslangic_adaylari[0]
                    varis_konumu = varis_adaylari[0]
                    rota = _yol_rotasi_al(
                        float(baslangic_konumu["latitude"]),
                        float(baslangic_konumu["longitude"]),
                        float(varis_konumu["latitude"]),
                        float(varis_konumu["longitude"]),
                    )
                    rota_noktalari = _rota_ornek_noktalari(rota["coordinates"])
                    cikis_yerel_iso = datetime.combine(
                        rota_cikis_tarihi, rota_cikis_saati
                    ).isoformat(timespec="minutes")
                    rota_asamasi = "forecast"
                    rota_tahminleri = _rota_hava_verilerini_al(
                        rota_noktalari,
                        rota["duration_seconds"],
                        cikis_yerel_iso,
                        rota_hemen_cik,
                        baslangic_konumu.get("timezone", "UTC"),
                    )
                    st.session_state.rota_sonucu = {
                        "start": baslangic_konumu["etiket"],
                        "destination": varis_konumu["etiket"],
                        "distance_km": rota["distance_km"],
                        "duration_seconds": rota["duration_seconds"],
                        "forecasts": rota_tahminleri,
                        "forecast_source": rota_tahminleri[0].get("source", "Open-Meteo"),
                        "departure": cikis_yerel_iso,
                        "depart_now": rota_hemen_cik,
                    }
        except (requests.RequestException, ValueError, KeyError, IndexError, TypeError) as exc:
            logger.warning("Route %s request failed: %s", rota_asamasi, exc)
            st.session_state.rota_sonucu = None
            st.error(
                ui["route_road_error"] if rota_asamasi == "road"
                else ui["route_forecast_error"]
            )

# --- SESLİ ARAMA OLAY İŞLEME (Canlı Web Speech + Yedek Ses Kaydı) ---
ses_olayi = st.session_state.get("atmos_voice_call_widget")
if ses_olayi and ses_olayi.get("id") != st.session_state.son_ses_olayi_id:
    st.session_state.son_ses_olayi_id = ses_olayi["id"]
    olay_turu = ses_olayi.get("kind")
    if olay_turu == "utterance":
        kullanici_sozu = (ses_olayi.get("text") or "").strip()
        with st.spinner(ui["voice_thinking"]):
            sonuc = _sesli_ajan_yanitla(
                kullanici_sozu,
                st.session_state.son_veri,
                st.session_state.ses_gecmisi,
                secili_dil,
                dp,
                ui,
                aktif_bcp47=ses_olayi.get("lang") or st.session_state.aktif_ses_dili,
                birim_sistemi=st.session_state.birim_sistemi,
            )
        if sonuc.get("new_data") and sonuc.get("new_location"):
            st.session_state.son_veri = sonuc["new_data"]
            st.session_state.aktif_konum_bilgi = sonuc["new_location"]
            st.session_state.son_sorgu = sonuc["new_location"]["name"]
            st.session_state.son_analiz = ""
            st.session_state.son_konumlar = _konumu_listeye_ekle(
                sonuc["new_location"],
                st.session_state.son_konumlar,
                6
            )
            try:
                st.query_params["city"] = sonuc["new_location"]["name"]
            except Exception:
                pass
        yeni_ses_kodu = sonuc.get("reply_lang") or st.session_state.aktif_ses_dili
        st.session_state.aktif_ses_dili = yeni_ses_kodu
        st.session_state.ses_gecmisi.append({"role": "caller", "text": kullanici_sozu})
        st.session_state.ses_gecmisi.append({"role": "assistant", "text": sonuc["reply"]})
        st.session_state.ses_gecmisi = st.session_state.ses_gecmisi[-10:]
        st.session_state.ses_yanit_id = f"r-{time.time_ns()}"
        st.session_state.ses_yanit_metni = sonuc["reply"]
        st.session_state.ses_yanit_audio_b64 = sonuc.get("audio_b64", "")
        st.session_state.ses_yanit_audio_mime = sonuc.get("audio_mime", "audio/wav")
        st.session_state.ses_yanit_lang = yeni_ses_kodu
        st.session_state.ses_yanit_call_id = ses_olayi.get("call_id", "")
        st.session_state.ses_yanit_request_id = ""
        st.session_state.ses_yanit_end_call = bool(sonuc.get("end_call", False))
        st.session_state.ses_disarida_oku = False
    elif olay_turu == "tts_request":
        istek_metin = (ses_olayi.get("text") or "").strip()
        istek_lang = (ses_olayi.get("lang") or st.session_state.aktif_ses_dili).strip()
        istek_dil_ad = _bcp47_dil_adi(istek_lang, secili_dil)
        istek_dp = _dil_paketi_getir(istek_dil_ad)
        with st.spinner(ui["voice_thinking"]):
            audio_b64, audio_mime = _ses_sentezle_gemini(istek_metin, istek_dp["prompt_dil"])
        st.session_state.ses_yanit_id = f"t-{time.time_ns()}"
        st.session_state.ses_yanit_metni = istek_metin
        st.session_state.ses_yanit_audio_b64 = audio_b64
        st.session_state.ses_yanit_audio_mime = audio_mime or "audio/wav"
        st.session_state.ses_yanit_lang = istek_lang
        st.session_state.ses_yanit_call_id = ses_olayi.get("call_id", "")
        st.session_state.ses_yanit_request_id = ses_olayi.get("id", "")
        st.session_state.ses_yanit_end_call = False
        st.session_state.ses_disarida_oku = (ses_olayi.get("mode") != "call")
    elif olay_turu == "call_end":
        st.session_state.ses_gecmisi = []
        st.session_state.ses_yanit_call_id = ""
        st.session_state.ses_yanit_request_id = ""
        st.session_state.ses_yanit_end_call = False
        st.session_state.ses_yanit_audio_b64 = ""
        st.session_state.ses_disarida_oku = False
    elif olay_turu == "unsupported":
        st.session_state.ses_yedek_ac = True

yedek_kayit = st.session_state.get("ses_yedek_kayit")
if yedek_kayit is not None and hasattr(yedek_kayit, "getvalue"):
    ses_bayt = yedek_kayit.getvalue()
    if ses_bayt:
        kayit_hash = hashlib.sha256(ses_bayt).hexdigest()
        if kayit_hash != st.session_state.son_ses_kayit_hash:
            st.session_state.son_ses_kayit_hash = kayit_hash
            with st.spinner(ui["voice_thinking"]):
                duyulan = _ses_kaydini_metne_cevir(
                    ses_bayt,
                    secili_dil,
                    dp,
                    getattr(yedek_kayit, "type", "audio/wav"),
                )
                if duyulan:
                    sonuc = _sesli_ajan_yanitla(
                        duyulan,
                        st.session_state.son_veri,
                        st.session_state.ses_gecmisi,
                        secili_dil,
                        dp,
                        ui,
                        aktif_bcp47=st.session_state.aktif_ses_dili,
                        birim_sistemi=st.session_state.birim_sistemi,
                    )
                    if sonuc.get("new_data") and sonuc.get("new_location"):
                        st.session_state.son_veri = sonuc["new_data"]
                        st.session_state.aktif_konum_bilgi = sonuc["new_location"]
                        st.session_state.son_sorgu = sonuc["new_location"]["name"]
                        st.session_state.son_analiz = ""
                        st.session_state.son_konumlar = _konumu_listeye_ekle(
                            sonuc["new_location"],
                            st.session_state.son_konumlar,
                            6
                        )
                    yeni_ses_kodu = sonuc.get("reply_lang") or st.session_state.aktif_ses_dili
                    st.session_state.aktif_ses_dili = yeni_ses_kodu
                    st.session_state.ses_gecmisi.append({"role": "caller", "text": duyulan})
                    st.session_state.ses_gecmisi.append({"role": "assistant", "text": sonuc["reply"]})
                    st.session_state.ses_gecmisi = st.session_state.ses_gecmisi[-10:]
                    st.session_state.ses_yanit_id = f"r-{time.time_ns()}"
                    st.session_state.ses_yanit_metni = sonuc["reply"]
                    st.session_state.ses_yanit_audio_b64 = sonuc.get("audio_b64", "")
                    st.session_state.ses_yanit_audio_mime = sonuc.get("audio_mime", "audio/wav")
                    st.session_state.ses_yanit_lang = yeni_ses_kodu
                    st.session_state.ses_yanit_call_id = ""
                    st.session_state.ses_yanit_request_id = ""
                    st.session_state.ses_yanit_end_call = False
                    st.session_state.ses_disarida_oku = True
                else:
                    st.warning(ui.get(
                        "voice_transcription_error",
                        "The voice recording could not be transcribed. Check microphone permission, internet access, and GEMINI_API_KEY."
                    ))
                    ses_yok_metni = ui["voice_no_speech"]
                    audio_b64, audio_mime = _ses_sentezle_gemini(ses_yok_metni, dp["prompt_dil"])
                    st.session_state.ses_yanit_id = f"r-{time.time_ns()}"
                    st.session_state.ses_yanit_metni = ses_yok_metni
                    st.session_state.ses_yanit_audio_b64 = audio_b64
                    st.session_state.ses_yanit_audio_mime = audio_mime or "audio/wav"
                    st.session_state.ses_yanit_lang = st.session_state.aktif_ses_dili
                    st.session_state.ses_yanit_call_id = ""
                    st.session_state.ses_yanit_request_id = ""
                    st.session_state.ses_yanit_end_call = False
                    st.session_state.ses_disarida_oku = True

# --- AKTİF TEMAYI UYGULA ---
v = st.session_state.son_veri
aktif_tema = v["tema"] if v else "sun"
is_day = bool(v.get("is_day", True)) if v else True
birim_sistemi = st.session_state.birim_sistemi
sicaklik_birim = "°F" if birim_sistemi == "imperial" else "°C"
ruzgar_birim = "mph" if birim_sistemi == "imperial" else "km/h"
aktif_palet = _tema_paleti_getir(aktif_tema, is_day)
_editorial_atmosfer_uygula(aktif_tema, rtl=(secili_dil in RTL_DILLER), is_day=is_day)

with h_col2:
    arama_oneri_sorgusu = (
        arama_olayi.get("query", "")
        if arama_olayi and arama_olayi.get("kind") == "typing"
        else ""
    )
    oneriler = _konum_onerileri(arama_oneri_sorgusu, dp["api_dil"]) if arama_oneri_sorgusu else []
    _LOCATION_SEARCH(
        language=dp["api_dil"],
        placeholder=dp["arama_placeholder"],
        button_label=dp["ara_buton"],
        geo_label=ui["geo_button"],
        geo_error=ui["geo_error"],
        empty_label=ui["empty_suggestions"],
        initial_query=st.session_state.get("arama_kutusu_ilk_deger", ""),
        suggestion_query=arama_oneri_sorgusu,
        suggestions=oneriler,
        theme=aktif_palet,
        rtl=(secili_dil in RTL_DILLER),
        key="weather_location_search",
    )

if hata_mesaji:
    st.error(hata_mesaji)
if harita_adi_bulunamadi:
    st.warning(ui["location_unknown"])

# --- SESLİ ARAMA & SESLİ DİNLEME PANELİ ---
sehir_selam = str(v["tam_ad"]).split(",")[0].strip() if v else st.session_state.son_sorgu
secili_ses_kodu = _ses_dili_kodu(secili_dil)
selam_metni = _sesli_selam_olustur(sehir_selam, secili_dil, dp)
ozet_metni = _hava_ozet_sesli(v, dp, ui, secili_dil, birim_sistemi) if v else selam_metni
aktif_ses_temasi = {
    "card": aktif_palet["card"],
    "card_strong": aktif_palet["card_strong"],
    "ink": aktif_palet["ink"],
    "muted": aktif_palet["muted"],
    "line": aktif_palet["line"],
    "pri": aktif_palet["pri"],
    "pri_ink": aktif_palet["pri_ink"],
    "dark": aktif_palet["dark"],
}
_VOICE_CALL(
    theme=aktif_ses_temasi,
    speech_lang=secili_ses_kodu,
    use_server_tts=bool(API_KEY),
    prefer_server_tts=bool(API_KEY),
    rtl=(secili_dil in RTL_DILLER),
    greeting_text=selam_metni,
    summary_text=ozet_metni,
    lbl_assistant_title=ui["voice_assistant_title"],
    lbl_assistant_sub=ui["voice_assistant_sub"],
    lbl_call=ui["voice_call"],
    lbl_listen=ui["voice_listen"],
    lbl_stop=ui["voice_stop"],
    lbl_hangup=ui["voice_hangup"],
    lbl_mute=ui["voice_mute"],
    lbl_unmute=ui["voice_unmute"],
    lbl_muted=ui["voice_muted"],
    lbl_replay=ui["voice_replay"],
    lbl_listening=ui["voice_listening"],
    lbl_thinking=ui["voice_thinking"],
    lbl_speaking=ui["voice_speaking"],
    lbl_tap_speak=ui["voice_tap_speak"],
    lbl_mic_blocked=ui["voice_mic_blocked"],
    lbl_no_speech=ui["voice_no_speech"],
    lbl_mic_error=ui["voice_mic_error"],
    lbl_unsupported=ui["voice_unsupported"],
    reply_id=st.session_state.ses_yanit_id,
    reply_text=st.session_state.ses_yanit_metni,
    reply_audio_b64=st.session_state.ses_yanit_audio_b64,
    reply_audio_mime=st.session_state.ses_yanit_audio_mime,
    reply_lang=st.session_state.ses_yanit_lang,
    reply_call_id=st.session_state.ses_yanit_call_id,
    reply_request_id=st.session_state.ses_yanit_request_id,
    end_call=st.session_state.ses_yanit_end_call,
    speak_outside_call=st.session_state.ses_disarida_oku,
    key="atmos_voice_call_widget"
)
if st.session_state.ses_yedek_ac:
    with st.expander(f"🎙️ {ui['voice_fallback_title']}", expanded=True):
        st.caption(ui["voice_fallback_help"])
        st.audio_input(ui["voice_fallback_title"], label_visibility="collapsed", key="ses_yedek_kayit")

with st.expander(f"💬 {ui['text_ask_title']}", expanded=False):
    with st.form("text_assistant_form", clear_on_submit=True):
        t_col1, t_col2 = st.columns([4.2, 1])
        with t_col1:
            metin_soru = st.text_input(
                ui["text_ask_title"],
                placeholder=ui["text_ask_placeholder"],
                label_visibility="collapsed",
                key="metin_asistan_soru",
            )
        with t_col2:
            metin_gonder = st.form_submit_button(ui["text_ask_button"])
    if metin_gonder and metin_soru.strip():
        with st.spinner(ui["voice_thinking"]):
            t_sonuc = _sesli_ajan_yanitla(
                metin_soru.strip(),
                st.session_state.son_veri,
                st.session_state.ses_gecmisi,
                secili_dil,
                dp,
                ui,
                aktif_bcp47=st.session_state.aktif_ses_dili,
                birim_sistemi=st.session_state.birim_sistemi,
                skip_tts=True,
            )
        st.session_state.metin_sohbet_son_soru = metin_soru.strip()
        st.session_state.metin_sohbet_son_yanit = t_sonuc["reply"]
        st.session_state.ses_gecmisi.append({"role": "caller", "text": metin_soru.strip()})
        st.session_state.ses_gecmisi.append({"role": "assistant", "text": t_sonuc["reply"]})
        st.session_state.ses_gecmisi = st.session_state.ses_gecmisi[-10:]
        if t_sonuc.get("new_data") and t_sonuc.get("new_location"):
            st.session_state.son_veri = t_sonuc["new_data"]
            st.session_state.aktif_konum_bilgi = t_sonuc["new_location"]
            st.session_state.son_sorgu = t_sonuc["new_location"]["name"]
            st.session_state.son_analiz = ""
            st.session_state.son_konumlar = _konumu_listeye_ekle(
                t_sonuc["new_location"], st.session_state.son_konumlar, 6
            )
            try:
                st.query_params["city"] = t_sonuc["new_location"]["name"]
            except Exception:
                pass
            st.rerun()
    if st.session_state.metin_sohbet_son_yanit:
        st.markdown(f"**{escape(st.session_state.metin_sohbet_son_soru)}**")
        st.info(st.session_state.metin_sohbet_son_yanit)

if st.session_state.rota_sonucu:
    rota_sonucu = st.session_state.rota_sonucu
    st.markdown(f"### {ui['route_weather']}: {rota_sonucu['start']} → {rota_sonucu['destination']}")
    if rota_sonucu["forecast_source"] == "MET Norway":
        st.info(ui["route_fallback_notice"])
    mesafe = rota_sonucu["distance_km"]
    mesafe_birim = "mi" if birim_sistemi == "imperial" else "km"
    if birim_sistemi == "imperial":
        mesafe *= 0.621371
    toplam_dakika = int(round(rota_sonucu["duration_seconds"] / 60))
    sure_metni = f"{toplam_dakika // 60} h {toplam_dakika % 60} min"
    cikis_metni = (
        ui["route_depart_now"]
        if rota_sonucu["depart_now"]
        else rota_sonucu["departure"].replace("T", " ")
    )
    rota_m1, rota_m2, rota_m3 = st.columns(3)
    rota_m1.metric(ui["route_distance"], f"{mesafe:.1f} {mesafe_birim}")
    rota_m2.metric(ui["route_duration"], sure_metni)
    rota_m3.metric(ui["route_departure"], cikis_metni)

    rota_nokta_adlari = (
        rota_sonucu["start"],
        ui["route_point_one"],
        ui["route_point_two"],
        rota_sonucu["destination"],
    )
    rota_satirlari = []
    rota_harita_noktalari = []
    for ad, tahmin in zip(rota_nokta_adlari, rota_sonucu["forecasts"]):
        sicaklik_degeri = tahmin["temperature_c"]
        ruzgar_degeri = tahmin["wind_speed_kmh"]
        sicaklik_metni = (
            "—" if sicaklik_degeri is None
            else f"{_sicaklik_birim(sicaklik_degeri, birim_sistemi)}{sicaklik_birim}"
        )
        ruzgar_metni = (
            "—" if ruzgar_degeri is None
            else f"{_ruzgar_birim(ruzgar_degeri, birim_sistemi)} {ruzgar_birim}"
        )
        yagis_degeri = tahmin["precipitation_probability"]
        yagis_metni = "—" if yagis_degeri is None else f"{yagis_degeri}%"
        kod = tahmin["weather_code"]
        durum = "—"
        if kod is not None and sicaklik_degeri is not None:
            rota_tema = _wmo_to_tema(kod, 0, 0, sicaklik_degeri, 0)
            durum = _tema_etiket_dil(rota_tema, dp)
        rota_satirlari.append({
            ui["route_point"]: ad,
            ui["route_eta"]: tahmin["eta"],
            ui["condition"]: durum,
            f"{ui['temperature']} ({sicaklik_birim})": sicaklik_metni,
            f"{ui['wind']} ({ruzgar_birim})": ruzgar_metni,
            ui["precipitation_chance"]: yagis_metni,
        })
        rota_harita_noktalari.append({
            "latitude": tahmin["latitude"],
            "longitude": tahmin["longitude"],
        })

    rota_tablo, rota_harita = st.columns([1.5, 1])
    with rota_tablo:
        st.dataframe(pd.DataFrame(rota_satirlari), hide_index=True, use_container_width=True)
    with rota_harita:
        st.map(pd.DataFrame(rota_harita_noktalari), zoom=5, height=260)

# --- ANA EKRAN YERLEŞİMİ ---
if v:
    ikon_temasi = _gunduz_gece_temasi(aktif_tema, is_day)
    durum_etiket = dp["durum"].get(ikon_temasi, "Açık")
    tarih_goster = v.get("yerel_tarih") or datetime.now().strftime('%d.%m.%Y')
    tarih_metni = f"{tarih_goster} • {dp['yerel_saat_etiket']}: {v['yerel_saat']} • {ui['source']}: {v['veri_kaynagi']}"
    sicaklik_goster = _sicaklik_birim(v["sicaklik"], birim_sistemi)
    hissedilen_goster = _sicaklik_birim(v["hissedilen"], birim_sistemi)
    ruzgar_goster = _ruzgar_birim(v["ruzgar"], birim_sistemi)
    pm25_goster = "—" if v["pm25"] is None else f"{float(v['pm25']):.1f}"
    pm10_sub = f"PM10: {float(v['pm10']):.1f} µg/m³" if v.get("pm10") is not None else ""
    uv_risk_anahtari = _uv_risk_anahtari(v.get("uv"))
    uv_goster = "—" if v.get("uv") is None else f"{float(v['uv']):.1f}"
    uv_sub = ui.get(uv_risk_anahtari, "") if uv_risk_anahtari else ui["uv_unavailable"]
    hamle_sub = (
        f"{ui['wind_gust']}: {_ruzgar_birim(v['ruzgar_hamlesi'], birim_sistemi)} {ruzgar_birim}"
        if v.get("ruzgar_hamlesi") is not None else ""
    )
    cig_sub = (
        f"{ui['dew_point']}: {_sicaklik_birim(v['cig_noktasi'], birim_sistemi)}{sicaklik_birim}"
        if v.get("cig_noktasi") is not None else ""
    )
    if v.get("gorunurluk_km") is not None:
        gorus_val = f"{v['gorunurluk_km']:.1f} km" if birim_sistemi == "metric" else f"{v['gorunurluk_km'] * 0.621371:.1f} mi"
    else:
        gorus_val = "—"
    bulut_sub = f"{ui['cloud_cover']}: %{v['bulutluluk']}" if v.get("bulutluluk") is not None else ""
    hi_g = _sicaklik_birim(v["hi"], birim_sistemi)
    lo_g = _sicaklik_birim(v["lo"], birim_sistemi)
    hilo_html = escape(
        dp["en_yuksek_dusuk"].format(hi=f"__HI__", lo=f"__LO__", basinc=f"__PR__")
    )
    hilo_html = (
        hilo_html
        .replace("__HI__°", f'<span class="ed-num">{hi_g}{sicaklik_birim}</span>')
        .replace("__LO__°", f'<span class="ed-num">{lo_g}{sicaklik_birim}</span>')
        .replace("__PR__ hPa", f'<span class="ed-num">{v["basinc"]} hPa</span>')
    )
    gun_isigi_html = ""
    if v.get("gun_dogumu") and v.get("gun_batimi"):
        gun_isigi_html = (
            f' · 🌅 {escape(ui["sunrise"])} <span class="ed-num">{escape(v["gun_dogumu"])}</span>'
            f' · 🌇 {escape(ui["sunset"])} <span class="ed-num">{escape(v["gun_batimi"])}</span>'
        )

    hero_sol, hero_sag = st.columns([1.05, 1.15])

    with hero_sol:
        st.markdown(_html_temizle(f"""
        <div class="ed-city">{escape(str(v['tam_ad']))}</div>
        <div class="ed-date">{escape(tarih_metni)}</div>
        <div class="ed-temp"><span class="ed-num">{sicaklik_goster}<span class="deg">{sicaklik_birim}</span></span></div>
        <div class="ed-cond">{_tema_ikon_svg(ikon_temasi, 34)} <span>{escape(durum_etiket)}</span></div>
        <div class="ed-hilo">{hilo_html}{gun_isigi_html}</div>
        """), unsafe_allow_html=True)
        konum = st.session_state.aktif_konum_bilgi
        konum_anahtari = _konum_anahtari(konum)
        favoride = any(_konum_anahtari(item) == konum_anahtari for item in st.session_state.favori_konumlar)
        if st.button(
            ui["favorite_remove"] if favoride else ui["favorite_add"],
            key="toggle_current_favorite"
        ):
            if favoride:
                st.session_state.favori_konumlar = [
                    item for item in st.session_state.favori_konumlar
                    if _konum_anahtari(item) != konum_anahtari
                ]
            else:
                st.session_state.favori_konumlar = _konumu_listeye_ekle(
                    konum,
                    st.session_state.favori_konumlar,
                    20
                )
            st.rerun()

    with hero_sag:
        m1, m2, m3 = st.columns(3)
        with m1:
            st.markdown(
                f'<div class="ed-metric"><div class="k">{escape(dp["hissedilen"])}</div><div class="v"><span class="ed-num">{hissedilen_goster}{sicaklik_birim}</span></div></div>',
                unsafe_allow_html=True,
            )
            st.markdown(
                f'<div class="ed-metric"><div class="k">{escape(ui["visibility"])}</div><div class="v"><span class="ed-num">{gorus_val}</span></div>'
                + (f'<div class="sub">{escape(ui["cloud_cover"])}: <span class="ed-num">{v["bulutluluk"]}%</span></div>' if v.get("bulutluluk") is not None else '')
                + '</div>',
                unsafe_allow_html=True,
            )
        with m2:
            st.markdown(
                f'<div class="ed-metric"><div class="k">{escape(dp["ruzgar"])} (<span class="ed-num">{escape(v["ruzgar_yon"])}</span>)</div><div class="v"><span class="ed-num">{ruzgar_goster} <span style="font-size:13px;opacity:0.75;">{ruzgar_birim}</span></span></div>'
                + (f'<div class="sub">{escape(ui["wind_gust"])}: <span class="ed-num">{_ruzgar_birim(v["ruzgar_hamlesi"], birim_sistemi)} {ruzgar_birim}</span></div>' if v.get("ruzgar_hamlesi") is not None else '')
                + '</div>',
                unsafe_allow_html=True,
            )
            st.markdown(
                f'<div class="ed-metric"><div class="k">{escape(dp["hava_kalitesi"])}</div><div class="v"><span class="ed-num">{pm25_goster} <span style="font-size:12px;opacity:0.75;">µg/m³</span></span></div>'
                + (f'<div class="sub">PM10: <span class="ed-num">{float(v["pm10"]):.1f} µg/m³</span></div>' if v.get("pm10") is not None else '')
                + '</div>',
                unsafe_allow_html=True,
            )
        with m3:
            st.markdown(
                f'<div class="ed-metric"><div class="k">{escape(dp["nem"])}</div><div class="v"><span class="ed-num">{v["nem"]}%</span></div>'
                + (f'<div class="sub">{escape(ui["dew_point"])}: <span class="ed-num">{_sicaklik_birim(v["cig_noktasi"], birim_sistemi)}{sicaklik_birim}</span></div>' if v.get("cig_noktasi") is not None else '')
                + '</div>',
                unsafe_allow_html=True,
            )
            st.markdown(
                f'<div class="ed-metric"><div class="k">{escape(ui["uv_index"])}</div><div class="v"><span class="ed-num">{uv_goster}</span></div>'
                + (f'<div class="sub">{escape(uv_sub)}</div>' if uv_sub else '')
                + '</div>',
                unsafe_allow_html=True,
            )

    veri_yasi_dakika = max(0, int((time.time() - v["veri_zamani_epoch"]) // 60))
    st.caption(
        f"{ui['updated']}: {v['guncelleme_zamani']} · "
        f"{ui['data_age'].format(minutes=veri_yasi_dakika)} · {ui['forecast_note']}"
    )
    if v["yedek_kaynak_kullanildi"]:
        st.info(ui["forecast_fallback"])
    if v["hava_kalite_durumu"] != "available":
        st.warning(ui["air_unavailable"])
    elif not v["pm25_available"]:
        st.caption(ui["pm25_unavailable"])
    uyarilar = _saatlik_uyarilar(v["saatlik"], aktif_tema)
    if uyarilar["rain"] or uyarilar["rain_now"]:
        rain_labels = ([ui["now"]] if uyarilar["rain_now"] else []) + uyarilar["rain"]
        rain_message = f"{ui['rain_alert']}: {', '.join(rain_labels)}"
        st.markdown(
            f'<div class="ed-weather-alert ed-weather-alert-rain" role="alert">{escape(rain_message)}</div>',
            unsafe_allow_html=True,
        )
    if uyarilar["snow"] or uyarilar["snow_now"]:
        snow_labels = ([ui["now"]] if uyarilar["snow_now"] else []) + uyarilar["snow"]
        snow_message = f"{ui['snow_alert']}: {', '.join(snow_labels)}"
        st.markdown(
            f'<div class="ed-weather-alert ed-weather-alert-snow" role="status">{escape(snow_message)}</div>',
            unsafe_allow_html=True,
        )
    if not any((uyarilar["rain"], uyarilar["rain_now"], uyarilar["snow"], uyarilar["snow_now"])):
        st.caption(ui["no_alert"])

    rapor_gunleri = []
    if v.get("gunluk"):
        rapor_gunleri.append(
            (v["gunluk"][0], v.get("bugun_saatlik", []), ui["today_report"], ui["today"])
        )
    if len(v["gunluk"]) > 1:
        rapor_gunleri.append(
            (v["gunluk"][1], v.get("yarin_saatlik", []), ui["tomorrow_report"], ui["tomorrow"])
        )

    rapor_kolonlari = st.columns(len(rapor_gunleri)) if rapor_gunleri else []
    for r_col, (rapor_gunu, rapor_saatlik, rapor_baslik, rapor_gun_etiketi) in zip(rapor_kolonlari, rapor_gunleri):
        best_window = _en_iyi_disari_penceresi(rapor_saatlik)
        if best_window:
            saat_araligi = f"{best_window['baslangic']}–{best_window['bitis']}"
            advice_template = ui["outdoor_advice"] if best_window["uygun"] else ui["caution_advice"]
            advice_text = advice_template.replace("km/h", ruzgar_birim).format(
                hours=saat_araligi,
                rain=best_window["yagis"],
                wind=_ruzgar_birim(best_window["ruzgar"], birim_sistemi)
            )
            extra_tips = []
            if best_window["yagis"] >= 40:
                extra_tips.append(ui["umbrella_tip"])
            if best_window["ruzgar"] >= 35:
                extra_tips.append(ui["wind_tip"])
            if best_window["hissedilen"] <= 8:
                extra_tips.append(ui["cold_tip"])
            elif best_window["hissedilen"] >= 27:
                extra_tips.append(ui["heat_tip"])
            if not extra_tips:
                extra_tips.append(ui["mild_tip"])
            advice_text += "".join(extra_tips)
            advice_class = "" if best_window["uygun"] else " caution"
            advice_time = f'<div class="ed-report-recommendation-time"><span class="ed-num">{escape(saat_araligi)}</span></div>'
        else:
            advice_text = ui["advice_unavailable"]
            advice_class = " caution"
            advice_time = ""

        with r_col:
            st.markdown(
                _html_temizle(f"""
                <div class="ed-tomorrow-report">
                    <div class="ed-report-head">
                        <div>
                            <div class="ed-report-eyebrow">{escape(rapor_baslik)}</div>
                            <div class="ed-report-location">{escape(v['tam_ad'])}</div>
                        </div>
                        <div class="ed-report-date">
                            <span>{escape(str(rapor_gunu['tarih']))}</span>
                            <small>{escape(rapor_gun_etiketi)}</small>
                        </div>
                    </div>
                    <div class="ed-report-main">
                        <div class="ed-report-condition">
                            {_tema_ikon_svg(rapor_gunu['tema'], 42)}
                            <span>{escape(str(rapor_gunu['durum']))}</span>
                        </div>
                        <div class="ed-report-temperature">
                            <span class="ed-report-label">{escape(ui['temperature_range'])}</span>
                            <div class="ed-report-temps">
                                <div class="ed-report-temp-card">
                                    <span class="ed-report-temp-label">&#8595; {escape(ui['minimum'])}</span>
                                    <strong class="ed-report-temp-value low"><span class="ed-num">{escape(str(_sicaklik_birim(rapor_gunu['min'], birim_sistemi)))}{sicaklik_birim}</span></strong>
                                </div>
                                <div class="ed-report-temp-card">
                                    <span class="ed-report-temp-label">&#8593; {escape(ui['maximum'])}</span>
                                    <strong class="ed-report-temp-value high"><span class="ed-num">{escape(str(_sicaklik_birim(rapor_gunu['max'], birim_sistemi)))}{sicaklik_birim}</span></strong>
                                </div>
                            </div>
                        </div>
                    </div>
                    <div class="ed-report-metrics">
                        <div class="ed-report-metric">
                            <span>{escape(ui['precipitation_chance'])}</span>
                            <strong><span class="ed-num">{escape(str(rapor_gunu['yagis']))}%</span></strong>
                        </div>
                        <div class="ed-report-metric">
                            <span>{escape(dp['kolon_ruzgar'])}</span>
                            <strong><span class="ed-num">{escape(str(_ruzgar_birim(rapor_gunu['ruzgar'], birim_sistemi)))} {ruzgar_birim}</span></strong>
                        </div>
                    </div>
                    <div class="ed-report-recommendation{advice_class}">
                        <div class="ed-report-recommendation-title">{escape(ui['best_hours'])}</div>
                        {advice_time}
                        <div class="ed-report-recommendation-text">{escape(advice_text)}</div>
                    </div>
                    <div class="ed-report-footnote">
                        {escape(ui['report_location_hint'])} {escape(ui['report_delivery_hint'])}
                    </div>
                </div>
                """),
                unsafe_allow_html=True
            )

    # --- SAATLİK ŞERİT ---
    saat_kartlari = "".join([
        f'<div class="ed-hr"><div class="h"><span class="ed-num">{s["saat"]}</span></div>{_tema_ikon_svg(s["tema"], 26)}<div class="t"><span class="ed-num">{_sicaklik_birim(s["sicaklik"], birim_sistemi)}{sicaklik_birim}</span></div></div>'
        for s in v["saatlik"]
    ])
    st.markdown(_html_temizle(f"""
    <div class="ed-panel">
        <div class="ed-panel-title">{dp["saatlik_serit_baslik"]}</div>
        <div class="ed-hours">{saat_kartlari}</div>
    </div>
    """), unsafe_allow_html=True)

    # --- 7 GÜNLÜK NET TAHMİN TABLOSU & SAATLİK DETAYLI TELEMETRİ ---
    alt_sol, alt_sag = st.columns([1.15, 1])
    with alt_sol:
        gun_satirlari = "".join([
            f'<div class="ed-d7-row">'
            f'<div><div class="ed-d7-day">{g["gun"]}</div><div class="ed-d7-date"><span class="ed-num">{g["tarih"]}</span></div></div>'
            f'<div class="ed-d7-cond">{_tema_ikon_svg(g["tema"], 20)}<span>{g["durum"]}</span></div>'
            f'<span class="ed-lo-val"><span class="ed-num">{_sicaklik_birim(g["min"], birim_sistemi)}{sicaklik_birim}</span></span>'
            f'<span class="ed-hi-val"><span class="ed-num">{_sicaklik_birim(g["max"], birim_sistemi)}{sicaklik_birim}</span></span>'
            f'<span><span class="ed-num">{g["yagis"]}%</span></span>'
            f'<span><span class="ed-num">{_ruzgar_birim(g["ruzgar"], birim_sistemi)} {ruzgar_birim}</span></span>'
            f'</div>'
            for g in v["gunluk"]
        ])
        st.markdown(_html_temizle(f"""
        <div class="ed-panel">
            <div class="ed-panel-title">{dp["gunluk_tablo_baslik"]}</div>
            <div class="ed-d7-header">
                <span>{dp["kolon_gun"]}</span>
                <span>{dp["kolon_durum"]}</span>
                <span>{dp["kolon_min"]} <span class="ed-num">{sicaklik_birim}</span></span>
                <span>{dp["kolon_maks"]} <span class="ed-num">{sicaklik_birim}</span></span>
                <span>{dp["kolon_yagis"]}</span>
                <span>{dp["kolon_ruzgar"]} <span class="ed-num">({ruzgar_birim})</span></span>
            </div>
            {gun_satirlari}
        </div>
        """), unsafe_allow_html=True)

    with alt_sag:
        deger_satirlari = "".join([
            f'<div class="ed-val-row">'
            f'<span><span class="ed-num">{s["saat"]}</span></span>'
            f'{_tema_ikon_svg(s["tema"], 20)}'
            f'<span class="ed-val-bold"><span class="ed-num">{_sicaklik_birim(s["sicaklik"], birim_sistemi)}{sicaklik_birim}</span></span>'
            f'<span><span class="ed-num">{_sicaklik_birim(s["hissedilen"], birim_sistemi)}{sicaklik_birim}</span></span>'
            f'<span><span class="ed-num">{s["yagis"]}%</span></span>'
            f'<span><span class="ed-num">{_ruzgar_birim(s["ruzgar"], birim_sistemi)} {ruzgar_birim}</span></span>'
            f'</div>'
            for s in v["saatlik"][:9]
        ])
        st.markdown(_html_temizle(f"""
        <div class="ed-panel">
            <div class="ed-panel-title">{dp["saatlik_tablo_baslik"]}</div>
            <div class="ed-val-header">
                <span>{dp["kolon_saat"]}</span>
                <span>{dp["kolon_hava"]}</span>
                <span>{dp["kolon_sic"]} <span class="ed-num">{sicaklik_birim}</span></span>
                <span>{dp["kolon_his"]} <span class="ed-num">{sicaklik_birim}</span></span>
                <span>{dp["kolon_yagis"]}</span>
                <span>{dp["kolon_ruzgar"]} <span class="ed-num">({ruzgar_birim})</span></span>
            </div>
            {deger_satirlari}
        </div>
        """), unsafe_allow_html=True)

    # --- GEMINI AI SİNOPTİK BRİFİNGİ & UYDU HARİTASI ---
    ai_col, map_col = st.columns([1.6, 1])
    with ai_col:
        with st.container(border=True):
            st.markdown(f'<div class="ed-panel-title">{escape(dp["brifing_baslik"])}</div>', unsafe_allow_html=True)
            ai_alani = st.empty()
            if not st.session_state.son_analiz:
                st.session_state.son_analiz = _yapay_zeka_sinoptik_brifing(
                    _metin_rapor_birimlendir(v["metin_rapor"], birim_sistemi),
                    v["tam_ad"],
                    ai_alani,
                    dp,
                )
            else:
                ai_alani.markdown(st.session_state.son_analiz)

    with map_col:
        with st.container(border=True):
            st.markdown(f'<div class="ed-panel-title">{escape(dp["harita_baslik"])}</div>', unsafe_allow_html=True)
            sat_lat = float(v["enlem"])
            sat_lon = float(v["boylam"])
            sat_label = json.dumps(str(v["tam_ad"]))
            lbl_sat = json.dumps(ui["map_layer_satellite"])
            lbl_dark = json.dumps(ui["map_layer_dark"])
            lbl_street = json.dumps(ui["map_layer_street"])
            default_layer = "sat"
            satellite_html = f"""<!doctype html>
<html>
<head>
  <meta charset="utf-8">
  <link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css">
  <style>
    html, body, #satmap {{ margin: 0; padding: 0; width: 100%; height: 290px; border-radius: 16px; overflow: hidden; background: #0f172a; }}
  </style>
</head>
<body>
  <div id="satmap"></div>
  <script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
  <script>
    const map = L.map("satmap").setView([{sat_lat}, {sat_lon}], 9);
    const sat = L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{{z}}/{{y}}/{{x}}", {{
      maxZoom: 18,
      attribution: "Tiles &copy; Esri"
    }});
    const dark = L.tileLayer("https://{{s}}.basemaps.cartocdn.com/dark_all/{{z}}/{{x}}/{{y}}{{r}}.png", {{
      maxZoom: 18,
      attribution: "&copy; OpenStreetMap &copy; CARTO"
    }});
    const street = L.tileLayer("https://{{s}}.tile.openstreetmap.org/{{z}}/{{x}}/{{y}}.png", {{
      maxZoom: 18,
      attribution: "&copy; OpenStreetMap"
    }});
    ({default_layer}).addTo(map);
    const layers = {{}};
    layers[{lbl_sat}] = sat;
    layers[{lbl_dark}] = dark;
    layers[{lbl_street}] = street;
    L.control.layers(layers, null, {{ position: "topright" }}).addTo(map);
    L.marker([{sat_lat}, {sat_lon}]).addTo(map).bindPopup({sat_label});
  </script>
</body>
</html>"""
            components.html(satellite_html, height=294)

    # --- İNTERAKTİF ANALİZ GRAFİĞİ PANELİ ---
    st.markdown("<br>", unsafe_allow_html=True)
    tab_saatlik, tab_haftalik = st.tabs([dp["sekme_18s"], dp["sekme_7g"]])
    with tab_saatlik:
        st.plotly_chart(
            _saatlik_analiz_grafigi(v["saatlik"], aktif_tema, dp, is_day, birim_sistemi),
            use_container_width=True,
            config={"displayModeBar": False},
        )
    with tab_haftalik:
        st.plotly_chart(
            _haftalik_analiz_grafigi(v["gunluk"], aktif_tema, dp, is_day, birim_sistemi),
            use_container_width=True,
            config={"displayModeBar": False},
        )

    with st.expander(ui["compare"], expanded=False):
        st.caption(ui["compare_help"])
        with st.form("compare_add_city_form", clear_on_submit=True):
            cmp_c1, cmp_c2 = st.columns([4, 1])
            with cmp_c1:
                cmp_yeni_sehir = st.text_input(
                    ui["compare_add_placeholder"],
                    placeholder=ui["compare_add_placeholder"],
                    label_visibility="collapsed",
                    key="karsilastirma_yeni_sehir",
                )
            with cmp_c2:
                cmp_ekle = st.form_submit_button(ui["compare_add_button"])
        if cmp_ekle and cmp_yeni_sehir.strip():
            bulunan = _strict_konum_bul(cmp_yeni_sehir.strip(), dp["api_dil"])
            if bulunan:
                yeni_konum = bulunan[0]
                st.session_state.karsilastirma_ek_konumlar = _konumu_listeye_ekle(
                    yeni_konum, st.session_state.karsilastirma_ek_konumlar, 12
                )
                secili_mevcut = list(st.session_state.get("karsilastirma_konumlari", []))
                yeni_tuple = (
                    yeni_konum["etiket"],
                    float(yeni_konum["latitude"]),
                    float(yeni_konum["longitude"]),
                )
                if yeni_tuple not in secili_mevcut and len(secili_mevcut) < 3:
                    secili_mevcut.append(yeni_tuple)
                    st.session_state["karsilastirma_konumlari"] = secili_mevcut
            else:
                st.warning(ui["compare_add_error"].format(sehir=cmp_yeni_sehir.strip()))

        karsilastirma_konumlari = []
        karsilastirma_anahtarlari = set()
        hazir_sehirler = [
            {"etiket": f"{ad}, {ulke}" if ad == bolge else f"{ad}, {bolge}, {ulke}", "latitude": en, "longitude": boy}
            for ad, bolge, ulke, _kod, en, boy in _BASLANGIC_KONUM_ONERILERI
            if _kod
        ]
        olasi_konumlar = [st.session_state.aktif_konum_bilgi]
        olasi_konumlar.extend(st.session_state.karsilastirma_ek_konumlar)
        olasi_konumlar.extend(st.session_state.favori_konumlar)
        olasi_konumlar.extend(st.session_state.son_konumlar)
        olasi_konumlar.extend(hazir_sehirler)
        for konum in olasi_konumlar:
            if not konum:
                continue
            anahtar = _konum_anahtari(konum)
            if anahtar in karsilastirma_anahtarlari:
                continue
            karsilastirma_anahtarlari.add(anahtar)
            karsilastirma_konumlari.append(
                (konum["etiket"], float(konum["latitude"]), float(konum["longitude"]))
            )

        secili_karsilastirma = st.multiselect(
            ui["choose_location"],
            options=karsilastirma_konumlari,
            default=karsilastirma_konumlari[:1],
            format_func=lambda konum: konum[0],
            max_selections=3,
            key="karsilastirma_konumlari"
        )
        if len(secili_karsilastirma) >= 2:
            karsilastirma_df = pd.DataFrame(
                _karsilastirma_verisi(tuple(secili_karsilastirma))
            )
            for alan in ("temperature", "minimum", "maximum"):
                if alan in karsilastirma_df:
                    sayilar = pd.to_numeric(karsilastirma_df[alan], errors="coerce")
                    karsilastirma_df[alan] = sayilar.map(
                        lambda value: _sicaklik_birim(value, birim_sistemi)
                        if pd.notna(value) else value
                    )
            if "wind" in karsilastirma_df:
                ruzgar_degerleri = pd.to_numeric(karsilastirma_df["wind"], errors="coerce")
                karsilastirma_df["wind"] = ruzgar_degerleri.map(
                    lambda value: _ruzgar_birim(value, birim_sistemi)
                    if pd.notna(value) else value
                )
            if "weather_code" in karsilastirma_df:
                karsilastirma_df["weather_code"] = karsilastirma_df["weather_code"].map(
                    lambda kod: _tema_etiket_dil(_wmo_to_tema(kod), dp) if pd.notna(kod) else "—"
                )
            karsilastirma_df = karsilastirma_df.rename(columns={
                "location": ui["location"],
                "temperature": f"{ui['temperature']} ({sicaklik_birim})",
                "minimum": f"{ui['minimum']} ({sicaklik_birim})",
                "maximum": f"{ui['maximum']} ({sicaklik_birim})",
                "humidity": f"{ui['humidity']} (%)",
                "wind": f"{ui['wind']} ({ruzgar_birim})",
                "precipitation": ui["precipitation"],
                "weather_code": ui["condition"],
                "error": ui["error"],
            })
            st.dataframe(karsilastirma_df, hide_index=True, use_container_width=True)

    st.markdown(
        _html_temizle(f"""
        <div class="ed-footer">
            <div>{escape(ui['footer_disclaimer'])}</div>
            <div style="margin-top:4px;">{escape(ui['pm25_explanation'])} {escape(ui['uv_explanation'])}</div>
        </div>
        """),
        unsafe_allow_html=True,
    )
