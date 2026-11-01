import streamlit as st
import pandas as pd
import time
from src.database.connection import SessionLocal, engine
from sqlalchemy import text
import io
import datetime
import plotly.express as px
import plotly.graph_objects as go
from src.osint.parser_inversiones import parse_investment_files
import plotly.express as px
import plotly.graph_objects as go
from src.osint.parser_inversiones import parse_investment_files
import os
import json
import importlib
import src.utils.excel_kyc_generator as excel_gen
import src.utils.kyc_email_generator as email_gen
importlib.reload(excel_gen)
importlib.reload(email_gen)

from src.database.models import Prospect, ClientProfile, ClientHeir, ClientProperty, ClientInsurance, ClientDebt, ClientCompany, ClientPortfolio, CompanyShareholder, CompanyRepresentative, ClientInventory
from src.utils.herencia_calculator import calculate_inheritance_chile
from src.utils.backup_manager import save_client_backup, get_latest_client_backup

def safe_int(val, default=0):
    if pd.isna(val) or val is None:
        return default
    try:
        val_str = str(val).strip().lower()
        if val_str in ["", "none", "nan", "null"]:
            return default
        return int(float(val_str))
    except Exception:
        return default

def safe_float(val, default=0.0):
    if pd.isna(val) or val is None:
        return default
    try:
        val_str = str(val).strip().lower()
        if val_str in ["", "none", "nan", "null"]:
            return default
        return float(val_str)
    except Exception:
        return default

def parse_name_components(full_name: str):
    if not full_name or str(full_name).strip().lower() in ["none", "nan", ""]:
        return "", "", ""
    parts = str(full_name).strip().split()
    if len(parts) == 1:
        return parts[0], "", ""
    elif len(parts) == 2:
        return parts[0], parts[1], ""
    elif len(parts) == 3:
        return parts[0], parts[1], parts[2]
    else:
        return " ".join(parts[:-2]), parts[-2], parts[-1]

