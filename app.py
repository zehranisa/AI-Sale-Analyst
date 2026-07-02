import streamlit as st #web arayuznu olustumak ıcn kullanıyoruz buna da st dıre kıslattık
import requests # streamlıtın arka planda calısan pythonapısı ıle konusabılmesı ııcın
import pandas as pd #verılerı yablo seklıne sokabılmek ıcın verı analız kutp


#sayfa duzenı
st.set_page_config(page_title="AI Satış Analisti", page_icon="🤖", layout="wide")

# Geçmişi saklamak için session_state kullanıyoruz
if "gecmis" not in st.session_state:
    st.session_state.gecmis = []

# ---- Sidebar ----
with st.sidebar: #ıcıne yazılan her seyı ekranın solndakı menuye koycak
    st.header("📜 Geçmiş Sorular")
    if st.session_state.gecmis:
        for i, kayit in enumerate(reversed(st.session_state.gecmis)): # en son sorulan en uste cıkcak
            if st.button(f"🔎 {kayit['soru']}", key=f"gecmis_{i}"): #dongu ıcınde buton oolsuturuken bnzersız eky olmalı ondan key uretıyo
                st.session_state.secilen = kayit
    else:
        st.write("Henüz soru sorulmadı.")

    if st.button("🗑️ Geçmişi temizle"):
        st.session_state.gecmis = [] # eger tıklarsa kullanıcı gecmıten bı seye o sorunun tum veılkerı ekrana gelır suan sorulmus gıbı
        st.rerun() #gecmıs temızlenırse her sey gıder

# ---- Ana başlık ----
st.title("🤖 AI Satış Analisti")
st.caption("Northwind veritabanına doğal dilde soru sor, AI senin için SQL üretip cevaplasın.")

soru = st.text_input("Sorunuzu yazın:", placeholder="Örn: En çok satılan 5 ürün hangileri?")

col1, col2 = st.columns([1, 5])
with col1:
    sor_basildi = st.button("🔍 Sor", use_container_width=True)


#eger kı sor a basılırsa ve soru varsa buraya duser
if sor_basildi and soru:
    with st.spinner("Düşünüyorum..."): #yapayu zeka calısırken kullancııya dusunuyorum dıye cıkar spınner denır buna
        response = requests.post( #response u  şu suncuuya gıt json paketınde gonder ıcınde soruyu sor ve anla
            "http://127.0.0.1:8000/ask",
            json={"soru": soru}
        )
        data = response.json() #bana cevapları grafıklerı tabloları vb yanıt olarak responsne eder doner
#jsona cevırırkı python rahat okusn

    # Geçmişe kaydet
    st.session_state.gecmis.append({"soru": soru, "data": data})
    st.session_state.secilen = {"soru": soru, "data": data}



#SONUCU GOSTEMREK ICIN
# EGer hafızanda  suan soru cevap varsa veya gecmısten bı seye tıklanmadıysa  bu blok calısmaz
if "secilen" in st.session_state:
    kayit = st.session_state.secilen
    data = kayit["data"]
#bunlar tasarım cızgı e  emojı fln
    st.divider()
    st.markdown(f"### ❓ {kayit['soru']}")


#eger  alakasız bı soru elırse hata mesajı cevrılır
    if data.get("alakasiz"):
        st.warning(data["mesaj"])

        #eger kı yapay zekanın urettıgı sqlde hata varsa onu da gosteırır
    elif "hata" in data:
        if "Güvenlik engeli" in data["hata"]:
            st.warning("🔒 " + data["hata"])
        else:
            st.error("Bir hata oluştu, SQL çalıştırılamadı:")
            st.code(data["hata"])
            with st.expander("Üretilen SQL'i gör"):
                st.code(data["sql"], language="sql")
    else:
        #eger kı her sey yolundaysa acıklamasını gosterıcek aı ın   tabloyu  graıfıgı gosterecek
        st.subheader("📝 Açıklama")
        st.info(data["aciklama"])

        # burası tablo - gelen veriyi dataframe e ceviriyor
        df = pd.DataFrame(data["rows"], columns=data["columns"])
        # kolon isimlerini string e cevir ve boslukları temizle
        df.columns = [str(col).strip() for col in df.columns]
        # kolon degerlerini de Python native tipine cevir
        df = df.apply(lambda col: col.map(lambda x: float(x) if hasattr(x, '__float__') and not isinstance(x, str) else x))

        tab1, tab2, tab3 = st.tabs(["📊 Tablo", "📈 Grafik", "🧾 SQL"])

        with tab1:
            st.dataframe(df, use_container_width=True)

           #grafık gorunumu burda verıler ı kontrol edıyo sayısal mı  dıye 2den fazla verı var mıd ıye bakıyor
        #tablonun  ısımlerını ayrlıyo tum sartlar saglanıyosa cubuk grafıge cevırıyo
        with tab2:
            sayisal_kolonlar = df.select_dtypes(include="number").columns
            if len(sayisal_kolonlar) > 0 and len(df) > 1:
                df_indexed = df.set_index(df.columns[0])
                ortak_kolonlar = [k for k in sayisal_kolonlar if k in df_indexed.columns]
                if ortak_kolonlar:
                    st.bar_chart(df_indexed[ortak_kolonlar])
                else:
                    st.write("Bu sonuç için grafik oluşturulamadı.")
            else:
                st.write("Bu sonuç için grafik oluşturulamadı (sayısal veri yok).")

# bu da sql kodu kısmı
        with tab3:
            st.code(data["sql"], language="sql")