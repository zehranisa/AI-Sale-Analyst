import os
import requests # hem openroutera hem tavilye istek atmak icin, eski projede pyodbc ile db ye baglanıyorduk simdi ai ve web icin de requests kullanıyoruz
import pyodbc # pythondan mssql e baglanmak icin, bu hic degismedi
import pandas as pd # veriyi tablo formatinda tutmak icin, pd kisaltması kullanıyoruz
import time # bekleme islemi icin, retry mekanizmasinda 3 sn bekletiyoruz
from fastapi import FastAPI # web servisi olusturmak icin, api katmanımız
from pydantic import BaseModel # gelen verinin format kontrolu, soru str mi diye bakar
from tavily import TavilyClient # internette arama yapmak icin, guncel fiyat vs icin kullanıyoruz

# ---- OPENROUTER AYARLARI ----
# Onceden Gemini kullanıyorduk ama gunluk 20 istek kotası doluyordu
# OpenRouter uzerinden ucretsiz modeller kullanıyoruz, daha yuksek kota
OPENROUTER_API_KEY = "---"
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions" # tum istekler bu adrese gidiyor
MODEL = "poolside/laguna-m.1:free"
# ---- TAVILY AYARLARI ----
# Tavily bir web arama motoru api si, kullanici guncel fiyat vb sorduğunda internette arama yapar
# Gemini veritabanini goremedigi gibi, ai da guncel internet bilgisini bilmiyor
# Tavily bu boslugu dolduruyor
tavily = TavilyClient(api_key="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")

# ---- NORTHWIND TABLO ŞEMASI ----
# AI veritabanini goremez, o yuzden her sorguda ona tablolarimizi yazili olarak anlatiyoruz
# Boylece hangi tablodan hangi kolonu cekeceğini bilip dogru sql yazabiliyor
SCHEMA = """
Tablolar:
- Products(ProductID, ProductName, UnitPrice, UnitsInStock, CategoryID, SupplierID)
- Customers(CustomerID, CompanyName, ContactName, Country)
- Orders(OrderID, CustomerID, EmployeeID, OrderDate)
- "Order Details"(OrderID, ProductID, UnitPrice, Quantity, Discount)
- Employees(EmployeeID, FirstName, LastName)
"""

# ---- AI ISTEGI GONDER FONKSIYONU ----
# Onceden bu fonksiyon gemini_istegi_gonder di, simdi openrouter kullandigimiz icin ismi degisti
# Ama mantik ayni: prompt u al, openroutera gonder, cevabi don
# Hata olursa 3 saniye bekleyip 4 kez dene, hala olmazsa hata mesaji gonder
def ai_istegi_gonder(prompt, deneme_sayisi=4):
    # openroutera gonderilen istek basligı, kimlik dogrulama burada yapiliyor
    headers = {
        "Authorization": f"Bearer {OPENROUTER_API_KEY}", # api key buraya giriliyor
        "Content-Type": "application/json" # json formatinda gonderiyoruz
    }
    # openroutera gonderilen asil paket: hangi model, ne sordugumuz
    payload = {
        "model": MODEL,
        "messages": [{"role": "user", "content": prompt}] # kullanici rolu ile prompt gonderiyoruz
    }

    for deneme in range(deneme_sayisi): # en fazla 4 kez dene
        try:
            # openroutera post isteği at, 30 saniye bekle, cevap gelmezse timeout
            response = requests.post(OPENROUTER_URL, headers=headers, json=payload, timeout=30)
            response.raise_for_status() # 4xx 5xx gibi hata kodlari varsa exception firlatir
            data = response.json() # gelen cevabi json a cevir
            return data["choices"][0]["message"]["content"].strip() # ai nin yazdigi metni al, boslukları temizle
        except Exception as e:
            if deneme < deneme_sayisi - 1: # hala deneme hakkimiz varsa
                time.sleep(3) # 3 saniye bekle, sonra tekrar dene
            else:
                raise Exception(f"Yapay zeka istegi basarisiz oldu: {str(e)}") # 4 denemede de olmadiysa hata firlatir

# ---- GUNCEL FIYAT ARAMA FONKSIYONU ----
# Kullanici guncel fiyat, enflasyon, piyasa değeri gibi bir sey sorduğunda bu fonksiyon calisir
# Tavily ile internette arama yapar, ilk 3 sonucun metnini birlestirir ve dondurur
# Bu metin daha sonra ai nin aciklama yaparken kullanacagi ek bilgi olarak verilir
def guncel_fiyat_ara(urun_adi):
    try:
        print(f"TAVILY ARAMA YAPILIYOR: {urun_adi}")
        sonuc = tavily.search(
            query=f"{urun_adi} current market price 2024 2025",
            max_results=3
        )
        metinler = [r["content"] for r in sonuc["results"]]
        sonuc_metni = "\n".join(metinler)
        print(f"TAVILY SONUCU: {sonuc_metni[:200]}")
        return sonuc_metni
    except Exception as e:
        print(f"TAVILY HATASI: {str(e)}")
        return f"Guncel fiyat aramasi yapilamadi: {str(e)}"