def render_client_management_ui():
    import os
    import importlib
    import src.utils.excel_kyc_generator as excel_gen
    import src.utils.kyc_email_generator as email_gen
    importlib.reload(excel_gen)
    importlib.reload(email_gen)

    main_container = st.container()
    
    def render_manual_button(file_name, label):
        path = os.path.join("assets", "manuales", file_name)
        if os.path.exists(path):
            with open(path, "rb") as f:
                st.download_button(label=label, data=f, file_name=file_name, mime="application/pdf", use_container_width=True)
        else:
            st.download_button(label=label, data=b"", file_name=file_name, mime="application/pdf", disabled=True, help="Manual no disponible", use_container_width=True)

    with main_container:
        st.markdown("""
            <div style='background: linear-gradient(135deg, #1e293b 0%, #0f172a 100%); padding: 30px; border-radius: 15px; margin-bottom: 25px; color: white;'>
                <h1 style='color: white; margin: 0; font-size: 2.5em; font-weight: 900;'>👥 Gestión de Clientes</h1>
                <p style='color: #94a3b8; margin: 10px 0 0 0; font-size: 1.2em;'>Punto de partida: Selecciona tu prospecto o cliente y enriquece su perfil detallado.</p>
            </div>
        """, unsafe_allow_html=True)

        tab1, tab2, tab_presentacion, tab3 = st.tabs([
            "🔍 Seleccionar Cliente", 
            "📝 Enriquecimiento de Perfil Avanzado", 
            "💎 Propuesta de Valor (Modo Presentación)", 
            "🗑️ Auditoría de Descartados OSINT"
        ])

    with tab1:
        st.subheader("Búsqueda en Base de Datos")
        with engine.connect() as con:
            df = pd.read_sql("SELECT rut, nombre, es_cliente, monto_suscrito, saldo_administrado FROM prospects", con=con)
        
        if df.empty:
            st.warning("No hay registros en la base de datos.")
            return

        # Priorizar por patrimonio / inversión
        m_vals = pd.to_numeric(df['monto_suscrito'], errors='coerce').fillna(0)
        s_vals = pd.to_numeric(df['saldo_administrado'], errors='coerce').fillna(0)
        df['patrimonio_total'] = m_vals + s_vals
        df = df.sort_values(by=['patrimonio_total', 'es_cliente'], ascending=[False, False])

        c_search1, c_search2 = st.columns(2)
        with c_search1:
            rut_manual = st.text_input("🔍 Escribir RUT Exacto (opcional):", placeholder="Ej: 12.345.678-9 o 12345678-9")
        
        from src.utils.rut_utils import format_rut_miles, clean_rut
        def format_option(row):
            monto = row['patrimonio_total']
            tag_monto = f" | Inversión: ${monto:,.0f}".replace(',', '.') if monto > 0 else ""
            tag_tipo = '(Cliente)' if row['es_cliente'] else '(Prospecto)'
            return f"{format_rut_miles(row['rut'])} - {row['nombre']}{tag_monto} {tag_tipo}"

        opciones = df.apply(format_option, axis=1).tolist()
        
        with c_search2:
            cliente_seleccionado_texto = st.selectbox("O buscar en lista desplegable:", ["Seleccione..."] + opciones)

        rut_seleccionado = None
        nombre_seleccionado = None

        if rut_manual:
            rut_manual_clean = clean_rut(rut_manual)
            match = df[df['rut'].str.contains(rut_manual, na=False, case=False) | df['rut'].str.contains(rut_manual_clean, na=False, case=False)]
            if not match.empty:
                rut_seleccionado = match.iloc[0]['rut']
                nombre_seleccionado = match.iloc[0]['nombre']
            else:
                st.warning("⚠️ RUT no encontrado en la base de datos.")
                with st.expander("➕ Registrar como Nuevo Prospecto", expanded=True):
                    nuevo_nombre = st.text_input("Nombre (Persona o Empresa):")
                    if st.button("Registrar y Seleccionar", type="primary"):
                        if nuevo_nombre.strip():
                            try:
                                with engine.begin() as con:
                                    con.execute(text("INSERT INTO prospects (rut, nombre, es_cliente) VALUES (:r, :n, 0)"), {"r": rut_manual_clean, "n": nuevo_nombre})
                                st.success("Prospecto creado exitosamente.")
                                st.session_state.current_client_rut = rut_manual_clean
                                st.session_state.current_client_name = nuevo_nombre
                                st.rerun()
                            except Exception as e:
                                st.error(f"Error al guardar en base de datos: {e}")
                        else:
                            st.error("Por favor, ingresa un nombre para registrar el prospecto.")
        elif cliente_seleccionado_texto != "Seleccione...":
            rut_raw = cliente_seleccionado_texto.split(" - ")[0]
            rut_seleccionado = clean_rut(rut_raw)
            nombre_seleccionado = cliente_seleccionado_texto.split(" - ")[1].split(" | ")[0].split(" (")[0].strip()

        if rut_seleccionado and nombre_seleccionado:
            st.session_state.current_client_rut = rut_seleccionado
            st.session_state.current_client_name = nombre_seleccionado
            st.success(f"✅ Cliente Seleccionado: {st.session_state.current_client_name} ({format_rut_miles(rut_seleccionado)})")
            st.info("Este cliente se utilizará como base para los análisis posteriores en la plataforma.")
        else:
            if "current_client_rut" in st.session_state:
                st.info(f"Cliente activo actualmente: {st.session_state.current_client_name} ({format_rut_miles(st.session_state.current_client_rut)})")



    with tab2:
        if "current_client_rut" not in st.session_state:
            st.warning("Primero selecciona un cliente en la pestaña de Búsqueda.")
        else:

            rut = st.session_state.current_client_rut
            st.subheader(f"Perfil: {st.session_state.current_client_name}")
        
            # Uso de variables planas en session_state para evitar problemas de referencia en st.data_editor
            k_hered = f"df_herederos_{rut}"
            k_prop = f"df_propiedades_{rut}"
            k_poliza = f"df_polizas_{rut}"
            k_debt = f"df_deudas_{rut}"
            k_comp = f"df_sociedades_{rut}"
            k_na = f"na_herederos_{rut}"
            k_test = f"test_{rut}"
            k_nota = f"nota_{rut}"
            k_alerta = f"alerta_{rut}"
            k_tipo_persona = f"tipo_persona_{rut}"
            k_socios = f"df_socios_{rut}"
            k_repres = f"df_repres_{rut}"
            k_inv = f"df_inversiones_{rut}"
            k_inv = f"df_inversiones_{rut}"
            k_fecha_const = f"fecha_const_{rut}"
            k_notaria = f"notaria_{rut}"
            k_repertorio = f"repertorio_{rut}"
            k_fecha_vig = f"fecha_vig_{rut}"
            k_doc_legal = f"doc_legal_{rut}"

            col_title, col_btn_ref, col_btn_res, col_btn_pdf, col_btn_prop = st.columns([0.32, 0.15, 0.15, 0.19, 0.19])
            col_title.markdown(f"## 👤 {rut} - Perfil Integral del Cliente")
            if col_btn_ref.button("🔄 Refrescar", help="Recarga la información desde la Base de Datos", width="stretch"):
                for key in list(st.session_state.keys()):
                    if rut in key or key.endswith(f"_{rut}") or key.startswith(f"{rut}_") or key.startswith(f"omit_{rut}_"):
                        del st.session_state[key]
                st.rerun()
                
            with col_btn_pdf:
                local_db = SessionLocal()
                try:
                    clean_rut_search = rut.replace(".", "").replace("-", "").strip()
                    prospect_obj = local_db.query(Prospect).filter(Prospect.rut.contains(clean_rut_search) | (Prospect.rut == rut)).first()
                    if prospect_obj:
                        from src.reporting.pdf_engine import generate_reporte_360
                        pdf_buffer = generate_reporte_360(prospect_obj.id, local_db)
                        if pdf_buffer:
                            st.download_button(
                                label="📄 Descargar Reporte Patrimonial 360",
                                data=pdf_buffer,
                                file_name=f"Reporte_360_{rut}.pdf",
                                mime="application/pdf",
                                width="stretch",
                                help="Genera reporte consolidado en PDF"
                            )
                except Exception as e:
                    st.error(f"Error PDF: {e}")
                finally:
                    local_db.close()

            with col_btn_prop:
                try:
                    from src.utils.pdf_generator_propuesta import get_cached_propuesta_pdf
                    pdf_prop_bytes = get_cached_propuesta_pdf(rut)
                    if pdf_prop_bytes:
                        clean_rut_p = rut.replace(".", "").replace("-", "")
                        st.download_button(
                            label="📄 Descargar Propuesta en PDF",
                            data=pdf_prop_bytes,
                            file_name=f"Propuesta_Valor_Patrimonial_{clean_rut_p}.pdf",
                            mime="application/pdf",
                            width="stretch",
                            key=f"dl_header_propuesta_{rut}",
                            help="Genera y descarga la Propuesta de Valor Patrimonial ejecutiva en PDF"
                        )
                except Exception as e_prop:
                    st.caption(f"Propuesta PDF no disp: {e_prop}")

            latest_backup = get_latest_client_backup(rut)
            if latest_backup and "_saved_at" in latest_backup:
                if col_btn_res.button("🛡️ Restaurar Copia", help=f"Restaurar copia física en disco del {latest_backup['_saved_at']}", width="stretch"):
                    try:
                        if latest_backup.get("nombre"): st.session_state[f"{rut}_nombre"] = latest_backup["nombre"]
                        if latest_backup.get("telefono"): st.session_state[f"{rut}_telefono"] = latest_backup["telefono"]
                        if latest_backup.get("email"): st.session_state[f"{rut}_email"] = latest_backup["email"]
                        if latest_backup.get("perfil"): st.session_state[f"{rut}_perfil"] = latest_backup["perfil"]
                        if latest_backup.get("objetivo"): st.session_state[f"{rut}_objetivo"] = latest_backup["objetivo"]
                        if latest_backup.get("herederos"): st.session_state[k_hered] = pd.DataFrame(latest_backup["herederos"])
                        if latest_backup.get("propiedades"): st.session_state[k_prop] = pd.DataFrame(latest_backup["propiedades"])
                        if latest_backup.get("polizas"): st.session_state[k_poliza] = pd.DataFrame(latest_backup["polizas"])
                        if latest_backup.get("deudas"): st.session_state[k_debt] = pd.DataFrame(latest_backup["deudas"])
                        if latest_backup.get("sociedades"): st.session_state[k_comp] = pd.DataFrame(latest_backup["sociedades"])
                        if latest_backup.get("inversiones"): st.session_state[k_inv] = pd.DataFrame(latest_backup["inversiones"])
                        st.success(f"¡Copia de seguridad local del {latest_backup['_saved_at']} restaurada exitosamente!")
                        st.rerun()
                    except Exception as e_res:
                        st.error(f"Error al restaurar respaldo: {e_res}")

            from src.utils.pdf_generator import generate_succession_report_pdf
            try:
                # Buscar id prospect para PDF
                db_top = SessionLocal()
                clean_rut_top = rut.replace(".", "").replace("-", "").strip()
                fmt_rut_top = clean_rut_top[:-1] + "-" + clean_rut_top[-1].upper() if len(clean_rut_top) > 1 else clean_rut_top
                p_top = db_top.query(Prospect).filter((Prospect.rut == fmt_rut_top) | (Prospect.rut == clean_rut_top) | (Prospect.rut == rut)).first()
                report_type = st.radio("Tipo de Reporte 360°", ["Ejecutivo (Resumen de Alto Impacto)", "Detallado (Análisis Completo)"], horizontal=True, key=f"rep_type_{rut}")
                
                pdf_cache_key = f"pdf_top_cache_{rut}_{report_type}"
                if pdf_cache_key not in st.session_state:
                    st.session_state[pdf_cache_key] = generate_succession_report_pdf(p_top.id, "Ejecutivo" if "Ejecutivo" in report_type else "Detallado") if p_top else None
                    
                pdf_top_bytes = st.session_state[pdf_cache_key]
                db_top.close()
            except:
                pdf_top_bytes = None

            if pdf_top_bytes:
                col_btn_pdf.download_button(
                    label="📜 Descargar Reporte 360° (PDF)",
                    data=pdf_top_bytes,
                    file_name=f"Reporte_Consolidado_360_{rut}.pdf",
                    mime="application/pdf",
                    type="primary",
                    width="stretch",
                    key=f"dl_top_pdf_{rut}"
                )

            if k_hered not in st.session_state:
                db = SessionLocal()
                clean_rut_search = rut.replace(".", "").replace("-", "").strip()
                fmt_rut_search = clean_rut_search[:-1] + "-" + clean_rut_search[-1].upper() if len(clean_rut_search) > 1 else clean_rut_search
                prospect = db.query(Prospect).filter((Prospect.rut == fmt_rut_search) | (Prospect.rut == clean_rut_search) | (Prospect.rut == rut)).first()
            
                df_hered = pd.DataFrame(columns=["RUT", "Relación", "Nombre", "Fecha de Nacimiento", "% Asignación"])
                df_prop = pd.DataFrame(columns=["Nombre/Alias", "Comuna", "ROL", "Dirección", "Destino", "Fojas", "Número", "Año", "% de Derecho", "Avalúo Fiscal (CLP)", "Valor Com. (UF)", "Deuda Hipotecaria", "Institución Hipoteca", "Monto Inicial (UF)", "Saldo Actual (UF)", "Monto Asegurado (UF)", "Tasación (UF)", "Tasa Interés (%)", "Tipo Tasa", "Fecha Escritura", "Dividendo", "Cuota Actual", "Total Cuotas", "Arrendada", "Monto Arriendo", "Moneda Arriendo", "Fecha Contrato Arriendo", "Meses Reajuste Arriendo", "Contribuciones Trim.", "Gastos Comunes Mensuales", "Mantención Anual (CLP)", "Plusvalía Esperada (%)", "__fecha_act_cuota"])
                df_poliza = pd.DataFrame(columns=["Aseguradora", "Tipo", "Monto (UF)", "Prima", "Coberturas", "Análisis IA", "Beneficiarios"])
                df_debt = pd.DataFrame(columns=["Institucion", "Tipo_Credito", "Monto Original", "Monto Actual", "Carga Financiera", "Otorgamiento", "Vencimiento", "Mora", "Observaciones"])
                df_comp = pd.DataFrame(columns=["RUT Empresa", "Razón Social", "Incorporación", "% Capital", "% Utilidades"])
                df_socios = pd.DataFrame(columns=["RUT", "Nombre", "% Participación", "Capital Aportado"])
                df_repres = pd.DataFrame(columns=["RUT", "Nombre", "Poderes y Restricciones"])
                df_inv = pd.DataFrame(columns=["Institucion", "Activo", "Tipo", "Monto", "Moneda", "Monto CLP"])
                na_val = False
                nota_val = ""
                tipo_persona_val = "PN"
                fecha_const_val = None
                notaria_val = ""
                repertorio_val = ""
                fecha_vig_val = None
                doc_legal_val = ""
                nombre_val = ""
                telefono_val = ""
                email_val = ""
                perfil_val = "Moderado"
                objetivo_val = "Otro"

            
                if prospect:
                    heirs = db.query(ClientHeir).filter(ClientHeir.prospect_id == prospect.id).all()
                    if heirs:
                        df_hered = pd.DataFrame([{
                            "RUT": h.rut, "Relación": h.relacion, "Nombre": h.nombre,
                            "Fecha de Nacimiento": h.fecha_nacimiento, "% Asignación": h.porcentaje_asignacion,
                            "¿Estudiante (18-24 años)?": bool(h.es_estudiante)
                        } for h in heirs if h.nombre and h.nombre.strip() != "Extraído por IA"])
                    
                    props = db.query(ClientProperty).filter(ClientProperty.prospect_id == prospect.id).all()
                    if props:
                        import datetime as dt_module
                        now = dt_module.datetime.now()
                        current_month_str = now.strftime("%Y-%m")
                        updated_any = False
                    
                        for p in props:
                            if p.deuda_hipotecaria > 0 and p.hipoteca_cuota_actual < p.hipoteca_total_cuotas:
                                if now.day >= 15 and p.hipoteca_fecha_ultima_actualizacion != current_month_str:
                                    p.hipoteca_cuota_actual += 1
                                    p.hipoteca_fecha_ultima_actualizacion = current_month_str
                                    updated_any = True
                                
                        if updated_any:
                            db.commit()

                        df_prop = pd.DataFrame([{
                            "Nombre/Alias": p.observaciones, "Comuna": p.comuna, "ROL": p.rol, "Dirección": p.direccion,
                            "Destino": p.destino, "Fojas": p.fojas, "Número": p.numero, "Año": p.ano,
                            "% de Derecho": p.porcentaje_derecho, "Avalúo Fiscal (CLP)": p.avaluo_fiscal,
                            "Valor Com. (UF)": p.valor_comercial_estimado, "Deuda Hipotecaria": bool(p.deuda_hipotecaria > 0),
                            "Institución Hipoteca": p.hipoteca_institucion,
                            "Monto Inicial (UF)": p.hipoteca_monto_inicial,
                            "Saldo Actual (UF)": p.hipoteca_saldo_actual,
                            "Monto Asegurado (UF)": p.hipoteca_monto_asegurado,
                            "Tasación (UF)": p.hipoteca_valor_tasacion or p.valor_comercial_estimado or 0.0,
                            "Tasa Interés (%)": p.hipoteca_tasa_interes,
                            "Tipo Tasa": p.hipoteca_tipo_tasa,
                            "Fecha Escritura": p.hipoteca_fecha_escritura,
                            "Dividendo": p.dividendo_mensual, "Cuota Actual": p.hipoteca_cuota_actual, "Total Cuotas": p.hipoteca_total_cuotas, "Arrendada": p.arriendo_mensual > 0,
                            "Monto Arriendo": p.arriendo_mensual,
                            "Moneda Arriendo": p.arriendo_moneda or "CLP",
                            "Fecha Contrato Arriendo": p.arriendo_fecha_contrato,
                            "Meses Reajuste Arriendo": p.arriendo_periodo_reajuste,
                            "Contribuciones Trim.": p.contribuciones_anuales / 4 if p.contribuciones_anuales else 0.0,
                            "Gastos Comunes Mensuales": p.gastos_comunes,
                            "Mantención Anual (CLP)": p.gastos_mantencion_anual,
                            "Plusvalía Esperada (%)": p.plusvalia_esperada_anual,
                            "__fecha_act_cuota": p.hipoteca_fecha_ultima_actualizacion
                        } for p in props if p.rol and str(p.rol).strip() not in ["", "None", "nan"]])

                    if df_prop.empty and prospect:
                        try:
                            from src.osint.property_lookup_engine import PropertyLookupEngine
                            engine_p = PropertyLookupEngine()
                            osint_init = engine_p.lookup_properties_by_rut(prospect.rut, prospect.nombre)
                            if osint_init:
                                df_prop = pd.DataFrame(osint_init)
                        except Exception as e_init_prop:
                            pass
                    
                    df_poliza = pd.DataFrame([{
                        "Aseguradora": p.compania,
                        "Asegurado": p.asegurado,
                        "Contratante": p.contratante,
                        "Tipo": p.tipo_seguro,
                        "N° Póliza": p.numero_poliza,
                        "Colectivo / Individual": p.colectivo_individual,
                        "Alias / Patente": p.alias_patente,
                        "Monto (UF)": p.capital_asegurado,
                        "Prima": p.prima_mensual,
                        "Medio de Pago": p.medio_pago,
                        "Fecha Contratación": getattr(p, "fecha_contratacion", "") or "",
                        "¿APV Póliza?": bool(getattr(p, "es_apv_poliza", False)),
                        "Coberturas": p.coberturas,
                        "Análisis IA": p.analisis_ia
                    } for p in prospect.insurances])
                    if df_poliza.empty:
                        df_poliza = pd.DataFrame(columns=["Aseguradora", "Asegurado", "Contratante", "Tipo", "N° Póliza", "Colectivo / Individual", "Alias / Patente", "Monto (UF)", "Prima", "Medio de Pago", "Fecha Contratación", "¿APV Póliza?", "Coberturas", "Análisis IA"])
                    
                    df_debt = pd.DataFrame([{
                        "Institucion": d.institucion,
                        "Tipo_Credito": d.tipo_credito,
                        "Monto Original": d.monto_original,
                        "Monto Actual": d.monto_actual,
                        "Carga Financiera": d.carga_financiera,
                        "Otorgamiento": d.fecha_otorgamiento,
                        "Vencimiento": d.fecha_vencimiento,
                        "Mora": d.monto_mora,
                        "Observaciones": getattr(d, "observaciones", "")
                    } for d in prospect.debts if d.institucion and str(d.institucion).strip() not in ["", "None", "nan"]])
                    if df_debt.empty:
                        df_debt = pd.DataFrame(columns=["Institucion", "Tipo_Credito", "Monto Original", "Monto Actual", "Carga Financiera", "Otorgamiento", "Vencimiento", "Mora", "Observaciones"])
                    else:
                        mask_valid = df_debt["Institucion"].notna() & (~df_debt["Institucion"].astype(str).str.strip().isin(["", "None", "nan"]))
                        df_debt = df_debt[mask_valid].reset_index(drop=True)
                
                    # INICIO EXTRAER SOCIEDADES (Directas + Relacionadas)
                    comp_list = []
                    for c in prospect.companies:
                        comp_list.append({
                            "RUT Empresa": c.rut_empresa,
                            "Razón Social": c.razon_social,
                            "Incorporación": c.fecha_incorporacion,
                            "% Capital": c.porcentaje_capital,
                            "% Utilidades": c.porcentaje_utilidades,
                            "Última Actualización": "",
                            "Observaciones": ""
                        })
                
                    my_clean = prospect.rut.replace(".", "").upper() if prospect.rut else ""
                    if my_clean:
                        from src.database.models import CompanyShareholder, Prospect as ProspectModel
                        socios_inversos = db.query(CompanyShareholder).all()
                        for socio in socios_inversos:
                            if socio.rut and socio.rut.replace(".", "").upper() == my_clean:
                                empresa = db.query(ProspectModel).filter_by(id=socio.prospect_id).first()
                                if empresa:
                                    if not any(x["RUT Empresa"] == empresa.rut for x in comp_list):
                                        comp_list.append({
                                            "RUT Empresa": empresa.rut,
                                            "Razón Social": empresa.nombre,
                                            "Incorporación": "[Falta Fecha]",
                                            "% Capital": socio.porcentaje_participacion,
                                            "% Utilidades": socio.porcentaje_participacion,
                                            "Última Actualización": "Cruce CRM",
                                            "Observaciones": "Extraído desde socios de la empresa."
                                        })
                                    
                    df_comp = pd.DataFrame(comp_list)
                    if df_comp.empty:
                        df_comp = pd.DataFrame(columns=["RUT Empresa", "Razón Social", "Incorporación", "% Capital", "% Utilidades", "Última Actualización", "Observaciones"])
                    
                    df_inv = pd.DataFrame([{
                        "Fecha de Corte": getattr(i, "fecha_corte", ""),
                        "Institucion": i.institucion,
                        "Activo": i.activo,
                        "Tipo": i.tipo_activo,
                        "Clase de Activo": getattr(i, "clase_activo", ""),
                        "Geografia": getattr(i, "geografia", ""),
                        "Monto": i.monto_original,
                        "Moneda": i.moneda_original,
                        "Monto CLP": i.monto_clp,
                        "Régimen": getattr(i, "regimen_tributario", "")
                    } for i in prospect.portfolios])
                    if df_inv.empty:
                        df_inv = pd.DataFrame(columns=["Fecha de Corte", "Institucion", "Activo", "Tipo", "Clase de Activo", "Geografia", "Monto", "Moneda", "Monto CLP", "Régimen"])

                    if prospect.company_shareholders:
                        df_socios = pd.DataFrame([{
                            "RUT": s.rut, "Nombre": s.nombre,
                            "% Participación": s.porcentaje_participacion, "Capital Aportado": s.capital_aportado
                        } for s in prospect.company_shareholders])
                    
                    if prospect.company_representatives:
                        df_repres = pd.DataFrame([{
                            "RUT": r.rut, "Nombre": r.nombre,
                            "Poderes y Restricciones": r.poderes_restricciones
                        } for r in prospect.company_representatives])

                    profile_obj = None
                    try:
                        profile_obj = prospect.profile
                    except Exception:
                        try:
                            with engine.begin() as _con:
                                _con.execute(text("ALTER TABLE client_profiles ADD COLUMN regimen_patrimonial VARCHAR(100) DEFAULT 'No Informado';"))
                            db.expire_all()
                            profile_obj = prospect.profile
                        except Exception:
                            profile_obj = None

                    if profile_obj:
                        nota_val = profile_obj.notas_neuroventas or ""
                        alerta_val = profile_obj.alertas_sistema or ""
                        tipo_persona_val = getattr(profile_obj, 'tipo_persona', 'PN') or 'PN'
                        fecha_const_val = getattr(profile_obj, 'fecha_constitucion', None)
                        notaria_val = getattr(profile_obj, 'notaria_constitucion', "") or ""
                        repertorio_val = getattr(profile_obj, 'repertorio_constitucion', "") or ""
                        fecha_vig_val = getattr(profile_obj, 'fecha_ultima_vigencia', None)
                        doc_legal_val = getattr(profile_obj, 'documentos_legales_path', "") or ""
                        perfil_val = getattr(profile_obj, 'nivel_riesgo', "Moderado") or "Moderado"
                        objetivo_val = getattr(profile_obj, 'objetivo_inversion', "Otro") or "Otro"
                        f_seguros_val = getattr(profile_obj, 'fecha_ultima_act_seguros', None)
                        f_deudas_val = getattr(profile_obj, 'fecha_ultima_act_deudas', None)
                        estado_civil_val = getattr(profile_obj, 'estado_civil', "No Informado") or "No Informado"
                        regimen_patrimonial_val = getattr(profile_obj, 'regimen_patrimonial', "No Informado") or "No Informado"
                        
                        secciones_omit = []
                        if getattr(profile_obj, 'secciones_omitidas', None):
                            try:
                                secciones_omit = json.loads(profile_obj.secciones_omitidas)
                            except:
                                pass
                    
                        if not heirs and profile_obj.cantidad_herederos == 0:
                            na_val = True
                            
                    nombre_val = str(prospect.nombre).strip() if prospect.nombre and str(prospect.nombre).strip().lower() not in ["none", "nan", ""] else ""
                    if profile_obj and (getattr(profile_obj, 'nombres', None) or getattr(profile_obj, 'apellido_paterno', None) or getattr(profile_obj, 'apellido_materno', None)):
                        nombres_val = getattr(profile_obj, 'nombres', "") or ""
                        paterno_val = getattr(profile_obj, 'apellido_paterno', "") or ""
                        materno_val = getattr(profile_obj, 'apellido_materno', "") or ""
                    else:
                        nombres_val, paterno_val, materno_val = parse_name_components(nombre_val)

                    telefono_val = str(prospect.telefono).strip() if prospect.telefono and str(prospect.telefono).strip().lower() not in ["none", "nan", "sin tel", ""] else ""
                    email_val = str(prospect.email).strip() if prospect.email and str(prospect.email).strip().lower() not in ["none", "nan", ""] else ""
                    direccion_val = str(prospect.direccion).strip() if getattr(prospect, "direccion", None) and str(prospect.direccion).strip().lower() not in ["none", "nan", ""] else ""

                db.close()

                df_hered["Fecha de Nacimiento"] = pd.to_datetime(df_hered["Fecha de Nacimiento"], errors='coerce')
                df_hered["% Asignación"] = pd.to_numeric(df_hered["% Asignación"], errors='coerce')
                df_prop["Fecha Escritura"] = pd.to_datetime(df_prop["Fecha Escritura"], errors='coerce')
            
                st.session_state[k_hered] = df_hered
                st.session_state[k_prop] = df_prop
                st.session_state[k_poliza] = df_poliza
                st.session_state[k_debt] = df_debt
                st.session_state[k_comp] = df_comp
                st.session_state[k_na] = na_val
                st.session_state[k_test] = False
                st.session_state[k_nota] = nota_val
                st.session_state[k_alerta] = alerta_val if 'alerta_val' in locals() else ""
                st.session_state[k_tipo_persona] = tipo_persona_val
                st.session_state[k_socios] = df_socios
                st.session_state[k_repres] = df_repres
                st.session_state[k_inv] = df_inv
                st.session_state[k_fecha_const] = fecha_const_val
                st.session_state[k_notaria] = notaria_val
                st.session_state[k_repertorio] = repertorio_val
                st.session_state[f"{rut}_estado_civil"] = estado_civil_val if 'estado_civil_val' in locals() else "No Informado"
                st.session_state[f"{rut}_regimen_patrimonial"] = regimen_patrimonial_val if 'regimen_patrimonial_val' in locals() else "No Informado"
                st.session_state[k_fecha_vig] = fecha_vig_val
                st.session_state[k_doc_legal] = doc_legal_val
                st.session_state[f"{rut}_nombre"] = nombre_val
                st.session_state[f"{rut}_nombres"] = nombres_val
                st.session_state[f"{rut}_paterno"] = paterno_val
                st.session_state[f"{rut}_materno"] = materno_val
                st.session_state[f"{rut}_telefono"] = telefono_val
                st.session_state[f"{rut}_email"] = email_val
                st.session_state[f"{rut}_direccion"] = direccion_val
                st.session_state[f"{rut}_perfil"] = perfil_val
                st.session_state[f"{rut}_objetivo"] = objetivo_val
                
                if 'f_seguros_val' in locals():
                    st.session_state[f"{rut}_f_seguros"] = f_seguros_val
                    st.session_state[f"{rut}_f_deudas"] = f_deudas_val
                else:
                    st.session_state[f"{rut}_f_seguros"] = None
                    st.session_state[f"{rut}_f_deudas"] = None
                
                if 'secciones_omit' not in locals():
                    secciones_omit = []
                st.session_state[f"omit_{rut}_sii"] = "sii" in secciones_omit
                st.session_state[f"omit_{rut}_inmobiliaria"] = "inmobiliaria" in secciones_omit
                st.session_state[f"omit_{rut}_seguros"] = "seguros" in secciones_omit
                st.session_state[f"omit_{rut}_deudas"] = "deudas" in secciones_omit
                st.session_state[f"omit_{rut}_inversiones"] = "inversiones" in secciones_omit

            if not st.session_state[k_prop].empty:
                if not pd.api.types.is_datetime64_any_dtype(st.session_state[k_prop]["Fecha Escritura"]):
                    st.session_state[k_prop]["Fecha Escritura"] = pd.to_datetime(st.session_state[k_prop]["Fecha Escritura"], errors='coerce')
                if "Fecha Contrato Arriendo" in st.session_state[k_prop].columns and not pd.api.types.is_datetime64_any_dtype(st.session_state[k_prop]["Fecha Contrato Arriendo"]):
                    st.session_state[k_prop]["Fecha Contrato Arriendo"] = pd.to_datetime(st.session_state[k_prop]["Fecha Contrato Arriendo"], errors='coerce')

            # Migración columnas propiedades SII
            expected_cols = ["Nombre/Alias", "Comuna", "ROL", "Dirección", "Destino", "Fojas", "Número", "Año", "% de Derecho", "Avalúo Fiscal (CLP)", "Valor Com. (UF)", "Deuda Hipotecaria", "Institución Hipoteca", "Monto Inicial (UF)", "Saldo Actual (UF)", "Monto Asegurado (UF)", "Tasación (UF)", "Tasa Interés (%)", "Tipo Tasa", "Fecha Escritura", "Dividendo", "Cuota Actual", "Total Cuotas", "Arrendada", "Monto Arriendo", "Moneda Arriendo", "Fecha Contrato Arriendo", "Meses Reajuste Arriendo", "Contribuciones Trim.", "Gastos Comunes Mensuales", "Mantención Anual (CLP)", "Plusvalía Esperada (%)", "__fecha_act_cuota"]
            for col in expected_cols:
                if col not in st.session_state[k_prop].columns:
                    st.session_state[k_prop][col] = None
        
            # Eliminar la antigua Avalúo (CLP) si existe
            if "Avalúo (CLP)" in st.session_state[k_prop].columns and "Avalúo Fiscal (CLP)" in st.session_state[k_prop].columns:
                st.session_state[k_prop] = st.session_state[k_prop].drop(columns=["Avalúo (CLP)"])

            # UI Toggle para Persona Natural o Jurídica
            col_t1, col_t2 = st.columns([1, 3])
            with col_t1:
                st.session_state[k_tipo_persona] = st.radio("Tipo de Entidad", ["PN", "PJ"], index=0 if st.session_state.get(k_tipo_persona, "PN") == "PN" else 1, horizontal=True)
        
            missing_herederos = st.session_state[k_hered].empty and not st.session_state[k_na] and st.session_state[k_tipo_persona] == "PN"
            missing_propiedades = st.session_state[k_prop].empty
            missing_polizas = st.session_state[k_poliza].empty

            st.markdown("---")
            
            # --- RADIOGRAFÍA PATRIMONIAL 360 ---
            st.markdown("### 📊 Radiografía Patrimonial 360°")
            
            has_360_data = False
            masa_patrimonial = 0
            flujo_neto_inmobiliario = 0
            brecha = 0
            
            db_360 = SessionLocal()
            try:
                clean_rut_360 = rut.replace(".", "").replace("-", "").strip()
                p_360 = db_360.query(Prospect).filter(Prospect.rut.contains(clean_rut_360) | (Prospect.rut == rut)).first()
                if p_360:
                    try:
                        from src.osint.indicadores import get_uf_today
                        uf_val = float(get_uf_today())
                        if uf_val <= 0: uf_val = 38000
                    except:
                        uf_val = 38000

                    total_inmuebles = sum([safe_float(p.valor_comercial_estimado)*uf_val for p in p_360.properties])
                    total_inversiones = sum([safe_float(inv.monto_original) for inv in p_360.portfolios])
                    masa_patrimonial = total_inmuebles + total_inversiones
                    
                    for p in p_360.properties:
                        flujo_neto_inmobiliario += (safe_float(p.arriendo_mensual) - safe_float(p.dividendo_mensual) - safe_float(p.gastos_comunes) - safe_float(p.seguros) - (safe_float(p.contribuciones_anuales) / 3))
                        
                    if p_360.profile and p_360.profile.flujo_sucesorio:
                        try:
                            flujo_sucesorio_data = json.loads(p_360.profile.flujo_sucesorio)
                            brecha = flujo_sucesorio_data.get('brecha_mensual', 0)
                            has_360_data = True
                        except:
                            pass
                            
                    if len(p_360.properties) > 0 or len(p_360.portfolios) > 0:
                        has_360_data = True
            finally:
                db_360.close()

            if has_360_data:
                col_m1, col_m2, col_m3 = st.columns(3)
                col_m1.metric("Masa Patrimonial Bruta", f"${masa_patrimonial:,.0f}")
                col_m2.metric("Flujo Inm. Mensual", f"${flujo_neto_inmobiliario:,.0f}")
                col_m3.metric("Brecha Sucesoria Mensual", f"${brecha:,.0f}")
                
                col_b1, col_b2 = st.columns([1, 2])
                with col_b1:
                    if st.button("📊 Abrir Reporte 360", key=f"btn_360_{rut}", width="stretch"):
                        st.session_state.main_nav = "📑 Reporte Patrimonial 360"
                        from src.web.report_generator_ui import load_client_data_to_session
                        load_client_data_to_session(rut)
                        st.rerun()

            else:
                st.info("Sin planificación 360 configurada")
                st.warning("Configure activos antes de exportar")
                if st.button("➕ Configurar Planificación 360", key=f"btn_360_empty_{rut}"):
                    st.session_state.main_nav = "📑 Reporte Patrimonial 360"
                    from src.web.report_generator_ui import load_client_data_to_session
                    load_client_data_to_session(rut)
                    st.rerun()
            
            st.markdown("---")
        
            # --- TABLAS DINÁMICAS ---
            if st.session_state.get(k_tipo_persona, "PN") == "PN":
                with st.expander("👨‍👩‍👧‍👦 (1) Datos Personales y Sucesión"):
                    st.info("ℹ️ Permite registrar o actualizar a un cliente/prospecto, su perfil de inversionista y calcular asignaciones legales.")
                    
                    st.markdown("#### Datos Personales")
                    col_n1, col_n2, col_n3 = st.columns(3)
                    with col_n1:
                        st.text_input("Nombres", key=f"{rut}_nombres")
                    with col_n2:
                        st.text_input("Apellido Paterno", key=f"{rut}_paterno")
                    with col_n3:
                        st.text_input("Apellido Materno", key=f"{rut}_materno")

                    col_dp2, col_dp3 = st.columns(2)
                    with col_dp2:
                        st.text_input("Teléfono", key=f"{rut}_telefono")
                    with col_dp3:
                        st.text_input("Email", key=f"{rut}_email")
                    
                    st.text_input("Dirección", key=f"{rut}_direccion")
                    
                    
                    st.markdown("---")
                    col_dp4, col_dp5 = st.columns(2)                    
                    opciones_perfil = [
                        "Muy conservador (0% Renta variable)",
                        "Conservador (10% Máxima exposición Renta variable)",
                        "Cauteloso (25% Máxima exposición Renta variable)",
                        "Moderado (50% Máxima exposición Renta variable)",
                        "Decidido (75% Máxima exposición Renta variable)",
                        "Agresivo (100% Máxima exposición Renta variable)"
                    ]
                    
                    # Normalizar valor anterior en session_state
                    perfil_actual = str(st.session_state.get(f"{rut}_perfil", "Moderado"))
                    matched_perfil = opciones_perfil[3]
                    for opc in opciones_perfil:
                        if perfil_actual and perfil_actual.lower() in opc.lower():
                            matched_perfil = opc
                            break
                    st.session_state[f"{rut}_perfil"] = matched_perfil
                    
                    with col_dp4:
                        st.selectbox("Perfil de Inversionista", opciones_perfil, key=f"{rut}_perfil")
                    
                    opciones_obj = ["Jubilación", "Compra de vivienda", "Fondo de emergencia", "Educación de los Hijos", "Preservación de Capital", "Crecimiento a Largo Plazo", "Otro"]
                    obj_actual = str(st.session_state.get(f"{rut}_objetivo", "Otro"))
                    if obj_actual not in opciones_obj:
                        obj_actual = "Otro"
                    st.session_state[f"{rut}_objetivo"] = obj_actual
                        
                    with col_dp5:
                        st.selectbox("Principales Objetivos de Inversión", opciones_obj, key=f"{rut}_objetivo")
                    
                    st.markdown("---")
                    st.markdown("#### 🏥 Estado Previsional y Régimen de Jubilación")
                    col_prev1, col_prev2 = st.columns(2)
                    with col_prev1:
                        prev_options = ["Cotizante Activo / Sueldo Empresarial", "Pensionado Retiro Programado (AFP)", "Pensionado Renta Vitalicia Simple", "Pensionado Renta Vitalicia Garantizada"]
                        curr_prev = str(st.session_state.get(f"{rut}_estado_prev", "Cotizante Activo / Sueldo Empresarial"))
                        if curr_prev not in prev_options:
                            curr_prev = "Cotizante Activo / Sueldo Empresarial"
                        st.session_state[f"{rut}_estado_prev"] = curr_prev
                        st.selectbox("Estado Previsional del Cliente", prev_options, key=f"{rut}_estado_prev")
                    with col_prev2:
                        if st.session_state[f"{rut}_estado_prev"] == "Pensionado Renta Vitalicia Garantizada":
                            st.session_state[f"{rut}_rv_anios"] = st.number_input("Período Garantizado Renta Vitalicia (Años)", min_value=1, max_value=30, value=int(st.session_state.get(f"{rut}_rv_anios", 15) or 15))
                        else:
                            st.session_state[f"{rut}_rv_anios"] = 0
                    st.markdown("#### Audio y Notas de Psicología (Neuroventas)")
                    st.info("ℹ️ Apuntes cualitativos, miedos, intereses y análisis de audio del cliente para preparar la próxima reunión.")
                    st.session_state[k_nota] = st.text_area("Agrega comentarios clave para la próxima reunión (intereses, miedos, familia):", value=st.session_state.get(k_nota, ""), height=150)
                    # Reproducir audio guardado si existe
                    db_temp = SessionLocal()
                    prospect_temp = db_temp.query(Prospect).filter(Prospect.rut == rut).first()
                    saved_audio_path = prospect_temp.profile.audio_path if prospect_temp and prospect_temp.profile else None
                    if saved_audio_path:
                        st.markdown("**🎙️ Audio guardado anteriormente:**")
                        if os.path.exists(saved_audio_path):
                            st.audio(saved_audio_path)
                        else:
                            st.warning("El archivo de audio físico no se encontró en el servidor.")
                    
                    c_audio1, c_audio2 = st.columns(2)
                    with c_audio1:
                        uploaded_audio_dp = st.file_uploader("Adjuntar nota de audio (opcional):", type=["mp3", "wav", "mp4", "m4a", "ogg", "aac"], key=f"audio_up_{rut}_1")
                    with c_audio2:
                        recorded_audio_dp = st.audio_input("🎙️ Grabar nota de voz desde tu PC:", key=f"audio_rec_{rut}_1")
                    db_temp.close()
                    
                    audio_to_process_bytes = None
                    if recorded_audio_dp:
                        audio_to_process_bytes = recorded_audio_dp.getvalue()
                    elif uploaded_audio_dp:
                        audio_to_process_bytes = uploaded_audio_dp.getvalue()
                    elif saved_audio_path and os.path.exists(saved_audio_path):
                        with open(saved_audio_path, "rb") as f:
                            audio_to_process_bytes = f.read()
                    
                    if audio_to_process_bytes:
                        if st.button("🧠 Procesar Audio con IA (Neurociencia)"):
                            with st.spinner("Escuchando y analizando..."):
                                from src.intelligence.audio_processor import process_client_audio
                                resultado_ia = process_client_audio(audio_to_process_bytes)
                                st.session_state[k_nota] = (st.session_state.get(k_nota, "") + "\n\n=== ANÁLISIS IA ===\n" + resultado_ia).strip()
                                st.rerun()
                    
                    st.markdown("---")
                    st.markdown("#### Sucesión Familiar")
                    col_est1, col_est2 = st.columns(2)
                    with col_est1:
                        opciones_estado_civil = ["Soltero", "Casado", "Divorciado", "Viudo", "Conviviente Civil", "No Informado"]
                        val_ec = st.session_state.get(f"{rut}_estado_civil", "No Informado")
                        idx_ec = opciones_estado_civil.index(val_ec) if val_ec in opciones_estado_civil else 5
                        st.session_state[f"{rut}_estado_civil"] = st.selectbox("Estado Civil", opciones_estado_civil, index=idx_ec, key=f"est_civil_{rut}")
                    with col_est2:
                        opciones_regimen = ["Sociedad Conyugal", "Separación de Bienes", "Participación en los Gananciales", "No Informado"]
                        val_reg = st.session_state.get(f"{rut}_regimen_patrimonial", "No Informado")
                        idx_reg = opciones_regimen.index(val_reg) if val_reg in opciones_regimen else 3
                        st.session_state[f"{rut}_regimen_patrimonial"] = st.selectbox("Régimen Patrimonial", opciones_regimen, index=idx_reg, key=f"reg_pat_{rut}")
                    
                    col_fam1, col_fam2, col_fam3 = st.columns(3)
                    with col_fam1:
                        st.session_state[k_na] = st.checkbox("No aplica (Sin herederos / Soltero sin hijos)", value=st.session_state[k_na])
                    with col_fam2:
                        st.session_state[k_test] = st.checkbox("Existe Testamento Vigente", value=st.session_state[k_test], help="Si hay testamento, los cálculos legales asumen que solo se debe garantizar la Mitad Legitimaria (50%) a los herederos forzosos.")
                    with col_fam3:
                        # --- Auto-cálculo de Patrimonio Neto ---
                        from src.osint.indicadores import get_uf_today
                        uf_hoy = get_uf_today()
                        auto_patrimonio = 0.0
                        
                        if uf_hoy > 0:
                            if k_prop in st.session_state and isinstance(st.session_state[k_prop], pd.DataFrame) and not st.session_state[k_prop].empty:
                                prop_clp = pd.to_numeric(st.session_state[k_prop]["Avalúo Fiscal (CLP)"], errors='coerce').sum()
                                auto_patrimonio += prop_clp / uf_hoy
                            
                            if k_inv in st.session_state and isinstance(st.session_state[k_inv], pd.DataFrame) and not st.session_state[k_inv].empty:
                                inv_clp = pd.to_numeric(st.session_state[k_inv]["Monto CLP"], errors='coerce').sum()
                                auto_patrimonio += inv_clp / uf_hoy
                                
                            k_inv_add_key = f"df_inv_add_{rut}"
                            if k_inv_add_key in st.session_state and isinstance(st.session_state[k_inv_add_key], pd.DataFrame) and not st.session_state[k_inv_add_key].empty:
                                inv_add_clp = pd.to_numeric(st.session_state[k_inv_add_key]["Valor Comercial ($)"], errors='coerce').sum()
                                auto_patrimonio += inv_add_clp / uf_hoy
                                
                            if k_debt in st.session_state and isinstance(st.session_state[k_debt], pd.DataFrame) and not st.session_state[k_debt].empty:
                                debt_clp = pd.to_numeric(st.session_state[k_debt]["Monto Actual"], errors='coerce').sum()
                                auto_patrimonio -= debt_clp / uf_hoy
                                
                        auto_patrimonio = max(0.0, float(auto_patrimonio))
                        if st.session_state.get(f"{rut}_regimen_patrimonial") == "Sociedad Conyugal":
                            auto_patrimonio = auto_patrimonio * 0.5
                        
                        
                        current_val = st.session_state.get(f"{rut}_patrimonio", 0.0)
                        
                        # Pre-poblar si está en cero
                        if current_val == 0.0 and auto_patrimonio > 0.0:
                            st.session_state[f"{rut}_patrimonio"] = auto_patrimonio
                            current_val = auto_patrimonio
                            
                        st.session_state[f"{rut}_patrimonio"] = st.number_input(
                            "Patrimonio Neto a Repartir (UF)", 
                            value=current_val, 
                            min_value=0.0, step=1000.0, format="%.2f", 
                            help="Puedes escribir un monto o usar el botón para calcular desde la plataforma."
                        )
                        
                        if st.button("🔄 Calcular desde Plataforma", help="Suma propiedades, inversiones, inventario y resta deudas vigentes."):
                            st.session_state[f"{rut}_patrimonio"] = auto_patrimonio
                            st.rerun()
                            
                        if st.session_state.get(f"{rut}_regimen_patrimonial") == "Sociedad Conyugal":
                            st.caption(f"💡 Patrimonio Detectado Automáticamente: **{auto_patrimonio:,.2f} UF** (Ajustado al 50% por Sociedad Conyugal y basado en Avalúo Fiscal)")
                        else:
                            st.caption(f"💡 Patrimonio Detectado Automáticamente: **{auto_patrimonio:,.2f} UF** (Basado en Avalúo Fiscal)")
                
                    edited_herederos = st.session_state[k_hered]
            
                    if not st.session_state[k_na]:
                        # Renderear data_editor usando la base de datos en session_state y una llave única
                        # Guardamos el resultado en edited_herederos en lugar de sobrescribir el origen inmediatamente
                        
                        # Add new columns to the dataframe if they don't exist yet for visualization
                        for col in ["Monto Herencia (UF)", "Impuesto Estimado (UF)", "Líquido a Recibir (UF)"]:
                            if col not in st.session_state[k_hered].columns:
                                st.session_state[k_hered][col] = 0.0
                                
                        edited_herederos = st.data_editor(
                            st.session_state[k_hered], 
                            num_rows="dynamic", 
                            width="stretch", 
                            key=f"editor_herederos_{rut}",
                            column_config={
                                "Relación": st.column_config.SelectboxColumn(
                                    "Relación",
                                    options=["Cónyuge", "Hijo/a", "Nieto/a", "Padre/Madre", "Hermano/a", "Sobrino/a", "Conviviente Civil", "Otro"]
                                ),
                                "Fecha de Nacimiento": st.column_config.DateColumn(
                                    "Fecha de Nacimiento",
                                    format="DD/MM/YYYY",
                                    min_value=datetime.date(1900, 1, 1),
                                    max_value=datetime.date.today(),
                                ),
                                "% Asignación": st.column_config.NumberColumn(
                                    "% Asignación",
                                    min_value=0.0,
                                    max_value=100.0,
                                    step=1.0,
                                    format="%.2f%%"
                                ),
                                "¿Estudiante (18-24 años)?": st.column_config.CheckboxColumn(
                                    "¿Estudiante (18-24 años)?",
                                    help="Pensión de Sobrevivencia para hijos estudiantes regulares entre 18 y 24 años (DL 3500 Art. 5 y 58)"
                                ),
                                "Monto Herencia (UF)": st.column_config.NumberColumn("Monto (UF)", format="%.2f", disabled=True),
                                "Impuesto Estimado (UF)": st.column_config.NumberColumn("Impuesto (UF)", format="%.2f", disabled=True),
                                "Líquido a Recibir (UF)": st.column_config.NumberColumn("Líquido (UF)", format="%.2f", disabled=True),
                            }
                        )

                        if st.button("⚖️ Calcular Asignación Legal (Ley Chilena)"):
                            # Calculamos sobre la versión editada para capturar las nuevas filas
                            new_df = calculate_inheritance_chile(edited_herederos, st.session_state[k_test], st.session_state[f"{rut}_patrimonio"])
                            # Actualizamos la base de datos
                            st.session_state[k_hered] = new_df
                            # Limpiamos el estado del widget para forzar que tome la nueva base
                            if f"editor_herederos_{rut}" in st.session_state:
                                del st.session_state[f"editor_herederos_{rut}"]
                            st.rerun()
                    
                        if st.session_state[k_test]:
                            st.info("💡 **Modo Testamento:** Se ha calculado el mínimo legal garantizado (Mitad Legitimaria, equivalente al 50% del patrimonio). El 50% restante corresponde a la Cuarta de Mejoras y Cuarta de Libre Disposición.")
                            st.markdown("""
                            <div style='background-color: #f8f9fa; padding: 15px; border-radius: 5px; border-left: 4px solid #0056b3; margin-top: 10px;'>
                            <b>📌 Ley de Herencias en Chile (con Testamento):</b><br>
                            - <b>Mitad Legitimaria (50%):</b> Para los herederos forzosos (cónyuge e hijos). Es intocable.<br>
                            - <b>Cuarta de Mejoras (25%):</b> Se puede usar para "mejorar" la cuota de cónyuge, descendientes o ascendientes exclusivamente.<br>
                            - <b>Cuarta de Libre Disposición (25%):</b> Se puede dejar a <b>cualquier persona</b> o institución (no requiere ser familiar).
                            </div>
                            """, unsafe_allow_html=True)
                        else:
                            st.markdown("""
                            <div style='background-color: #f8f9fa; padding: 15px; border-radius: 5px; border-left: 4px solid #0056b3; margin-top: 10px;'>
                            <b>📌 Ley de Herencias en Chile (sin Testamento / Intestada):</b><br>
                            - El patrimonio se divide según los "Órdenes de Sucesión" que dicta la ley.<br>
                            - Si hay cónyuge e hijos (Primer Orden): El cónyuge recibe el doble que cada hijo, asegurando al menos el 25% del total.<br>
                            - Todo el patrimonio se reparte bajo esta regla; no hay porcentajes de libre disposición.
                            </div>
                            """, unsafe_allow_html=True)
                            
                        # Desglose de Masa Hereditaria Teórica
                        st.markdown("### 🏛️ Desglose de Masa Hereditaria Teórica")
                        from src.utils.herencia_calculator import HerenciaCalculator
                        calc_herencia = HerenciaCalculator()
                        patrimonio_uf = st.session_state.get(f"{rut}_patrimonio", 0.0)
                        masas = calc_herencia.calcular_masas_hereditarias(patrimonio_uf)
                        
                        col_h1, col_h2, col_h3 = st.columns(3)
                        col_h1.metric("Mitad Legitimaria (50%)", f"{masas['mitad_legitimaria']:,.2f} UF", help="Distribución forzosa a herederos legales.")
                        col_h2.metric("Cuarta de Mejoras (25%)", f"{masas['cuarta_mejoras']:,.2f} UF", help="Para mejorar la cuota de descendientes, ascendientes o cónyuge.")
                        col_h3.metric("Libre Disposición (25%)", f"{masas['cuarta_libre_disposicion']:,.2f} UF", help="Asignable a cualquier persona o institución (requiere testamento).")

                        st.markdown("---")
                        # Botón para descargar Reporte Sucesorio Completo PDF
                        from src.utils.pdf_generator import generate_succession_report_pdf
                        try:
                            report_type_sec = st.radio("Tipo de Reporte Sucesorio", ["Ejecutivo (Resumen de Alto Impacto)", "Detallado (Análisis Completo)"], horizontal=True, key=f"rep_type_sec_{rut}")
                            pdf_suc_bytes = generate_succession_report_pdf(prospect.id, "Ejecutivo" if "Ejecutivo" in report_type_sec else "Detallado") if prospect else None
                        except:
                            pdf_suc_bytes = None

                        if pdf_suc_bytes:
                            st.download_button(
                                label="📜 Descargar Informe Executive Sucesorio y Análisis Legal (PDF)",
                                data=pdf_suc_bytes,
                                file_name=f"Informe_Sucesorio_Legal_{rut}.pdf",
                                mime="application/pdf",
                                type="primary",
                                width="stretch",
                                key=f"dl_suc_pdf_{rut}"
                            )
            else:
                with st.expander("🏛️ (1) Datos de la Sociedad y Representación"):
                    st.info("ℹ️ Permite procesar informes legales para extraer datos societarios y de representación legal.")
            
                    st.info("Sube el Informe Legal o Documentos de Constitución (PDF) para extraer los datos con IA.")
                    doc_legal = st.file_uploader("Subir Informe Legal (PDF)", type=["pdf"], key=f"legal_{rut}", accept_multiple_files=True)
                    if doc_legal:
                        if st.button("Procesar Informe con IA", type="primary"):
                            with st.spinner("Analizando documento con IA (esto tomará unos segundos)..."):
                                try:
                                    import sys
                                    import importlib
                                    import src.osint.parser_informe_legal
                                    importlib.reload(src.osint.parser_informe_legal)
                                    from src.osint.parser_informe_legal import LegalReportParser
                                    parser = LegalReportParser()
                                    datos = parser.parse_pdfs([doc.getvalue() for doc in doc_legal])
                            
                                    st.session_state[k_fecha_const] = pd.to_datetime(datos.get("fecha_constitucion"), errors='coerce').date() if datos.get("fecha_constitucion") else None
                                    st.session_state[k_notaria] = datos.get("notaria_constitucion", "") or ""
                                    st.session_state[k_repertorio] = datos.get("repertorio_constitucion", "") or ""
                                    st.session_state[k_fecha_vig] = pd.to_datetime(datos.get("fecha_ultima_vigencia"), errors='coerce').date() if datos.get("fecha_ultima_vigencia") else None
                            
                                    if datos.get("socios"):
                                        df_s = pd.DataFrame(datos["socios"])
                                        df_s = df_s.rename(columns={"rut": "RUT", "nombre": "Nombre", "porcentaje_participacion": "% Participación", "capital_aportado": "Capital Aportado"})
                                        st.session_state[k_socios] = df_s
                            
                                    if datos.get("representantes"):
                                        df_r = pd.DataFrame(datos["representantes"])
                                        df_r = df_r.rename(columns={"rut": "RUT", "nombre": "Nombre", "poderes_restricciones": "Poderes y Restricciones"})
                                        st.session_state[k_repres] = df_r
                                
                                    st.success("¡Datos extraídos correctamente! Por favor, verifica la información abajo y presiona 'Guardar y Actualizar Perfil Integral'.")
                                except Exception as e:
                                    st.error(f"Error procesando el PDF con IA: {e}")

                    col_c1, col_c2, col_c3, col_c4 = st.columns(4)
                    with col_c1:
                        st.session_state[k_fecha_const] = st.date_input("Fecha Constitución", value=st.session_state[k_fecha_const] if isinstance(st.session_state[k_fecha_const], datetime.date) else None)
                    with col_c2:
                        st.session_state[k_notaria] = st.text_input("Notaría", value=st.session_state[k_notaria])
                    with col_c3:
                        st.session_state[k_repertorio] = st.text_input("Repertorio", value=st.session_state[k_repertorio])
                    with col_c4:
                        st.session_state[k_fecha_vig] = st.date_input("Última Vigencia", value=st.session_state[k_fecha_vig] if isinstance(st.session_state[k_fecha_vig], datetime.date) else None)

                    st.markdown("##### Accionistas / Socios")
                    edited_socios = st.data_editor(st.session_state[k_socios], num_rows="dynamic", width="stretch", key=f"ed_socios_{rut}")

                    st.markdown("##### Representantes Legales / Apoderados")
                    edited_repres = st.data_editor(st.session_state[k_repres], num_rows="dynamic", width="stretch", key=f"ed_repres_{rut}")


            with st.expander("🏢 (2) Perfil Tributario y Sociedades (SII)"):
                st.session_state[f"omit_{rut}_sii"] = st.checkbox("Omitir sección", value=st.session_state.get(f"omit_{rut}_sii", False), key=f"cb_omit_{rut}_sii")
                if st.session_state[f"omit_{rut}_sii"]:
                    st.info("⚠️ La sección de Perfil Tributario fue omitida intencionalmente.")
                    if st.button("Restaurar Sección", key=f"rest_{rut}_sii"):
                        st.session_state[f"omit_{rut}_sii"] = False
                        st.rerun()
                else:
                    st.info("ℹ️ Información sobre las empresas en las que el cliente tiene participación y sus propiedades.")
                    with st.expander("📥 Importar desde Carpeta Tributaria (SII)", expanded=False):
                        st.info("Sube el PDF de la Carpeta Tributaria para extraer participaciones societarias.")
                        render_manual_button("manual_sii_carpeta.pdf", "📄 Descargar Manual SII (Carpeta Tributaria)")
                        sii_pdf_file = st.file_uploader("Subir PDF Carpeta Tributaria", type=["pdf"], key=f"sii_pdf_{rut}")
                        if sii_pdf_file:
                            if st.button("Procesar Sociedades", type="primary"):
                                with st.spinner("Extrayendo..."):
                                    import sys
                                    import importlib
                                    import src.osint.parser_sii
                                    importlib.reload(src.osint.parser_sii)
                                    from src.osint.parser_sii import parse_sii_carpeta_pdf
                                    df_sociedades, renta, df_propiedades = parse_sii_carpeta_pdf(sii_pdf_file.getvalue())
                        
                                    if not df_sociedades.empty:
                                        import datetime as dt_lib
                                        now_str = dt_lib.datetime.now().strftime("%Y-%m-%d %H:%M")
                            
                                        current_df = st.session_state[k_comp].copy()
                                        if "Última Actualización" not in current_df.columns:
                                            current_df["Última Actualización"] = ""
                                        if "Observaciones" not in current_df.columns:
                                            current_df["Observaciones"] = ""
                                
                                        for idx, new_row in df_sociedades.iterrows():
                                            rut_nueva = new_row.get("RUT Empresa", "")
                                            match_idx = current_df[current_df["RUT Empresa"] == rut_nueva].index
                                
                                            if len(match_idx) > 0:
                                                # Ya existe, actualizar y anotar diferencias
                                                idx_to_update = match_idx[0]
                                                old_cap = current_df.at[idx_to_update, "% Capital"]
                                                new_cap = new_row.get("% Capital", "")
                                                obs = "Actualizado vía PDF."
                                                if str(old_cap) != str(new_cap) and str(old_cap) != "nan" and old_cap:
                                                    obs += f" Capital previo: {old_cap}%."
                                    
                                                current_df.at[idx_to_update, "Incorporación"] = new_row.get("Incorporación", current_df.at[idx_to_update, "Incorporación"])
                                                current_df.at[idx_to_update, "% Capital"] = new_cap
                                                current_df.at[idx_to_update, "% Utilidades"] = new_row.get("% Utilidades", "")
                                                current_df.at[idx_to_update, "Última Actualización"] = now_str
                                                current_df.at[idx_to_update, "Observaciones"] = obs
                                            else:
                                                # Es nueva
                                                new_row_dict = new_row.to_dict()
                                                new_row_dict["Última Actualización"] = now_str
                                                new_row_dict["Observaciones"] = "Importado desde PDF SII."
                                                current_df = pd.concat([current_df, pd.DataFrame([new_row_dict])], ignore_index=True)
                                    
                                        st.session_state[k_comp] = current_df
                                        st.success(f"Se procesaron {len(df_sociedades)} sociedades del PDF (actualizadas o añadidas).")
                                        if f"editor_sociedades_{rut}" in st.session_state:
                                            del st.session_state[f"editor_sociedades_{rut}"]
                                    else:
                                        st.warning("No se encontraron sociedades en este documento.")
                            
                                    if not df_propiedades.empty:
                                        existing_rols = [str(r).strip() for r in st.session_state[k_prop]["ROL"].tolist() if str(r).strip() not in ["", "nan", "None"]] if "ROL" in st.session_state[k_prop].columns else []
                                        df_propiedades["_clean_rol"] = df_propiedades["ROL"].astype(str).str.strip()
                                        new_props = df_propiedades[~df_propiedades["_clean_rol"].isin(existing_rols)].drop(columns=["_clean_rol"])
                                
                                        if not new_props.empty:
                                            st.session_state[k_prop] = pd.concat([st.session_state[k_prop], new_props], ignore_index=True)
                                            st.success(f"{len(new_props)} propiedades nuevas importadas desde Carpeta Tributaria.")
                                            for k_del in [f"editor_propiedades_{rut}", f"editor_propiedades_{rut}_v2"]:
                                                if k_del in st.session_state:
                                                    del st.session_state[k_del]
                                        else:
                                            st.info("Las propiedades de la Carpeta Tributaria ya estaban registradas (sin duplicados).")
                                    
                                        # Guardar renta en base de datos temporalmente
                                    if renta > 0:
                                        db = SessionLocal()
                                        prospect = db.query(Prospect).filter(Prospect.rut == rut).first()
                                        if prospect and prospect.profile:
                                            prospect.profile.renta_anual_declarada = renta
                                            db.commit()
                                        db.close()
                                        st.success(f"Renta anual declarada capturada: ${renta:,.0f} CLP")
                            
                                st.rerun()

                    # Validación visual para campos vacíos (Missing Info)
                    current_df = st.session_state[k_comp]
                    if not current_df.empty:
                        if current_df['Incorporación'].astype(str).str.contains(r'Falta Fecha|None', regex=True, case=False).any() or current_df['Incorporación'].isnull().any():
                            st.warning("⚠️ **Información Incompleta:** Algunas sociedades cruzadas desde el CRM no tienen fecha de incorporación. Por favor, edita la celda correspondiente para completarla o sube una carpeta tributaria.")

                    
                    edited_sociedades_rows = []
                    # Initialize columns if missing
                    if "Valor Estimado ($)" not in current_df.columns:
                        current_df["Valor Estimado ($)"] = 0.0
                    if "¿Posee Bienes Raíces?" not in current_df.columns:
                        current_df["¿Posee Bienes Raíces?"] = False
                    if "Activos Líquidos ($)" not in current_df.columns:
                        current_df["Activos Líquidos ($)"] = 0.0
                    if "Activos Ilíquidos ($)" not in current_df.columns:
                        current_df["Activos Ilíquidos ($)"] = 0.0

                    for idx, row in current_df.iterrows():
                        with st.container(border=True):
                            st.markdown(f"""
                            <div style="padding: 15px; border-radius: 8px; background-color: rgba(41, 128, 185, 0.05); display: flex; align-items: center; gap: 20px; margin-bottom: 15px; border-left: 5px solid #2980b9;">
                                <div style="font-size: 2.5em;">🏢</div>
                                <div>
                                    <h4 style="margin: 0; color: #2980b9; font-weight: 600;">{row.get('Razon Social', row.get('Razón Social', 'Sin Nombre'))}</h4>
                                    <p style="margin: 0; opacity: 0.8; font-size: 0.9em;">RUT: {row.get('RUT Empresa', '')}</p>
                                </div>
                            </div>
                            """, unsafe_allow_html=True)
                            col1, col2, col3 = st.columns(3)
                            with col1:
                                rut_emp = st.text_input("RUT Empresa", value=str(row.get("RUT Empresa", "")), key=f"emp_rut_{rut}_{idx}")
                                razon = st.text_input("Razón Social", value=str(row.get("Razón Social", row.get("Razon Social", ""))), key=f"emp_rs_{rut}_{idx}")
                            with col2:
                                incorp = st.text_input("Incorporación", value=str(row.get("Incorporación", "")), key=f"emp_inc_{rut}_{idx}")
                                cap = st.text_input("% Capital", value=str(row.get("% Capital", "")), key=f"emp_cap_{rut}_{idx}")
                                util = st.text_input("% Utilidades", value=str(row.get("% Utilidades", "")), key=f"emp_util_{rut}_{idx}")
                            with col3:
                                st.markdown("**Valorización (VPP)**")
                                val_float = float(row.get("Valor Estimado ($)") or 0.0)
                                val_str_initial = f"{int(val_float):,}".replace(",", ".")
                                val_est_str = st.text_input("Valor Estimado de la Sociedad ($) (Ej: 10.000.000)", value=val_str_initial, key=f"emp_val_{rut}_{idx}")
                                try:
                                    val_est = float(val_est_str.replace(".", "").replace(",", "").strip())
                                except ValueError:
                                    val_est = 0.0
                                bienes = st.checkbox("¿Posee Bienes Raíces?", value=bool(row.get("¿Posee Bienes Raíces?", False)), key=f"emp_bienes_{rut}_{idx}")
                            
                            act_liq = float(row.get("Activos Líquidos ($)") or 0.0)
                            act_iliq = float(row.get("Activos Ilíquidos ($)") or 0.0)
                            
                            if val_est > 0:
                                st.markdown("---")
                                st.markdown("**Desglose del Valor Estimado**")
                                
                                if act_liq == 0 and act_iliq == 0:
                                    if bienes:
                                        act_iliq_initial = val_est
                                        act_liq_initial = 0.0
                                    else:
                                        act_liq_initial = val_est
                                        act_iliq_initial = 0.0
                                else:
                                    act_liq_initial = act_liq
                                    act_iliq_initial = act_iliq
                                    
                                col_liq, col_iliq = st.columns(2)
                                with col_liq:
                                    liq_str = st.text_input("Activos Líquidos ($) (Caja, Fondos, Acciones)", value=f"{int(act_liq_initial):,}".replace(",", "."), key=f"emp_liq_{rut}_{idx}")
                                    try:
                                        act_liq = float(liq_str.replace(".", "").replace(",", "").strip())
                                    except ValueError:
                                        act_liq = 0.0
                                with col_iliq:
                                    iliq_str = st.text_input("Activos Ilíquidos ($) (Bienes Raíces, Fijos)", value=f"{int(act_iliq_initial):,}".replace(",", "."), key=f"emp_iliq_{rut}_{idx}")
                                    try:
                                        act_iliq = float(iliq_str.replace(".", "").replace(",", "").strip())
                                    except ValueError:
                                        act_iliq = 0.0
                                        
                                if (act_liq + act_iliq) != val_est:
                                    st.warning(f"⚠️ El desglose ({act_liq + act_iliq:,.0f}) no coincide con el total estimado ({val_est:,.0f}).")
                            
                            new_row = row.copy()
                            new_row["RUT Empresa"] = rut_emp
                            new_row["Razón Social"] = razon
                            new_row["Incorporación"] = incorp
                            new_row["% Capital"] = cap
                            new_row["% Utilidades"] = util
                            new_row["Valor Estimado ($)"] = val_est
                            new_row["Activos Líquidos ($)"] = act_liq
                            new_row["Activos Ilíquidos ($)"] = act_iliq
                            new_row["¿Posee Bienes Raíces?"] = bienes
                            edited_sociedades_rows.append(new_row)

                    if st.button("➕ Añadir Sociedad Manual", key=f"add_soc_{rut}"):
                        empty_row = {c: "" for c in current_df.columns}
                        empty_row["Valor Estimado ($)"] = 0.0
                        empty_row["Activos Líquidos ($)"] = 0.0
                        empty_row["Activos Ilíquidos ($)"] = 0.0
                        empty_row["¿Posee Bienes Raíces?"] = False
                        edited_sociedades_rows.append(empty_row)
                        st.session_state[k_comp] = pd.DataFrame(edited_sociedades_rows)
                        st.rerun()

                    edited_sociedades = pd.DataFrame(edited_sociedades_rows) if edited_sociedades_rows else current_df


            with st.expander("🏠 (3) Cartera Inmobiliaria"):
                st.session_state[f"omit_{rut}_inmobiliaria"] = st.checkbox("Omitir sección", value=st.session_state.get(f"omit_{rut}_inmobiliaria", False), key=f"cb_omit_{rut}_inmobiliaria")
                if st.session_state[f"omit_{rut}_inmobiliaria"]:
                    st.info(" La seccin de Cartera Inmobiliaria fue omitida intencionalmente.")
                else:
                    st.info("ℹ️ Detalle de bienes raíces, avalúos, créditos hipotecarios y cálculos de rentabilidad inmobiliaria.")
        
                    # BOTÓN DE AUDITORÍA Y BÚSQUEDA AUTOMÁTICA POR RUT / CATASTRO NACIONAL (dequienes.cl / SII)
                    if st.button("🏢 Auditar / Consultar Propiedades por RUT (Catastro Nacional)", key=f"btn_lookup_prop_{rut}", width="stretch"):
                        try:
                            from src.osint.property_lookup_engine import PropertyLookupEngine
                            engine_prop = PropertyLookupEngine()
                            df_p = st.session_state[k_prop].copy()
                            
                            # 1. Búsqueda OSINT de propiedades en fuentes abiertas e indexadas del Catastro
                            client_name = prospect.nombre if ('prospect' in locals() and prospect and prospect.nombre) else ""
                            osint_props = engine_prop.lookup_properties_by_rut(rut, client_name)
                            
                            new_osint_count = 0
                            if osint_props:
                                existing_rols = [str(r).strip() for r in df_p["ROL"].tolist() if str(r).strip() not in ["", "nan", "None"]] if ("ROL" in df_p.columns and not df_p.empty) else []
                                existing_dirs = [str(d).strip().upper() for d in df_p["Dirección"].tolist() if str(d).strip() not in ["", "nan", "None"]] if ("Dirección" in df_p.columns and not df_p.empty) else []
                                
                                nuevas_encontradas = []
                                for op in osint_props:
                                    rol_op = str(op.get("ROL", "")).strip()
                                    dir_op = str(op.get("Dirección", "")).strip().upper()
                                    if (rol_op and rol_op in existing_rols) or (dir_op and dir_op in existing_dirs):
                                        continue
                                    nuevas_encontradas.append(op)
                                
                                if nuevas_encontradas:
                                    new_df_osint = pd.DataFrame(nuevas_encontradas)
                                    df_p = pd.concat([df_p, new_df_osint], ignore_index=True)
                                    new_osint_count = len(nuevas_encontradas)
                            
                            # 2. Recalcular Factor AI y Valor Sugerido AI (UF), preservando tasaciones reales ingresadas por el cliente
                            updated_count = 0
                            if not df_p.empty:
                                for idx, row in df_p.iterrows():
                                    avaluo = float(row.get("Avalúo Fiscal (CLP)", 0.0) or 0.0)
                                    comuna = str(row.get("Comuna", "") or "").strip()
                                    destino = str(row.get("Destino", "HABITACIONAL") or "HABITACIONAL").strip()
                                    rol_str = str(row.get("ROL", "") or "").strip()
                                    
                                    is_valid_row = (avaluo > 0) or (comuna not in ["", "nan", "None"]) or (rol_str not in ["", "nan", "None"])
                                    if not is_valid_row:
                                        df_p.at[idx, "Factor Estimación"] = None
                                        df_p.at[idx, "Valor Sugerido AI (UF)"] = None
                                        df_p.at[idx, "Origen Tasación"] = None
                                        continue

                                    res_est = engine_prop.estimate_commercial_value_uf(avaluo, comuna, destino)
                                    if isinstance(res_est, (tuple, list)):
                                        val_sugerido_uf, factor_total = float(res_est[0]), float(res_est[1])
                                    else:
                                        val_sugerido_uf, factor_total = float(res_est), 1.85

                                    df_p.at[idx, "Factor Estimación"] = f"{factor_total:.2f}x"
                                    df_p.at[idx, "Valor Sugerido AI (UF)"] = val_sugerido_uf
                                    
                                    val_actual_uf = float(row.get("Valor Com. (UF)", 0.0) or 0.0)
                                    origen_prev = str(row.get("Origen Tasación", "") or "").strip()
                                    
                                    if origen_prev == "Tasación Real / Cliente" or (val_actual_uf > 0 and abs(val_actual_uf - val_sugerido_uf) > 1.0):
                                        df_p.at[idx, "Origen Tasación"] = "Tasación Real / Cliente"
                                    else:
                                        df_p.at[idx, "Valor Com. (UF)"] = val_sugerido_uf
                                        df_p.at[idx, "Origen Tasación"] = "Sugerida por AI"
                                        
                                    updated_count += 1
                                        
                            st.session_state[k_prop] = df_p
                            for k_del in [f"editor_propiedades_{rut}", f"editor_propiedades_{rut}_v2"]:
                                if k_del in st.session_state:
                                    del st.session_state[k_del]
                                
                            if new_osint_count > 0:
                                st.success(f"🔍 **Catastro OSINT:** Se encontraron e importaron **{new_osint_count}** nuevas propiedades desde fuentes públicas para el RUT {rut}. Se auditaron {updated_count} propiedades en total.")
                            else:
                                st.success(f"✅ **Auditoría completada:** Se auditaron {updated_count} propiedades para el RUT {rut} y se actualizaron sus factores de estimación AI.")
                            st.rerun()
                        except Exception as e:
                            st.error(f"Error consultando catastro inmobiliario: {e}")
        
                    with st.expander("📥 Importar desde Excel de Bienes Raíces (SII)", expanded=False):
                        st.info("Sube el archivo Excel descargado desde la página del SII ('Consultar mis bienes raíces').")
                        render_manual_button("manual_sii_bienes_raices.pdf", "📄 Descargar Manual SII (Bienes Raíces)")
                        sii_file = st.file_uploader("Subir Excel SII", type=["xlsx", "xls"], key=f"sii_file_{rut}")
                        if sii_file:
                            if st.button("Procesar Excel SII"):
                                try:
                                    df_sii = pd.read_excel(sii_file)
                                    nuevas_propiedades = []
                                    existing_rols = [str(r).strip() for r in st.session_state[k_prop]["ROL"].tolist() if str(r).strip() not in ["", "nan", "None"]] if "ROL" in st.session_state[k_prop].columns else []
                            
                                    for _, row in df_sii.iterrows():
                                        rol_val = str(row.get("ROL", "")).strip()
                                        if rol_val in existing_rols and rol_val != "":
                                            continue  # Evitar duplicados
                                    
                                        val_avaluo = str(row.get("Avalúo Fiscal", "0")).replace("$", "").replace(".", "").strip()
                                        try:
                                            val_avaluo = float(val_avaluo)
                                        except:
                                            val_avaluo = 0.0
                            
                                        porcentaje = str(row.get("% de Derecho de la propiedad", "100")).replace("%", "").strip()
                                        try:
                                            porcentaje = float(porcentaje)
                                        except:
                                            porcentaje = 100.0

                                        nueva_prop = {
                                            "Nombre/Alias": "Propiedad SII",
                                            "Comuna": str(row.get("Comuna", "")),
                                            "ROL": str(row.get("ROL", "")),
                                            "Dirección": str(row.get("Dirección", "")),
                                            "Destino": str(row.get("Destino", "")),
                                            "Fojas": str(row.get("Fojas", "")),
                                            "Número": str(row.get("Número", "")),
                                            "Año": str(row.get("Año", "")),
                                            "% de Derecho": porcentaje,
                                            "Avalúo Fiscal (CLP)": val_avaluo,
                                            "Valor Com. (UF)": 0.0,
                                            "Deuda Hipotecaria": False,
                                            "Institución Hipoteca": "",
                                            "Monto Inicial (UF)": 0.0,
                                            "Saldo Actual (UF)": 0.0,
                                            "Monto Asegurado (UF)": 0.0,
                                            "Tasación (UF)": 0.0,
                                            "Tasa Interés (%)": 0.0,
                                            "Tipo Tasa": "",
                                            "Fecha Escritura": "",
                                            "Dividendo": 0.0,
                                            "Cuota Actual": 0,
                                            "Total Cuotas": 0,
                                            "Arrendada": False,
                                            "Monto Arriendo": 0.0,
                                            "Moneda Arriendo": "CLP",
                                            "Fecha Contrato Arriendo": "",
                                            "Meses Reajuste Arriendo": 12,
                                            "Contribuciones Trim.": 0.0,
                                            "Gastos Comunes Mensuales": 0.0,
                                            "Mantención Anual (CLP)": 0.0,
                                            "Plusvalía Esperada (%)": 0.0,
                                            "__fecha_act_cuota": None
                                        }
                                        nuevas_propiedades.append(nueva_prop)
                        
                                    if nuevas_propiedades:
                                        st.session_state[k_prop] = pd.concat([st.session_state[k_prop], pd.DataFrame(nuevas_propiedades)], ignore_index=True)
                                        if f"editor_propiedades_{rut}" in st.session_state:
                                            del st.session_state[f"editor_propiedades_{rut}"]
                                        st.success(f"{len(nuevas_propiedades)} propiedades importadas exitosamente.")
                                        st.rerun()
                                except Exception as e:
                                    st.error(f"Error procesando Excel: {e}")

                    # Asegurar columnas de auditoría AI y tasación cliente
                    df_props_curr = st.session_state[k_prop].copy()
                    if not df_props_curr.empty:
                        from src.osint.property_lookup_engine import PropertyLookupEngine
                        engine_prop = PropertyLookupEngine()
                        
                        # 1. Filtrar filas totalmente vacías
                        if "ROL" in df_props_curr.columns and "Dirección" in df_props_curr.columns:
                            valid_mask = (~df_props_curr["ROL"].fillna("").astype(str).str.strip().isin(["", "nan", "None"])) | (~df_props_curr["Dirección"].fillna("").astype(str).str.strip().isin(["", "nan", "None"])) | (~df_props_curr["Comuna"].fillna("").astype(str).str.strip().isin(["", "nan", "None"]))
                            df_props_curr = df_props_curr[valid_mask].reset_index(drop=True)
                        
                        if "Factor Estimación" not in df_props_curr.columns:
                            df_props_curr["Factor Estimación"] = "1.85x"
                        if "Valor Sugerido AI (UF)" not in df_props_curr.columns:
                            df_props_curr["Valor Sugerido AI (UF)"] = 0.0
                        if "Origen Tasación" not in df_props_curr.columns:
                            df_props_curr["Origen Tasación"] = "Sugerida por AI"
                        
                        for idx, row in df_props_curr.iterrows():
                            avaluo = float(row.get("Avalúo Fiscal (CLP)") or row.get("Avalúo Fiscal") or 0.0)
                            comuna = str(row.get("Comuna") or row.get("comuna") or "").strip()
                            destino = str(row.get("Destino") or row.get("destino") or "HABITACIONAL").strip()
                            
                            res_est = engine_prop.estimate_commercial_value_uf(avaluo, comuna, destino)
                            if isinstance(res_est, (tuple, list)):
                                val_sug_uf, factor_tot = float(res_est[0]), float(res_est[1])
                            else:
                                val_sug_uf, factor_tot = float(res_est), 1.85

                            df_props_curr.at[idx, "Factor Estimación"] = f"{factor_tot:.2f}x"
                            df_props_curr.at[idx, "Valor Sugerido AI (UF)"] = val_sug_uf
                            
                            val_com_actual = float(row.get("Valor Com. (UF)", 0.0) or 0.0)
                            if val_com_actual == 0.0:
                                df_props_curr.at[idx, "Valor Com. (UF)"] = val_sug_uf
                                
                        st.session_state[k_prop] = df_props_curr

                    # 2. Asignar columna explícita de Correlativo N° (1, 2, 3...)
                    df_display = st.session_state[k_prop].copy()
                    if not df_display.empty:
                        # Eliminar filas totalmente vacías de la vista
                        if "ROL" in df_display.columns and "Dirección" in df_display.columns:
                            valid_m = (~df_display["ROL"].fillna("").astype(str).str.strip().isin(["", "nan", "None"])) | (~df_display["Dirección"].fillna("").astype(str).str.strip().isin(["", "nan", "None"])) | (~df_display["Comuna"].fillna("").astype(str).str.strip().isin(["", "nan", "None"]))
                            df_display = df_display[valid_m].reset_index(drop=True)
                        df_display["N°"] = range(1, len(df_display) + 1)
                        cols_all = [c for c in df_display.columns if c != "N°"]
                        df_display = df_display[["N°"] + cols_all]

                    cols = df_display.columns.tolist()
                    if "Dividendo (CLP)" in cols and "Dividendo" in cols:
                        cols.remove("Dividendo (CLP)")
                        idx = cols.index("Dividendo")
                        cols.insert(idx + 1, "Dividendo (CLP)")
                        df_display = df_display[cols]

                                        # --- NUEVO RENDERIZADO VERTICAL DE PROPIEDADES (HITO 1) ---
                    edited_rows = []
                    for idx, row in df_display.iterrows():
                        with st.container(border=True):
                            st.markdown(f"""
                            <div style="padding: 15px; border-radius: 8px; background-color: rgba(39, 174, 96, 0.05); display: flex; align-items: center; gap: 20px; margin-bottom: 15px; border-left: 5px solid #27ae60;">
                                <div style="font-size: 2.5em;">🏠</div>
                                <div>
                                    <h4 style="margin: 0; color: #27ae60; font-weight: 600;">Propiedad {row.get('N°', idx+1)}: {row.get('Dirección', 'Sin Dirección')}</h4>
                                    <p style="margin: 0; opacity: 0.8; font-size: 0.9em;">Comuna: {row.get('Comuna', '')} | ROL: {row.get('ROL', '')}</p>
                                </div>
                            </div>
                            """, unsafe_allow_html=True)
                            col1, col2, col3, col4 = st.columns(4)
                            with col1:
                                rol = st.text_input("ROL", value=str(row.get("ROL", "")), key=f"rol_{rut}_{idx}")
                                direccion = st.text_input("Dirección", value=str(row.get("Dirección", "")), key=f"dir_{rut}_{idx}")
                                comuna = st.text_input("Comuna", value=str(row.get("Comuna", "")), key=f"com_{rut}_{idx}")
                                destino = st.text_input("Destino", value=str(row.get("Destino", "HABITACIONAL")), key=f"dest_{rut}_{idx}")
                            with col2:
                                avaluo = st.number_input("Avalúo Fiscal ($)", value=float(row.get("Avalúo Fiscal (CLP)") or 0.0), key=f"avaluo_{rut}_{idx}")
                                val_com = st.number_input("Valor Comercial (UF)", value=float(row.get("Valor Com. (UF)") or 0.0), key=f"valcom_{rut}_{idx}")
                                origen = st.selectbox("Origen Valor", ["Sugerida por AI", "Tasación Real / Cliente"], index=0 if row.get("Origen Tasación", "") == "Sugerida por AI" else 1, key=f"orig_{rut}_{idx}")
                                pct_derecho = st.number_input("% de Derecho", value=float(row.get("% de Derecho") or 100.0), max_value=100.0, key=f"pct_{rut}_{idx}")
                            with col3:
                                tiene_deuda = st.checkbox("¿Tiene Deuda?", value=bool(row.get("Deuda Hipotecaria", False)), key=f"deuda_{rut}_{idx}")
                                monto_ini = st.number_input("Monto Inicial (UF)", value=float(row.get("Monto Inicial (UF)") or 0.0), key=f"mini_{rut}_{idx}")
                                saldo_act = st.number_input("Saldo Actual (UF)", value=float(row.get("Saldo Actual (UF)") or 0.0), key=f"sact_{rut}_{idx}")
                                dividendo = st.number_input("Dividendo (UF)", value=float(row.get("Dividendo") or 0.0), key=f"div_{rut}_{idx}")
                            with col4:
                                arrendada = st.checkbox("¿Arrendada?", value=bool(row.get("Arrendada", False)), key=f"arren_{rut}_{idx}")
                                monto_arr = st.number_input("Monto Arriendo ($)", value=float(row.get("Monto Arriendo") or 0.0), key=f"marr_{rut}_{idx}")
                                cap_rate = st.number_input("Cap Rate (%)", value=float(row.get("Rentabilidad S/Deuda (Cap Rate %)") or 0.0), disabled=True, key=f"cap_{rut}_{idx}")
                                roe = st.number_input("ROE (%)", value=float(row.get("Retorno C/Deuda (ROE %)") or 0.0), disabled=True, key=f"roe_{rut}_{idx}")
                            
                            st.markdown("###### 💸 Gastos Operativos y Plusvalía")
                            c1, c2, c3, c4 = st.columns(4)
                            with c1:
                                contrib = st.number_input("Contribuciones Trim. ($)", value=float(row.get("Contribuciones Trim.") or 0.0), key=f"cont_{rut}_{idx}")
                            with c2:
                                gastos_com = st.number_input("Gastos Comunes Mes ($)", value=float(row.get("Gastos Comunes Mensuales") or 0.0), key=f"gcom_{rut}_{idx}")
                            with c3:
                                mantencion = st.number_input("Mantención Anual ($)", value=float(row.get("Mantención Anual (CLP)") or 0.0), key=f"man_{rut}_{idx}")
                            with c4:
                                plusvalia = st.number_input("Plusvalía Anual (%)", value=float(row.get("Plusvalía Esperada (%)") or 0.0), key=f"plu_{rut}_{idx}")
                            
                            new_row = row.copy()
                            new_row["ROL"] = rol
                            new_row["Dirección"] = direccion
                            new_row["Comuna"] = comuna
                            new_row["Destino"] = destino
                            new_row["Avalúo Fiscal (CLP)"] = avaluo
                            new_row["Valor Com. (UF)"] = val_com
                            new_row["Origen Tasación"] = origen
                            new_row["% de Derecho"] = pct_derecho
                            new_row["Deuda Hipotecaria"] = tiene_deuda
                            new_row["Monto Inicial (UF)"] = monto_ini
                            new_row["Saldo Actual (UF)"] = saldo_act
                            new_row["Dividendo"] = dividendo
                            new_row["Arrendada"] = arrendada
                            new_row["Monto Arriendo"] = monto_arr
                            new_row["Contribuciones Trim."] = contrib
                            new_row["Gastos Comunes Mensuales"] = gastos_com
                            new_row["Mantención Anual (CLP)"] = mantencion
                            new_row["Plusvalía Esperada (%)"] = plusvalia
                            edited_rows.append(new_row)

                    if st.button("➕ Añadir Propiedad Manual", key=f"add_prop_{rut}"):
                        empty_row = {c: 0.0 if "UF" in c or "CLP" in c or "%" in c else "" for c in df_display.columns}
                        empty_row["N°"] = len(edited_rows) + 1
                        edited_rows.append(empty_row)
                        st.session_state[k_prop] = pd.DataFrame(edited_rows)
                        st.rerun()

                    edited_propiedades = pd.DataFrame(edited_rows) if edited_rows else df_display

                    # --- CÁLCULO DE MÉTRICAS INMOBILIARIAS EN VIVO ---
                    from src.osint.indicadores import get_uf_today
                    uf_hoy = get_uf_today()
        
                    def recalc_metrics(df):
                        df = df.copy()
                        for col in ["Rentabilidad S/Deuda (Cap Rate %)", "Retorno C/Deuda (ROE %)", "Flujo Caja Anual (CLP)", "Retorno Total (%)", "Dividendo (CLP)"]:
                            if col not in df.columns:
                                df[col] = 0.0
                    
                        for idx, row in df.iterrows():
                            try:
                                vc_clp = safe_float(row.get('Valor Com. (UF)')) * uf_hoy
                                arr = safe_float(row.get('Monto Arriendo'))
                                con = safe_float(row.get('Contribuciones Trim.')) * 4
                                gas = safe_float(row.get('Gastos Comunes Mensuales')) * 12
                                man = safe_float(row.get('Mantención Anual (CLP)'))
                                div_uf = safe_float(row.get('Dividendo'))
                                div_clp = div_uf * uf_hoy
                                deu_uf = safe_float(row.get('Saldo Actual (UF)'))
                                deu_clp = deu_uf * uf_hoy
                                plu = safe_float(row.get('Plusvalía Esperada (%)'))
                    
                                ingreso_anual = (arr * 12) - con - gas - man
                                cap_rate = (ingreso_anual / vc_clp * 100) if vc_clp > 0 else 0.0
                    
                                patrimonio = vc_clp - deu_clp
                                roe = ((ingreso_anual - (div_clp * 12)) / patrimonio * 100) if patrimonio > 0 else 0.0
                    
                                flujo = ingreso_anual - (div_clp * 12)
                                retorno_total = (roe if row.get('Deuda Hipotecaria', False) and deu_clp > 0 else cap_rate) + plu
                    
                                df.at[idx, 'Dividendo (CLP)'] = div_clp
                                df.at[idx, 'Rentabilidad S/Deuda (Cap Rate %)'] = cap_rate
                                df.at[idx, 'Retorno C/Deuda (ROE %)'] = roe
                                df.at[idx, 'Flujo Caja Anual (CLP)'] = flujo
                                df.at[idx, 'Retorno Total (%)'] = retorno_total
                            except Exception as e:
                                pass
                        return df
            
                    edited_propiedades = recalc_metrics(edited_propiedades)
        
                    # Si las métricas calculadas difieren de session_state, actualizar para reflejarlas en la UI
                    # Solo comparamos las columnas de métricas para evitar reruns infinitos
                    metric_cols = ["Rentabilidad S/Deuda (Cap Rate %)", "Retorno C/Deuda (ROE %)", "Flujo Caja Anual (CLP)", "Retorno Total (%)", "Dividendo (CLP)"]
                    for col in metric_cols:
                        if col not in st.session_state[k_prop].columns:
                            st.session_state[k_prop][col] = 0.0
                
                    needs_rerun = False
                    for col in metric_cols:
                        if not edited_propiedades[col].equals(st.session_state[k_prop][col]):
                            needs_rerun = True
                            break
                
                    if needs_rerun:
                        st.session_state[k_prop] = edited_propiedades
                        st.rerun()

            with st.expander("🚗 (3.5) Inventario Adicional (Vehículos, Colecciones y Otros)"):
                st.session_state[f"omit_{rut}_inventario"] = st.checkbox("Omitir sección", value=st.session_state.get(f"omit_{rut}_inventario", False), key=f"cb_omit_{rut}_inventario")
                if st.session_state[f"omit_{rut}_inventario"]:
                    st.info("⚠️ La sección de Inventario Adicional fue omitida intencionalmente.")
                else:
                    st.info("ℹ️ Registro de Vehículos, Colecciones, Obras de Arte y otros activos físicos con impacto patrimonial/sucesorio.")
                    
                    k_inv_add = f"df_inv_add_{rut}"
                    
                    with st.container(border=True):
                        st.markdown("#### 📥 Carga Dinámica desde Excel")
                        from src.utils.excel_inventory_generator import generar_excel_inventario_adicional_sucesion
                        excel_bytes = generar_excel_inventario_adicional_sucesion(prospect.nombre if ('prospect' in locals() and prospect and prospect.nombre) else "Cliente")
                        st.download_button(
                            label="1️⃣ Descargar Plantilla Excel (Inventario y Sucesión)",
                            data=excel_bytes,
                            file_name=f"Inventario_Adicional_{rut.replace('-', '_')}.xlsx",
                            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                        )
                        
                        uploaded_inv_file = st.file_uploader("2️⃣ Subir Excel Completado", type=["xlsx"], key=f"up_inv_add_{rut}")
                        if uploaded_inv_file:
                            if st.button("Procesar Inventario Excel", key=f"btn_proc_inv_{rut}", type="primary"):
                                try:
                                    df_uploaded = pd.read_excel(uploaded_inv_file, skiprows=3)
                                    if not df_uploaded.empty and len(df_uploaded.columns) >= 5:
                                        df_uploaded = df_uploaded.iloc[:, :5]
                                        df_uploaded.columns = ["Categoría", "Descripción", "Valor Comercial ($)", "Deuda Asociada ($)", "Observaciones (Sucesión)"]
                                        # Quitar ejemplos
                                        df_uploaded = df_uploaded[~df_uploaded["Descripción"].astype(str).str.contains("Volvo XC90|Pintores Chilenos|Billetera Fría Ledger", na=False, case=False)]
                                        df_uploaded = df_uploaded.dropna(subset=["Categoría", "Descripción"], how="all")
                                        
                                        df_uploaded["Valor Comercial ($)"] = pd.to_numeric(df_uploaded["Valor Comercial ($)"], errors='coerce').fillna(0.0)
                                        df_uploaded["Deuda Asociada ($)"] = pd.to_numeric(df_uploaded["Deuda Asociada ($)"], errors='coerce').fillna(0.0)
                                        
                                        if not df_uploaded.empty:
                                            if k_inv_add in st.session_state and not st.session_state[k_inv_add].empty:
                                                st.session_state[k_inv_add] = pd.concat([st.session_state[k_inv_add], df_uploaded], ignore_index=True)
                                            else:
                                                st.session_state[k_inv_add] = df_uploaded
                                            st.success(f"Se importaron {len(df_uploaded)} registros correctamente.")
                                            st.rerun()
                                        else:
                                            st.warning("El archivo no contenía datos válidos nuevos, solo ejemplos o filas vacías.")
                                except Exception as e:
                                    st.error(f"Error procesando Excel: {str(e)}")
                    
                    if k_inv_add not in st.session_state:
                        # Load from DB
                        local_db = SessionLocal()
                        clean_rut_search = rut.replace(".", "").replace("-", "").strip()
                        local_prospect = local_db.query(Prospect).filter(Prospect.rut.contains(clean_rut_search) | (Prospect.rut == rut)).first()
                        db_inv = []
                        if local_prospect:
                            db_inv = local_db.query(ClientInventory).filter(ClientInventory.prospect_id == local_prospect.id).all()
                        local_db.close()
                        if db_inv:
                            df_inv_add = pd.DataFrame([{
                                "Categoría": i.categoria,
                                "Descripción": i.descripcion,
                                "Valor Comercial ($)": i.valor_comercial,
                                "Deuda Asociada ($)": i.deuda_asociada,
                                "Observaciones (Sucesión)": i.observaciones
                            } for i in db_inv])
                        else:
                            df_inv_add = pd.DataFrame(columns=[
                                "Categoría", "Descripción", "Valor Comercial ($)", "Deuda Asociada ($)", "Observaciones (Sucesión)"
                            ])
                        st.session_state[k_inv_add] = df_inv_add

                    edited_inv_add = st.data_editor(
                        st.session_state[k_inv_add],
                        num_rows="dynamic",
                        column_config={
                            "Categoría": st.column_config.SelectboxColumn("Categoría", options=["Vehículos", "Arte/Joyas", "Colecciones", "Otro"], required=True),
                            "Valor Comercial ($)": st.column_config.NumberColumn(format="$ %d"),
                            "Deuda Asociada ($)": st.column_config.NumberColumn(format="$ %d")
                        },
                        width="stretch",
                        key=f"editor_inv_add_{rut}"
                    )
                    
                    if not edited_inv_add.equals(st.session_state[k_inv_add]):
                        st.session_state[k_inv_add] = edited_inv_add
                        # We don't force a rerun here unless we need to calculate totals, but let's do it on Save.

            with st.expander("🛡️ (4) Auditoría Patrimonial de Seguros (CMF)"):
                st.session_state[f"omit_{rut}_seguros"] = st.checkbox("Omitir sección", value=st.session_state.get(f"omit_{rut}_seguros", False), key=f"cb_omit_{rut}_seguros")
                if st.session_state[f"omit_{rut}_seguros"]:
                    st.info("⚠️ La sección de Seguros fue omitida intencionalmente.")
                else:
                    st.info("ℹ️ Auditoría 'Zero-Touch': Sube el Certificado CMF para extraer pólizas vigentes, calcular descalces y generar alertas comerciales automáticamente.")
        
                    with st.container(border=True):
                        st.markdown("#### 📥 Carga Automática (Certificado CMF)")
                        render_manual_button("manual_cmf_seguros.pdf", "📄 Descargar Manual CMF (Seguros)")
                        cmf_file = st.file_uploader("Subir PDF 'Conoce Tu Seguro' de la CMF", type=["pdf"], key=f"cmf_file_{rut}")
                        
                        if cmf_file:
                            if st.button("Procesar y Auditar Pólizas", type="primary", key=f"btn_audit_{rut}"):
                                with st.spinner("Extrayendo pólizas y calculando brechas..."):
                                    try:
                                        from src.osint.parser_cmf_pdf import parse_cmf_insurance_pdf
                                        df_cmf, no_responden = parse_cmf_insurance_pdf(cmf_file.getvalue())
                                        if not df_cmf.empty:
                                            nuevas_polizas = []
                                            existing_polizas = st.session_state[k_poliza]['N° Póliza'].tolist() if 'N° Póliza' in st.session_state[k_poliza].columns else []
                                            for _, row in df_cmf.iterrows():
                                                if str(row['numero_poliza']) not in existing_polizas:
                                                    nuevas_polizas.append({
                                                        "Aseguradora": row['compania'],
                                                        "Asegurado": row['asegurado'],
                                                        "Contratante": row['contratante'],
                                                        "Tipo": row['tipo_seguro'],
                                                        "N° Póliza": row['numero_poliza'],
                                                        "Colectivo / Individual": row['colectivo_individual'],
                                                        "Alias / Patente": "",
                                                        "Monto (UF)": 0.0,
                                                        "Prima": 0.0,
                                                        "Medio de Pago": "",
                                                        "Coberturas": row.get('coberturas', ''),
                                                        "Análisis IA": ""
                                                    })
                                
                                            if nuevas_polizas:
                                                st.session_state[k_poliza] = pd.concat([st.session_state[k_poliza], pd.DataFrame(nuevas_polizas)], ignore_index=True)
                                                st.session_state[f"{rut}_f_seguros"] = datetime.date.today()
                                    
                                            if no_responden:
                                                import datetime as dt_module
                                                alerta = f"\n🚨 CMF Alerta ({(dt_module.datetime.now()).strftime('%d-%m-%Y')}): Las siguientes compañías NO respondieron la consulta, verificar con el cliente: {', '.join(no_responden)}."
                                                if "CMF Alerta" not in st.session_state[k_nota]:
                                                    st.session_state[k_nota] = (st.session_state[k_nota] + alerta).strip()
                                        
                                            st.success(f"{len(nuevas_polizas)} pólizas procesadas. Revisa la tabla inferior.")
                                        else:
                                            st.warning("No se encontraron pólizas vigentes en el documento.")
                                    except Exception as e:
                                        st.error(f"Error al procesar el archivo PDF: {str(e)}")
                                        
                    from src.osint.indicadores import get_uf_today
                    uf_val = get_uf_today()
                    deuda_total_clp = 0.0
                    local_db = SessionLocal()
                    try:
                        clean_rut_search = rut.replace(".", "").replace("-", "").strip()
                        prospect_obj = local_db.query(Prospect).filter(Prospect.rut.contains(clean_rut_search) | (Prospect.rut == rut)).first()
                        if prospect_obj:
                            deuda_total_clp += sum(d.monto_actual for d in prospect_obj.debts)
                            for prop in prospect_obj.properties:
                                deuda_total_clp += prop.deuda_hipotecaria
                    finally:
                        local_db.close()
                        
                    deuda_total_uf = deuda_total_clp / uf_val if uf_val > 0 else 0.0
                    
                    current_polizas = st.session_state[k_poliza].copy()
                    
                    if not current_polizas.empty:
                        alertas = []
                        cobertura_total_uf = 0.0
                        for _, row in current_polizas.iterrows():
                            tipo = str(row.get("Tipo", "")).lower()
                            monto = float(row.get("Monto (UF)") or 0.0)
                            contratante = str(row.get("Contratante", "")).lower()
                            
                            if "vida" in tipo or "desgravamen" in tipo:
                                cobertura_total_uf += monto
                                
                            is_captive = any(b in contratante for b in ["banco", "cencosud", "falabella", "ripley", "cmr", "banchile", "scotiabank", "itau", "bci", "santander", "estado"])
                            
                            if is_captive and ("vida" in tipo or "desgravamen" in tipo):
                                alertas.append("🟡 Cautiva: Acreedor")
                            elif "vida" in tipo:
                                if monto < 1000:
                                    alertas.append("🔴 Brecha Sucesoria")
                                else:
                                    alertas.append("🟢 Cobertura Ok")
                            elif "desgravamen" in tipo:
                                if monto == 0:
                                    alertas.append("🟡 Falta Monto")
                                elif monto >= deuda_total_uf and deuda_total_uf > 0:
                                    alertas.append("🟢 Hipotecaria Ok")
                                else:
                                    alertas.append("🔴 Descalce Hipotecario")
                            else:
                                alertas.append("⚪ Otro")
                                
                        current_polizas["Estado/Alerta Comercial"] = alertas
                        brecha_patrimonial = max(0, deuda_total_uf - cobertura_total_uf)
                        
                        st.markdown("### 📊 Auditoría y Descalce Patrimonial")
                        c1, c2, c3 = st.columns(3)
                        c1.metric("Pasivos Totales (Deuda)", f"{deuda_total_uf:,.0f} UF")
                        c2.metric("Cobertura de Vida/Desgravamen", f"{cobertura_total_uf:,.0f} UF")
                        c3.metric("Brecha Patrimonial (Descalce)", f"{brecha_patrimonial:,.0f} UF", delta=f"-{brecha_patrimonial:,.0f} UF" if brecha_patrimonial > 0 else "0 UF", delta_color="inverse")
                        
                        st.markdown("#### 📑 Tabla Ejecutiva Clasificada")
                        
                        all_cols = list(current_polizas.columns)
                        if "Estado/Alerta Comercial" in all_cols:
                            all_cols.remove("Estado/Alerta Comercial")
                        tipo_idx = all_cols.index("Tipo") if "Tipo" in all_cols else 2
                        all_cols.insert(tipo_idx + 1, "Estado/Alerta Comercial")
                        
                        current_polizas = current_polizas[all_cols]
                        
                        edited_polizas = st.data_editor(
                            current_polizas,
                            num_rows="dynamic",
                            disabled=["Estado/Alerta Comercial", "Análisis IA"],
                            width="stretch",
                            key=f"editor_polizas_{rut}"
                        )
                        
                        if not edited_polizas.drop(columns=["Estado/Alerta Comercial"], errors='ignore').equals(st.session_state[k_poliza]):
                            st.session_state[k_poliza] = edited_polizas.drop(columns=["Estado/Alerta Comercial"], errors='ignore')
                            st.rerun()
                            
                        if st.button("🤖 Generar Análisis IA Comercial (Todas las pólizas)", type="primary"):
                            with st.spinner("Analizando cláusulas técnicas con IA (esto tomará unos segundos)..."):
                                from src.intelligence.insurance_analyzer import InsurancePolicyAnalyst
                                analyst = InsurancePolicyAnalyst()
                                df_copy = st.session_state[k_poliza].copy()
                    
                                for idx, row in df_copy.iterrows():
                                    cob = str(row.get("Coberturas", ""))
                                    if cob and len(cob) > 10 and not str(row.get("Análisis IA", "")).startswith("- **"):
                                        res = analyst.analyze_cmf_coberturas(str(row.get("Tipo", "")), cob)
                                        df_copy.at[idx, "Análisis IA"] = res
                    
                                st.session_state[k_poliza] = df_copy
                                st.success("¡Análisis IA completado! Revisa la columna de 'Análisis IA' para el diagnóstico.")
                                st.rerun()
                    else:
                        edited_polizas = st.session_state[k_poliza]
                        st.info("Sube el certificado CMF para generar la Tabla Ejecutiva de forma automática.")

            with st.expander("💳 (5) Mapa de Deudas (CMF)"):
                st.session_state[f"omit_{rut}_deudas"] = st.checkbox("Omitir sección", value=st.session_state.get(f"omit_{rut}_deudas", False), key=f"cb_omit_{rut}_deudas")
                if st.session_state[f"omit_{rut}_deudas"]:
                    st.info(" La seccin de Deudas fue omitida intencionalmente.")
                else:
                    st.info("ℹ️ Consolidación de deudas del sistema financiero, cargas financieras y morosidades.")
                    with st.expander("📥 Importar Informe de Deudas CMF (CSV / Excel)", expanded=False):
                        st.info("Sube el archivo CSV o Excel del Informe de Deudas de la CMF ('Conoce tu deuda').")
                        render_manual_button("manual_cmf_deudas.pdf", "📄 Descargar Manual CMF (Deudas)")
                        cmf_csv_file = st.file_uploader("Subir Informe Deudas CMF (CSV/Excel)", type=["csv", "xls", "xlsx"], key=f"cmf_deuda_{rut}")
                        if cmf_csv_file:
                            if st.button("Procesar Deudas", type="primary"):
                                with st.spinner("Procesando deudas..."):
                                    import sys
                                    import importlib
                                    import src.osint.parser_cmf_deudas
                                    importlib.reload(src.osint.parser_cmf_deudas)
                                    from src.osint.parser_cmf_deudas import parse_cmf_deudas_csv
                                    df_deudas = parse_cmf_deudas_csv(cmf_csv_file.getvalue(), filename=cmf_csv_file.name)
                        
                                    if not df_deudas.empty:
                                        # Asegurar columnas base en k_debt si estaba vacío
                                        expected_cols = ["Institucion", "Tipo_Credito", "Monto Original", "Monto Actual", "Carga Financiera", "Otorgamiento", "Vencimiento", "Mora", "Observaciones"]
                                        if st.session_state[k_debt].empty:
                                            st.session_state[k_debt] = pd.DataFrame(columns=expected_cols)

                                        st.session_state[k_debt] = pd.concat([st.session_state[k_debt], df_deudas], ignore_index=True)
                                        # Forzar columnas correctas y limpiar basura residual
                                        valid_cols = [c for c in expected_cols if c in st.session_state[k_debt].columns]
                                        st.session_state[k_debt] = st.session_state[k_debt][valid_cols]
                                        # Eliminar filas vacías o con Institucion vacía
                                        mask = st.session_state[k_debt]["Institucion"].notna() & (st.session_state[k_debt]["Institucion"] != "") & (st.session_state[k_debt]["Institucion"] != "None")
                                        st.session_state[k_debt] = st.session_state[k_debt][mask]
                                        # Conservar observaciones previas para las deudas actualizadas
                                        subset_cols = ["Institucion", "Tipo_Credito", "Monto Original", "Otorgamiento"]
                                        st.session_state[k_debt]["Observaciones"] = st.session_state[k_debt].groupby(subset_cols)["Observaciones"].ffill()
                                        # Eliminar duplicados para evitar duplicación futura al reimportar
                                        st.session_state[k_debt].drop_duplicates(subset=subset_cols, keep='last', inplace=True)
                                        st.session_state[k_debt].reset_index(drop=True, inplace=True)
                                        st.success(f"{len(df_deudas)} deudas procesadas exitosamente.")
                                        if f"editor_deudas_{rut}" in st.session_state:
                                            del st.session_state[f"editor_deudas_{rut}"]
                                        st.session_state[f"{rut}_f_deudas"] = datetime.date.today()
                                        st.rerun()
                                    else:
                                        st.warning("No se encontraron deudas en el archivo subido.")

                    edited_deudas = st.data_editor(
                        st.session_state[k_debt],
                        num_rows="dynamic",
                        width="stretch",
                        key=f"editor_deudas_{rut}",
                        column_config={
                            "Institucion": st.column_config.TextColumn("Institución"),
                            "Tipo_Credito": st.column_config.TextColumn("Tipo Crédito"),
                            "Monto Original": st.column_config.NumberColumn(format="$ %,d"),
                            "Monto Actual": st.column_config.NumberColumn(format="$ %,d"),
                            "Carga Financiera": st.column_config.NumberColumn(format="$ %,d"),
                            "Mora": st.column_config.NumberColumn(format="$ %,d"),
                            "Observaciones": st.column_config.TextColumn("Observaciones / Propiedad", width="large")
                        }
                    )

            with st.expander("💳 (5.5) Egresos, Deducciones y Flujo Recurrente"):
                st.info("ℹ️ Egresos regulares anualizados y beneficios tributarios (Gastos y Retenciones).")
                
                col_g1, col_g2 = st.columns(2)
                with col_g1:
                    v_gastos = st.number_input(
                        "Gastos Recurrentes (Costo Vida Familiar) Anualizado",
                        min_value=0.0,
                        value=float(st.session_state.get(f"{rut}_gastos_recurrentes", 0.0)),
                        format="%.0f",
                        key=f"ui_{rut}_gastos"
                    )
                    st.session_state[f"{rut}_gastos_recurrentes"] = v_gastos
                    
                    v_reten = st.number_input(
                        "Retenciones 2da Categoría Anual (CLP)",
                        min_value=0.0,
                        value=float(st.session_state.get(f"{rut}_retenciones_2da_cat", 0.0)),
                        format="%.0f",
                        key=f"ui_{rut}_reten"
                    )
                    st.session_state[f"{rut}_retenciones_2da_cat"] = v_reten
                    
                with col_g2:
                    v_hipo = st.number_input(
                        "Intereses Hipotecarios (Art. 55 bis LIR) Anual (CLP)",
                        min_value=0.0,
                        value=float(st.session_state.get(f"{rut}_intereses_hipotecario", 0.0)),
                        format="%.0f",
                        key=f"ui_{rut}_hipo"
                    )
                    st.session_state[f"{rut}_intereses_hipotecario"] = v_hipo
                    
                    v_edu = st.number_input(
                        "Gastos en Educación (Art. 55 ter) Anual (CLP)",
                        min_value=0.0,
                        value=float(st.session_state.get(f"{rut}_gastos_educacion", 0.0)),
                        format="%.0f",
                        key=f"ui_{rut}_edu"
                    )
                    st.session_state[f"{rut}_gastos_educacion"] = v_edu
                
                gasto_mensual = v_gastos / 12 if v_gastos > 0 else 0
                st.metric("Gasto Mensual Estimado", f"$ {gasto_mensual:,.0f}".replace(",", "."))

            with st.expander("📈 (6) Inversiones Consolidadas"):
                st.session_state[f"omit_{rut}_inversiones"] = st.checkbox("Omitir sección", value=st.session_state.get(f"omit_{rut}_inversiones", False), key=f"cb_omit_{rut}_inversiones")
                if st.session_state[f"omit_{rut}_inversiones"]:
                    st.info("⚠️ La sección de Inversiones fue omitida intencionalmente.")
                else:
                    st.info("ℹ️ Consolidación de portafolios de inversión, AFP y otros activos.")
                    
                    with st.expander("📥 Importar Cartolas de Inversión y AFP", expanded=False):
                        st.info("Sube múltiples cartolas de AFP, Fondos Mutuos o Inversiones.")
                        inv_files = st.file_uploader("Subir archivos (PDF/Excel)", type=["pdf", "xlsx", "xls", "csv"], accept_multiple_files=True, key=f"inv_files_{rut}")
                        if inv_files:
                            if st.button("Procesar Cartolas con IA", type="primary"):
                                with st.spinner("Analizando cartolas con Inteligencia Artificial (Gemini)..."):
                                    file_bytes_list = [f.read() for f in inv_files]
                                    file_names = [f.name for f in inv_files]
                                    try:
                                        import importlib
                                        import src.osint.parser_inversiones
                                        importlib.reload(src.osint.parser_inversiones)
                                        from src.osint.parser_inversiones import parse_investment_files
                                        
                                        df_extracted = parse_investment_files(file_bytes_list, file_names)
                                        if not df_extracted.empty:
                                            st.session_state[k_inv] = pd.concat([st.session_state[k_inv], df_extracted], ignore_index=True)
                                            st.success(f"✅ Se extrajeron {len(df_extracted)} posiciones correctamente.")
                                        else:
                                            st.error("No se encontraron posiciones o hubo un error en la extracción.")
                                    except Exception as e:
                                        st.error(f"Error procesando cartolas: {e}")
                    
                    st.markdown("##### Portafolio de Inversiones")
                    edited_inv = st.data_editor(
                        st.session_state[k_inv],
                        num_rows="dynamic",
                        width="stretch",
                        key=f"editor_inversiones_{rut}",
                        column_config={
                            "Fecha de Corte": st.column_config.TextColumn("Fecha de Corte", help="YYYY-MM-DD"),
                            "Institucion": st.column_config.TextColumn("Institución", width="medium"),
                            "Activo": st.column_config.TextColumn(width="large"),
                            "Tipo": st.column_config.SelectboxColumn(
                                "Tipo",
                                options=["Cotización Obligatoria", "APV-A", "APV-B", "APV con Póliza", "Depósito Convenido (DC-R)", "Depósito Convenido (DC-L)", "Cuenta 2", "Fondo Mutuo", "Acciones", "Depósito a Plazo", "Otro"]
                            ),
                            "Clase de Activo": st.column_config.SelectboxColumn(
                                "Clase de Activo",
                                options=["Renta Variable", "Renta Fija", "Activos Alternativos", "Caja/Liquidez", "Otro"]
                            ),
                            "Geografia": st.column_config.SelectboxColumn(
                                "Geografía",
                                options=["Chile", "Estados Unidos (USA)", "Mercados Desarrollados (Ex-USA)", "Mercados Emergentes", "Global", "Otro"]
                            ),
                            "Monto": st.column_config.NumberColumn("Monto Original", format="$ %,d"),
                            "Moneda": st.column_config.SelectboxColumn("Moneda", options=["CLP", "USD", "UF", "EUR"]),
                            "Monto CLP": st.column_config.NumberColumn("Monto (CLP)", format="$ %,d"),
                            "Régimen": st.column_config.SelectboxColumn(
                                "Régimen Tributario",
                                options=["Régimen General", "107 LIR", "54 Bis", "APV Régimen A", "APV Régimen B", "Exento", "Otro"]
                            )
                        }
                    )
                    
                    if not edited_inv.empty:
                        st.markdown("##### 📈 Panel Analítico de Inversiones (WealthTech)")
                        df_plot = edited_inv.copy()
                        df_plot["Monto CLP"] = pd.to_numeric(df_plot["Monto CLP"], errors='coerce').fillna(0)
                        df_plot = df_plot[df_plot["Monto CLP"] > 0]
                        
                        if not df_plot.empty:
                            # 1. Filtro Temporal y Snapshot Vigente
                            fechas_disponibles = sorted([f for f in df_plot["Fecha de Corte"].unique() if str(f).strip() not in ["", "nan", "None"]], reverse=True)
                            
                            if fechas_disponibles:
                                opciones_fecha = ["Último Corte Disponible"] + fechas_disponibles
                                selected_corte_str = st.selectbox("Seleccione el corte temporal a analizar:", opciones_fecha, key=f"corte_{rut}")
                                
                                if selected_corte_str == "Último Corte Disponible":
                                    corte_actual = fechas_disponibles[0]
                                else:
                                    corte_actual = selected_corte_str
                                
                                df_snapshot = df_plot[df_plot["Fecha de Corte"] == corte_actual].copy()
                            else:
                                st.info("No hay fechas de corte registradas. Se asume que todas las posiciones son actuales.")
                                df_snapshot = df_plot.copy()
                                corte_actual = "Actual"
                                
                            # 4. Métricas Clave C-Level (KPI Cards)
                            total_actual = df_snapshot["Monto CLP"].sum()
                            
                            # Calculate Exposures
                            rv_total = df_snapshot[df_snapshot["Clase de Activo"] == "Renta Variable"]["Monto CLP"].sum()
                            rf_total = df_snapshot[df_snapshot["Clase de Activo"] == "Renta Fija"]["Monto CLP"].sum()
                            pct_rv = (rv_total / total_actual * 100) if total_actual > 0 else 0
                            pct_rf = (rf_total / total_actual * 100) if total_actual > 0 else 0
                            
                            chile_total = df_snapshot[df_snapshot["Geografia"].isin(["Chile", "Nacional"])]["Monto CLP"].sum()
                            offshore_total = total_actual - chile_total
                            pct_chile = (chile_total / total_actual * 100) if total_actual > 0 else 0
                            pct_offshore = (offshore_total / total_actual * 100) if total_actual > 0 else 0
                            
                            # Rendimiento Histórico (if >= 2 dates)
                            rentabilidad_abs = 0.0
                            rentabilidad_pct = 0.0
                            if len(fechas_disponibles) >= 2:
                                primer_corte = fechas_disponibles[-1]
                                total_inicial = df_plot[df_plot["Fecha de Corte"] == primer_corte]["Monto CLP"].sum()
                                if total_inicial > 0:
                                    rentabilidad_abs = total_actual - total_inicial
                                    rentabilidad_pct = (rentabilidad_abs / total_inicial) * 100
                            
                            m1, m2, m3, m4 = st.columns(4)
                            with m1:
                                st.metric("Patrimonio Financiero", f"$ {total_actual:,.0f}".replace(",", "."))
                            with m2:
                                st.metric("Exposición RV / RF", f"{pct_rv:.1f}% / {pct_rf:.1f}%")
                            with m3:
                                st.metric("Offshore / Local", f"{pct_offshore:.1f}% / {pct_chile:.1f}%")
                            with m4:
                                if len(fechas_disponibles) >= 2:
                                    st.metric("Rentabilidad Acumulada", f"$ {rentabilidad_abs:,.0f}".replace(",", "."), f"{rentabilidad_pct:.2f}%")
                                else:
                                    st.metric("Rentabilidad Acumulada", "N/A", "Línea base")
                                    
                            # 2. Dashboard de Distribución Multi-Dimensional
                            st.markdown(f"###### Asset Allocation (Corte: {corte_actual})")
                            c1, c2, c3 = st.columns(3)
                            
                            # Validar que los campos existan para evitar errores si vienen vacíos
                            df_snapshot.loc[:, "Clase de Activo"] = df_snapshot["Clase de Activo"].fillna("No Clasificado").replace("", "No Clasificado")
                            df_snapshot.loc[:, "Geografia"] = df_snapshot["Geografia"].fillna("No Clasificada").replace("", "No Clasificada")
                            df_snapshot.loc[:, "Régimen"] = df_snapshot["Régimen"].fillna("No Clasificado").replace("", "No Clasificado")
                            df_snapshot.loc[:, "Moneda"] = df_snapshot["Moneda"].fillna("Desconocida").replace("", "Desconocida")
                            
                            with c1:
                                fig_clase = px.pie(df_snapshot, values="Monto CLP", names="Clase de Activo", title="Clase de Activo", hole=0.4, color_discrete_sequence=px.colors.sequential.Teal)
                                fig_clase.update_traces(textposition='inside', textinfo='percent+label')
                                st.plotly_chart(fig_clase, width="stretch", use_container_width=True)
                            with c2:
                                fig_geo = px.pie(df_snapshot, values="Monto CLP", names="Geografia", title="Geografía", hole=0.4, color_discrete_sequence=px.colors.sequential.Burg)
                                fig_geo.update_traces(textposition='inside', textinfo='percent+label')
                                st.plotly_chart(fig_geo, width="stretch", use_container_width=True)
                            with c3:
                                df_snapshot["Moneda_Regimen"] = df_snapshot["Moneda"].astype(str) + " - " + df_snapshot["Régimen"].astype(str)
                                fig_moneda = px.pie(df_snapshot, values="Monto CLP", names="Moneda_Regimen", title="Moneda y Régimen", hole=0.4)
                                fig_moneda.update_traces(textposition='inside', textinfo='percent+label')
                                st.plotly_chart(fig_moneda, width="stretch", use_container_width=True)
                                
                            # 3. Gráfico de Evolución Temporal
                            st.markdown("###### Evolución del Patrimonio Financiero")
                            if len(fechas_disponibles) >= 2:
                                # Aggregate totals by date
                                df_evol = df_plot.groupby("Fecha de Corte")["Monto CLP"].sum().reset_index()
                                df_evol = df_evol.sort_values("Fecha de Corte")
                                fig_evol = px.area(df_evol, x="Fecha de Corte", y="Monto CLP", markers=True)
                                fig_evol.update_layout(yaxis_title="Monto Consolidado (CLP)", xaxis_title="Fecha de Corte")
                                st.plotly_chart(fig_evol, width="stretch", use_container_width=True)
                            else:
                                st.info("💡 Línea base registrada. Registre un nuevo hito/corte temporal para habilitar el seguimiento de rentabilidad histórica en formato de gráfico de área.")
                        else:
                            st.info("Ingresa montos válidos en CLP para visualizar la distribución.")

                    

            with st.expander("🎙️ (6.5) Historial de Reuniones (Minutas e Insights)"):
                st.info("ℹ️ Registro histórico de minutas y compromisos procesados por Gemini AI.")
                
                db_minutes = SessionLocal()
                try:
                    clean_rut = rut.replace(".", "").replace("-", "").strip()
                    prospect_minutes = db_minutes.query(Prospect).filter(Prospect.rut.contains(clean_rut) | (Prospect.rut == rut)).first()
                    
                    if prospect_minutes and prospect_minutes.meeting_minutes:
                        for idx, minute in enumerate(prospect_minutes.meeting_minutes):
                            fecha_str = minute.fecha_reunion.strftime('%d/%m/%Y') if minute.fecha_reunion else "Fecha desconocida"
                            with st.container():
                                st.markdown(f"**Reunión {idx+1}: {fecha_str} - {minute.tipo_reunion}**")
                                
                                m_col1, m_col2 = st.columns(2)
                                with m_col1:
                                    st.markdown("##### Resumen Ejecutivo")
                                    st.markdown(minute.resumen_ejecutivo or "Sin resumen")
                                with m_col2:
                                    st.markdown("##### Tareas y Compromisos")
                                    st.markdown(minute.tareas_compromisos or "Sin tareas")
                                
                                with st.expander("Ver Transcripción Completa"):
                                    st.markdown(minute.transcripcion or "Sin transcripción")
                                st.divider()
                    else:
                        st.info("No hay minutas guardadas para este cliente. Utiliza la sección '🎙️ Minutas e Inteligencia de Reuniones' para agregar una.")
                except Exception as e_min:
                    st.error(f"No se pudo cargar el historial de reuniones: {e_min}")
                finally:
                    db_minutes.close()

            with st.expander("🚨 (7) Alertas y Pendientes"):
                st.info("ℹ️ Resumen de notificaciones importantes, fechas de reajuste de arriendo y observaciones de compliance.")
                
                # Check for omitted sections
                if st.session_state.get(f"omit_{rut}_sii"):
                    st.warning("⚠️ La sección de Perfil Tributario (SII) fue omitida intencionalmente.")
                if st.session_state.get(f"omit_{rut}_inmobiliaria"):
                    st.warning("⚠️ La sección de Cartera Inmobiliaria fue omitida intencionalmente.")
                if st.session_state.get(f"omit_{rut}_seguros"):
                    st.warning("⚠️ La sección de Pólizas y Seguros fue omitida intencionalmente.")
                if st.session_state.get(f"omit_{rut}_deudas"):
                    st.warning("⚠️ La sección Mapa de Deudas (CMF) fue omitida intencionalmente.")
                if st.session_state.get(f"omit_{rut}_inversiones"):
                    st.warning("⚠️ La sección de Inversiones Consolidadas fue omitida intencionalmente.")
                
                # Alertas de información faltante
                if missing_herederos:
                    st.warning("⚠️ **Falta información de Herederos:** Sin este dato, no se puede generar el informe detallado de *Sucesión Patrimonial*.")
                if missing_propiedades and not st.session_state.get(f"omit_{rut}_inmobiliaria"):
                    st.warning("⚠️ **Falta información de Propiedades:** No se puede ejecutar la valorización patrimonial ni el *Análisis Inmobiliario / Bienes Raíces*.")
                if missing_polizas and not st.session_state.get(f"omit_{rut}_seguros"):
                    st.info("💡 **Información de Pólizas:** Agregar las pólizas de vida habilitará el análisis de *Estrategia Tributaria Avanzada e Inembargabilidad*.")
                
                if not missing_herederos and not missing_propiedades and not missing_polizas:
                    st.success("✅ **Perfil Completo:** Tienes toda la información necesaria para los análisis avanzados.")

                f_seguros = st.session_state.get(f"{rut}_f_seguros")
                if f_seguros and not st.session_state.get(f"omit_{rut}_seguros"):
                    f_seg_date = f_seguros.date() if hasattr(f_seguros, 'date') else (pd.to_datetime(f_seguros).date() if pd.notna(f_seguros) else None)
                    if f_seg_date:
                        diff = (datetime.date.today() - f_seg_date).days
                        if diff > 180:
                            st.warning("⚠️ **Información de Seguros desactualizada:** Hace más de 6 meses que no se actualizan las pólizas.")

                f_deudas = st.session_state.get(f"{rut}_f_deudas")
                if f_deudas and not st.session_state.get(f"omit_{rut}_deudas"):
                    f_deu_date = f_deudas.date() if hasattr(f_deudas, 'date') else (pd.to_datetime(f_deudas).date() if pd.notna(f_deudas) else None)
                    if f_deu_date:
                        diff = (datetime.date.today() - f_deu_date).days
                        if diff > 90:
                            st.warning("⚠️ **Información de Deudas desactualizada:** Hace más de 3 meses que no se actualiza el mapa de deudas (CMF).")

                st.markdown("##### 🔔 Alertas y Reajustes de Arriendo")
                from src.osint.indicadores import get_uf_today, get_ipc_accumulated
        
                arriendos_activos = edited_propiedades[edited_propiedades["Arrendada"] == True]
                if arriendos_activos.empty:
                    st.info("No hay propiedades marcadas como arrendadas para mostrar alertas.")
                else:
                    uf_hoy = get_uf_today()
                    alertas = []
            
                    for idx, row in arriendos_activos.iterrows():
                        direccion = row.get("Dirección", "") or f"Propiedad {idx+1}"
                        monto = row.get("Monto Arriendo", 0.0)
                        moneda = row.get("Moneda Arriendo", "CLP")
                        fecha_contrato = row.get("Fecha Contrato Arriendo")
                        meses_reajuste = row.get("Meses Reajuste Arriendo", 12)
                
                        if pd.isna(monto) or pd.isna(fecha_contrato) or pd.isna(meses_reajuste):
                            continue
                    
                        fecha_dt = pd.to_datetime(fecha_contrato, errors='coerce')
                        if pd.isna(fecha_dt):
                            continue
                    
                        # Calcular fechas de reajuste
                        now = pd.Timestamp.now()
                        proximo_reajuste = fecha_dt
                        while proximo_reajuste <= now:
                            proximo_reajuste += pd.DateOffset(months=int(meses_reajuste))
                
                        ultimo_reajuste = proximo_reajuste - pd.DateOffset(months=int(meses_reajuste))
                        if ultimo_reajuste < fecha_dt:
                            ultimo_reajuste = fecha_dt
                
                        if moneda == "UF":
                            monto_clp = monto * uf_hoy
                            alertas.append(f"**{direccion}**: Contrato en UF. Valor actual: **${monto_clp:,.0f} CLP** ({monto} UF).")
                        elif moneda == "CLP":
                            # Calcular IPC desde ultimo reajuste
                            ipc_var = get_ipc_accumulated(ultimo_reajuste.strftime('%Y-%m-%d'))
                            nuevo_monto = monto * (1 + (ipc_var/100.0))
                    
                            if (proximo_reajuste - now).days <= 45:
                                st.warning(f"⚠️ **Atención:** {direccion} tiene fecha de reajuste el **{proximo_reajuste.strftime('%d-%m-%Y')}**.")
                                st.write(f"➤ *Información referencial:* La variación del IPC acumulada estrictamente **a la fecha de hoy** (desde {ultimo_reajuste.strftime('%d-%m-%Y')}) es de **{ipc_var:.1f}%**.")
                                st.write("*(Recuerda que el monto exacto a cobrar dependerá de la inflación oficial publicada al cierre del mes anterior a la fecha de cobro).*")
                                st.markdown("---")
                            else:
                                alertas.append(f"**{direccion}**: Próximo reajuste programado para el **{proximo_reajuste.strftime('%d-%m-%Y')}**.")
            
                    for a in alertas:
                        st.write(f"👉 {a}")

                st.markdown("##### 🚨 Panel de Alertas y Observaciones del Sistema")
                st.session_state[k_alerta] = st.text_area("Agrega advertencias, falta de información, o asuntos de compliance:", value=st.session_state[k_alerta], height=100)

            # 🔗 INFO DINÁMICA DE ENTIDADES RELACIONADAS (NUEVO)
            if prospect_temp:
                db_temp = SessionLocal()
                p_full = db_temp.query(Prospect).filter_by(id=prospect_temp.id).first()
                if p_full:
                    related_prospects = p_full.get_related_prospects(db_temp)
                    if related_prospects:
                        st.markdown("---")
                        with st.expander("🔗 (8) Información de Entidades Relacionadas"):
                            st.info("ℹ️ Permite escuchar los audios y leer las notas de los familiares o socios comerciales sin tener que salir de la página del cliente actual, dando una vista panorámica del grupo familiar o económico.")
                            st.caption("Los siguientes datos provienen de empresas o socios vinculados a este perfil.")
                            for rp in related_prospects:
                                if rp.profile:
                                    has_notes = bool(rp.profile.notas_neuroventas)
                                    has_audio = bool(rp.profile.audio_path and os.path.exists(rp.profile.audio_path))
                            
                                    if has_notes or has_audio:
                                        with st.expander(f"📌 {rp.nombre} (RUT: {rp.rut})"):
                                            if has_notes:
                                                st.markdown(f"**Notas:** {rp.profile.notas_neuroventas}")
                                            if has_audio:
                                                st.markdown("**Audio:**")
                                                st.audio(rp.profile.audio_path)
                    db_temp.close()
            
            with st.expander("📄 (9) Generación e Ingesta de Informes 360° y Formularios KYC", expanded=True):
                st.info("ℹ️ Creación automatizada de Informes Ejecutivo 360°, Planificación Sucesoria y Manuales KYC para el cliente.")
                
                # 1. Informe Ejecutivo Total 360°
                st.markdown("#### 📜 Informe Ejecutivo Consolidated 360° & Planificación Sucesoria")
                st.caption("Contiene el mapa integral de activos (propiedades, inversiones, seguros, deudas CMF), cálculo de herencia, exenciones (Cuenta 2 Art. 72, Ley 21.420), extinción por desgravamen y matriz legal por artículo.")
                
                # --- NUEVO: Acuerdo de Confidencialidad (NDA) ---
                st.markdown("##### 🔐 Acuerdo de Confidencialidad (NDA)")
                st.info("Por estándar de la industria MFO, se requiere firmar un NDA antes de emitir informes que contengan la consolidación total del patrimonio familiar.")
                
                nda_path = os.path.join(os.getcwd(), "assets", "docs", "NDA_AltusCore_Estandar.md")
                if os.path.exists(nda_path):
                    with open(nda_path, "r", encoding="utf-8") as f_nda:
                        nda_text = f_nda.read()
                        
                    # Extraer datos reales del cliente
                    db_nda = SessionLocal()
                    clean_rut_nda = rut.replace(".", "").replace("-", "").strip()
                    prospect_nda = db_nda.query(Prospect).filter(Prospect.rut.contains(clean_rut_nda) | (Prospect.rut == rut)).first()
                    
                    c_nombre = prospect_nda.nombre if prospect_nda and prospect_nda.nombre else st.session_state.get("current_client_name", "Cliente MFO")
                    c_rut = prospect_nda.rut if prospect_nda and prospect_nda.rut else rut
                    
                    dir_cliente = st.session_state.get(f"{rut}_direccion", getattr(prospect_nda, "direccion", ""))
                    if not dir_cliente or str(dir_cliente).strip() == "":
                        dir_cliente = "___________________________"
                        
                    db_nda.close()
                    
                    # Reemplazar placeholders para visualización en pantalla
                    nda_text = nda_text.replace("[NOMBRE DEL CLIENTE]", c_nombre)
                    nda_text = nda_text.replace("[RUT DEL CLIENTE]", c_rut)
                    nda_text = nda_text.replace("[Dirección del Cliente]", dir_cliente)
                    nda_text = nda_text.replace("XX.XXX.XXX-X", "78.491.305-8")
                    
                    with st.expander("Ver Plantilla Estándar de NDA (Formato Legal MFO)"):
                        st.markdown(nda_text)
                    
                    # Generar el PDF dinámico con los datos del cliente real
                    import src.utils.pdf_generator
                    import importlib
                    importlib.reload(src.utils.pdf_generator)
                    from src.utils.pdf_generator import generate_nda_pdf
                    pdf_nda_bytes = generate_nda_pdf(cliente_nombre=c_nombre, cliente_rut=c_rut, cliente_direccion=dir_cliente)
                    
                    st.download_button(
                        label="⬇️ Descargar NDA Listo para Firma (PDF)",
                        data=pdf_nda_bytes,
                        file_name=f"NDA_AltusCore_{rut}.pdf",
                        mime="application/pdf",
                        type="secondary"
                    )
                    
                    with st.expander("✉️ Generar Correo para Envío de NDA al Cliente"):
                        st.markdown("**Asunto Sugerido:**")
                        st.code("Acuerdo Marco de Confidencialidad (NDA Institucional) - FV Asesorías e Inversiones SpA", language="text")
                        
                        cuerpo_correo = f"""Estimado/a {c_nombre},

Junto con saludar, y como paso previo para dar inicio formal a nuestros servicios de estructuración patrimonial y análisis financiero (Multi-Family Office), adjunto a este correo el Acuerdo Marco de Confidencialidad y No Divulgación.

Este documento garantiza formalmente que toda la información que nos proporciones será tratada bajo los más estrictos estándares de secreto corporativo y ciberseguridad, resguardando en todo momento tu privacidad.

Para proceder con la firma electrónica del acuerdo (conforme a la Ley N° 19.799), basta con que respondas a este mismo correo indicando "Acepto los términos del NDA adjunto".

Quedo atento a tu respuesta para dar inicio oficial a nuestra fase de recopilación y análisis patrimonial.

Saludos cordiales,
"""
                        st.markdown("**Cuerpo del Correo:** *(Puedes copiarlo con el botón que aparece en la esquina superior derecha del cuadro)*")
                        st.code(cuerpo_correo, language="text")
                        import urllib.parse
                        asunto_enc = urllib.parse.quote("Acuerdo Marco de Confidencialidad (NDA Institucional) - FV Asesorías e Inversiones SpA")
                        cuerpo_enc = urllib.parse.quote(cuerpo_correo)
                        
                        col1, col2 = st.columns(2)
                        with col1:
                            st.link_button("📧 Abrir en Aplicación de Correo (Outlook)", f"mailto:?subject={asunto_enc}&body={cuerpo_enc}", width="stretch")
                        with col2:
                            st.link_button("🌐 Abrir en Gmail Web (Recomendado)", f"https://mail.google.com/mail/?view=cm&fs=1&su={asunto_enc}&body={cuerpo_enc}", width="stretch")
                            
                        st.caption("💡 *Tip: No olvides adjuntar el archivo PDF que descargaste en el botón de arriba.*")
                else:
                    st.warning("El archivo de plantilla NDA no se encuentra.")
                
                nda_firmado = st.checkbox("✅ El cliente ha firmado o aceptado el Acuerdo de Confidencialidad (NDA)", key=f"nda_{rut}")
                
                # --- File Uploader para resguardo digital ---
                if nda_firmado:
                    st.file_uploader("Subir copia digital del NDA firmado (PDF/Docx)", type=["pdf", "docx", "jpg", "png"], key=f"nda_upload_{rut}", help="Sube aquí el documento firmado digitalmente (Ej. DocuSign) o escaneado físicamente. Se almacenará en la bóveda cifrada del cliente.")
                
                if not nda_firmado:
                    st.warning("⚠️ Debes confirmar el NDA para habilitar la descarga del Reporte 360°.")
                
                if pdf_top_bytes:
                    st.download_button(
                        label="📜 Descargar Informe Executive Total 360° (PDF)",
                        data=pdf_top_bytes,
                        file_name=f"Reporte_Consolidado_360_{rut}.pdf",
                        mime="application/pdf",
                        type="primary",
                        width="stretch",
                        key=f"dl_sec9_pdf_{rut}",
                        disabled=not nda_firmado
                    )
                else:
                    st.warning("⚠️ No se pudo generar el informe PDF para este cliente.")

                st.markdown("---")
                st.markdown("#### 📋 Manual de Recopilación y Formularios KYC")
                st.markdown("Envíale un formulario estructurado al cliente solicitando la información faltante específica.")
        
                c_form1, c_form2 = st.columns(2)
                with c_form1:
                    from src.utils.pdf_generator import generate_kyc_manual
                    current_name = st.session_state.get("current_client_name", str(rut))
                    try:
                        pdf_bytes = generate_kyc_manual(current_name)
                    except Exception as e:
                        pdf_bytes = None

                    if pdf_bytes:
                        st.download_button(
                            label="📥 Descargar Manual de Recopilación (PDF)",
                            data=pdf_bytes,
                            file_name=f"Manual_KYC_{rut}.pdf",
                            mime="application/pdf",
                            width="stretch",
                            key=f"dl_kyc_pdf_{rut}"
                        )
                    else:
                        st.button("📥 Manual no disponible", disabled=True, width="stretch")
            
                    # Generar Excel solo con lo que falta
                    req_fields = []
                    req_reasons = []
                    if missing_herederos:
                        req_fields.append("Detalle de Herederos (Parentesco, Nombre, Fecha de Nacimiento)")
                        req_reasons.append("Requerido para la planificación de sucesión y distribución legal eficiente.")
                    if missing_propiedades:
                        req_fields.append("Detalle de Propiedades (ROL, Valor, Deuda Hipotecaria vigente)")
                        req_reasons.append("Necesario para calcular patrimonio neto consolidado y planificar liquidez sucesoria.")
                    if missing_polizas:
                        req_fields.append("Pólizas de Vida o APV (Aseguradora, Montos)")
                        req_reasons.append("Para auditar estructuras inembargables y maximizar beneficios tributarios (Art. 57 LIR, etc).")
                
                    client_name_str = st.session_state.get('current_client_name', 'Cliente')
                    
                    solicitud_tipo = st.radio(
                        "🎯 Selecciona el Enfoque de la Solicitud para el Cliente:",
                        options=["🏛️ Auditoría Patrimonial 360° (KYC General)", "🎯 Aporte Mensual APV & Reliquidación de Impuestos"],
                        key=f"rad_solic_tipo_{rut}"
                    )
                    
                    if "APV" in solicitud_tipo:
                        from src.utils.excel_kyc_generator import generar_excel_apv_reliquidacion
                        from src.utils.kyc_email_generator import generar_comunicacion_apv_reliquidacion
                        
                        val = generar_excel_apv_reliquidacion(client_name=client_name_str)
                        comm = generar_comunicacion_apv_reliquidacion(client_name=client_name_str)
                        file_out_name = f"Formulario_APV_Reliquidacion_{client_name_str.replace(' ', '_')}.xlsx"
                        btn_label = "💾 Descargar Excel APV & Reliquidación para Cliente"
                    else:
                        from src.utils.excel_kyc_generator import generar_excel_kyc_corporativo
                        from src.utils.kyc_email_generator import generar_comunicacion_kyc
                        
                        val = generar_excel_kyc_corporativo(
                            client_name=client_name_str,
                            missing_herederos=missing_herederos,
                            missing_propiedades=missing_propiedades,
                            missing_polizas=missing_polizas
                        )
                        comm = generar_comunicacion_kyc(
                            client_name=client_name_str,
                            missing_herederos=missing_herederos,
                            missing_propiedades=missing_propiedades,
                            missing_polizas=missing_polizas
                        )
                        file_out_name = f"Altus_KYC_{client_name_str.replace(' ', '_')}.xlsx"
                        btn_label = "💾 Descargar Excel KYC Corporativo para Cliente"
                
                    st.download_button(
                        label=btn_label,
                        data=val,
                        file_name=file_out_name,
                        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        width="stretch"
                    )
                    
                    with st.expander("✉️ Ver y Copiar Texto de Correo (Sin Asteriscos para Outlook) & WhatsApp", expanded=False):
                        st.markdown(f"**Asunto Sugerido:** `{comm['asunto']}`")
                        st.markdown("##### 📩 Texto del Correo Electrónico (Listo para pegar en Outlook):")
                        st.code(comm['cuerpo_email'], language="text")
                        
                        import urllib.parse
                        asunto_enc = urllib.parse.quote(comm['asunto'])
                        cuerpo_enc = urllib.parse.quote(comm['cuerpo_email'])
                        st.link_button("📧 Abrir en Outlook / Mail y Enviar", f"mailto:?subject={asunto_enc}&body={cuerpo_enc}", width="stretch")
                        st.caption("💡 *Tip: Asegúrate de adjuntar el Excel KYC descargado arriba.*")

                        st.markdown("##### 📱 Mensaje Corto para WhatsApp:")
                        st.code(comm['mensaje_whatsapp'], language="text")
                
                with c_form2:
                    uploaded_form = st.file_uploader("📤 Subir Excel/PDF completado por el cliente", type=["xlsx", "xls", "pdf"])
                    if uploaded_form:
                        if st.button("Procesar Archivo y Actualizar Base de Datos", width="stretch"):
                            with st.spinner("El Agente IA está extrayendo los datos de las tablas del documento..."):
                                try:
                                    file_bytes = uploaded_form.read()
                                    from src.utils.excel_kyc_parser import parse_excel_kyc_file
                                    extracted = parse_excel_kyc_file(file_bytes)
                                    
                                    # 1. Herederos
                                    if extracted.get("herederos"):
                                        df_h_new = pd.DataFrame(extracted["herederos"])
                                        st.session_state[k_hered] = df_h_new
                                        for k_del in [f"editor_herederos_{rut}", f"editor_herederos_{rut}_v2"]:
                                            if k_del in st.session_state: del st.session_state[k_del]
                                            
                                    # 2. Propiedades
                                    if extracted.get("propiedades"):
                                        df_p_new = pd.DataFrame(extracted["propiedades"])
                                        if k_prop in st.session_state and not st.session_state[k_prop].empty:
                                            st.session_state[k_prop] = pd.concat([st.session_state[k_prop], df_p_new], ignore_index=True)
                                        else:
                                            st.session_state[k_prop] = df_p_new
                                        for k_del in [f"editor_propiedades_{rut}", f"editor_propiedades_{rut}_v2"]:
                                            if k_del in st.session_state: del st.session_state[k_del]
                                            
                                    # 3. Pólizas / APV
                                    if extracted.get("polizas"):
                                        df_pol_new = pd.DataFrame(extracted["polizas"])
                                        if k_poliza in st.session_state and not st.session_state[k_poliza].empty:
                                            st.session_state[k_poliza] = pd.concat([st.session_state[k_poliza], df_pol_new], ignore_index=True)
                                        else:
                                            st.session_state[k_poliza] = df_pol_new
                                        for k_del in [f"editor_polizas_{rut}", f"editor_polizas_{rut}_v2"]:
                                            if k_del in st.session_state: del st.session_state[k_del]
                                            
                                    # 4. Inventario Adicional
                                    if extracted.get("inventarios"):
                                        k_inv = f"inventarios_{rut}"
                                        df_inv_new = pd.DataFrame(extracted["inventarios"])
                                        if k_inv in st.session_state and not st.session_state[k_inv].empty:
                                            st.session_state[k_inv] = pd.concat([st.session_state[k_inv], df_inv_new], ignore_index=True)
                                        else:
                                            st.session_state[k_inv] = df_inv_new
                                        for k_del in [f"editor_inventario_{rut}", f"editor_inventario_{rut}_v2"]:
                                            if k_del in st.session_state: del st.session_state[k_del]
                                            
                                    # 5. Datos Financieros y Tributarios
                                    if extracted.get("datos_financieros"):
                                        dfin = extracted["datos_financieros"]
                                        st.session_state[f"{rut}_gastos_recurrentes"] = dfin.get("gastos_recurrentes", 0.0)
                                        st.session_state[f"{rut}_retenciones_2da_cat"] = dfin.get("retenciones_2da_cat", 0.0)
                                        st.session_state[f"{rut}_intereses_hipotecario"] = dfin.get("intereses_hipotecario", 0.0)
                                        st.session_state[f"{rut}_gastos_educacion"] = dfin.get("gastos_educacion", 0.0)
                                            
                                    h_cnt = len(extracted.get("herederos", []))
                                    p_cnt = len(extracted.get("propiedades", []))
                                    pol_cnt = len(extracted.get("polizas", []))
                                    inv_cnt = len(extracted.get("inventarios", []))
                                    st.success(f"✅ **Extracción IA Exitosa:** Se capturaron **{h_cnt} herederos**, **{p_cnt} propiedades**, **{pol_cnt} pólizas/APV** y **{inv_cnt} bienes del inventario adicional**, además de los gastos y retenciones del Excel.")
                                    st.rerun()
                                except Exception as e_proc:
                                    st.error(f"Error al procesar archivo Excel: {e_proc}")
                        
            st.markdown("---")
            col_save1, col_save2 = st.columns([0.5, 0.5])
            with col_save2:
                if pdf_top_bytes:
                    st.download_button(
                        label="📜 Descargar Reporte Executive Total 360° (PDF)",
                        data=pdf_top_bytes,
                        file_name=f"Reporte_Consolidado_360_{rut}.pdf",
                        mime="application/pdf",
                        width="stretch",
                        key=f"dl_foot_pdf_{rut}"
                    )
            
            with col_save1:
                btn_guardar_click = st.button("💾 Guardar y Actualizar Perfil Integral", type="primary", width="stretch")

            if btn_guardar_click:
                # Sincronizamos la base de datos con las ediciones finales
                if "edited_herederos" in locals():
                    st.session_state[k_hered] = edited_herederos
                if "edited_propiedades" in locals():
                    st.session_state[k_prop] = edited_propiedades
                if "edited_polizas" in locals():
                    st.session_state[k_poliza] = edited_polizas
                if "edited_socios" in locals():
                    st.session_state[k_socios] = edited_socios
                if "edited_repres" in locals():
                    st.session_state[k_repres] = edited_repres
                if "edited_inv" in locals():
                    st.session_state[k_inv] = edited_inv
                if "edited_deudas" in locals():
                    st.session_state[k_debt] = edited_deudas

                # --- 0. GARANTÍA DE CERO PÉRDIDA: RESPALDO FÍSICO EN DISCO LOCAL ---
                nombres_in = str(st.session_state.get(f"{rut}_nombres", "")).strip()
                paterno_in = str(st.session_state.get(f"{rut}_paterno", "")).strip()
                materno_in = str(st.session_state.get(f"{rut}_materno", "")).strip()
                full_name_concat = f"{nombres_in} {paterno_in} {materno_in}".strip()
                while "  " in full_name_concat:
                    full_name_concat = full_name_concat.replace("  ", " ")
                if full_name_concat:
                    st.session_state[f"{rut}_nombre"] = full_name_concat

                backup_payload = {
                    "nombres": nombres_in,
                    "paterno": paterno_in,
                    "materno": materno_in,
                    "nombre": full_name_concat,
                    "telefono": st.session_state.get(f"{rut}_telefono"),
                    "email": st.session_state.get(f"{rut}_email"),
                    "direccion": st.session_state.get(f"{rut}_direccion"),
                    "perfil": st.session_state.get(f"{rut}_perfil"),
                    "objetivo": st.session_state.get(f"{rut}_objetivo"),
                    "estado_prev": st.session_state.get(f"{rut}_estado_prev"),
                    "rv_anios": st.session_state.get(f"{rut}_rv_anios"),
                    "herederos": st.session_state.get(k_hered),
                    "propiedades": st.session_state.get(k_prop),
                    "polizas": st.session_state.get(k_poliza),
                    "deudas": st.session_state.get(k_debt),
                    "sociedades": st.session_state.get(k_comp),
                    "inversiones": st.session_state.get(k_inv),
                    "socios": st.session_state.get(k_socios),
                    "repres": st.session_state.get(k_repres),
                    "nota": st.session_state.get(k_nota)
                }
                saved_backup_file = save_client_backup(rut, backup_payload)
            
                # Obtener el documento legal actual si existe en el uploader
                uploaded_doc_legal = st.session_state.get(f"legal_{rut}")
            
                # --- PERSISTENCIA EN BASE DE DATOS REAL ---
                try:
                    db = SessionLocal()
                    clean_rut_save = rut.replace(".", "").replace("-", "").strip()
                    fmt_rut_save = clean_rut_save[:-1] + "-" + clean_rut_save[-1].upper() if len(clean_rut_save) > 1 else clean_rut_save
                    prospect = db.query(Prospect).filter((Prospect.rut == fmt_rut_save) | (Prospect.rut == clean_rut_save) | (Prospect.rut == rut)).first()
                
                    if prospect:
                        # 1. Perfil Base y Datos Personales
                        if not prospect.profile:
                            nuevo_perfil = ClientProfile(prospect_id=prospect.id)
                            db.add(nuevo_perfil)
                            db.flush()
                            prospect.profile = nuevo_perfil
                            
                        # Actualizar datos de Prospect y Profile
                        if full_name_concat:
                            prospect.nombre = full_name_concat
                        prospect.profile.nombres = nombres_in
                        prospect.profile.apellido_paterno = paterno_in
                        prospect.profile.apellido_materno = materno_in
                        prospect.telefono = st.session_state.get(f"{rut}_telefono", prospect.telefono)
                        prospect.email = st.session_state.get(f"{rut}_email", prospect.email)
                        prospect.direccion = st.session_state.get(f"{rut}_direccion", getattr(prospect, "direccion", ""))
                        
                        prospect.profile.cantidad_herederos = len(st.session_state[k_hered]) if k_hered in st.session_state and not st.session_state.get(k_na) else 0
                        prospect.profile.notas_neuroventas = st.session_state.get(k_nota)
                        prospect.profile.alertas_sistema = st.session_state.get(k_alerta)
                        prospect.profile.tipo_persona = st.session_state.get(k_tipo_persona)
                        prospect.profile.estado_civil = st.session_state.get(f"{rut}_estado_civil", prospect.profile.estado_civil)
                        prospect.profile.regimen_patrimonial = st.session_state.get(f"{rut}_regimen_patrimonial", getattr(prospect.profile, "regimen_patrimonial", "No Informado"))
                        prospect.profile.nivel_riesgo = st.session_state.get(f"{rut}_perfil", prospect.profile.nivel_riesgo)
                        prospect.profile.objetivo_inversion = st.session_state.get(f"{rut}_objetivo", prospect.profile.objetivo_inversion)
                        prospect.estado_previsional = st.session_state.get(f"{rut}_estado_prev", getattr(prospect, "estado_previsional", ""))
                        prospect.periodo_garantizado_rv_meses = safe_int(st.session_state.get(f"{rut}_rv_anios", 0), default=0) * 12
                        
                        try:
                            prospect.gastos_recurrentes = float(st.session_state.get(f"{rut}_gastos_recurrentes", prospect.gastos_recurrentes) or 0.0)
                            prospect.retenciones_2da_cat = float(st.session_state.get(f"{rut}_retenciones_2da_cat", prospect.retenciones_2da_cat) or 0.0)
                            prospect.intereses_hipotecario = float(st.session_state.get(f"{rut}_intereses_hipotecario", prospect.intereses_hipotecario) or 0.0)
                            prospect.gastos_educacion = float(st.session_state.get(f"{rut}_gastos_educacion", prospect.gastos_educacion) or 0.0)
                        except ValueError:
                            pass
                        
                        omit_list = []
                        if st.session_state.get(f"omit_{rut}_sii"): omit_list.append("sii")
                        if st.session_state.get(f"omit_{rut}_inmobiliaria"): omit_list.append("inmobiliaria")
                        if st.session_state.get(f"omit_{rut}_seguros"): omit_list.append("seguros")
                        if st.session_state.get(f"omit_{rut}_deudas"): omit_list.append("deudas")
                        if st.session_state.get(f"omit_{rut}_inversiones"): omit_list.append("inversiones")
                        prospect.profile.secciones_omitidas = json.dumps(omit_list)
                        
                        prospect.profile.fecha_ultima_act_seguros = st.session_state.get(f"{rut}_f_seguros")
                        prospect.profile.fecha_ultima_act_deudas = st.session_state.get(f"{rut}_f_deudas")
                    
                        # Guardar Audio si existe uno nuevo
                        audio_dir = os.path.join("assets", "audio")
                        os.makedirs(audio_dir, exist_ok=True)
                        audio_to_save = None
                        if 'recorded_audio_dp' in locals() and recorded_audio_dp:
                            audio_to_save = recorded_audio_dp
                        elif 'uploaded_audio_dp' in locals() and uploaded_audio_dp:
                            audio_to_save = uploaded_audio_dp
                            
                        if audio_to_save:
                            ext = audio_to_save.name.split('.')[-1] if hasattr(audio_to_save, 'name') and '.' in audio_to_save.name else "wav"
                            safe_rut = str(rut).replace(".", "").replace("-", "_")
                            audio_filename = f"audio_{safe_rut}.{ext}"
                            audio_filepath = os.path.join(audio_dir, audio_filename)
                            with open(audio_filepath, "wb") as f:
                                f.write(audio_to_save.getbuffer())
                            prospect.profile.audio_path = audio_filepath
                    
                        # 2. Herederos (Sincronización total y persistencia)
                        df_hered_to_save = None
                        if "edited_herederos" in locals() and isinstance(edited_herederos, pd.DataFrame):
                            df_hered_to_save = edited_herederos
                            st.session_state[k_hered] = edited_herederos
                        elif k_hered in st.session_state and isinstance(st.session_state[k_hered], pd.DataFrame):
                            df_hered_to_save = st.session_state[k_hered]

                        if df_hered_to_save is not None:
                            db.query(ClientHeir).filter(ClientHeir.prospect_id == prospect.id).delete()
                            if not st.session_state.get(k_na, False):
                                for _, row in df_hered_to_save.iterrows():
                                    fecha_nac = None
                                    if pd.notnull(row.get("Fecha de Nacimiento")):
                                        fecha_nac = row["Fecha de Nacimiento"]
                                
                                    nuevo_heredero = ClientHeir(
                                        prospect_id=prospect.id,
                                        rut=str(row.get("RUT", "") or ""),
                                        relacion=str(row.get("Relación", "") or ""),
                                        nombre=str(row.get("Nombre", "") or ""),
                                        fecha_nacimiento=fecha_nac,
                                        porcentaje_asignacion=safe_float(row.get("% Asignación"), default=0.0),
                                        es_estudiante=bool(row.get("¿Estudiante (18-24 años)?", False))
                                    )
                                    db.add(nuevo_heredero)
                            
                        # 3. Propiedades
                        if "edited_propiedades" in locals():
                            db.query(ClientProperty).filter(ClientProperty.prospect_id == prospect.id).delete()
                            for _, row in edited_propiedades.iterrows():
                                nueva_prop = ClientProperty(
                                    prospect_id=prospect.id,
                                    direccion=str(row.get("Dirección", "") or ""),
                                    comuna=str(row.get("Comuna", "") or ""),
                                    destino=str(row.get("Destino", "") or ""),
                                    fojas=str(row.get("Fojas", "") or ""),
                                    numero=str(row.get("Número", "") or ""),
                                    ano=safe_int(row.get("Año"), default=None),
                                    porcentaje_derecho=safe_float(row.get("% de Derecho"), default=100.0),
                                    avaluo_fiscal=safe_float(row.get("Avalúo Fiscal (CLP)"), default=0.0),
                                    rol=str(row.get("ROL", "") or ""),
                                    valor_comercial_estimado=safe_float(row.get("Valor Com. (UF)"), default=0.0),
                                    deuda_hipotecaria=float(1) if row.get("Deuda Hipotecaria") else 0.0,
                                    hipoteca_institucion=str(row.get("Institución Hipoteca", "") or ""),
                                    hipoteca_monto_inicial=safe_float(row.get("Monto Inicial (UF)"), default=0.0),
                                    hipoteca_saldo_actual=safe_float(row.get("Saldo Actual (UF)"), default=0.0),
                                    hipoteca_fecha_escritura=str(row.get("Fecha Escritura", "")) if pd.notna(row.get("Fecha Escritura")) else "",
                                    hipoteca_valor_tasacion=safe_float(row.get("Tasación (UF)"), default=0.0),
                                    hipoteca_monto_asegurado=safe_float(row.get("Monto Asegurado (UF)"), default=0.0),
                                    hipoteca_tasa_interes=safe_float(row.get("Tasa Interés (%)"), default=0.0),
                                    hipoteca_tipo_tasa=str(row.get("Tipo Tasa", "") or ""),
                                    hipoteca_cuota_actual=safe_int(row.get("Cuota Actual"), default=0),
                                    hipoteca_total_cuotas=safe_int(row.get("Total Cuotas"), default=0),
                                    hipoteca_fecha_ultima_actualizacion=row.get("__fecha_act_cuota"),
                                    dividendo_mensual=safe_float(row.get("Dividendo"), default=0.0),
                                    arriendo_mensual=safe_float(row.get("Monto Arriendo"), default=0.0),
                                    arriendo_moneda=str(row.get("Moneda Arriendo", "CLP") or "CLP"),
                                    arriendo_fecha_contrato=str(row.get("Fecha Contrato Arriendo", "")) if pd.notna(row.get("Fecha Contrato Arriendo")) else "",
                                    arriendo_periodo_reajuste=safe_int(row.get("Meses Reajuste Arriendo"), default=12),
                                    contribuciones_anuales=safe_float(row.get("Contribuciones Trim."), default=0.0) * 4,
                                    gastos_comunes=safe_float(row.get("Gastos Comunes Mensuales"), default=0.0),
                                    gastos_mantencion_anual=safe_float(row.get("Mantención Anual (CLP)"), default=0.0),
                                    plusvalia_esperada_anual=safe_float(row.get("Plusvalía Esperada (%)"), default=0.0),
                                    observaciones=str(row.get("Nombre/Alias", "") or "")
                                )
                                db.add(nueva_prop)
                        
                        # 4. Pólizas (Persistencia garantizada)
                        df_polizas_to_save = None
                        if "edited_polizas" in locals() and isinstance(edited_polizas, pd.DataFrame):
                            df_polizas_to_save = edited_polizas
                            st.session_state[k_poliza] = edited_polizas
                        elif k_poliza in st.session_state and isinstance(st.session_state[k_poliza], pd.DataFrame):
                            df_polizas_to_save = st.session_state[k_poliza]

                        if df_polizas_to_save is not None:
                            db.query(ClientInsurance).filter(ClientInsurance.prospect_id == prospect.id).delete()
                            for _, row in df_polizas_to_save.iterrows():
                                nueva_poliza = ClientInsurance(
                                    prospect_id=prospect.id,
                                    compania=str(row.get("Aseguradora", "") or ""),
                                    asegurado=str(row.get("Asegurado", "") or ""),
                                    contratante=str(row.get("Contratante", "") or ""),
                                    tipo_seguro=str(row.get("Tipo", "") or ""),
                                    numero_poliza=str(row.get("N° Póliza", "") or ""),
                                    colectivo_individual=str(row.get("Colectivo / Individual", "") or ""),
                                    alias_patente=str(row.get("Alias / Patente", "") or ""),
                                    capital_asegurado=safe_float(row.get("Monto (UF)"), default=0.0),
                                    prima_mensual=safe_float(row.get("Prima"), default=0.0),
                                    medio_pago=str(row.get("Medio de Pago", "") or ""),
                                    fecha_contratacion=str(row.get("Fecha Contratación", "") or ""),
                                    es_apv_poliza=bool(row.get("¿APV Póliza?", False)),
                                    coberturas=str(row.get("Coberturas", "") or ""),
                                    analisis_ia=str(row.get("Análisis IA", "") or "")
                                )
                                db.add(nueva_poliza)
                        
                        # 5. Deudas (Persistencia garantizada)
                        df_deudas_to_save = None
                        if "edited_deudas" in locals() and isinstance(edited_deudas, pd.DataFrame):
                            df_deudas_to_save = edited_deudas
                            st.session_state[k_debt] = edited_deudas
                        elif k_debt in st.session_state and isinstance(st.session_state[k_debt], pd.DataFrame):
                            df_deudas_to_save = st.session_state[k_debt]

                        if df_deudas_to_save is not None:
                            db.query(ClientDebt).filter(ClientDebt.prospect_id == prospect.id).delete()
                            for _, row in df_deudas_to_save.iterrows():
                                inst_val = str(row.get("Institucion", "")).strip() if pd.notna(row.get("Institucion")) else ""
                                if not inst_val or inst_val in ["None", "nan", ""]:
                                    continue

                                kwargs = {
                                    "prospect_id": prospect.id,
                                    "institucion": inst_val,
                                    "tipo_credito": str(row.get("Tipo_Credito", "")) if pd.notna(row.get("Tipo_Credito")) and str(row.get("Tipo_Credito")) != "None" else "",
                                    "monto_original": safe_float(row.get("Monto Original")),
                                    "monto_actual": safe_float(row.get("Monto Actual")),
                                    "carga_financiera": safe_float(row.get("Carga Financiera")),
                                    "fecha_otorgamiento": str(row.get("Otorgamiento", "")) if pd.notna(row.get("Otorgamiento")) and str(row.get("Otorgamiento")) not in ["nan", "None"] else "",
                                    "fecha_vencimiento": str(row.get("Vencimiento", "")) if pd.notna(row.get("Vencimiento")) and str(row.get("Vencimiento")) not in ["nan", "None"] else "",
                                    "monto_mora": safe_float(row.get("Mora"))
                                }
                                nueva_deuda = ClientDebt(**kwargs)
                                setattr(nueva_deuda, "observaciones", str(row.get("Observaciones", "")) if pd.notna(row.get("Observaciones")) and str(row.get("Observaciones")) != "None" else "")
                                db.add(nueva_deuda)
                        
                        # 6. Sociedades
                        if "edited_sociedades" in locals():
                            st.session_state[k_comp] = edited_sociedades
                            db.query(ClientCompany).filter(ClientCompany.prospect_id == prospect.id).delete()
                            for _, row in edited_sociedades.iterrows():
                                try:
                                    cap_str = str(row.get("% Capital", "0")).replace("%", "").replace(",", ".").strip()
                                    cap = float(cap_str) if cap_str else 0.0
                                except:
                                    cap = 0.0
                                try:
                                    ut_str = str(row.get("% Utilidades", "0")).replace("%", "").replace(",", ".").strip()
                                    ut = float(ut_str) if ut_str else 0.0
                                except:
                                    ut = 0.0
                                    
                                nueva_sociedad = ClientCompany(
                                    prospect_id=prospect.id,
                                    rut_empresa=str(row.get("RUT Empresa", "")),
                                    razon_social=str(row.get("Razón Social", "")),
                                    fecha_incorporacion=str(row.get("Incorporación", "")),
                                    porcentaje_capital=cap,
                                    porcentaje_utilidades=ut
                                )
                                nueva_sociedad.valor_estimado = float(row.get("Valor Estimado ($)", 0.0))
                                nueva_sociedad.monto_activos_liquidos = float(row.get("Activos Líquidos ($)", 0.0))
                                nueva_sociedad.monto_activos_iliquidos = float(row.get("Activos Ilíquidos ($)", 0.0))
                                nueva_sociedad.posee_bienes_raices = bool(row.get("¿Posee Bienes Raíces?", False))
                                db.add(nueva_sociedad)
                        # 7. Inversiones (Persistencia garantizada)
                        df_inv_to_save = None
                        if "edited_inv" in locals() and isinstance(edited_inv, pd.DataFrame):
                            df_inv_to_save = edited_inv
                            st.session_state[k_inv] = edited_inv
                        elif k_inv in st.session_state and isinstance(st.session_state[k_inv], pd.DataFrame):
                            df_inv_to_save = st.session_state[k_inv]

                        if df_inv_to_save is not None:
                            # Sólo eliminar las fechas de corte que estamos editando para no destruir historia anterior
                            fechas_editadas = set(df_inv_to_save["Fecha de Corte"].dropna().unique())
                            if not fechas_editadas or "" in fechas_editadas:
                                # Si no hay fechas o hay campos vacíos, borramos todo para evitar duplicados del comportamiento anterior
                                db.query(ClientPortfolio).filter(ClientPortfolio.prospect_id == prospect.id).delete()
                            else:
                                for f_corte in fechas_editadas:
                                    db.query(ClientPortfolio).filter(ClientPortfolio.prospect_id == prospect.id, ClientPortfolio.fecha_corte == f_corte).delete()
                            
                            for _, row in df_inv_to_save.iterrows():
                                inst_name = str(row.get("Institucion", "")).strip() if pd.notna(row.get("Institucion")) else ""
                                if not inst_name or inst_name in ["None", "nan", ""]:
                                    continue

                                kwargs = {
                                    "prospect_id": prospect.id,
                                    "institucion": inst_name,
                                    "activo": str(row.get("Activo", "")),
                                    "tipo_activo": str(row.get("Tipo", "")),
                                    "monto_original": safe_float(row.get("Monto")),
                                    "moneda_original": str(row.get("Moneda", "CLP")),
                                    "monto_clp": safe_float(row.get("Monto CLP")),
                                    "fecha_corte": str(row.get("Fecha de Corte", "")) if pd.notna(row.get("Fecha de Corte")) else "",
                                    "clase_activo": str(row.get("Clase de Activo", "")) if pd.notna(row.get("Clase de Activo")) else "",
                                    "geografia": str(row.get("Geografia", "")) if pd.notna(row.get("Geografia")) else "",
                                    "regimen_tributario": str(row.get("Régimen", "")) if pd.notna(row.get("Régimen")) else ""
                                }
                                db.add(ClientPortfolio(**kwargs))

                        # 7.5 Inventario Adicional (Persistencia garantizada)
                        df_inv_add_to_save = None
                        if "edited_inv_add" in locals() and isinstance(edited_inv_add, pd.DataFrame):
                            df_inv_add_to_save = edited_inv_add
                            st.session_state[k_inv_add] = edited_inv_add
                        elif k_inv_add in st.session_state and isinstance(st.session_state[k_inv_add], pd.DataFrame):
                            df_inv_add_to_save = st.session_state[k_inv_add]

                        if df_inv_add_to_save is not None:
                            db.query(ClientInventory).filter(ClientInventory.prospect_id == prospect.id).delete()
                            for _, row in df_inv_add_to_save.iterrows():
                                if pd.notna(row.get("Categoría")) and row.get("Categoría") != "":
                                    db.add(ClientInventory(
                                        prospect_id=prospect.id,
                                        categoria=str(row.get("Categoría", "")),
                                        descripcion=str(row.get("Descripción", "")),
                                        valor_comercial=safe_float(row.get("Valor Comercial ($)")),
                                        deuda_asociada=safe_float(row.get("Deuda Asociada ($)")),
                                        observaciones=str(row.get("Observaciones (Sucesión)", ""))
                                    ))


                        # 7. Datos de Persona Jurídica (Socios y Representantes)
                        if st.session_state.get(k_tipo_persona) == "PJ":
                        
                            prospect.profile.fecha_constitucion = st.session_state[k_fecha_const] if pd.notna(st.session_state[k_fecha_const]) else None
                            prospect.profile.notaria_constitucion = st.session_state[k_notaria]
                            prospect.profile.repertorio_constitucion = st.session_state[k_repertorio]
                            prospect.profile.fecha_ultima_vigencia = st.session_state[k_fecha_vig] if pd.notna(st.session_state[k_fecha_vig]) else None
                        
                            if 'uploaded_doc_legal' in locals() and uploaded_doc_legal:
                                docs_dir = os.path.join("assets", "docs")
                                os.makedirs(docs_dir, exist_ok=True)
                                safe_rut = str(rut).replace(".", "").replace("-", "_")
                                doc_filepaths = []
                                
                                for idx, doc in enumerate(uploaded_doc_legal):
                                    ext = doc.name.split('.')[-1] if hasattr(doc, 'name') and '.' in doc.name else "pdf"
                                    doc_filename = f"legal_{safe_rut}_{idx}.{ext}"
                                    doc_filepath = os.path.join(docs_dir, doc_filename)
                                    with open(doc_filepath, "wb") as f:
                                        f.write(doc.getbuffer())
                                    doc_filepaths.append(doc_filepath)
                                    
                                combined_paths = ";".join(doc_filepaths)
                                prospect.profile.documentos_legales_path = combined_paths
                                st.session_state[k_doc_legal] = combined_paths
                        
                            if "edited_socios" in locals():
                                db.query(CompanyShareholder).filter(CompanyShareholder.prospect_id == prospect.id).delete()
                                for _, row in edited_socios.iterrows():
                                    if pd.notna(row.get("Nombre")):
                                        nuevo_socio = CompanyShareholder(
                                            prospect_id=prospect.id,
                                            rut=row.get("RUT"),
                                            nombre=row.get("Nombre"),
                                            porcentaje_participacion=row.get("% Participación") if pd.notna(row.get("% Participación")) else None,
                                            capital_aportado=row.get("Capital Aportado") if pd.notna(row.get("Capital Aportado")) else None
                                        )
                                        db.add(nuevo_socio)
                        
                            if "edited_repres" in locals():
                                db.query(CompanyRepresentative).filter(CompanyRepresentative.prospect_id == prospect.id).delete()
                                for _, row in edited_repres.iterrows():
                                    if pd.notna(row.get("Nombre")):
                                        nuevo_rep = CompanyRepresentative(
                                            prospect_id=prospect.id,
                                            rut=str(row.get("RUT", "")),
                                            nombre=str(row.get("Nombre", "")),
                                            poderes_restricciones=str(row.get("Poderes y Restricciones", ""))
                                        )
                                        db.add(nuevo_rep)

                        db.commit()
                        try:
                            from src.utils.gcs_sync import upload_db_to_gcs
                            upload_db_to_gcs()
                        except Exception:
                            pass
                            
                        # Limpiar cache del PDF para que se regenere con los datos nuevos
                        keys_to_delete = [k for k in st.session_state.keys() if k.startswith(f"pdf_top_cache_{rut}")]
                        for k in keys_to_delete:
                            del st.session_state[k]
                            
                        st.success("¡Perfil integral guardado exitosamente en la base de datos permanente!")
                except Exception as e:
                    st.error(f"Error guardando en base de datos: {e}")
                finally:
                    if 'db' in locals():
                        db.close()
            
                st.rerun()
            
            st.markdown("---")
            
            # Botón PDF al final de la página
            st.markdown("### 📄 Descarga de Documentos")
            if st.button("📄 Descargar 360 (PDF)", key=f"btn_360_pdf_bottom_{rut}", width="stretch"):
                with st.spinner("Generando PDF..."):
                    from src.web.report_generator_ui import load_client_data_to_session, auto_generate_markdown
                    from src.utils.pdf_generator import generate_reporte_360_from_markdown
                    load_client_data_to_session(rut)
                    texto = auto_generate_markdown({})
                    pdf_bytes = generate_reporte_360_from_markdown(texto, "Reporte Patrimonial 360°")
                    if pdf_bytes:
                        st.session_state[f'dl_pdf_bytes_bottom_{rut}'] = pdf_bytes
                        st.rerun()
            if st.session_state.get(f'dl_pdf_bytes_bottom_{rut}'):
                b = st.session_state[f'dl_pdf_bytes_bottom_{rut}']
                st.download_button("⬇️ Guardar PDF", data=b, file_name=f"Reporte_360_{rut.replace('.','').replace('-','')}.pdf", mime="application/pdf", key=f"dl_btn_pdf_bottom_{rut}", type="primary", width="stretch")

    with tab_presentacion:
        from src.web.components.client_presentation import render_valor_presentation_view
        if "current_client_rut" not in st.session_state or not st.session_state.current_client_rut:
            st.info("💡 Por favor, selecciona un prospecto o cliente en la pestaña **'🔍 Seleccionar Cliente'** para activar el Modo Presentación Ejecutiva.")
        else:
            render_valor_presentation_view(
                st.session_state.current_client_rut, 
                st.session_state.get("current_client_name", "Cliente")
            )

    with tab3:
        st.subheader("🗑️ Auditoría de Prospectos Descartados (OSINT)")
        st.write("Leads descartados durante la ingesta masiva por reglas automáticas. Evalúa y rescata oportunidades que puedan tener patrimonio oculto en sociedades.")
        
        try:
            with engine.connect() as con:
                # Buscar prospectos descartados
                query_descartados = """
                    SELECT id, rut, nombre, origen_info, status_contacto, observaciones 
                    FROM prospects 
                    WHERE status_contacto LIKE 'Descartado%'
                    ORDER BY id DESC
                """
                df_descartados = pd.read_sql(query_descartados, con=con)
                
            if df_descartados.empty:
                st.info("✅ No hay prospectos descartados en este momento.")
            else:
                # Renderizar tarjetas
                for _, row in df_descartados.iterrows():
                    with st.container():
                        st.markdown(f"**Nombre:** {row['nombre']} | **RUT:** {row['rut']}")
                        st.markdown(f"**Origen:** {row.get('origen_info', 'Desconocido')}")
                        
                        # Inferir motivo de descarte
                        obs = str(row.get('observaciones', ''))
                        motivo = obs if obs and obs.strip() != "None" else "Sin motivo explícito. Posible bajo score o teléfono equivocado."
                        if "Teléfono Equivocado" in row['status_contacto']:
                            motivo = "Teléfono Equivocado / Contacto Inválido"
                            
                        st.markdown(f"**Motivo de Descarte:** {motivo}")
                        
                        if st.button("♻️ Rescatar Prospecto", key=f"rescate_{row['id']}"):
                            try:
                                with engine.connect() as con2:
                                    con2.execute(text("UPDATE prospects SET status_contacto = 'Prospecto HNWI' WHERE id = :pid"), {"pid": row['id']})
                                    con2.commit()
                                st.success(f"Prospecto '{row['nombre']}' rescatado con éxito. Ya está de vuelta en el Embudo Patrimonial.")
                                time.sleep(1.5)
                                st.rerun()
                            except Exception as e:
                                st.error(f"Error al rescatar prospecto: {e}")
                        st.markdown("---")
        except Exception as e:
            st.error(f"Error al cargar descartados: {e}")
