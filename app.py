import io
import re
from pathlib import Path

import pandas as pd
import requests
import streamlit as st

# ============== KONFIGURACJA ==============
# Link udostępniania (albo samo ID) pliku z Dysku Google:
GDRIVE_FILE_ID = "https://drive.google.com/file/d/121MltSasiwHE4z8JBGPxopAvHPMwFZ-K/view?usp=sharing"
LOCAL_FILE = Path("rcn_wroclaw.parquet")
# ==========================================

st.set_page_config(
    page_title="Ceny Transakcyjne RCN — Wrocław",
    page_icon="🏠",
    layout="wide",
    initial_sidebar_state="collapsed",
)


def extract_file_id(value: str) -> str:
    value = (value or "").strip()
    m = re.search(r"/d/([a-zA-Z0-9_-]+)", value)
    if m:
        return m.group(1)
    m = re.search(r"[?&]id=([a-zA-Z0-9_-]+)", value)
    if m:
        return m.group(1)
    return value


def download_from_gdrive(file_id: str) -> bytes:
    urls = [
        f"https://drive.usercontent.google.com/download?id={file_id}&export=download&confirm=t",
        f"https://drive.google.com/uc?export=download&id={file_id}",
    ]
    session = requests.Session()
    last_error = ""
    for url in urls:
        try:
            resp = session.get(url, timeout=60)
            resp.raise_for_status()
            data = resp.content
            if data[:4] == b"PAR1":
                return data
            last_error = (
                "Dysk Google zwrócił stronę zamiast pliku Parquet. "
                "Sprawdź uprawnienia („Każda osoba mająca link” — Przeglądający) oraz link pliku."
            )
        except Exception as e:
            last_error = str(e)
    raise RuntimeError(last_error or "Nie udało się pobrać pliku z Dysku Google.")


def load_raw_bytes(file_id: str) -> tuple[bytes, str]:
    if LOCAL_FILE.exists():
        return LOCAL_FILE.read_bytes(), f"lokalny ({LOCAL_FILE.name})"
    if not file_id or file_id == "TU_WKLEJ_ID_PLIKU":
        raise RuntimeError(
            "Brak pliku lokalnego i nie ustawiono GDRIVE_FILE_ID (w app.py lub Streamlit Secrets)."
        )
    return download_from_gdrive(file_id), "Dysk Google"


def clean_text_series(series: pd.Series) -> pd.Series:
    s = series.astype("object").fillna("").astype(str).str.strip()
    return s.where(~s.isin(["nan", "None", "<NA>", "NaT"]), "")


@st.cache_data(ttl=43200, show_spinner="Wczytuję bazę cen transakcyjnych RCN Wrocław...")
def load_data(file_id: str) -> tuple[pd.DataFrame, str]:
    raw, zrodlo = load_raw_bytes(file_id)
    df = pd.read_parquet(io.BytesIO(raw))

    df["data"] = pd.to_datetime(df["data"], errors="coerce")
    df = df.dropna(subset=["data"]).copy()
    df["rok"] = df["data"].dt.year.astype("int16")

    for col in ("kategoria", "rynek", "rodzaj_trans", "nier_rodzaj", "ulica", "nr_domu", "udzial", "szczegoly"):
        if col in df.columns:
            df[col] = clean_text_series(df[col])
        else:
            df[col] = ""

    df["adres"] = (df["ulica"] + " " + df["nr_domu"]).str.strip()
    df["cena"] = pd.to_numeric(df["cena"], errors="coerce")
    df["pow_uzyt_m2"] = pd.to_numeric(df["pow_uzyt_m2"], errors="coerce")

    if "pow_gruntu" in df.columns:
        df["pow_gruntu_ha"] = pd.to_numeric(df["pow_gruntu"], errors="coerce")
    else:
        df["pow_gruntu_ha"] = float("nan")
    df["pow_gruntu_m2"] = (df["pow_gruntu_ha"] * 10000.0).round(0)

    df["cena_m2"] = pd.to_numeric(df["cena_m2"], errors="coerce")
    df["cena_m2_gruntu"] = float("nan")
    mask_dz = (df["kategoria"] == "Działka") & (df["pow_gruntu_m2"] > 0) & (df["cena"] > 0)
    df.loc[mask_dz, "cena_m2_gruntu"] = (df.loc[mask_dz, "cena"] / df.loc[mask_dz, "pow_gruntu_m2"]).round(0)

    df["cena_m2_pokaz"] = df["cena_m2"].where(df["kategoria"] != "Działka", df["cena_m2_gruntu"])

    df["udzial_norm"] = df["udzial"].str.replace(" ", "", regex=False)
    df["jest_mieszkalne"] = df["szczegoly"].str.contains("mieszkaln", case=False, na=False, regex=False)

    df["lat"] = pd.to_numeric(df["lat"], errors="coerce").astype("float64")
    df["lon"] = pd.to_numeric(df["lon"], errors="coerce").astype("float64")
    df["mapa_url"] = None
    mask_gps = df["lat"].notna() & df["lon"].notna()
    df.loc[mask_gps, "mapa_url"] = (
        "https://www.google.com/maps?q="
        + df.loc[mask_gps, "lat"].map(lambda x: f"{x:.6f}")
        + ","
        + df.loc[mask_gps, "lon"].map(lambda x: f"{x:.6f}")
    )

    return df.sort_values("data", ascending=False), zrodlo