# ---- GUNCEL FIYAT SORUSU MU KONTROLU ----
# Kullanicinin sorusunda "guncel fiyat", "enflasyon", "piyasa fiyati" gibi kelimeler var mi diye bakar
# Varsa Tavily ile web araması yapilmasi gerektigini anlariz
# Bu kontrol sayesinde her sorguda web aramasi yapmiyoruz, sadece gerektiginde yapıyoruz
def guncel_fiyat_sorusu_mu(soru):
    # elle anahtar kelime listesi yerine ai ya soruyoruz, o daha iyi anlıyor
    prompt = f"""
Kullanıcı şu soruyu sordu: "{soru}"

Bu soru güncel piyasa fiyatı, enflasyon, bugünkü değer, fiyat karşılaştırması 
veya internetten güncel bilgi gerektiriyor mu?

Sadece "EVET" veya "HAYIR" yaz, başka hiçbir şey yazma.
"""
    cevap = ai_istegi_gonder(prompt)
    return "EVET" in cevap.upper()
# ---- SORUYU SQL E CEVIR FONKSIYONU ----
# Kullanicinin dogal dil sorusunu alip ai ya gonderiyoruz
# Ai ya hem sema yi hem soruyu veriyoruz ki dogru sql yazabilsin
# Alakasiz soru ise ALAKASIZ_SORU metni donuyor, sql donmuyor
def soruyu_sqle_cevir(soru):
    prompt = f"""
Sen bir SQL uzmanısın. Aşağıdaki şemaya göre, kullanıcının sorusuna cevap verecek
bir Microsoft SQL Server (T-SQL) sorgusu yaz.

Şema:
{SCHEMA}

Kullanıcı sorusu: {soru}

Eğer bu soru veritabanıyla, satışlarla, ürünlerle, müşterilerle veya çalışanlarla
İLGİLİ DEĞİLSE (örneğin "merhaba", "naber", "sen kimsin" gibi alakasız bir mesajsa),
SQL üretme. Bunun yerine SADECE şu metni aynen döndür:
ALAKASIZ_SORU

Eğer soru veritabanıyla ilgiliyse, SADECE SQL kodu döndür. Açıklama yazma,
markdown (```sql gibi) kullanma.
"""
    return ai_istegi_gonder(prompt) # hazirlanan promptu ai ya gonderiyoruz

# ---- SQL GUVENLIK KONTROLU ----
# Ai bazen kullanicinin istedigi seye gore DELETE, DROP, UPDATE gibi tehlikeli sql yazabilir
# Bunu calistirmadan once kontrol ediyoruz, tehlikeli kelime varsa engelliyoruz
# Sadece SELECT e izin veriyoruz, yani sadece veri okuyabiliriz, silemeyiz degistiremeyiz
def sql_guvenli_mi(sql):
    tehlikeli_kelimeler = ["DELETE", "DROP", "INSERT", "UPDATE", "TRUNCATE", "ALTER", "CREATE", "EXEC", "EXECUTE"]
    sql_upper = sql.upper() # buyuk kucuk harf farki olmadan kontrol etmek icin
    for kelime in tehlikeli_kelimeler:
        if kelime in sql_upper:
            return False, kelime # tehlikeli kelime bulundu, False ve o kelimeyi dondur
    return True, None # tehlikeli bir sey yok, True dondur

# ---- SQL CALISTIRMA FONKSIYONU ----
# Ai nin urettigi sql i alip northwind veritabaninda calistiriyor
# Baglanti kuruluyor, sorgu calistiriliyor, sonuclar aliniyor, baglanti kapatiliyor
def sqlyi_calistir(sql):
    conn = pyodbc.connect(
        "DRIVER={ODBC Driver 17 for SQL Server};"
        "SERVER=ZEHRANISA\\SQLEXPRESS;" # bizim sql server sunucu adimiz
        "DATABASE=Northwind;" # kullandigimiz veritabani
        "Trusted_Connection=yes;" # windows kullanici bilgilerimle girebilsin, sifre sormasin
    )
    cursor = conn.cursor() # cursor, baglanti uzerinden komut gonderip almamizi saglar
    cursor.execute(sql) # ai nin urettigi sql kodu burada northwind de calistirilir
    columns = [column[0] for column in cursor.description] # sutun isimlerini listeye topluyoruz
    rows = cursor.fetchall() # sorgunun tum satir sonuclarini getiriyor
    conn.close() # islimiz bitti, baglantıyı kapatiyoruz, gereksiz acik kalmasin
    return columns, rows # sutun isimleri ve satirlari donduruyoruz

