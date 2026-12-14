import io
import os
import sys
import time
from datetime import datetime
import pandas as pd
import plotly.express as px
import streamlit as st
from sqlalchemy import text

sys.path.append(os.getcwd())
from src.database.gestion_connection import (
    GESTION_BACKUP_PREFIX,
    GESTION_DB_FILENAME,
    GESTION_DB_PATH,
    GestionSessionLocal as SessionLocal,
    gestion_engine as engine,
    init_gestion_db,
)
from src.database.models import CompanyFinancialMovement, CompanyAccount


def fmt_money(val) -> str:
    if val is None or pd.isna(val):
        return "$ 0"
    v = round(float(val))
    if v < 0:
        return f"-$ {abs(v):,.0f}".replace(",", ".")
    return f"$ {v:,.0f}".replace(",", ".")


def _normalize_account_alias(raw_acc: str) -> str:
    """Unifica variantes tipográficas menores de cuentas corrientes (ej. sin dos puntos en BCI)."""
    s = str(raw_acc or "").strip()
    if not s:
        return "CTA. CTE. BCI: FV ASESORIAS"
    up = s.upper()
    if "BCI" in up and "FV" in up:
        return "CTA. CTE. BCI: FV ASESORIAS"
    if "CHILE" in up and ("FCO" in up or "FRANCISCO" in up):
        return "CTA. CTE. BANCO CHILE: FCO"
    if "SANTANDER" in up and "NATALIA" in up:
        return "CTA. CTE. BANCO SANTANDER: NATALIA"
    if "CHILE" in up and "NATALIA" in up:
        return "CTA. CTE. BANCO CHILE: NATALIA"
    return s


def _parse_date_safe(val):
    if pd.notna(val):
        try:
            if isinstance(val, str):
                s = val.strip().split(" ")[0]
                for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
                    try:
                        return datetime.strptime(s, fmt).date()
                    except ValueError:
                        continue
            elif hasattr(val, "date"):
                d = val.date()
                if not pd.isna(d):
                    return d
            else:
                return val
        except Exception:
            pass
    return datetime.today().date()


def _build_f29_dataframe(df_all: pd.DataFrame) -> pd.DataFrame:
    """
    Construye el cuadro mensual F29 con Ventas Netas, Compras Netas, IVA Débito, IVA Crédito,
    arrastre real de Remanente de Crédito Fiscal (mes a mes) e IVA Efectivo a Pagar.
    """
    if df_all.empty or "Período" not in df_all.columns:
        return pd.DataFrame()

    df_valid = df_all[
        df_all["Tipo"].isin(["INGRESO", "EGRESO"])
        & df_all["Período"].astype(str).str.match(r"^\d{4}-\d{2}$", na=False)
    ].copy()
    if df_valid.empty:
        return pd.DataFrame()

    periodos = sorted(df_valid["Período"].unique())
    rows = []
    remanente_anterior = 0.0
    for per in periodos:
        sub = df_valid[df_valid["Período"] == per]
        ing = sub[sub["Tipo"] == "INGRESO"]
        egr = sub[sub["Tipo"] == "EGRESO"]

        ventas_netas = float(ing["Monto Neto"].sum()) if not ing.empty else 0.0
        iva_debito = float(ing["IVA"].sum()) if not ing.empty else 0.0
        compras_netas = float(egr["Monto Neto"].sum()) if not egr.empty else 0.0
        iva_credito = float(egr["IVA"].sum()) if not egr.empty else 0.0

        dif_mes = iva_debito - iva_credito
        neto_con_rem = dif_mes - remanente_anterior
        if neto_con_rem >= 0:
            iva_a_pagar = neto_con_rem
            remanente_siguiente = 0.0
            estado = "A Pagar"
        else:
            iva_a_pagar = 0.0
            remanente_siguiente = abs(neto_con_rem)
            estado = "Remanente a Favor"

        rows.append({
            "Período": per,
            "Ventas Netas": round(ventas_netas),
            "IVA Débito (Ventas)": round(iva_debito),
            "Compras Netas": round(compras_netas),
            "IVA Crédito (Compras)": round(iva_credito),
            "Diferencia Mes": round(dif_mes),
            "Remanente Acum.": round(remanente_siguiente),
            "IVA Efectivo a Pagar": round(iva_a_pagar),
            "Estado": estado,
        })
        remanente_anterior = remanente_siguiente

    return pd.DataFrame(rows)


def _build_excel_export_bytes(
    empresa_sel: str,
    df_ingresos: pd.DataFrame,
    df_egresos: pd.DataFrame,
    df_socios: pd.DataFrame,
    df_f29: pd.DataFrame,
    kpis: dict,
) -> bytes:
    """Genera un reporte Excel multi-hoja limpio y listo para el contador o directorio."""
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        resumen_rows = [
            {"Indicador": "Empresa", "Valor": empresa_sel},
            {"Indicador": "Fecha Exportación", "Valor": datetime.now().strftime("%d/%m/%Y %H:%M")},
            {"Indicador": "Ingresos Ventas (Neto de NC)", "Valor": round(kpis["total_ingresos"])},
            {"Indicador": "Egresos Gastos (Neto de NC)", "Valor": round(kpis["total_egresos"])},
            {"Indicador": "Utilidad Operacional", "Valor": round(kpis["utilidad_neta"])},
            {"Indicador": "Préstamos a Socios (Consolidado)", "Valor": round(kpis["prestamo_neto_socio"])},
            {"Indicador": "  - Deuda Neta Francisco Valencia", "Valor": round(kpis["fco_neto"])},
            {"Indicador": "  - Deuda Neta Natalia Tapia", "Valor": round(kpis["nat_neto"])},
            {"Indicador": "Saldo Cta Cte BCI Real", "Valor": round(kpis["saldo_bci_real"])},
        ]
        pd.DataFrame(resumen_rows).to_excel(writer, sheet_name="Resumen_KPI", index=False)
        (df_ingresos if not df_ingresos.empty else pd.DataFrame()).to_excel(writer, sheet_name="Ingresos_Ventas", index=False)
        (df_egresos if not df_egresos.empty else pd.DataFrame()).to_excel(writer, sheet_name="Egresos_Compras", index=False)
        (df_socios if not df_socios.empty else pd.DataFrame()).to_excel(writer, sheet_name="Cuentas_Socios", index=False)
        (df_f29 if not df_f29.empty else pd.DataFrame()).to_excel(writer, sheet_name="Impuestos_F29", index=False)
    buf.seek(0)
    return buf.getvalue()


