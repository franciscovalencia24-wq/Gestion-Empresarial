import os
import sys
import logging
import streamlit as st

# Configuración de Página Streamlit
st.set_page_config(
    page_title="FV Gestión — Control Financiero y Tributario",
    page_icon="🏢",
    layout="wide",
    initial_sidebar_state="expanded"
)

# Prevenir que la traducción automática de Google Chrome rompa el DOM de React
# y aplicar refinamiento visual corporativo limpio (Navy + Dorado + Tarjetas nítidas)
st.markdown("""
<head>
    <meta name="google" content="notranslate">
</head>
<style>
    html { translate: no !important; }
    .block-container {
        padding-top: 1.4rem;
        padding-bottom: 2.5rem;
    }
    div[data-testid="stMetric"] {
        background: #f8fafc;
        border: 1px solid #e2e8f0;
        border-top: 3.5px solid #0b1629;
        border-radius: 12px;
        padding: 14px 16px;
        box-shadow: 0 2px 8px rgba(15, 23, 42, 0.05);
    }
    div[data-testid="stMetricLabel"] p {
        font-weight: 700 !important;
        color: #334155 !important;
        font-size: 0.86rem !important;
    }
    div[data-testid="stMetricValue"] {
        font-size: 1.55rem !important;
        font-weight: 800 !important;
        color: #0b1629 !important;
    }
    div[data-testid="stMetricDelta"] {
        font-size: 0.78rem !important;
        font-weight: 600 !important;
    }
    button[data-baseweb="tab"] {
        font-weight: 700 !important;
        font-size: 0.92rem !important;
    }
</style>
""", unsafe_allow_html=True)

# -----------------------------------------------------------------------------
# BASE DE DATOS EXCLUSIVA E INDEPENDIENTE (data/fv_gestion_database.db)
# Totalmente desvinculada de crm_database.db y de los sistemas de ALTUS.
# -----------------------------------------------------------------------------
sys.path.append(os.getcwd())

from src.database.gestion_connection import (
    GESTION_DB_FILENAME,
    GESTION_DB_PATH,
    gestion_engine,
    init_gestion_db,
)

# -----------------------------------------------------------------------------
# SINCRONIZACIÓN AUTOMÁTICA CON LA NUBE (Google Cloud Storage)
# -----------------------------------------------------------------------------
if "gcs_session_initialized" not in st.session_state:
    try:
        from src.utils.gcs_sync import ensure_latest_database_from_gcs, get_gcs_cloud_status
        ensure_latest_database_from_gcs(
            db_filename=GESTION_DB_FILENAME,
            destination_path=GESTION_DB_PATH,
            engine_override=gestion_engine,
        )

        c_stat = get_gcs_cloud_status(db_filename=GESTION_DB_FILENAME)
        if c_stat.get("exists"):
            st.session_state.gcs_db_generation = c_stat.get("generation")
            st.session_state.gcs_last_sync_time = c_stat.get("updated_chile_str")
        st.session_state["gcs_session_initialized"] = True
    except Exception as e:
        logging.warning(f"Session GCS init check: {e}")

init_gestion_db()

# -----------------------------------------------------------------------------
# INTERFAZ DE USUARIO PRINCIPAL
# -----------------------------------------------------------------------------
from src.web.company_management_ui import render_company_management_ui

render_company_management_ui()