# ---- SONUCU ACIKLAYAN METIN FONKSIYONU ----
# Veritabanindan gelen tabloyu ve kullanicinin sorusunu ai ya veriyor
# Ai bunu 2-3 cumlede turkce olarak ozetliyor
# Eger web aramasi yapildiysa (tavily) o bilgiyi de ai ya veriyoruz ki karsilastirma yapabilsin
def sonucu_aciklayan_metin(soru, df, web_bilgisi=None):
    web_kismi = ""
    if web_bilgisi: # eger tavily den web bilgisi geldiyse bunu prompta ekliyoruz
        web_kismi = f"""
Ayrica internetten su guncel bilgi bulundu:
{web_bilgisi}

Bu guncel bilgiyi de kullanarak karsilastirma yap, enflasyon veya fiyat yorumu ekle.
"""
    prompt = f"""
Kullanıcı şunu sordu: "{soru}"

Veritabanından şu sonuç geldi (tablo halinde):
{df.to_string(index=False)}
{web_kismi}
Bu sonucu kullanıcıya 2-3 cümlelik basit, anlaşılır bir Türkçe açıklama olarak özetle.
Sayısal verileri yorumla ama tabloyu tekrar yazma.
"""
    return ai_istegi_gonder(prompt)


# ---- FASTAPI WEB SERVISI ----
# Bu kisim, tum fonksiyonlarimizi internetten erisilebilir bir api haline getiriyor
# Streamlit buraya istek atiyor, buradan cevap aliyor
app = FastAPI() # web servisi nesnesi olusturduk, ismi app

# Gelen istegin formatini tanimliyoruz: icinde "soru" adinda bir metin olmali
class Soru(BaseModel):
    soru: str # str = metin demek, sayi veya baska bir sey kabul etmez

# /ask adresine POST istegi geldiginde bu fonksiyon calisir
# Streamlit her soru sorduğunda buraya geliyor
@app.post("/ask")
def ask(istek: Soru):
    try:
        # 1. adim: kullanicinin sorusunu sql e ceviriyoruz
        sql = soruyu_sqle_cevir(istek.soru)

        # 2. adim: eger alakasiz soru ise ozel mesaj dondur, sql calistirma
        if sql.strip() == "ALAKASIZ_SORU":
            return {
                "alakasiz": True,
                "mesaj": "Bu bir veritabanı/satış sorusu gibi görünmüyor. "
                         "Ben Northwind veritabanındaki satışlar, ürünler, müşteriler "
                         "ve çalışanlarla ilgili sorularına cevap verebilirim. "
                         "Örneğin: 'En çok satılan 5 ürün hangileri?' gibi bir şey sorabilirsin."
            }

        # 3. adim: sql guvenlik kontrolu, tehlikeli komutlar varsa engelle
        guvenli, tehlikeli_kelime = sql_guvenli_mi(sql)
        if not guvenli:
            return {
                "sql": sql,
                "hata": f"Güvenlik engeli: Bu sorgu '{tehlikeli_kelime}' içeriyor. "
                        f"Yalnızca veri okuma (SELECT) işlemlerine izin verilmektedir."
            }

        # 4. adim: sql i northwind veritabaninda calistir
        try:
            columns, rows = sqlyi_calistir(sql)
        except pyodbc.Error as db_err:
            # sql calistirma hatasi varsa (yanlis kolon adi vb), hatayi goster
            return {"sql": sql, "hata": f"Veritabanı çalıştırma hatası: {str(db_err)}"}

        # 5. adim: gelen veriyi pandas dataframe e cevir (tablo yapisi)
        df = pd.DataFrame.from_records(rows, columns=columns)

        # 6. adim: guncel fiyat sorusu mu diye kontrol et
        # Eger oylesse tavily ile internette ara ve web bilgisini al
        web_bilgisi = None
        if guncel_fiyat_sorusu_mu(istek.soru):
            ilk_deger = str(rows[0][0]) if rows else istek.soru # tablodaki ilk urunu arama sorusu olarak kullan
            web_bilgisi = guncel_fiyat_ara(ilk_deger)

        # 7. adim: ai dan turkce aciklama al (varsa web bilgisini de ekle)
        aciklama = sonucu_aciklayan_metin(istek.soru, df, web_bilgisi)

        # 8. adim: tum sonuclari streamlit e gonder
        return {
            "sql": sql,
            "columns": columns,
            "rows": df.values.tolist(),
            "aciklama": aciklama,
            "web_arama": web_bilgisi is not None # web aramasi yapildi mi bilgisi
        }
    except Exception as e:
        # Hicbir adimda beklenmedik bir hata olursa buraya duser, program catlamaz
        return {"sql": "", "hata": f"Sistemsel bir hata oluştu: {str(e)}"}