def render_company_management_ui():
    from src.utils.gcs_sync import (
        get_gcs_cloud_status as _get_gcs_cloud_status,
        download_db_from_gcs as _download_db_from_gcs,
        safe_upload_with_streamlit_ui as _safe_upload_with_streamlit_ui,
        execute_db_mutation_with_gcs_sync as _execute_db_mutation_with_gcs_sync,
        list_cloud_backups as _list_cloud_backups,
    )

    # Wrappers estrictamente aislados sobre fv_gestion_database.db (NUNCA toca crm_database.db)
    def get_gcs_cloud_status():
        return _get_gcs_cloud_status(db_filename=GESTION_DB_FILENAME)

    def download_db_from_gcs():
        return _download_db_from_gcs(
            db_filename=GESTION_DB_FILENAME,
            destination_path=GESTION_DB_PATH,
            engine_override=engine,
        )

    def safe_upload_with_streamlit_ui(force=False):
        return _safe_upload_with_streamlit_ui(
            force=force,
            source_path=GESTION_DB_PATH,
            db_filename=GESTION_DB_FILENAME,
            backup_prefix=GESTION_BACKUP_PREFIX,
        )

    def list_cloud_backups(limit=10):
        return _list_cloud_backups(limit=limit, prefix=f"{GESTION_BACKUP_PREFIX}auto_")

    def execute_db_mutation_with_gcs_sync(mutation_fn, max_retries=2):
        return _execute_db_mutation_with_gcs_sync(
            mutation_fn,
            db_filename=GESTION_DB_FILENAME,
            destination_path=GESTION_DB_PATH,
            max_retries=max_retries,
            engine_override=engine,
            session_factory=SessionLocal,
            backup_prefix=GESTION_BACKUP_PREFIX,
        )

    # Inicialización defensiva de esquema SQLite (solo las 2 tablas de gestión)
    init_gestion_db()

    db_init = SessionLocal()
    for col_sql in (
        "ALTER TABLE company_financial_movements ADD COLUMN monto_exento FLOAT DEFAULT 0.0",
        "ALTER TABLE company_financial_movements ADD COLUMN created_at DATETIME",
    ):
        try:
            db_init.execute(text(col_sql))
            db_init.commit()
        except Exception:
            db_init.rollback()
    db_init.close()

    # Consultar estado en vivo de la Bóveda GCS para detectar cambios hechos por otro usuario
    cloud_status = get_gcs_cloud_status()
    cloud_gen = cloud_status.get("generation") if cloud_status.get("exists") else None
    session_gen = st.session_state.get("gcs_db_generation")
    is_cloud_ahead = bool(cloud_gen and session_gen and str(cloud_gen) != str(session_gen))

    # =========================================================================
    # CABECERA CORPORATIVA EJECUTIVA (FV ASESORÍAS & ALTUS AI)
    # =========================================================================
    sync_badge_html = (
        f"<span style='color:#4ade80; font-weight:700;'>● Bóveda Sincronizada</span> · {cloud_status.get('updated_chile_str')}"
        if cloud_status.get("exists") and not is_cloud_ahead
        else (
            "<span style='color:#fbbf24; font-weight:700;'>● Nueva versión en la Nube</span> · Presiona Restaurar"
            if is_cloud_ahead
            else "<span style='color:#f87171; font-weight:700;'>● Sin conexión a Google Cloud</span>"
        )
    )

    st.markdown(f"""
    <div style='background: linear-gradient(135deg, #0b1629 0%, #162642 100%); padding: 22px 26px; border-radius: 14px;
                margin-bottom: 18px; color: #ffffff; box-shadow: 0 8px 24px rgba(11, 22, 41, 0.22);
                border-bottom: 4px solid #d4af37;'>
        <div style='display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 12px;'>
            <div>
                <div style='font-size: 0.74rem; letter-spacing: 1.4px; text-transform: uppercase; color: #fbbf24; font-weight: 800;'>
                    FV GESTIÓN · CONTROL FINANCIERO Y TRIBUTARIO
                </div>
                <h1 style='color: #ffffff; margin: 4px 0 0 0; font-size: 1.78rem; font-weight: 800; line-height: 1.15;'>
                    🏢 Gestión Empresarial y Financiera
                </h1>
                <p style='color: #cbd5e1; margin: 5px 0 0 0; font-size: 0.92rem;'>
                    Facturación SII (con Notas de Crédito Tipo 61), Egresos, Préstamos a Socios, Impuestos F29 y Conciliación BCI.
                </p>
            </div>
            <div style='background: rgba(255,255,255,0.07); padding: 10px 16px; border-radius: 10px;
                        border: 1px solid rgba(255,255,255,0.14); text-align: right; font-size: 0.82rem;'>
                <div style='color: #94a3b8; text-transform: uppercase; letter-spacing: 0.06em; font-size: 0.72rem;'>Acceso Multiusuario Seguro</div>
                <div style='font-weight: 700; color: #38bdf8; margin: 2px 0;'>👥 Francisco Valencia &amp; Natalia Tapia</div>
                <div style='font-size: 0.76rem; color: #e2e8f0;'>{sync_badge_html}</div>
            </div>
        </div>
    </div>
    """, unsafe_allow_html=True)

    # Aviso inmediato si otro socio actualizó la Nube mientras esta pestaña estaba abierta
    if is_cloud_ahead:
        al_c1, al_c2 = st.columns([4, 1.3])
        with al_c1:
            st.warning(
                f"☁️ **Actualización disponible en la Nube ({cloud_status.get('updated_chile_str')}):** "
                "Otra sesión guardó cambios más recientes. Actualiza tu vista antes de revisar totales "
                "(al guardar cualquier nuevo registro el sistema igual sincroniza automáticamente antes de escribir para evitar pérdidas)."
            )
        with al_c2:
            if st.button("☁️ Actualizar Vista Ahora", type="primary", use_container_width=True, key="btn_top_refresh_cloud", help="Descarga la última versión desde Google Cloud Storage para asegurar que ves los cambios más recientes."):
                with st.spinner("Sincronizando última versión desde GCS..."):
                    if download_db_from_gcs():
                        st.cache_data.clear()
                        st.cache_resource.clear()
                        st.rerun()

    # =========================================================================
    # BARRA SUPERIOR DE CONTROL (EMPRESA + ACCIONES RÁPIDAS)
    # =========================================================================
    c_emp, c_act1, c_act2 = st.columns([2.6, 1.2, 1.4])
    with c_emp:
        empresa_sel = st.selectbox(
            "🏢 Empresa Activa:",
            ["FV Asesorías SpA", "ALTUS AI SpA (En constitución)"],
            index=0,
            key="company_sel_main",
        )
    with c_act1:
        st.markdown("<div style='margin-top: 28px;'></div>", unsafe_allow_html=True)
        show_new_form = st.checkbox("➕ Nuevo Movimiento", key="toggle_new_mov")
    with c_act2:
        st.markdown("<div style='margin-top: 28px;'></div>", unsafe_allow_html=True)
        show_sii_import = st.checkbox("📥 Importar CSV SII (Compras/Ventas)", key="toggle_sii_imp")

    # =========================================================================
    # SIDEBAR: BÓVEDA EN LA NUBE (GCS), RESPALDOS AUTOMÁTICOS Y EXPORTACIÓN
    # =========================================================================
    st.sidebar.markdown("### ☁️ Bóveda en la Nube (GCS)")
    if cloud_status.get("exists"):
        _sz_b = cloud_status.get("size_bytes", 0) or 0
        _sz_label = f"{round(_sz_b / 1024, 1)} KB" if _sz_b < 1024 * 1024 else f"{cloud_status.get('size_mb')} MB"
        st.sidebar.markdown(f"""
        <div style='background-color: #0b1629; padding: 12px 14px; border-radius: 10px;
                    border: 1px solid #334155; border-left: 4px solid {"#fbbf24" if is_cloud_ahead else "#22c55e"};
                    font-size: 0.82rem; margin-bottom: 10px; color: #f8fafc;'>
            <div style='color: {"#fbbf24" if is_cloud_ahead else "#4ade80"}; font-weight: 800; margin-bottom: 4px;'>
                {"● Nueva versión disponible" if is_cloud_ahead else "● Sincronizado con Google Cloud"}
            </div>
            <div style='color: #94a3b8;'>Último respaldo en Nube:</div>
            <div style='color: #ffffff; font-weight: 700; font-size: 0.92rem; margin-top: 2px;'>{cloud_status.get("updated_chile_str")}</div>
            <div style='color: #94a3b8; font-size: 0.72rem; margin-top: 5px;'>
                BD Exclusiva: <code style='color:#38bdf8;'>{GESTION_DB_FILENAME}</code>
            </div>
            <div style='color: #64748b; font-size: 0.72rem; margin-top: 2px;'>
                Tamaño: {_sz_label} &bull; Bloqueo optimista activo
            </div>
        </div>
        """, unsafe_allow_html=True)
    else:
        st.sidebar.error(f"⚠️ {cloud_status.get('error', 'Desconectado de Google Cloud')}")

    sb_c1, sb_c2 = st.sidebar.columns(2)
    with sb_c1:
        if st.button("☁️ Restaurar", use_container_width=True, help="Descarga la versión más reciente desde Google Cloud Storage"):
            with st.spinner("Descargando Bóveda desde GCS..."):
                if download_db_from_gcs():
                    st.cache_data.clear()
                    st.cache_resource.clear()
                    st.sidebar.success("✅ Datos sincronizados desde la Nube.")
                    time.sleep(0.6)
                    st.rerun()
                else:
                    st.sidebar.error("Error al descargar desde Google Cloud.")

    with sb_c2:
        if st.button("💾 Respaldar", use_container_width=True, type="primary", help="Sincroniza y respalda de forma segura sin sobrescribir cambios de otros usuarios"):
            with st.spinner("Verificando y respaldando en GCS..."):
                def _persist_pending_edits(tx_db):
                    changed = 0
                    for key_ed, key_ids in (("editor_egresos_fv", "current_egr_view_ids"), ("editor_ingresos_fv", "current_ing_view_ids")):
                        ed_state = st.session_state.get(key_ed)
                        if isinstance(ed_state, dict) and ed_state.get("edited_rows"):
                            view_ids = st.session_state.get(key_ids, [])
                            id_map = {i: m_id for i, m_id in enumerate(view_ids)}
                            for r_idx, diff_cols in ed_state["edited_rows"].items():
                                target_id = id_map.get(int(r_idx))
                                if not target_id:
                                    continue
                                target_mov = tx_db.query(CompanyFinancialMovement).filter_by(id=target_id).first()
                                if target_mov:
                                    if "Categoría" in diff_cols: target_mov.categoria = str(diff_cols["Categoría"]).strip()
                                    if "Cuenta Corriente" in diff_cols: target_mov.cuenta_corriente = _normalize_account_alias(diff_cols["Cuenta Corriente"])
                                    if "Concepto / Detalle" in diff_cols: target_mov.concepto = str(diff_cols["Concepto / Detalle"]).strip()
                                    if "Razón Social / Proveedor" in diff_cols: target_mov.razon_social = str(diff_cols["Razón Social / Proveedor"]).strip()
                                    if "Razón Social / Cliente" in diff_cols: target_mov.razon_social = str(diff_cols["Razón Social / Cliente"]).strip()
                                    if "Folio" in diff_cols: target_mov.folio_factura = str(diff_cols["Folio"]).strip()
                                    if "Monto Neto" in diff_cols: target_mov.monto_neto = float(diff_cols["Monto Neto"] or 0)
                                    if "IVA" in diff_cols: target_mov.monto_iva = float(diff_cols["IVA"] or 0)
                                    if "Monto Total" in diff_cols: target_mov.monto_total = float(diff_cols["Monto Total"] or 0)
                                    if "Observaciones" in diff_cols: target_mov.observaciones = str(diff_cols["Observaciones"]).strip()
                                    changed += 1
                    return changed

                ok_sync, changed_n, sync_msg = execute_db_mutation_with_gcs_sync(_persist_pending_edits)
                if ok_sync:
                    for k_del in ("editor_egresos_fv", "editor_ingresos_fv"):
                        if k_del in st.session_state:
                            del st.session_state[k_del]
                    st.sidebar.success(f"✅ Respaldo seguro confirmado ({changed_n} ediciones aplicadas).")
                    time.sleep(0.7)
                    st.rerun()
                else:
                    st.sidebar.error(f"⚠️ {sync_msg}")

    # =========================================================================
    # IMPORTADOR CSV SII (COMPRAS Y VENTAS CON NOTAS DE CRÉDITO TIPO 61)
    # =========================================================================
    if show_sii_import:
        with st.expander("📥 Importar Registro de Compras / Ventas SII (CSV)", expanded=True):
            st.info(
                "📌 **Soporte completo SII Chile:** Detecta automáticamente Compras y Ventas, evita duplicados por folio "
                "y registra las **Notas de Crédito (Tipo 61)** con **signo negativo (-)** para rebajar facturas anuladas en Ventas, Gastos y F29."
            )
            sii_files = st.file_uploader(
                "Arrastra aquí uno o más archivos CSV descargados desde el portal del SII:",
                type=["csv"],
                accept_multiple_files=True,
                key="sii_csv_uploader",
            )
            if sii_files and st.button("🚀 Procesar y Respaldar Archivos SII", type="primary", key="btn_proc_sii_csv", help="Importa archivos CSV de Compras y Ventas del SII evitando duplicados y sincroniza en Google Cloud Storage."):
                from src.ingestion.sii_importer import process_sii_dataframe

                parsed_frames = []
                read_errors = []
                for f in sii_files:
                    try:
                        content = f.getvalue().decode("latin-1", errors="replace")
                        first_line = content.split("\n")[0] if content else ""
                        sep = ";" if ";" in first_line else ","
                        df_csv = pd.read_csv(io.StringIO(content), sep=sep, index_col=False)
                        parsed_frames.append((f.name, df_csv))
                    except Exception as e:
                        read_errors.append(f"Error leyendo {f.name}: {e}")

                for err in read_errors:
                    st.error(err)

                if parsed_frames:
                    with st.spinner("Sincronizando con Bóveda GCS e importando documentos SII..."):
                        def _import_sii_tx(tx_db):
                            results = []
                            for fname, df_csv in parsed_frames:
                                res = process_sii_dataframe(df_csv, empresa_sel, fname, db=tx_db)
                                results.append(res)
                            return results

                        ok_sii, results_list, msg_sii = execute_db_mutation_with_gcs_sync(_import_sii_tx)
                        if results_list:
                            for r in results_list:
                                if r["status"] == "success":
                                    st.success(f"✅ {r['message']}")
                                else:
                                    st.error(f"❌ {r['message']}")
                        if ok_sii:
                            st.success(f"☁️ {msg_sii}")
                            time.sleep(1.0)
                            st.rerun()
                        else:
                            st.error(f"⚠️ {msg_sii}")

    # =========================================================================
    # CARGA DE DATOS DESDE BD LOCAL (YA SINCRONIZADA CON GCS)
    # =========================================================================
    db = SessionLocal()
    try:
        emp_filter = (
            CompanyFinancialMovement.empresa.like("%FV%")
            if "FV" in empresa_sel
            else CompanyFinancialMovement.empresa.like("%ALTUS%")
        )
        movs = db.query(CompanyFinancialMovement).filter(emp_filter).order_by(CompanyFinancialMovement.fecha.desc(), CompanyFinancialMovement.id.desc()).all()

        data_list = []
        for m in movs:
            neto_v = round(float(m.monto_neto or 0.0))
            iva_v = round(float(m.monto_iva or 0.0))
            total_v = round(float(m.monto_total or 0.0))
            if total_v == 0 and (neto_v != 0 or iva_v != 0):
                total_v = neto_v + iva_v

            data_list.append({
                "ID": m.id,
                "Tipo": m.tipo_movimiento,
                "Categoría": m.categoria or "GENERAL",
                "Fecha": m.fecha,
                "Período": m.periodo or "",
                "Folio": m.folio_factura or "",
                "RUT": m.rut_contraparte or "",
                "Razón Social / Proveedor": m.razon_social or "",
                "Concepto / Detalle": m.concepto or "",
                "Monto Neto": neto_v,
                "IVA": iva_v,
                "Monto Total": total_v,
                "Cuenta Corriente": _normalize_account_alias(m.cuenta_corriente),
                "Observaciones": m.observaciones or "",
            })

        cols_base = [
            "ID", "Tipo", "Categoría", "Fecha", "Período", "Folio", "RUT",
            "Razón Social / Proveedor", "Concepto / Detalle", "Monto Neto",
            "IVA", "Monto Total", "Cuenta Corriente", "Observaciones",
        ]
        df_all = pd.DataFrame(data_list) if data_list else pd.DataFrame(columns=cols_base)

        # =====================================================================
        # FORMULARIO INTELIGENTE DE REGISTRO MANUAL (COHERENTE Y ANTI-DUPLICADOS)
        # =====================================================================
        if show_new_form:
            with st.expander("📝 Registro Manual de Movimiento (Validación Automática + Respaldo GCS)", expanded=True):
                tipo_labels = {
                    "EGRESO": "🔴 Egreso / Gasto / Factura de Compra",
                    "INGRESO": "🟢 Ingreso / Factura de Venta / Abono",
                    "PRESTAMO_SOCIO": "🤝 Préstamo de Empresa a Socio",
                    "DEVOLUCION_SOCIO": "💵 Devolución de Préstamo de Socio",
                    "MOVIMIENTO_CTA_CTE": "🔄 Reembolso / Sueldo Cuenta Corriente Socio",
                }
                fc1, fc2, fc3 = st.columns(3)

                with fc1:
                    n_tipo = st.selectbox(
                        "1. Tipo de Movimiento",
                        list(tipo_labels.keys()),
                        format_func=lambda k: tipo_labels[k],
                        key="n_mov_tipo",
                    )

                    if n_tipo == "EGRESO":
                        cat_choices = [
                            "GASTO / COMPRA", "ARRIENDO", "PREVIRED", "IMPUESTOS F29",
                            "SUELDO", "PAGO SUELDOS SOCIO", "HONORARIOS", "SERVICIOS",
                            "NOTA DE CRÉDITO COMPRA", "OTROS", "⚠️ CLASIFICAR GASTO",
                        ]
                    elif n_tipo == "INGRESO":
                        cat_choices = ["FACTURACION / ABONO", "NOTA DE CRÉDITO VENTA", "OTROS"]
                    elif n_tipo == "PRESTAMO_SOCIO":
                        cat_choices = ["PRÉSTAMO A SOCIO"]
                    elif n_tipo == "DEVOLUCION_SOCIO":
                        cat_choices = ["DEVOLUCIÓN PRÉSTAMO SOCIO"]
                    else:
                        cat_choices = ["REEMBOLSO GASTO / COMPRA SOCIO", "PAGO SUELDOS SOCIO"]

                    n_categoria = st.selectbox("2. Categoría", cat_choices, key=f"n_mov_cat_{n_tipo}")
                    n_fecha = st.date_input("3. Fecha del Movimiento", value=datetime.today(), key="n_mov_fecha")

                is_socio_flow = n_tipo in ("PRESTAMO_SOCIO", "DEVOLUCION_SOCIO", "MOVIMIENTO_CTA_CTE")
                is_manual_nc = "NOTA DE CRÉDITO" in n_categoria.upper()

                with fc2:
                    n_folio = st.text_input("N° Factura / Folio (opcional)", value="", key="n_mov_folio")
                    if is_socio_flow:
                        n_razon = st.selectbox(
                            "Socio Correspondiente",
                            ["FRANCISCO VALENCIA (SOCIO)", "NATALIA TAPIA (SOCIA)"],
                            key="n_mov_socio_sel",
                        )
                        n_rut = "15.884.242-4" if "FRANCISCO" in n_razon else "16.189.053-7"
                        st.caption(f"RUT Socio asignado automáticamente: `{n_rut}`")
                    else:
                        n_razon_opt = st.selectbox(
                            "Entidad / Proveedor / Cliente",
                            [
                                "OTRO PROVEEDOR / CLIENTE",
                                "PREVIRED",
                                "PAGO FORMULARIO 29 (SII)",
                                "FRANCISCO VALENCIA (SOCIO)",
                                "NATALIA TAPIA (SOCIA)",
                            ],
                            key="n_mov_razon_opt",
                        )
                        if n_razon_opt == "OTRO PROVEEDOR / CLIENTE":
                            n_razon = st.text_input("Nombre Razón Social / Proveedor", value="", placeholder="Ej: Inmobiliaria / Entel / Principal", key="n_mov_razon_txt")
                            n_rut = st.text_input("RUT Contraparte (opcional)", value="", key="n_mov_rut_txt")
                        else:
                            n_razon = n_razon_opt
                            n_rut = "15.884.242-4" if "FRANCISCO" in n_razon else ("16.189.053-7" if "NATALIA" in n_razon else n_razon_opt.split(" ")[0])

                with fc3:
                    default_concepto = {
                        "PRESTAMO_SOCIO": f"Préstamo a {n_razon.title()}",
                        "DEVOLUCION_SOCIO": f"Devolución parcial préstamo {n_razon.split(' ')[0].title()}",
                        "MOVIMIENTO_CTA_CTE": f"{n_categoria.title()} - {n_razon.split(' ')[0].title()}",
                    }.get(n_tipo, "Pago de Arriendo Oficina" if n_categoria == "ARRIENDO" else "")

                    n_concepto = st.text_input(
                        "Concepto / Detalle",
                        value=default_concepto,
                        placeholder="Describe brevemente el movimiento...",
                        key=f"n_mov_concepto_{n_tipo}_{n_categoria}",
                    )

                    n_neto = st.number_input(
                        "Monto Neto ($ CLP)",
                        min_value=0,
                        value=200000 if (n_tipo == "EGRESO" and n_categoria == "ARRIENDO") else 0,
                        step=10000,
                        format="%d",
                        key=f"n_neto_val_{n_tipo}",
                    )

                    if is_socio_flow:
                        n_iva = 0
                        st.caption("ℹ️ Los movimientos de socios (préstamos/devoluciones/reembolsos) no llevan IVA ($0).")
                    else:
                        n_calc_iva = st.checkbox("☑️ Incluir IVA (19%) automático", value=False, key="n_chk_calc_iva_auto")
                        auto_iva = int(round(n_neto * 0.19)) if n_calc_iva else 0
                        n_iva = st.number_input(
                            f"Monto IVA ($) ➔ {fmt_money(auto_iva)}",
                            min_value=0,
                            value=auto_iva,
                            step=1000,
                            format="%d",
                            key=f"n_iva_val_{'auto' if n_calc_iva else 'man'}",
                        )

                    cta_opts = [
                        "CTA. CTE. BCI: FV ASESORIAS",
                        "CTA. CTE. BANCO CHILE: FCO",
                        "CTA. CTE. BANCO SANTANDER: NATALIA",
                        "CTA. CTE. BANCO CHILE: NATALIA",
                    ]
                    def_cta_idx = 0
                    if n_tipo == "MOVIMIENTO_CTA_CTE" and "NATALIA" in n_razon:
                        def_cta_idx = 2
                    elif n_tipo == "MOVIMIENTO_CTA_CTE" and "FRANCISCO" in n_razon:
                        def_cta_idx = 1

                    n_cuenta = st.selectbox("Cuenta Corriente", cta_opts, index=def_cta_idx, key=f"n_mov_cta_{n_tipo}")

                sign_manual = -1 if is_manual_nc else 1
                n_neto_signed = sign_manual * int(n_neto)
                n_iva_signed = sign_manual * int(n_iva)
                n_total_signed = n_neto_signed + n_iva_signed

                nc_notice = " · ⚠️ Se guardará en NEGATIVO (Nota de Crédito)" if is_manual_nc else ""
                st.info(
                    f"💵 **Neto:** {fmt_money(n_neto_signed)} | 🏛️ **IVA:** {fmt_money(n_iva_signed)} | "
                    f"💰 **Total Movimiento:** {fmt_money(n_total_signed)}{nc_notice}"
                )

                # Guardia preventiva anti-duplicado antes de guardar
                dup_found = False
                if n_total_signed != 0 and not df_all.empty:
                    dup_mask = (
                        (df_all["Fecha"] == n_fecha)
                        & (df_all["Tipo"] == n_tipo)
                        & (df_all["Monto Total"] == n_total_signed)
                        & (df_all["Razón Social / Proveedor"].fillna("").str.upper() == str(n_razon or "").strip().upper())
                    )
                    dup_found = bool(dup_mask.any())

                confirm_dup = True
                if dup_found:
                    st.warning("⚠️ Ya existe un movimiento con la **misma fecha, tipo, entidad y monto** en la base de datos.")
                    confirm_dup = st.checkbox("Confirmo que es un movimiento distinto y deseo guardarlo igualmente", value=False, key="chk_confirm_dup_manual")

                if st.button("💾 Guardar Movimiento y Respaldar en GCS", key="btn_save_manual_mov_btn", type="primary", help="Registra el movimiento manual en fv_gestion_database.db y lo sincroniza automáticamente con la Bóveda GCS."):
                    if n_total_signed == 0:
                        st.error("Ingresa un monto mayor a $0 antes de guardar.")
                    elif not str(n_concepto or "").strip():
                        st.error("Ingresa un Concepto / Detalle descriptivo.")
                    elif not confirm_dup:
                        st.error("Marca la casilla de confirmación si realmente deseas registrar este movimiento repetido.")
                    else:
                        n_periodo = n_fecha.strftime("%Y-%m")
                        with st.spinner("Sincronizando con la Nube y guardando movimiento..."):
                            def _insert_manual_tx(tx_db):
                                new_m = CompanyFinancialMovement(
                                    empresa=empresa_sel,
                                    tipo_movimiento=n_tipo,
                                    categoria=n_categoria,
                                    fecha=n_fecha,
                                    periodo=n_periodo,
                                    folio_factura=str(n_folio or "").strip(),
                                    rut_contraparte=str(n_rut or "").strip(),
                                    razon_social=str(n_razon or "").strip(),
                                    concepto=str(n_concepto or "").strip(),
                                    monto_neto=float(n_neto_signed),
                                    monto_iva=float(n_iva_signed),
                                    monto_exento=float(n_neto_signed) if n_iva_signed == 0 else 0.0,
                                    monto_total=float(n_total_signed),
                                    cuenta_corriente=_normalize_account_alias(n_cuenta),
                                    observaciones="Registrado manualmente desde Dashboard Web",
                                    created_at=datetime.utcnow(),
                                )
                                tx_db.add(new_m)
                                tx_db.flush()
                                return new_m.id

                            ok_ins, new_id, msg_ins = execute_db_mutation_with_gcs_sync(_insert_manual_tx)
                            if ok_ins:
                                st.success(f"✅ Movimiento ID {new_id} registrado y respaldado en Google Cloud: {n_concepto} ({fmt_money(n_total_signed)}).")
                                time.sleep(0.8)
                                st.rerun()
                            else:
                                st.error(f"⚠️ {msg_ins}")

        # =====================================================================
        # CÁLCULO DE INDICADORES FINANCIEROS CONSOLIDADOS Y SOCIOS
        # =====================================================================
        df_ingresos = df_all[df_all["Tipo"] == "INGRESO"].copy() if not df_all.empty else pd.DataFrame(columns=cols_base)
        df_egresos = df_all[df_all["Tipo"] == "EGRESO"].copy() if not df_all.empty else pd.DataFrame(columns=cols_base)
        df_prestamos_otorgados = df_all[df_all["Tipo"] == "PRESTAMO_SOCIO"].copy() if not df_all.empty else pd.DataFrame(columns=cols_base)
        df_devoluciones_socio = df_all[df_all["Tipo"] == "DEVOLUCION_SOCIO"].copy() if not df_all.empty else pd.DataFrame(columns=cols_base)
        df_socio_all = df_all[df_all["Tipo"].isin(["PRESTAMO_SOCIO", "DEVOLUCION_SOCIO", "MOVIMIENTO_CTA_CTE"])].copy() if not df_all.empty else pd.DataFrame(columns=cols_base)

        misclassified_loans = pd.DataFrame()
        if not df_egresos.empty:
            misclassified_loans = df_egresos[
                df_egresos["Categoría"].fillna("").str.upper().str.contains("PRÉSTAMO|PRESTAMO", regex=True)
            ]

        total_ingresos = float(df_ingresos["Monto Total"].sum()) if not df_ingresos.empty else 0.0
        total_egresos = float(df_egresos["Monto Total"].sum()) if not df_egresos.empty else 0.0
        utilidad_neta = total_ingresos - total_egresos
        margen_op = (utilidad_neta / total_ingresos * 100.0) if total_ingresos > 0 else 0.0

        nc_ing_count = int((df_ingresos["Monto Total"] < 0).sum()) if not df_ingresos.empty else 0
        nc_egr_count = int((df_egresos["Monto Total"] < 0).sum()) if not df_egresos.empty else 0

        total_pres_otorgados = float(df_prestamos_otorgados["Monto Total"].sum()) if not df_prestamos_otorgados.empty else 0.0
        total_devoluciones = float(df_devoluciones_socio["Monto Total"].sum()) if not df_devoluciones_socio.empty else 0.0
        prestamo_neto_socio = total_pres_otorgados - total_devoluciones

        def _is_fco(df_sub):
            rs = df_sub["Razón Social / Proveedor"].fillna("").str.upper()
            cc = df_sub["Cuenta Corriente"].fillna("").str.upper()
            return rs.str.contains("FRANCISCO|FCO", regex=True) | ((~rs.str.contains("NATALIA")) & cc.str.contains("FCO"))

        def _is_nat(df_sub):
            rs = df_sub["Razón Social / Proveedor"].fillna("").str.upper()
            cc = df_sub["Cuenta Corriente"].fillna("").str.upper()
            return rs.str.contains("NATALIA") | ((~rs.str.contains("FRANCISCO|FCO", regex=True)) & cc.str.contains("NATALIA"))

        df_fco_p = df_prestamos_otorgados[_is_fco(df_prestamos_otorgados)] if not df_prestamos_otorgados.empty else pd.DataFrame()
        df_fco_d = df_devoluciones_socio[_is_fco(df_devoluciones_socio)] if not df_devoluciones_socio.empty else pd.DataFrame()
        fco_otorgado = float(df_fco_p["Monto Total"].sum()) if not df_fco_p.empty else 0.0
        fco_devuelto = float(df_fco_d["Monto Total"].sum()) if not df_fco_d.empty else 0.0
        fco_neto = fco_otorgado - fco_devuelto

        df_nat_p = df_prestamos_otorgados[_is_nat(df_prestamos_otorgados)] if not df_prestamos_otorgados.empty else pd.DataFrame()
        df_nat_d = df_devoluciones_socio[_is_nat(df_devoluciones_socio)] if not df_devoluciones_socio.empty else pd.DataFrame()
        nat_otorgado = float(df_nat_p["Monto Total"].sum()) if not df_nat_p.empty else 0.0
        nat_devuelto = float(df_nat_d["Monto Total"].sum()) if not df_nat_d.empty else 0.0
        nat_neto = nat_otorgado - nat_devuelto

        # Saldo Banco BCI disponible real (filtrado por empresa y matching flexible de alias BCI)
        saldo_bci_base = 0.0
        fecha_concil = None
        bci_acc_db = None
        if "FV" in empresa_sel:
            bci_acc_db = db.query(CompanyAccount).filter(
                CompanyAccount.alias == "CTA. CTE. BCI: FV ASESORIAS"
            ).first()
            if bci_acc_db:
                saldo_bci_base = float(bci_acc_db.saldo_actual or 0.0)
                fecha_concil = bci_acc_db.created_at

        saldo_bci_real = saldo_bci_base
        if fecha_concil and "FV" in empresa_sel:
            nuevos_ing = db.query(CompanyFinancialMovement).filter(
                emp_filter,
                CompanyFinancialMovement.cuenta_corriente.like("%BCI%"),
                CompanyFinancialMovement.tipo_movimiento.in_(["INGRESO", "DEVOLUCION_SOCIO"]),
                CompanyFinancialMovement.created_at > fecha_concil,
            ).all()
            nuevos_egr = db.query(CompanyFinancialMovement).filter(
                emp_filter,
                CompanyFinancialMovement.cuenta_corriente.like("%BCI%"),
                CompanyFinancialMovement.tipo_movimiento.in_(["EGRESO", "PRESTAMO_SOCIO"]),
                CompanyFinancialMovement.created_at > fecha_concil,
            ).all()
            sum_in = sum(float(m.monto_total or 0.0) for m in nuevos_ing)
            sum_out = sum(float(m.monto_total or 0.0) for m in nuevos_egr)
            saldo_bci_real += (sum_in - sum_out)

        df_f29 = _build_f29_dataframe(df_all)

        # Exportación Excel contable en barra lateral
        st.sidebar.markdown("---")
        st.sidebar.markdown("### 📊 Reporte Contable")
        try:
            xlsx_bytes = _build_excel_export_bytes(
                empresa_sel=empresa_sel,
                df_ingresos=df_ingresos,
                df_egresos=df_egresos,
                df_socios=df_socio_all,
                df_f29=df_f29,
                kpis={
                    "total_ingresos": total_ingresos,
                    "total_egresos": total_egresos,
                    "utilidad_neta": utilidad_neta,
                    "prestamo_neto_socio": prestamo_neto_socio,
                    "fco_neto": fco_neto,
                    "nat_neto": nat_neto,
                    "saldo_bci_real": saldo_bci_real,
                },
            )
            slug_emp = "FV" if "FV" in empresa_sel else "ALTUS"
            st.sidebar.download_button(
                "📥 Descargar Excel Contable",
                data=xlsx_bytes,
                file_name=f"Gestion_{slug_emp}_{datetime.now().strftime('%Y%m%d')}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                use_container_width=True,
                help="Exporta Resumen KPI, Ingresos, Egresos, Socios y F29 en 5 hojas listas para tu contador.",
            )
            from src.utils.fv_gestion_tools import build_fv_gestion_backup_zip_bytes
            _accs_export = [
                {
                    "id": a.id, "empresa": a.empresa, "banco": a.banco, "titular": a.titular,
                    "alias": a.alias, "saldo_actual": float(a.saldo_actual or 0.0),
                    "created_at": str(a.created_at or ""),
                }
                for a in db.query(CompanyAccount).all()
            ]
            _zip_bytes = build_fv_gestion_backup_zip_bytes(empresa_sel, xlsx_bytes, df_all, _accs_export)
            st.sidebar.download_button(
                "📦 Respaldo Total (.zip)",
                data=_zip_bytes,
                file_name=f"Respaldo_Total_{slug_emp}_{datetime.now().strftime('%Y%m%d')}.zip",
                mime="application/zip",
                use_container_width=True,
                help="Descarga en 1 clic tu respaldo íntegro: Excel Contable de 5 hojas + JSON completo de movimientos/cuentas + Certificado SHA-256 (cero cautiverio tecnológico).",
            )
        except Exception as ex_xls:
            st.sidebar.caption(f"Exportación Excel no disponible: {ex_xls}")

        with st.sidebar.expander("🛡️ Respaldos Automáticos GCS", expanded=False):
            st.caption("Cada escritura guarda primero un respaldo horario/diario automático en Google Cloud antes de actualizar la Bóveda.")
            if st.button("🔄 Ver últimos respaldos", key="btn_list_gcs_baks", use_container_width=True, help="Lista los respaldos horarios y diarios guardados automáticamente en Google Cloud Storage."):
                baks = list_cloud_backups(limit=8)
                if baks:
                    for b in baks:
                        b_sz = f"{b.get('size_kb', 0)} KB" if b.get("size_mb", 0) < 1 else f"{b['size_mb']} MB"
                        st.caption(f"• `{os.path.basename(b['name'])}` ({b['updated_chile']} · {b_sz})")
                else:
                    st.caption("Aún no se listan respaldos rodantes.")
            st.markdown("---")
            chk_force = st.checkbox("Habilitar sobrescritura forzada (emergencia)", value=False, key="chk_force_push_emg")
            if chk_force and st.button("⚠️ Forzar Subida Local → Nube", key="btn_force_push_emg", use_container_width=True, help="Solo emergencias: sobrescribe la bóveda en la nube con la copia local actual."):
                if safe_upload_with_streamlit_ui(force=True):
                    st.sidebar.success("✅ Sobrescritura de emergencia completada.")
                    time.sleep(0.8)
                    st.rerun()

        # =====================================================================
        # FILA DE 5 KPIS EJECUTIVOS CONSOLIDADOS
        # =====================================================================
        st.markdown("### 📊 Indicadores Financieros Consolidados y Conciliación Bancaria")
        k1, k2, k3, k4, k5 = st.columns(5)

        with k1:
            ing_delta = f"{len(df_ingresos)} docs" + (f" · {nc_ing_count} NC" if nc_ing_count else "")
            st.metric("🟢 Ingresos Ventas", fmt_money(total_ingresos), delta=ing_delta, delta_color="off", help="Suma total de facturas emitidas e ingresos, neto de Notas de Crédito (Tipo 61 en negativo).")
        with k2:
            egr_delta = f"{len(df_egresos)} docs" + (f" · {nc_egr_count} NC rebajada" if nc_egr_count else "")
            st.metric("🔴 Egresos Gastos", fmt_money(total_egresos), delta=egr_delta, delta_color="off", help="Suma total de facturas de compra y gastos operacionales registrados, neto de Notas de Crédito.")
        with k3:
            st.metric("💰 Utilidad Operacional", fmt_money(utilidad_neta), delta=f"Margen {margen_op:.1f}%", help="Resultado operacional neto: Ingresos Ventas menos Egresos Gastos (excluye préstamos y retiros de socios).")
        with k4:
            st.metric(
                "🤝 Préstamos a Socios",
                fmt_money(prestamo_neto_socio),
                delta=f"Fco {fmt_money(fco_neto)} | Nat {fmt_money(nat_neto)}",
                delta_color="off",
                help=(
                    f"Desglose consolidado (Préstamos - Devoluciones):\n"
                    f"• Francisco Valencia: {fmt_money(fco_otorgado)} - {fmt_money(fco_devuelto)} = {fmt_money(fco_neto)}\n"
                    f"• Natalia Tapia: {fmt_money(nat_otorgado)} - {fmt_money(nat_devuelto)} = {fmt_money(nat_neto)}\n"
                    f"• Total Deuda Socios: {fmt_money(prestamo_neto_socio)}"
                ),
            )
        with k5:
            concil_lbl = f"Base {fecha_concil.strftime('%d/%m/%Y')}" if fecha_concil else "Sin conciliar"
            st.metric(
                "🏦 Saldo Cta Cte BCI Real",
                fmt_money(saldo_bci_real),
                delta=concil_lbl,
                delta_color="off",
                help="Saldo real conciliado de la Cta. Cte. Banco BCI + movimientos posteriores registrados en cuenta BCI.",
            )

        # =====================================================================
        # MÓDULO DE CONCILIACIÓN BANCARIA BCI
        # =====================================================================
        with st.expander("🏦 Módulo de Conciliación Bancaria BCI (Saldo Banco vs. Cuadratura de Caja)"):
            c_conc1, c_conc2, c_conc3 = st.columns(3)
            with c_conc1:
                st.markdown("##### 1. Actualizar Saldo Real BCI")
                nuevo_saldo_bci = st.number_input(
                    "Saldo Disponible en Banco ($ CLP):",
                    value=float(saldo_bci_real),
                    step=100000.0,
                    format="%.0f",
                    key="input_saldo_bci_real_banco",
                )
                if st.button("💾 Conciliar y Respaldar Saldo BCI", key="btn_save_saldo_bci", type="primary", use_container_width=True, help="Fija el saldo base verificado de la cartola BCI como punto de corte y respalda en Google Cloud Storage."):
                    def _update_bci_tx(tx_db):
                        acc = tx_db.query(CompanyAccount).filter(
                            CompanyAccount.alias == "CTA. CTE. BCI: FV ASESORIAS"
                        ).first()
                        if not acc:
                            acc = CompanyAccount(
                                empresa=empresa_sel,
                                banco="Banco BCI",
                                titular=empresa_sel,
                                alias="CTA. CTE. BCI: FV ASESORIAS",
                                saldo_actual=float(nuevo_saldo_bci),
                                created_at=datetime.utcnow(),
                            )
                            tx_db.add(acc)
                        else:
                            acc.saldo_actual = float(nuevo_saldo_bci)
                            acc.created_at = datetime.utcnow()
                        return float(nuevo_saldo_bci)

                    ok_bci, _, msg_bci = execute_db_mutation_with_gcs_sync(_update_bci_tx)
                    if ok_bci:
                        st.success(f"✅ Saldo Banco BCI actualizado a {fmt_money(nuevo_saldo_bci)} y respaldado en GCS.")
                        time.sleep(0.7)
                        st.rerun()
                    else:
                        st.error(f"⚠️ {msg_bci}")

            with c_conc2:
                st.markdown("##### 2. Cuadratura Teórica de Caja")
                caja_teorica = utilidad_neta - prestamo_neto_socio
                st.markdown(f"""
                <div style='background-color: #0b1629; padding: 15px; border-radius: 10px; border: 1px solid #334155; color: #e2e8f0;'>
                    <div style='line-height: 1.75; font-size: 0.92rem;'>
                        💰 <b>Utilidad Operacional:</b> <span style='color: #4ade80; float:right;'>{fmt_money(utilidad_neta)}</span><br/>
                        🤝 <b>Préstamos a Socios:</b> <span style='color: #f87171; float:right;'>-{fmt_money(prestamo_neto_socio)}</span>
                        <hr style='border-color: #334155; margin: 8px 0;'/>
                        📊 <b>Caja Líquida Teórica:</b> <span style='font-weight: 800; color: #38bdf8; float:right;'>{fmt_money(caja_teorica)}</span>
                    </div>
                </div>
                """, unsafe_allow_html=True)

            with c_conc3:
                descalce_caja = saldo_bci_real - (utilidad_neta - prestamo_neto_socio)
                st.markdown("##### 3. Diferencia de Conciliación")
                st.markdown(f"""
                <div style='background-color: #0b1629; padding: 15px; border-radius: 10px;
                            border-left: 5px solid {"#22c55e" if abs(descalce_caja) < 1500000 else "#f59e0b"}; color: #f8fafc;'>
                    <div style='font-weight: 800; font-size: 1.02rem;'>🏦 Saldo Real BCI: {fmt_money(saldo_bci_real)}</div>
                    <div style='color: #cbd5e1; font-size: 0.88rem; margin-top: 8px; line-height: 1.6;'>
                        📊 Caja Teórica: <b>{fmt_money(utilidad_neta - prestamo_neto_socio)}</b><br/>
                        ⚖️ Ajuste IVA / F29 / Reembolsos / Tránsito: <b style='color: #fbbf24;'>{fmt_money(descalce_caja)}</b>
                    </div>
                </div>
                """, unsafe_allow_html=True)

        st.markdown("---")

        # =====================================================================
        # GRÁFICOS EJECUTIVOS (ORDEN CRONOLÓGICO + PROTECCIÓN CONTRA NC NEGATIVAS)
        # =====================================================================
        gcol1, gcol2 = st.columns(2)
        with gcol1:
            st.markdown("##### 📈 Evolución Mensual: Ingresos vs. Egresos")
            df_mov_graf = df_all[
                df_all["Tipo"].isin(["INGRESO", "EGRESO"])
                & df_all["Período"].astype(str).str.match(r"^\d{4}-\d{2}$", na=False)
            ]
            if not df_mov_graf.empty:
                df_grouped = df_mov_graf.groupby(["Período", "Tipo"])["Monto Total"].sum().reset_index().sort_values("Período")
                fig_bar = px.bar(
                    df_grouped,
                    x="Período",
                    y="Monto Total",
                    color="Tipo",
                    barmode="group",
                    color_discrete_map={"INGRESO": "#10b981", "EGRESO": "#ef4444"},
                    labels={"Monto Total": "CLP ($)", "Período": "Mes"},
                )
                fig_bar.update_layout(height=310, margin=dict(l=16, r=16, t=20, b=16), legend_title_text="")
                st.plotly_chart(fig_bar, use_container_width=True)
            else:
                st.info("Sin datos suficientes para graficar evolución mensual.")

        with gcol2:
            st.markdown("##### 🍕 Distribución de Egresos por Categoría")
            if not df_egresos.empty:
                df_cat = df_egresos.groupby("Categoría")["Monto Total"].sum().reset_index()
                df_cat = df_cat[df_cat["Monto Total"] > 0].sort_values("Monto Total", ascending=False)
                if not df_cat.empty:
                    fig_pie = px.pie(
                        df_cat,
                        values="Monto Total",
                        names="Categoría",
                        hole=0.42,
                        color_discrete_sequence=px.colors.qualitative.Set2,
                    )
                    fig_pie.update_layout(height=310, margin=dict(l=16, r=16, t=20, b=16))
                    st.plotly_chart(fig_pie, use_container_width=True)
                else:
                    st.info("Sin categorías positivas para graficar.")
            else:
                st.info("Sin registros de egresos para clasificar.")

        st.markdown("---")

        # =====================================================================
        # FUNCIONES TRANSACCIONALES DE PERSISTENCIA PARA TABLAS EDITABLES
        # =====================================================================
        def _apply_table_diff_tx(tx_db, edited_df, original_df, tipo_mov_target, default_cat):
            orig_ids = set(original_df["ID"].dropna().astype(int)) if (original_df is not None and not original_df.empty and "ID" in original_df.columns) else set()
            current_ids = set()
            updated_n = 0
            inserted_n = 0
            deleted_n = 0

            for _, row in edited_df.iterrows():
                m_id = row.get("ID")
                has_id = pd.notna(m_id) and str(m_id).strip() not in ("", "nan", "None")
                f_dt = _parse_date_safe(row.get("Fecha"))
                neto_val = float(row.get("Monto Neto", 0.0) or 0.0)
                iva_val = float(row.get("IVA", 0.0) or 0.0)
                tot_val = float(row.get("Monto Total", 0.0) or 0.0)
                if tot_val == 0.0 and (neto_val != 0.0 or iva_val != 0.0):
                    tot_val = neto_val + iva_val

                razon_val = str(row.get("Razón Social / Proveedor") or row.get("Razón Social / Cliente") or "").strip()
                cat_val = str(row.get("Categoría") or default_cat).strip() or default_cat
                cta_val = _normalize_account_alias(row.get("Cuenta Corriente"))

                if has_id:
                    m_int = int(float(m_id))
                    current_ids.add(m_int)
                    mov_db = tx_db.query(CompanyFinancialMovement).filter_by(id=m_int).first()
                    if mov_db:
                        mov_db.fecha = f_dt
                        mov_db.periodo = f_dt.strftime("%Y-%m")
                        mov_db.categoria = cat_val
                        if "Folio" in row: mov_db.folio_factura = str(row.get("Folio") or "").strip()
                        if "RUT" in row: mov_db.rut_contraparte = str(row.get("RUT") or "").strip()
                        mov_db.razon_social = razon_val
                        mov_db.concepto = str(row.get("Concepto / Detalle") or "").strip()
                        mov_db.monto_neto = neto_val
                        mov_db.monto_iva = iva_val
                        mov_db.monto_total = tot_val
                        mov_db.cuenta_corriente = cta_val
                        mov_db.observaciones = str(row.get("Observaciones") or "").strip()
                        updated_n += 1
                else:
                    if tot_val != 0.0 or str(row.get("Concepto / Detalle") or "").strip() or razon_val:
                        new_mov = CompanyFinancialMovement(
                            empresa=empresa_sel,
                            tipo_movimiento=tipo_mov_target,
                            categoria=cat_val,
                            fecha=f_dt,
                            periodo=f_dt.strftime("%Y-%m"),
                            folio_factura=str(row.get("Folio") or "").strip(),
                            rut_contraparte=str(row.get("RUT") or "").strip(),
                            razon_social=razon_val,
                            concepto=str(row.get("Concepto / Detalle") or "").strip(),
                            monto_neto=neto_val,
                            monto_iva=iva_val,
                            monto_total=tot_val,
                            cuenta_corriente=cta_val,
                            observaciones=str(row.get("Observaciones") or "Agregado en tabla editable").strip(),
                            created_at=datetime.utcnow(),
                        )
                        tx_db.add(new_mov)
                        inserted_n += 1

            for d_id in (orig_ids - current_ids):
                del_mov = tx_db.query(CompanyFinancialMovement).filter_by(id=d_id).first()
                if del_mov:
                    tx_db.delete(del_mov)
                    deleted_n += 1

            return {"updated": updated_n, "inserted": inserted_n, "deleted": deleted_n}

        # =====================================================================
        # PESTAÑAS OPERATIVAS (7 TABS — INCLUYE IMPORTADOR UNIVERSAL Y MANUAL VIVO)
        # =====================================================================
        tab1, tab2, tab3, tab4, tab5, tab6, tab7 = st.tabs([
            "🟢 Facturas Emitidas / Ingresos",
            "🔴 Facturas de Compra / Egresos",
            "🤝 Socios (Francisco & Natalia)",
            "🏛️ Impuestos F29",
            "🏦 Cuentas Corrientes",
            "📥 Importador Universal",
            "📖 Manual",
        ])

        # ---------------------------------------------------------------------
        # TAB 1: INGRESOS / FACTURAS EMITIDAS (CON SOPORTE NC NEGATIVAS)
        # ---------------------------------------------------------------------
        with tab1:
            c_ingh1, c_ingh2 = st.columns([3, 1.5])
            with c_ingh1:
                st.markdown("##### 🟢 Registro de Facturación Emitida, Notas de Crédito e Ingresos")
                st.caption("Edita valores directamente o agrega filas. Las Notas de Crédito (Tipo 61) aparecen en negativo para cuadrar el total real.")
            with c_ingh2:
                btn_save_ing_top = st.button("💾 Guardar Cambios Ingresos", key="btn_save_ing_top", type="primary", use_container_width=True, help="Guarda todas las ediciones realizadas en la tabla de Ingresos y sincroniza en GCS.")

            fi_c1, fi_c2, fi_c3 = st.columns([2.2, 1.3, 1.8])
            with fi_c1:
                search_ing_txt = st.text_input("🔍 Buscar en Ingresos:", placeholder="Cliente, RUT, Concepto, Folio...", key="search_ing_txt")
            with fi_c2:
                avail_ing_pers = sorted(list(df_ingresos["Período"].dropna().unique()), reverse=True) if not df_ingresos.empty else []
                filter_ing_pers = st.multiselect("📅 Período:", options=avail_ing_pers, placeholder="Todos los meses", key="filter_ing_pers")
            with fi_c3:
                sort_ing = st.selectbox("🔃 Ordenar por:", [
                    "Fecha (Más reciente primero)", "Fecha (Más antigua primero)",
                    "Monto Total (Mayor a Menor)", "Monto Total (Menor a Mayor)",
                    "N° Folio (Mayor a Menor)", "N° Folio (Menor a Mayor)",
                ], key="sort_ing_sel")

            df_ing_view = df_ingresos.copy()
            if not df_ing_view.empty:
                df_ing_view = df_ing_view[[
                    "ID", "Fecha", "Período", "Categoría", "Folio", "RUT",
                    "Razón Social / Proveedor", "Concepto / Detalle", "Monto Neto",
                    "IVA", "Monto Total", "Cuenta Corriente", "Observaciones",
                ]].rename(columns={"Razón Social / Proveedor": "Razón Social / Cliente"})

                if search_ing_txt:
                    sterm = search_ing_txt.strip().lower()
                    mask = (
                        df_ing_view["Razón Social / Cliente"].fillna("").astype(str).str.lower().str.contains(sterm)
                        | df_ing_view["Concepto / Detalle"].fillna("").astype(str).str.lower().str.contains(sterm)
                        | df_ing_view["Folio"].fillna("").astype(str).str.lower().str.contains(sterm)
                        | df_ing_view["RUT"].fillna("").astype(str).str.lower().str.contains(sterm)
                        | df_ing_view["Observaciones"].fillna("").astype(str).str.lower().str.contains(sterm)
                    )
                    df_ing_view = df_ing_view[mask]
                if filter_ing_pers:
                    df_ing_view = df_ing_view[df_ing_view["Período"].isin(filter_ing_pers)]

                if "Fecha (Más reciente" in sort_ing: df_ing_view = df_ing_view.sort_values("Fecha", ascending=False)
                elif "Fecha (Más antigua" in sort_ing: df_ing_view = df_ing_view.sort_values("Fecha", ascending=True)
                elif "Monto Total (Mayor" in sort_ing: df_ing_view = df_ing_view.sort_values("Monto Total", ascending=False)
                elif "Monto Total (Menor" in sort_ing: df_ing_view = df_ing_view.sort_values("Monto Total", ascending=True)
                elif "Folio (Mayor" in sort_ing:
                    df_ing_view["_fn"] = pd.to_numeric(df_ing_view["Folio"], errors="coerce").fillna(0)
                    df_ing_view = df_ing_view.sort_values("_fn", ascending=False).drop(columns=["_fn"])
                elif "Folio (Menor" in sort_ing:
                    df_ing_view["_fn"] = pd.to_numeric(df_ing_view["Folio"], errors="coerce").fillna(0)
                    df_ing_view = df_ing_view.sort_values("_fn", ascending=True).drop(columns=["_fn"])

            tot_ing_f = float(df_ing_view["Monto Total"].sum()) if not df_ing_view.empty else 0.0
            ci1, ci2 = st.columns([3.5, 1])
            with ci1:
                st.caption(f"Mostrando **{len(df_ing_view)}** de **{len(df_ingresos)}** registros | Total neto en vista: **{fmt_money(tot_ing_f)}**")
            with ci2:
                if (search_ing_txt or filter_ing_pers) and st.button("✖️ Limpiar", key="btn_clr_ing", use_container_width=True, help="Limpia los filtros activos de búsqueda y período en Ingresos."):
                    st.session_state["search_ing_txt"] = ""
                    st.session_state["filter_ing_pers"] = []
                    st.rerun()

            st.session_state["current_ing_view_ids"] = list(df_ing_view["ID"]) if (not df_ing_view.empty and "ID" in df_ing_view.columns) else []
            df_ing_view = df_ing_view.reset_index(drop=True)
            edited_ing = st.data_editor(
                df_ing_view,
                num_rows="dynamic",
                use_container_width=True,
                hide_index=True,
                disabled=["ID"],
                key="editor_ingresos_fv",
                column_config={
                    "ID": st.column_config.NumberColumn("ID", width=50),
                    "Fecha": st.column_config.DateColumn("Fecha", format="DD/MM/YYYY", width=95),
                    "Período": st.column_config.TextColumn("Período", width=72),
                    "Categoría": st.column_config.SelectboxColumn("Categoría", options=["FACTURACION / ABONO", "NOTA DE CRÉDITO VENTA", "OTROS"], width=140),
                    "Folio": st.column_config.TextColumn("Folio", width=72),
                    "RUT": st.column_config.TextColumn("RUT", width=95),
                    "Razón Social / Cliente": st.column_config.TextColumn("Cliente", width=180),
                    "Concepto / Detalle": st.column_config.TextColumn("Concepto / Detalle", width=220),
                    "Monto Neto": st.column_config.NumberColumn("Neto ($)", format="$ %,.0f", width=115),
                    "IVA": st.column_config.NumberColumn("IVA ($)", format="$ %,.0f", width=95),
                    "Monto Total": st.column_config.NumberColumn("Total ($)", format="$ %,.0f", width=120),
                    "Cuenta Corriente": st.column_config.TextColumn("Cuenta Corriente", width=170),
                    "Observaciones": st.column_config.TextColumn("Observaciones", width=180),
                },
            )

            btn_save_ing_bottom = st.button("💾 Guardar Cambios en Ingresos", key="btn_save_ing_bottom", type="primary", help="Guarda todas las ediciones realizadas en la tabla de Ingresos y sincroniza en GCS.")
            if btn_save_ing_top or btn_save_ing_bottom:
                with st.spinner("Sincronizando y guardando cambios en Ingresos..."):
                    ok_si, info_si, msg_si = execute_db_mutation_with_gcs_sync(
                        lambda tx_db: _apply_table_diff_tx(tx_db, edited_ing, df_ing_view, "INGRESO", "FACTURACION / ABONO")
                    )
                    if ok_si:
                        if "editor_ingresos_fv" in st.session_state:
                            del st.session_state["editor_ingresos_fv"]
                        st.success(f"✅ Ingresos actualizados y respaldados en GCS ({info_si['inserted']} nuevos, {info_si['deleted']} eliminados).")
                        time.sleep(0.8)
                        st.rerun()
                    else:
                        st.error(f"⚠️ {msg_si}")

            with st.expander("🗑️ Eliminar un Ingreso Específico (Con Confirmación)"):
                if not df_ingresos.empty:
                    opts_del_ing = {
                        f"ID {int(r['ID'])} | {r['Fecha']} | Folio {r['Folio'] or '-'} | {r['Concepto / Detalle']} | {fmt_money(r['Monto Total'])}": int(r["ID"])
                        for _, r in df_ingresos.iterrows()
                    }
                    sel_del_ing = st.selectbox("Seleccione el ingreso a eliminar:", list(opts_del_ing.keys()), key="sel_del_ing_opt")
                    chk_del_ing = st.checkbox("Confirmo que deseo eliminar permanentemente este ingreso", value=False, key="chk_del_ing_ok")
                    if chk_del_ing and st.button("🗑️ Eliminar Ingreso Seleccionado", key="btn_confirm_del_ing", type="primary", help="Elimina de forma definitiva el movimiento seleccionado de fv_gestion_database.db y GCS."):
                        target_id = opts_del_ing[sel_del_ing]
                        ok_di, _, msg_di = execute_db_mutation_with_gcs_sync(
                            lambda tx_db: tx_db.query(CompanyFinancialMovement).filter_by(id=target_id).delete()
                        )
                        if ok_di:
                            st.success(f"✅ Ingreso ID {target_id} eliminado y sincronizado en GCS.")
                            time.sleep(0.7)
                            st.rerun()
                        else:
                            st.error(f"⚠️ {msg_di}")
                else:
                    st.info("No hay ingresos registrados.")

        # ---------------------------------------------------------------------
        # TAB 2: EGRESOS / COMPRAS (CON CLASIFICADOR RÁPIDO Y NC NEGATIVAS)
        # ---------------------------------------------------------------------
        with tab2:
            unclass_egr = df_egresos[df_egresos["Categoría"] == "⚠️ CLASIFICAR GASTO"] if not df_egresos.empty else pd.DataFrame()
            if not unclass_egr.empty:
                with st.expander(f"⚡ Clasificador Rápido: {len(unclass_egr)} Gastos Pendientes de Clasificar", expanded=True):
                    cat_opts_q = [
                        "GASTO / COMPRA", "ARRIENDO", "SERVICIOS", "PAGO SUELDOS SOCIO",
                        "IMPUESTOS F29", "REEMBOLSO GASTO / COMPRA SOCIO", "SUELDO",
                        "PREVIRED", "HONORARIOS", "NOTA DE CRÉDITO COMPRA", "OTROS", "⚠️ CLASIFICAR GASTO",
                    ]
                    quick_cats_map = {}
                    for _, u_row in unclass_egr.iterrows():
                        u_id = int(u_row["ID"])
                        c1, c2, c3, c4 = st.columns([1.1, 2.8, 1.2, 1.8])
                        with c1: st.markdown(f"**ID {u_id}**<br/><small>{u_row['Fecha']}</small>", unsafe_allow_html=True)
                        with c2: st.markdown(f"🏢 **{u_row['Razón Social / Proveedor']}**<br/><small>{u_row['Concepto / Detalle']}</small>", unsafe_allow_html=True)
                        with c3: st.markdown(f"💰 **{fmt_money(u_row['Monto Total'])}**")
                        with c4:
                            ptxt = f"{u_row['Razón Social / Proveedor']} {u_row['Concepto / Detalle']}".upper()
                            def_idx = 0
                            if "ARRIENDO" in ptxt: def_idx = 1
                            elif any(k in ptxt for k in ("ENTEL", "CLARO", "WOM", "ENEL", "AGUAS", "CHILQUINTA")): def_idx = 2
                            elif "SUELDO" in ptxt: def_idx = 3
                            elif "IMPUESTO" in ptxt: def_idx = 4
                            quick_cats_map[u_id] = st.selectbox(f"Cat {u_id}", cat_opts_q, index=def_idx, key=f"qcat_{u_id}", label_visibility="collapsed")
                        st.markdown("<hr style='margin: 4px 0;'/>", unsafe_allow_html=True)

                    if st.button("💾 Guardar Categorías y Respaldar en GCS", key="btn_apply_quick_cats", type="primary", use_container_width=True, help="Aplica masivamente las categorías seleccionadas a los egresos filtrados y respalda en GCS."):
                        def _apply_qcat_tx(tx_db):
                            for m_id, n_cat in quick_cats_map.items():
                                obj = tx_db.query(CompanyFinancialMovement).filter_by(id=m_id).first()
                                if obj:
                                    obj.categoria = str(n_cat).strip()
                            return len(quick_cats_map)

                        ok_q, cnt_q, msg_q = execute_db_mutation_with_gcs_sync(_apply_qcat_tx)
                        if ok_q:
                            if "editor_egresos_fv" in st.session_state:
                                del st.session_state["editor_egresos_fv"]
                            st.success(f"✅ {cnt_q} gastos clasificados y respaldados en GCS.")
                            time.sleep(0.7)
                            st.rerun()
                        else:
                            st.error(f"⚠️ {msg_q}")

            c_egrh1, c_egrh2 = st.columns([3, 1.5])
            with c_egrh1:
                st.markdown("##### 🔴 Registro Completo de Compras, Notas de Crédito, Gastos y Arriendos")
                st.caption("Las Notas de Crédito (Tipo 61) aparecen en negativo bajo 'NOTA DE CRÉDITO COMPRA' para rebajar automáticamente facturas anuladas.")
            with c_egrh2:
                btn_save_egr_top = st.button("💾 Guardar Cambios Egresos", key="btn_save_egr_top", type="primary", use_container_width=True, help="Guarda todas las ediciones realizadas en la tabla de Egresos y sincroniza en GCS.")

            fe_c1, fe_c2, fe_c3, fe_c4 = st.columns([2, 1.5, 1.4, 1.7])
            with fe_c1:
                search_egr_txt = st.text_input("🔍 Buscar en Egresos:", placeholder="Proveedor, RUT, Folio, Concepto...", key="search_egr_txt")
            with fe_c2:
                avail_cats = sorted(list(df_egresos["Categoría"].dropna().unique())) if not df_egresos.empty else []
                filter_egr_cats = st.multiselect("📂 Categoría:", options=avail_cats, placeholder="Todas", key="filter_egr_cats")
            with fe_c3:
                avail_pers = sorted(list(df_egresos["Período"].dropna().unique()), reverse=True) if not df_egresos.empty else []
                filter_egr_pers = st.multiselect("📅 Período:", options=avail_pers, placeholder="Todos los meses", key="filter_egr_pers")
            with fe_c4:
                sort_egr = st.selectbox("🔃 Ordenar por:", [
                    "Fecha (Más reciente primero)", "Fecha (Más antigua primero)",
                    "Monto Total (Mayor a Menor)", "Monto Total (Menor a Mayor)",
                    "Proveedor (A-Z)", "Categoría (A-Z)",
                ], key="sort_egr_sel")

            df_egr_view = df_egresos.copy()
            if not df_egr_view.empty:
                df_egr_view = df_egr_view[[
                    "ID", "Fecha", "Período", "Categoría", "Folio", "RUT",
                    "Razón Social / Proveedor", "Concepto / Detalle", "Monto Neto",
                    "IVA", "Monto Total", "Cuenta Corriente", "Observaciones",
                ]]
                if search_egr_txt:
                    sterm = search_egr_txt.strip().lower()
                    mask = (
                        df_egr_view["Razón Social / Proveedor"].fillna("").astype(str).str.lower().str.contains(sterm)
                        | df_egr_view["Concepto / Detalle"].fillna("").astype(str).str.lower().str.contains(sterm)
                        | df_egr_view["Folio"].fillna("").astype(str).str.lower().str.contains(sterm)
                        | df_egr_view["RUT"].fillna("").astype(str).str.lower().str.contains(sterm)
                        | df_egr_view["Observaciones"].fillna("").astype(str).str.lower().str.contains(sterm)
                    )
                    df_egr_view = df_egr_view[mask]
                if filter_egr_cats:
                    df_egr_view = df_egr_view[df_egr_view["Categoría"].isin(filter_egr_cats)]
                if filter_egr_pers:
                    df_egr_view = df_egr_view[df_egr_view["Período"].isin(filter_egr_pers)]

                if "Fecha (Más reciente" in sort_egr: df_egr_view = df_egr_view.sort_values("Fecha", ascending=False)
                elif "Fecha (Más antigua" in sort_egr: df_egr_view = df_egr_view.sort_values("Fecha", ascending=True)
                elif "Monto Total (Mayor" in sort_egr: df_egr_view = df_egr_view.sort_values("Monto Total", ascending=False)
                elif "Monto Total (Menor" in sort_egr: df_egr_view = df_egr_view.sort_values("Monto Total", ascending=True)
                elif "Proveedor" in sort_egr: df_egr_view = df_egr_view.sort_values("Razón Social / Proveedor", ascending=True)
                elif "Categoría" in sort_egr: df_egr_view = df_egr_view.sort_values("Categoría", ascending=True)

            tot_egr_f = float(df_egr_view["Monto Total"].sum()) if not df_egr_view.empty else 0.0
            ce1, ce2 = st.columns([3.5, 1])
            with ce1:
                st.caption(f"Mostrando **{len(df_egr_view)}** de **{len(df_egresos)}** egresos | Total neto en vista: **{fmt_money(tot_egr_f)}**")
            with ce2:
                if (search_egr_txt or filter_egr_cats or filter_egr_pers) and st.button("✖️ Limpiar", key="btn_clr_egr", use_container_width=True, help="Limpia todos los filtros de búsqueda, categoría y período en Egresos."):
                    st.session_state["search_egr_txt"] = ""
                    st.session_state["filter_egr_cats"] = []
                    st.session_state["filter_egr_pers"] = []
                    st.rerun()

            st.session_state["current_egr_view_ids"] = list(df_egr_view["ID"]) if (not df_egr_view.empty and "ID" in df_egr_view.columns) else []
            df_egr_view = df_egr_view.reset_index(drop=True)
            edited_egr = st.data_editor(
                df_egr_view,
                num_rows="dynamic",
                use_container_width=True,
                hide_index=True,
                disabled=["ID"],
                key="editor_egresos_fv",
                column_config={
                    "ID": st.column_config.NumberColumn("ID", width=50),
                    "Fecha": st.column_config.DateColumn("Fecha", format="DD/MM/YYYY", width=95),
                    "Período": st.column_config.TextColumn("Período", width=72),
                    "Categoría": st.column_config.SelectboxColumn(
                        "Categoría",
                        options=[
                            "ARRIENDO", "GASTO / COMPRA", "NOTA DE CRÉDITO COMPRA",
                            "PAGO SUELDOS SOCIO", "IMPUESTOS F29", "REEMBOLSO GASTO / COMPRA SOCIO",
                            "SERVICIOS", "OTROS", "SUELDO", "PREVIRED", "HONORARIOS",
                            "PRÉSTAMO A SOCIO", "⚠️ CLASIFICAR GASTO",
                        ],
                        width=145,
                    ),
                    "Folio": st.column_config.TextColumn("Folio", width=75),
                    "RUT": st.column_config.TextColumn("RUT", width=95),
                    "Razón Social / Proveedor": st.column_config.TextColumn("Proveedor / Entidad", width=180),
                    "Concepto / Detalle": st.column_config.TextColumn("Concepto / Detalle", width=220),
                    "Monto Neto": st.column_config.NumberColumn("Neto ($)", format="$ %,.0f", width=115),
                    "IVA": st.column_config.NumberColumn("IVA ($)", format="$ %,.0f", width=95),
                    "Monto Total": st.column_config.NumberColumn("Total ($)", format="$ %,.0f", width=120),
                    "Cuenta Corriente": st.column_config.SelectboxColumn(
                        "Cuenta Corriente",
                        options=[
                            "CTA. CTE. BCI: FV ASESORIAS",
                            "CTA. CTE. BANCO CHILE: FCO",
                            "CTA. CTE. BANCO SANTANDER: NATALIA",
                            "CTA. CTE. BANCO CHILE: NATALIA",
                        ],
                        width=175,
                    ),
                    "Observaciones": st.column_config.TextColumn("Observaciones", width=190),
                },
            )

            btn_save_egr_bottom = st.button("💾 Guardar Cambios en Egresos", key="btn_save_egr_bottom", type="primary", help="Guarda todas las ediciones realizadas en la tabla de Egresos y sincroniza en GCS.")
            if btn_save_egr_top or btn_save_egr_bottom:
                with st.spinner("Sincronizando y guardando cambios en Egresos..."):
                    ok_se, info_se, msg_se = execute_db_mutation_with_gcs_sync(
                        lambda tx_db: _apply_table_diff_tx(tx_db, edited_egr, df_egr_view, "EGRESO", "GASTO / COMPRA")
                    )
                    if ok_se:
                        if "editor_egresos_fv" in st.session_state:
                            del st.session_state["editor_egresos_fv"]
                        st.success(f"✅ Egresos actualizados y respaldados en GCS ({info_se['inserted']} nuevos, {info_se['deleted']} eliminados).")
                        time.sleep(0.8)
                        st.rerun()
                    else:
                        st.error(f"⚠️ {msg_se}")

            with st.expander("🗑️ Eliminar un Egreso Específico (Con Confirmación)"):
                if not df_egresos.empty:
                    opts_del_egr = {
                        f"ID {int(r['ID'])} | {r['Fecha']} | Folio {r['Folio'] or '-'} | {r['Razón Social / Proveedor']} | {fmt_money(r['Monto Total'])}": int(r["ID"])
                        for _, r in df_egresos.iterrows()
                    }
                    sel_del_egr = st.selectbox("Seleccione el egreso a eliminar:", list(opts_del_egr.keys()), key="sel_del_egr_opt")
                    chk_del_egr = st.checkbox("Confirmo que deseo eliminar permanentemente este egreso", value=False, key="chk_del_egr_ok")
                    if chk_del_egr and st.button("🗑️ Eliminar Egreso Seleccionado", key="btn_confirm_del_egr", type="primary", help="Elimina de forma definitiva el egreso seleccionado de fv_gestion_database.db y GCS."):
                        target_id = opts_del_egr[sel_del_egr]
                        ok_de, _, msg_de = execute_db_mutation_with_gcs_sync(
                            lambda tx_db: tx_db.query(CompanyFinancialMovement).filter_by(id=target_id).delete()
                        )
                        if ok_de:
                            st.success(f"✅ Egreso ID {target_id} eliminado y sincronizado en GCS.")
                            time.sleep(0.7)
                            st.rerun()
                        else:
                            st.error(f"⚠️ {msg_de}")
                else:
                    st.info("No hay egresos registrados.")

        # ---------------------------------------------------------------------
        # TAB 3: CUENTAS DE SOCIOS (PRÉSTAMOS, DEVOLUCIONES Y REEMBOLSOS)
        # ---------------------------------------------------------------------
        with tab3:
            st.markdown("##### 🤝 Control de Préstamos, Devoluciones y Cuentas Corrientes de Socios")
            st.caption("Separa estrictamente los Préstamos/Devoluciones (deuda real de socios) de los Sueldos y Reembolsos por compras personales.")

            if not misclassified_loans.empty:
                st.info(
                    f"ℹ️ Nota de auditoría: existe(n) {len(misclassified_loans)} registro(s) en la pestaña Egresos con categoría 'Préstamo a Socio' "
                    f"(IDs: {', '.join(str(int(x)) for x in misclassified_loans['ID'].tolist())}). No se suma a Préstamos a Socios para evitar doble conteo."
                )

            # Tarjetas ejecutivas simétricas para Francisco y Natalia
            df_fco = df_socio_all[_is_fco(df_socio_all)] if not df_socio_all.empty else pd.DataFrame(columns=cols_base)
            df_nat = df_socio_all[_is_nat(df_socio_all)] if not df_socio_all.empty else pd.DataFrame(columns=cols_base)

            fco_reembolsos = float(df_fco[(df_fco["Tipo"] == "MOVIMIENTO_CTA_CTE") & (~df_fco["Categoría"].fillna("").str.upper().str.contains("SUELDO"))]["Monto Total"].sum()) if not df_fco.empty else 0.0
            nat_sueldos = float(df_nat[(df_nat["Tipo"] == "MOVIMIENTO_CTA_CTE") & (df_nat["Categoría"].fillna("").str.upper().str.contains("SUELDO"))]["Monto Total"].sum()) if not df_nat.empty else 0.0
            nat_reembolsos = float(df_nat[(df_nat["Tipo"] == "MOVIMIENTO_CTA_CTE") & (~df_nat["Categoría"].fillna("").str.upper().str.contains("SUELDO"))]["Monto Total"].sum()) if not df_nat.empty else 0.0

            r_col1, r_col2 = st.columns(2)
            with r_col1:
                st.markdown(f"""
                <div style='background: #0b1629; padding: 16px 18px; border-radius: 12px; border-left: 5px solid #38bdf8; color: #f8fafc; margin-bottom: 14px;'>
                    <h4 style='color: #38bdf8; margin: 0 0 8px 0;'>👨🏻‍💼 Socio: Francisco Valencia</h4>
                    <div style='font-size: 0.92rem; line-height: 1.75; color: #e2e8f0;'>
                        • <b>Préstamos Otorgados:</b> <span style='float:right;'>{fmt_money(fco_otorgado)}</span><br/>
                        • <b>Devoluciones / Ajustes:</b> <span style='float:right; color:#4ade80;'>-{fmt_money(fco_devuelto)}</span><br/>
                        • <b>Deuda Neta Préstamos:</b> <span style='float:right; color:#fbbf24; font-weight:800; font-size:1.05rem;'>{fmt_money(fco_neto)}</span>
                        <hr style='border-color: #1e293b; margin: 7px 0;'/>
                        • <b>Reembolsos de Compras Personales:</b> <span style='float:right;'>{fmt_money(fco_reembolsos)}</span>
                    </div>
                </div>
                """, unsafe_allow_html=True)

            with r_col2:
                st.markdown(f"""
                <div style='background: #0b1629; padding: 16px 18px; border-radius: 12px; border-left: 5px solid #ec4899; color: #f8fafc; margin-bottom: 14px;'>
                    <h4 style='color: #f472b6; margin: 0 0 8px 0;'>👩🏻‍💼 Socia: Natalia Tapia</h4>
                    <div style='font-size: 0.92rem; line-height: 1.75; color: #e2e8f0;'>
                        • <b>Préstamos Otorgados:</b> <span style='float:right;'>{fmt_money(nat_otorgado)}</span><br/>
                        • <b>Devoluciones / Ajustes:</b> <span style='float:right; color:#4ade80;'>-{fmt_money(nat_devuelto)}</span><br/>
                        • <b>Deuda Neta Préstamos:</b> <span style='float:right; color:#fbbf24; font-weight:800; font-size:1.05rem;'>{fmt_money(nat_neto)}</span>
                        <hr style='border-color: #1e293b; margin: 7px 0;'/>
                        • <b>Sueldos (Cta. Cte.):</b> {fmt_money(nat_sueldos)} &nbsp;|&nbsp; <b>Reembolsos:</b> {fmt_money(nat_reembolsos)}
                    </div>
                </div>
                """, unsafe_allow_html=True)

            cs1, cs2 = st.columns([2, 2])
            with cs1:
                socio_sel = st.radio("👤 Socio:", ["👥 Todos", "👨🏻‍💼 Francisco Valencia", "👩🏻‍💼 Natalia Tapia"], horizontal=True, key="rad_soc_who")
            with cs2:
                tipo_soc_sel = st.radio("📂 Tipo:", ["Todos", "Solo Préstamos / Devoluciones", "Solo Reembolsos / Sueldos"], horizontal=True, key="rad_soc_type")

            df_socio_view = df_socio_all.copy()
            if not df_socio_view.empty:
                if "Francisco" in socio_sel:
                    df_socio_view = df_socio_view[_is_fco(df_socio_view)]
                elif "Natalia" in socio_sel:
                    df_socio_view = df_socio_view[_is_nat(df_socio_view)]

                if tipo_soc_sel == "Solo Préstamos / Devoluciones":
                    df_socio_view = df_socio_view[df_socio_view["Tipo"].isin(["PRESTAMO_SOCIO", "DEVOLUCION_SOCIO"])]
                elif tipo_soc_sel == "Solo Reembolsos / Sueldos":
                    df_socio_view = df_socio_view[df_socio_view["Tipo"] == "MOVIMIENTO_CTA_CTE"]

            if not df_socio_view.empty:
                st.dataframe(
                    df_socio_view[["ID", "Fecha", "Tipo", "Razón Social / Proveedor", "Categoría", "Concepto / Detalle", "Cuenta Corriente", "Monto Total", "Observaciones"]],
                    use_container_width=True,
                    hide_index=True,
                    column_config={
                        "ID": st.column_config.NumberColumn("ID", width="small"),
                        "Fecha": st.column_config.DateColumn("Fecha", format="DD/MM/YYYY", width="small"),
                        "Tipo": st.column_config.TextColumn("Tipo", width="small"),
                        "Razón Social / Proveedor": st.column_config.TextColumn("Socio", width="medium"),
                        "Categoría": st.column_config.TextColumn("Categoría", width="medium"),
                        "Concepto / Detalle": st.column_config.TextColumn("Concepto / Detalle", width="large"),
                        "Cuenta Corriente": st.column_config.TextColumn("Cuenta Corriente", width="medium"),
                        "Monto Total": st.column_config.NumberColumn("Monto ($)", format="$ %,.0f", width="medium"),
                        "Observaciones": st.column_config.TextColumn("Observaciones", width="medium"),
                    },
                )

                with st.expander("🗑️ Eliminar un Movimiento de Socio (Con Confirmación)", expanded=False):
                    opts_del_soc = {
                        f"ID {int(r['ID'])} | {r['Fecha']} | {r['Tipo']} | {r['Razón Social / Proveedor']} | {r['Concepto / Detalle']} | {fmt_money(r['Monto Total'])}": int(r["ID"])
                        for _, r in df_socio_all.iterrows()
                    }
                    sel_del_soc = st.selectbox("Seleccione el movimiento a eliminar:", list(opts_del_soc.keys()), key="sel_del_soc_opt")
                    chk_del_soc = st.checkbox("Confirmo que deseo eliminar permanentemente este movimiento de socio", value=False, key="chk_del_soc_ok")
                    if chk_del_soc and st.button("🗑️ Eliminar Movimiento de Socio", key="btn_confirm_del_soc", type="primary", help="Elimina el movimiento de cuenta corriente de socios seleccionado y sincroniza en GCS."):
                        target_id = opts_del_soc[sel_del_soc]
                        ok_ds, _, msg_ds = execute_db_mutation_with_gcs_sync(
                            lambda tx_db: tx_db.query(CompanyFinancialMovement).filter_by(id=target_id).delete()
                        )
                        if ok_ds:
                            st.success(f"✅ Movimiento ID {target_id} eliminado y sincronizado en GCS.")
                            time.sleep(0.7)
                            st.rerun()
                        else:
                            st.error(f"⚠️ {msg_ds}")
            else:
                st.info("Sin registros de socios para el filtro seleccionado.")

        # ---------------------------------------------------------------------
        # TAB 4: ESTIMACIÓN IMPUESTOS F29 (CON ARRASTRE REAL DE REMANENTE IVA)
        # ---------------------------------------------------------------------
        with tab4:
            st.markdown("##### 🏛️ Control Mensual de IVA / Formulario 29 (Con Arrastre de Remanente)")
            st.caption("Incluye automáticamente el efecto negativo de Notas de Crédito (Tipo 61) en IVA Débito y Crédito, más el arrastre mensual de remanente a favor.")

            if not df_f29.empty:
                f1, f2, f3, f4 = st.columns(4)
                with f1: st.metric("IVA Débito Acumulado", fmt_money(df_f29["IVA Débito (Ventas)"].sum()), help="Suma histórica del IVA Débito (19%) generado por facturas de venta emitidas.")
                with f2: st.metric("IVA Crédito Acumulado", fmt_money(df_f29["IVA Crédito (Compras)"].sum()), help="Suma histórica del IVA Crédito (19%) recuperable de facturas de compra.")
                with f3: st.metric("IVA Efectivo Pagado / a Pagar", fmt_money(df_f29["IVA Efectivo a Pagar"].sum()), help="Suma del IVA efectivo determinado en F29 tras descontar remanentes mensuales.")
                with f4: st.metric("Remanente Vigente Último Mes", fmt_money(df_f29["Remanente Acum."].iloc[-1]), help="Saldo de Remanente de Crédito Fiscal a favor disponible para rebajar el F29 del mes siguiente.")

                st.dataframe(
                    df_f29,
                    use_container_width=True,
                    hide_index=True,
                    column_config={
                        "Período": st.column_config.TextColumn("Período", width="small"),
                        "Ventas Netas": st.column_config.NumberColumn("Ventas Netas", format="$ %,.0f"),
                        "IVA Débito (Ventas)": st.column_config.NumberColumn("IVA Débito", format="$ %,.0f"),
                        "Compras Netas": st.column_config.NumberColumn("Compras Netas", format="$ %,.0f"),
                        "IVA Crédito (Compras)": st.column_config.NumberColumn("IVA Crédito", format="$ %,.0f"),
                        "Diferencia Mes": st.column_config.NumberColumn("Dif. del Mes", format="$ %,.0f"),
                        "Remanente Acum.": st.column_config.NumberColumn("Remanente a Favor", format="$ %,.0f"),
                        "IVA Efectivo a Pagar": st.column_config.NumberColumn("IVA a Pagar", format="$ %,.0f"),
                        "Estado": st.column_config.TextColumn("Estado", width="medium"),
                    },
                )
            else:
                st.info("Sin registros con período válido (YYYY-MM) para calcular F29.")

        # ---------------------------------------------------------------------
        # TAB 5: DESGLOSE REAL POR CUENTAS CORRIENTES (TODOS LOS TIPOS)
        # ---------------------------------------------------------------------
        with tab5:
            st.markdown("##### 🏦 Flujo Consolidado por Cuenta Corriente (Incluye Préstamos, Devoluciones y Reembolsos)")
            if not df_all.empty:
                df_cta = df_all.groupby(["Cuenta Corriente", "Tipo"])["Monto Total"].sum().unstack(fill_value=0).reset_index()
                for col_t in ("INGRESO", "DEVOLUCION_SOCIO", "EGRESO", "PRESTAMO_SOCIO", "MOVIMIENTO_CTA_CTE"):
                    if col_t not in df_cta.columns:
                        df_cta[col_t] = 0.0
                df_cta["Entradas Totales"] = df_cta["INGRESO"] + df_cta["DEVOLUCION_SOCIO"]
                df_cta["Salidas Totales"] = df_cta["EGRESO"] + df_cta["PRESTAMO_SOCIO"] + df_cta["MOVIMIENTO_CTA_CTE"]
                df_cta["Flujo Neto Cuenta"] = df_cta["Entradas Totales"] - df_cta["Salidas Totales"]

                st.dataframe(
                    df_cta[["Cuenta Corriente", "INGRESO", "DEVOLUCION_SOCIO", "EGRESO", "PRESTAMO_SOCIO", "MOVIMIENTO_CTA_CTE", "Flujo Neto Cuenta"]],
                    use_container_width=True,
                    hide_index=True,
                    column_config={
                        "Cuenta Corriente": st.column_config.TextColumn("Cuenta Corriente", width="medium"),
                        "INGRESO": st.column_config.NumberColumn("Ingresos (+)", format="$ %,.0f"),
                        "DEVOLUCION_SOCIO": st.column_config.NumberColumn("Devol. Socios (+)", format="$ %,.0f"),
                        "EGRESO": st.column_config.NumberColumn("Egresos (-)", format="$ %,.0f"),
                        "PRESTAMO_SOCIO": st.column_config.NumberColumn("Préstamos (-)", format="$ %,.0f"),
                        "MOVIMIENTO_CTA_CTE": st.column_config.NumberColumn("Reemb./Sueldos (-)", format="$ %,.0f"),
                        "Flujo Neto Cuenta": st.column_config.NumberColumn("Flujo Neto", format="$ %,.0f"),
                    },
                )
            else:
                st.info("Sin movimientos registrados.")

        # ---------------------------------------------------------------------
        # TAB 6: IMPORTADOR INTELIGENTE UNIVERSAL (CARTOLAS BANCARIAS / PLANILLAS)
        # ---------------------------------------------------------------------
        with tab6:
            from src.utils.fv_gestion_tools import (
                list_bank_excel_sheets,
                preview_gestion_import_rows,
                read_any_bank_file,
                suggest_gestion_column_mapping,
            )

            st.markdown("##### 📥 Importador Universal de Cartolas Bancarias y Planillas Chilenas")
            st.caption(
                "Sube cualquier Excel (.xlsx/.xls) o CSV de banco (BCI, Chile, Santander) o contador. "
                "Salta encabezados decorativos, entiende montos chilenos (`$ 145.000`, negativos o columnas Cargo/Abono) y fechas `DD/MM/YYYY`."
            )

            if st.session_state.get("fv_imp_banner"):
                st.success(st.session_state["fv_imp_banner"])
                if st.button("Ocultar aviso", key="btn_hide_fv_imp_banner", help="Cierra la notificación de última importación."):
                    st.session_state.pop("fv_imp_banner", None)
                    st.rerun()

            imp_ver = st.session_state.get("fv_imp_ver", 0)
            up_bank = st.file_uploader(
                "Subir cartola bancaria o planilla Excel / CSV:",
                type=["xlsx", "xls", "csv"],
                key=f"fv_univ_uploader_{imp_ver}",
                help="Selecciona un archivo .xlsx, .xls o .csv para previsualizar y mapear sus columnas antes de grabar en fv_gestion_database.db y GCS.",
            )
            if up_bank is not None:
                raw_b = up_bank.getvalue()
                sheets_b = list_bank_excel_sheets(raw_b, up_bank.name)
                sel_sheet = None
                if len(sheets_b) > 1:
                    sel_sheet = st.selectbox(
                        "Hoja Excel a leer:",
                        sheets_b,
                        key="fv_imp_sheet_sel",
                        help="Elige la pestaña del archivo Excel que contiene la tabla de movimientos.",
                    )
                try:
                    df_raw_b, meta_b = read_any_bank_file(raw_b, up_bank.name, sheet_name=sel_sheet)
                    st.info(f"Archivo leído correctamente: **{up_bank.name}** ({meta_b['format']} · {len(df_raw_b)} filas · {len(df_raw_b.columns)} columnas).")
                    cols_b = ["(No usar / Automático)"] + list(df_raw_b.columns)
                    auto_map = suggest_gestion_column_mapping(list(df_raw_b.columns))

                    def _idx_col(key_name: str) -> int:
                        c = auto_map.get(key_name, "")
                        return cols_b.index(c) if c in cols_b else 0

                    mc1, mc2, mc3, mc4 = st.columns(4)
                    with mc1:
                        m_fecha = st.selectbox("Fecha:", cols_b, index=_idx_col("fecha"), key="fv_map_fecha", help="Columna de fecha del movimiento.")
                        m_desc = st.selectbox("Descripción / Glosa:", cols_b, index=_idx_col("descripcion"), key="fv_map_desc", help="Columna con el concepto o glosa.")
                    with mc2:
                        m_contra = st.selectbox("Contraparte / Proveedor:", cols_b, index=_idx_col("contraparte"), key="fv_map_contra", help="Nombre de cliente o proveedor.")
                        m_rut = st.selectbox("RUT (opcional):", cols_b, index=_idx_col("rut"), key="fv_map_rut", help="RUT de la contraparte si viene en el archivo.")
                    with mc3:
                        m_monto = st.selectbox("Monto único (con signo):", cols_b, index=_idx_col("monto"), key="fv_map_monto", help="Columna de monto si vienen ingresos/egresos juntos.")
                        m_tipo = st.selectbox("Tipo (opcional):", cols_b, index=_idx_col("tipo"), key="fv_map_tipo", help="Columna que indique Ingreso o Egreso.")
                    with mc4:
                        m_abono = st.selectbox("Abono / Depósito (+):", cols_b, index=_idx_col("abono"), key="fv_map_abono", help="Columna separada de abonos bancarios.")
                        m_cargo = st.selectbox("Cargo / Giro (-):", cols_b, index=_idx_col("cargo"), key="fv_map_cargo", help="Columna separada de cargos bancarios.")

                    oc1, oc2, oc3 = st.columns([2, 1.5, 1.2])
                    with oc1:
                        acc_dest = st.selectbox(
                            "Cuenta Corriente destino:",
                            [
                                "CTA. CTE. BCI: FV ASESORIAS",
                                "CTA. CTE. BANCO CHILE: FCO",
                                "CTA. CTE. BANCO SANTANDER: NATALIA",
                                "CTA. CTE. BANCO CHILE: NATALIA",
                            ],
                            key="fv_imp_acc_dest",
                            help="Cuenta bancaria donde se registrarán estos movimientos.",
                        )
                    with oc2:
                        cat_dest = st.text_input(
                            "Categoría por defecto:",
                            value="Importación Cartola Bancaria",
                            key="fv_imp_cat_dest",
                            help="Categoría contable asignada si el archivo no trae columna Categoría.",
                        )
                    with oc3:
                        chk_iva = st.checkbox(
                            "Desglosar IVA 19%",
                            value=False,
                            key="fv_imp_iva",
                            help="Actívalo solo si los montos de esta planilla corresponden a facturas afectas con IVA incluido.",
                        )

                    user_map = {
                        "fecha": "" if m_fecha.startswith("(") else m_fecha,
                        "descripcion": "" if m_desc.startswith("(") else m_desc,
                        "contraparte": "" if m_contra.startswith("(") else m_contra,
                        "rut": "" if m_rut.startswith("(") else m_rut,
                        "documento": auto_map.get("documento", ""),
                        "monto": "" if m_monto.startswith("(") else m_monto,
                        "abono": "" if m_abono.startswith("(") else m_abono,
                        "cargo": "" if m_cargo.startswith("(") else m_cargo,
                        "tipo": "" if m_tipo.startswith("(") else m_tipo,
                        "categoria": auto_map.get("categoria", ""),
                    }
                    prev_rows = preview_gestion_import_rows(df_raw_b, user_map, default_account=acc_dest, default_cat=cat_dest, con_iva=chk_iva)
                    if prev_rows:
                        st.markdown(f"**Vista previa lista: `{len(prev_rows)}` movimientos válidos detectados**")
                        st.dataframe(pd.DataFrame(prev_rows).head(25), use_container_width=True, hide_index=True)
                        if st.button(
                            f"🚀 Confirmar e Importar {len(prev_rows)} Movimientos a FV Gestión",
                            key="btn_commit_fv_univ",
                            type="primary",
                            help="Graba los movimientos en fv_gestion_database.db y sincroniza de forma transaccional con Google Cloud Storage.",
                        ):
                            def _insert_univ_tx(tx_db):
                                inserted_u = 0
                                for r_item in prev_rows:
                                    f_dt = _parse_date_safe(r_item["fecha"])
                                    mov = CompanyFinancialMovement(
                                        empresa=empresa_sel,
                                        tipo_movimiento=r_item["tipo"],
                                        categoria=r_item["categoria"],
                                        fecha=f_dt,
                                        periodo=r_item["periodo"],
                                        folio_factura=r_item["nro_documento"] or None,
                                        rut_contraparte=r_item["rut_entidad"] or None,
                                        razon_social=r_item["entidad_relacionada"],
                                        concepto=r_item["descripcion"],
                                        monto_exento=0.0 if chk_iva else r_item["monto_total"],
                                        monto_neto=r_item["monto_neto"],
                                        monto_iva=r_item["iva"],
                                        monto_total=r_item["monto_total"],
                                        cuenta_corriente=_normalize_account_alias(r_item["cuenta_bancaria"]),
                                        observaciones=f"Importador Universal ({up_bank.name})",
                                    )
                                    tx_db.add(mov)
                                    inserted_u += 1
                                return inserted_u

                            ok_u, cnt_u, msg_u = execute_db_mutation_with_gcs_sync(_insert_univ_tx)
                            if ok_u:
                                st.session_state["fv_imp_banner"] = f"✅ Importación completada ({up_bank.name}): {cnt_u} movimientos grabados y sincronizados ({msg_u})."
                                st.session_state["fv_imp_ver"] = imp_ver + 1
                                st.rerun()
                            else:
                                st.error(f"No se pudo completar la importación: {msg_u}")
                    else:
                        st.warning("No se detectaron filas con monto > 0 bajo el mapeo actual. Ajusta las columnas de Monto o Cargo/Abono.")
                except Exception as ex_imp:
                    st.error(f"Error leyendo archivo: {ex_imp}")

        # ---------------------------------------------------------------------
        # TAB 7: MANUAL DE USUARIO VIVO AUTO-ACTUALIZABLE
        # ---------------------------------------------------------------------
        with tab7:
            from src.intelligence.fv_gestion_manual_spec import MANUAL_SPEC as FV_MANUAL_SPEC
            from src.utils.docs.living_manual_engine import render_streamlit_living_manual

            render_streamlit_living_manual(FV_MANUAL_SPEC, os.path.abspath(__file__), key_prefix="fv_gestion")

    except Exception as e:
        import traceback
        st.error(f"Error en Gestión Empresarial: {e}")
        traceback.print_exc()
    finally:
        db.close()