def fmt_zl(val) -> str:
    if pd.isna(val):
        return "—"
    return f"{int(round(float(val))):,}".replace(",", " ") + " zł"


def fmt_m2(val) -> str:
    if pd.isna(val):
        return "—"
    v = float(val)
    if v <= 0:
        return "—"
    if v.is_integer():
        return f"{int(v):,}".replace(",", " ") + " m²"
    return f"{v:,.1f}".replace(",", " ").replace(".", ",") + " m²"


def main():
    # ---- Nagłówek autorski nad tytułem ----
    st.markdown(
        """
        <style>
        .krzesaj-banner {
            color: #d91e18;
            font-weight: 700;
            font-size: 1.05rem;
            line-height: 1.35;
            margin: 0 0 0.2rem 0;
        }
        .stApp h1 {
            padding-top: 0 !important;
            margin-top: 0 !important;
        }
        </style>
        <div class="krzesaj-banner">KRZESAJ NIERUCHOMOSCI (c)2027 kod stanowi własność intelektualną twórcy</div>
        """,
        unsafe_allow_html=True,
    )
    st.title("Ceny transakcyjne — Wrocław (RCN)")

    secret_id = ""
    try:
        secret_id = st.secrets.get("GDRIVE_FILE_ID", "")
    except Exception:
        secret_id = ""
    file_id = extract_file_id(secret_id or GDRIVE_FILE_ID)

    try:
        df, zrodlo = load_data(file_id)
    except Exception as e:
        st.error(f"Nie udało się wczytać danych: {e}")
        st.stop()

    min_rok = int(df["rok"].min())
    max_rok = int(df["rok"].max())
    ostatnia_data = df["data"].max().strftime("%Y-%m-%d")
    liczba_rekordow = f"{len(df):,}".replace(",", " ")

    st.caption(
        f"Źródło pliku: **{zrodlo}** • Rekordów: **{liczba_rekordow}** • "
        f"Najnowszy akt: **{ostatnia_data}** • Pow. gruntu przeliczona z ha na m²"
    )

    # ---- Filtry główne (wygodne na telefonie i komputerze) ----
    c1, c2, c3 = st.columns([2.2, 1.3, 1.3])
    with c1:
        szukaj = st.text_input("Ulica lub adres", placeholder="np. Braci Gierymskich, Borowska")
    with c2:
        kategoria = st.selectbox("Kategoria", ["Budynek", "Lokal", "Działka", "Wszystkie"], index=0)
    with c3:
        lata = st.slider(
            "Zakres lat",
            min_value=min_rok,
            max_value=max_rok,
            value=(max(min_rok, 2024), max_rok),
        )

    # ---- Szybkie przełączniki i sortowanie ----
    q1, q2, q3 = st.columns([1.4, 1.4, 2.0])
    with q1:
        tylko_caly_udzial = st.checkbox(
            "Tylko pełny udział (1/1)",
            value=True,
            help="Wyklucza sprzedaż udziałów ułamkowych (np. 551/10000), które zaniżają medianę cen.",
        )
    with q2:
        tylko_mieszkalne = st.checkbox(
            "Tylko mieszkalne",
            value=True,
            disabled=(kategoria == "Działka"),
            help=(
                "Filtruje budynki i lokale po słowie „mieszkaln” w polu Szczegóły "
                "(np. mieszkalny, mieszkalna). Odznacz, jeśli chcesz zobaczyć też obiekty "
                "niemieszkalne lub rekordy bez uzupełnionego rodzaju budynku."
            ),
        )
    with q3:
        sort_opt = st.selectbox(
            "Sortowanie",
            [
                "Najnowsze",
                "Cena: od najwyższej",
                "Cena: od najniższej",
                "Cena za m²: od najwyższej",
                "Cena za m²: od najniższej",
            ],
            label_visibility="collapsed",
        )

    with st.expander("Dodatkowe filtry", expanded=False):
        f1, f2, f3 = st.columns(3)
        with f1:
            tylko_wolny = st.checkbox("Tylko wolny rynek", value=False)
            tylko_gps = st.checkbox("Tylko z punktem GPS", value=False)
        with f2:
            opcje_rynku = sorted([x for x in df["rynek"].unique().tolist() if x])
            rynek_wybor = st.multiselect(
                "Rynek",
                options=opcje_rynku,
                default=[],
                placeholder="Wszystkie",
            )
        with f3:
            cena_min = st.number_input("Cena min. (zł)", min_value=0, value=0, step=50000)
            cena_max = st.number_input("Cena max. (zł, 0 = bez limitu)", min_value=0, value=0, step=100000)

    # ---- Filtrowanie ----
    sub = df[(df["rok"] >= lata[0]) & (df["rok"] <= lata[1])]
    if kategoria != "Wszystkie":
        sub = sub[sub["kategoria"] == kategoria]
    if szukaj.strip():
        q = szukaj.strip()
        mask = sub["adres"].str.contains(q, case=False, na=False, regex=False) | sub["szczegoly"].str.contains(
            q, case=False, na=False, regex=False
        )
        sub = sub[mask]
    if tylko_caly_udzial:
        sub = sub[sub["udzial_norm"].isin(["1/1", "1", "100%", "100.0%", "100,0%"])]
    if tylko_mieszkalne:
        if kategoria in ("Budynek", "Lokal"):
            sub = sub[sub["jest_mieszkalne"]]
        elif kategoria == "Wszystkie":
            sub = sub[(sub["kategoria"] == "Działka") | sub["jest_mieszkalne"]]
    if tylko_wolny:
        sub = sub[sub["rodzaj_trans"] == "Wolny rynek"]
    if tylko_gps:
        sub = sub[sub["lat"].notna() & sub["lon"].notna()]
    if rynek_wybor:
        sub = sub[sub["rynek"].isin(rynek_wybor)]
    if cena_min > 0:
        sub = sub[sub["cena"] >= cena_min]
    if cena_max > 0:
        sub = sub[sub["cena"] <= cena_max]

    kol_m2 = "cena_m2_gruntu" if kategoria == "Działka" else "cena_m2_pokaz"
    if sort_opt == "Cena: od najwyższej":
        sub = sub.sort_values("cena", ascending=False, na_position="last")
    elif sort_opt == "Cena: od najniższej":
        sub = sub.sort_values("cena", ascending=True, na_position="last")
    elif sort_opt == "Cena za m²: od najwyższej":
        sub = sub.sort_values(kol_m2, ascending=False, na_position="last")
    elif sort_opt == "Cena za m²: od najniższej":
        sub = sub.sort_values(kol_m2, ascending=True, na_position="last")
    else:
        sub = sub.sort_values("data", ascending=False)

    if kategoria == "Wszystkie":
        st.info(
            "Uwaga: w widoku „Wszystkie” jedna sprzedaż domu może wystąpić dwa razy "
            "(osobno jako Budynek i osobno jako Działka z tą samą ceną aktu). "
            "Mediana zł/m² nie jest tu łączona, ponieważ dla działek dotyczy gruntu."
        )

    # ---- Wskaźniki ----
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Wyniki", f"{len(sub):,}".replace(",", " "))
    m2.metric("Mediana ceny", fmt_zl(sub["cena"].median()) if len(sub) else "—")
    if kategoria == "Wszystkie":
        m3.metric("Mediana zł/m²", "—")
    else:
        etykieta_m2 = "Mediana zł/m² gruntu" if kategoria == "Działka" else "Mediana zł/m² pow. użytk."
        med_m2 = sub[kol_m2].median() if len(sub) else None
        m3.metric(etykieta_m2, fmt_zl(med_m2))
    najnowsza = sub["data"].max().strftime("%Y-%m-%d") if len(sub) else "—"
    m4.metric("Najnowszy wynik", najnowsza)

    if sub.empty:
        st.warning(
            "Brak transakcji spełniających wybrane kryteria. "
            "Jeśli szukasz konkretnego adresu, spróbuj odznaczyć „Tylko mieszkalne” lub „Tylko pełny udział (1/1)”."
        )
        return

    # ---- Zakładki ----
    tab_tabela, tab_mapa = st.tabs(["📋 Lista transakcji", "🗺️ Mapa GPS"])

    with tab_tabela:
        limit = 500
        widok = sub.head(limit).copy()

        tabela_df = pd.DataFrame(
            {
                "Data": widok["data"].dt.strftime("%Y-%m-%d"),
                "Kategoria": widok["kategoria"],
                "Adres": widok["adres"].replace("", "—"),
                "Cena": widok["cena"].map(fmt_zl),
                "zł/m²": widok[kol_m2].map(fmt_zl),
                "Pow. użytk.": widok["pow_uzyt_m2"].map(fmt_m2),
                "Działka": widok["pow_gruntu_m2"].map(fmt_m2),
                "Udział": widok["udzial"].replace("", "—"),
                "Rynek": widok["rynek"].replace("", "—"),
                "Rodzaj": widok["rodzaj_trans"].replace("", "—"),
                "Mapa": widok["mapa_url"],
                "Szczegóły": widok["szczegoly"].replace("", "—"),
            }
        )

        st.dataframe(
            tabela_df,
            use_container_width=True,
            hide_index=True,
            column_config={
                "Data": st.column_config.TextColumn("Data", width="small"),
                "Kategoria": st.column_config.TextColumn("Kategoria", width="small"),
                "Adres": st.column_config.TextColumn("Adres", width="large"),
                "Cena": st.column_config.TextColumn("Cena", width="medium"),
                "zł/m²": st.column_config.TextColumn(
                    "zł/m² gruntu" if kategoria == "Działka" else "zł/m²",
                    width="small",
                ),
                "Pow. użytk.": st.column_config.TextColumn("Pow. użytk.", width="small"),
                "Działka": st.column_config.TextColumn("Działka", width="small"),
                "Udział": st.column_config.TextColumn("Udział", width="small"),
                "Rynek": st.column_config.TextColumn("Rynek", width="small"),
                "Rodzaj": st.column_config.TextColumn("Rodzaj", width="small"),
                "Mapa": st.column_config.LinkColumn("Mapa", display_text="Google Maps", width="small"),
                "Szczegóły": st.column_config.TextColumn("Szczegóły", width="medium"),
            },
        )
        st.caption(
            "Do sortowania liczbowego po cenie lub cenie za m² używaj listy **Sortowanie** nad tabelą."
        )
        if len(sub) > limit:
            st.caption(
                f"Wyświetlono pierwsze {limit} z {len(sub):,} rekordów. Zawęź filtr lub pobierz CSV.".replace(",", " ")
            )

        csv_df = sub.head(5000).copy()
        csv_df["data"] = csv_df["data"].dt.strftime("%Y-%m-%d")
        csv_cols = [
            "data",
            "kategoria",
            "adres",
            "cena",
            "pow_uzyt_m2",
            "pow_gruntu_m2",
            "cena_m2",
            "cena_m2_gruntu",
            "udzial",
            "rynek",
            "rodzaj_trans",
            "lat",
            "lon",
            "szczegoly",
        ]
        csv_bytes = csv_df[csv_cols].to_csv(index=False, sep=";", decimal=",").encode("utf-8-sig")
        st.download_button(
            label="📥 Pobierz wyniki do CSV (Excel, maks. 5 000)",
            data=csv_bytes,
            file_name="rcn_wroclaw_wyniki.csv",
            mime="text/csv",
        )

    with tab_mapa:
        gps_df = sub.dropna(subset=["lat", "lon"])
        if gps_df.empty:
            st.info("Wybrane transakcje nie mają współrzędnych GPS w rejestrze.")
        else:
            max_pts = 2000
            if len(gps_df) > max_pts:
                st.caption(
                    f"Na mapie pokazano {max_pts} najnowszych punktów z {len(gps_df):,}.".replace(",", " ")
                )
            st.map(gps_df.head(max_pts)[["lat", "lon"]], zoom=11 if not szukaj.strip() else 14)

    st.divider()
    col_l, col_r = st.columns([3, 1])
    with col_l:
        st.caption(
            "Dane otwarte: Rejestr Cen Nieruchomości (ZGKiKM Wrocław / GUGiK) — bez danych osobowych. "
            "Brakujące wartości oznaczane są jako „—”. Autor aplikacji: Mariusz Krzesaj."
        )
    with col_r:
        if st.button("🔄 Odśwież dane z Dysku"):
            st.cache_data.clear()
            st.rerun()


if __name__ == "__main__":
    main()