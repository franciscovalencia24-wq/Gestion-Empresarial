import pandas as pd
import os
import sys
import re
import logging
from datetime import datetime

sys.path.append(os.getcwd())
from src.database.gestion_connection import GestionSessionLocal as SessionLocal
from src.database.models import CompanyFinancialMovement

logger = logging.getLogger("sii_importer")

# Códigos oficiales DTE del SII Chile:
# 33: Factura Electrónica | 34: Factura No Afecta/Exenta | 43: Liquidación Factura
# 46: Factura de Compra | 56: Nota de Débito Electrónica | 61: Nota de Crédito Electrónica (RESTA)
CREDIT_NOTE_DOC_TYPES = {"61", "60"}  # 61 = NC Electrónica, 60 = NC papel


def auto_categorize_compra(razon_social: str) -> str:
    """Aplica heurísticas a la razón social para deducir la categoría. Por defecto asigna GASTO / COMPRA."""
    if not razon_social:
        return "GASTO / COMPRA"

    razon = str(razon_social).upper()
    if "SUELDO" in razon:
        return "SUELDO"
    if "PREVIRED" in razon:
        return "PREVIRED"
    if "SII" in razon or "IMPUESTO" in razon or "TESORERIA" in razon:
        return "IMPUESTOS F29"
    if "ARRIENDO" in razon:
        return "ARRIENDO"
    if "HONORARIO" in razon or "BOLETA" in razon:
        return "HONORARIOS"

    return "GASTO / COMPRA"


def _parse_sii_number(val) -> float:
    """Convierte montos de CSV del SII (enteros, decimales o strings con puntos/comas) a float seguro."""
    if val is None or pd.isna(val):
        return 0.0
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip().replace("$", "").replace(" ", "")
    if not s or s == "-":
        return 0.0
    # En CSV SII los montos suelen venir como enteros ("143277") o con separador de miles
    if "," in s and "." in s:
        s = s.replace(".", "").replace(",", ".")
    elif "," in s:
        s = s.replace(",", ".")
    elif s.count(".") > 1:
        s = s.replace(".", "")
    try:
        return float(s)
    except ValueError:
        return 0.0


def _extract_doc_type_code(val) -> str:
    """Extrae el código numérico de Tipo Doc SII (ej. 33, 34, 56, 61) desde int/float/string."""
    if val is None or pd.isna(val):
        return ""
    if isinstance(val, (int, float)):
        return str(int(val))
    m = re.search(r"\b(\d{2,3})\b", str(val).strip())
    return m.group(1) if m else str(val).strip()


def process_sii_dataframe(df: pd.DataFrame, company_name: str, filename_context: str = "", db=None):
    """
    Procesa un dataframe parseado de un CSV del SII (Registro de Compras o Ventas RCV)
    y los inserta a SQLite sin duplicar documentos:
    - Respeta el código 'Tipo Doc' del SII:
      * Tipo 61 (Nota de Crédito Electrónica): se registra con montos NEGATIVOS (-Neto, -IVA, -Exento, -Total)
        para anular/rebajar correctamente la factura correspondiente en Ingresos/Egresos, F29 y Caja.
      * Si una Nota de Crédito (Tipo 61) había sido importada antes con signo positivo por error,
        se corrige automáticamente a negativo en lugar de duplicarla.
    - Si se entrega una sesión `db` externa (ej. desde `execute_db_mutation_with_gcs_sync`),
      opera dentro de esa transacción sin cerrarla.
    """
    owns_session = db is None
    if owns_session:
        db = SessionLocal()
    added_count = 0
    updated_nc_count = 0
    skipped_count = 0

    try:
        cols_upper = [str(c).upper() for c in df.columns]

        is_venta = any("RUT CLIENTE" in c for c in cols_upper)
        is_compra = any("RUT PROVEEDOR" in c for c in cols_upper)

        if not is_venta and not is_compra:
            return {
                "status": "error",
                "message": f"El archivo {filename_context} no parece ser un archivo válido del SII (Faltan columnas de RUT Cliente o Proveedor)."
            }

        for idx, row in df.iterrows():
            def get_val(keywords):
                for kw in keywords:
                    for col in df.columns:
                        if kw in str(col).upper():
                            val = row[col]
                            if pd.notna(val) and str(val).strip() != "":
                                return val
                return None

            folio_raw = get_val(["FOLIO"])
            if folio_raw is None or pd.isna(folio_raw) or str(folio_raw).strip() == "":
                continue
            folio_str = str(int(folio_raw)) if isinstance(folio_raw, (int, float)) else str(folio_raw).strip()

            tipo_doc_raw = get_val(["TIPO DOC", "TIPO DOCTO", "TIPO_DOC", "TPO DOC"])
            tipo_doc_code = _extract_doc_type_code(tipo_doc_raw)
            is_credit_note = tipo_doc_code in CREDIT_NOTE_DOC_TYPES or "CREDITO" in str(tipo_doc_raw or "").upper() or "CRÉDITO" in str(tipo_doc_raw or "").upper()

            rut_contraparte = str(get_val(["RUT CLIENTE", "RUT PROVEEDOR"]) or "").strip()
            razon_social = str(get_val(["RAZON SOCIAL", "RAZÓN SOCIAL"]) or "").strip()
            fecha_raw = get_val(["FECHA DOCTO", "FECHA EMISION", "FECHA EMISIÓN"])

            exento_val = abs(_parse_sii_number(get_val(["MONTO EXENTO"])))
            neto_raw_val = get_val(["MONTO NETO"])
            iva_raw_val = get_val(["MONTO IVA RECUPERABLE", "MONTO IVA"])
            total_raw_val = get_val(["MONTO TOTAL"])

            if total_raw_val is None or pd.isna(total_raw_val):
                continue

            total_abs = abs(_parse_sii_number(total_raw_val))
            if total_abs <= 0:
                continue

            neto_abs = abs(_parse_sii_number(neto_raw_val)) if neto_raw_val is not None else 0.0
            iva_abs = abs(_parse_sii_number(iva_raw_val)) if iva_raw_val is not None else 0.0

            # En compras SII a veces IVA viene en "Monto IVA No Recuperable" o "IVA Uso Comun" o queda en 0 si es factura afecta con neto+iva=total
            if iva_abs == 0.0 and neto_abs > 0 and exento_val == 0.0 and total_abs > neto_abs:
                iva_no_rec = abs(_parse_sii_number(get_val(["IVA NO RECUPERABLE", "IVA USO COMUN", "IVA USO COMÚN"])))
                if iva_no_rec > 0:
                    iva_abs = iva_no_rec
                elif abs((total_abs - neto_abs) - round(neto_abs * 0.19)) <= 10:
                    iva_abs = round(total_abs - neto_abs)

            if neto_abs == 0.0 and exento_val == 0.0 and iva_abs == 0.0:
                # Facturas exentas (ej. pasajes aéreos Tipo 34) donde solo viene Monto Total
                exento_val = total_abs

            # Aplicar signo NEGATIVO para Notas de Crédito (Tipo 61)
            sign = -1.0 if is_credit_note else 1.0
            neto_val = sign * neto_abs
            iva_val = sign * iva_abs
            exento_signed = sign * exento_val
            total_val = sign * total_abs

            fecha_dt = None
            periodo_str = ""
            if fecha_raw is not None and pd.notna(fecha_raw):
                f_txt = str(fecha_raw).split(" ")[0].strip()
                for fmt in ("%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d"):
                    try:
                        fecha_dt = datetime.strptime(f_txt, fmt).date()
                        periodo_str = fecha_dt.strftime("%Y-%m")
                        break
                    except Exception:
                        continue

            if not fecha_dt:
                fecha_dt = datetime.today().date()
                periodo_str = fecha_dt.strftime("%Y-%m")

            # Detectar folio de referencia si el CSV lo trae (útil en Notas de Crédito)
            folio_ref_raw = get_val(["FOLIO DOCTO REFERENCIA", "FOLIO REFERENCIA"])
            folio_ref_str = ""
            if folio_ref_raw is not None and pd.notna(folio_ref_raw):
                f_ref_clean = str(int(folio_ref_raw)) if isinstance(folio_ref_raw, (int, float)) else str(folio_ref_raw).strip()
                if f_ref_clean and f_ref_clean != "0":
                    folio_ref_str = f_ref_clean

            if is_venta:
                tipo_mov = "INGRESO"
                cat = "NOTA DE CRÉDITO VENTA" if is_credit_note else "FACTURACION / ABONO"
                doc_prefix = "Nota de Crédito Venta (Tipo 61)" if is_credit_note else (f"Factura Venta (Tipo {tipo_doc_code})" if tipo_doc_code else "Factura Venta")
                concepto = f"{doc_prefix} - {razon_social}"
            else:
                tipo_mov = "EGRESO"
                cat = "NOTA DE CRÉDITO COMPRA" if is_credit_note else auto_categorize_compra(razon_social)
                doc_prefix = "Nota de Crédito Compra (Tipo 61)" if is_credit_note else (f"Factura Compra (Tipo {tipo_doc_code})" if tipo_doc_code else "Factura Compra")
                concepto = f"{doc_prefix} - {razon_social}"

            obs_parts = ["Importado desde SII RCV"]
            if tipo_doc_code:
                obs_parts.append(f"Tipo {tipo_doc_code}")
            if is_credit_note:
                obs_parts.append(f"Anula/Rebaja Folio {folio_ref_str}" if folio_ref_str else "Nota de Crédito (Rebaja)")
            obs_str = " | ".join(obs_parts)

            # REGLA ANTI-DUPLICADOS + AUTO-CORRECCIÓN DE NOTAS DE CRÉDITO MAL IMPORTADAS COMO POSITIVAS
            candidates = db.query(CompanyFinancialMovement).filter(
                CompanyFinancialMovement.empresa == company_name,
                CompanyFinancialMovement.tipo_movimiento == tipo_mov,
                CompanyFinancialMovement.folio_factura == folio_str,
            ).all()

            existe = None
            for cand in candidates:
                same_rut = (not rut_contraparte or not cand.rut_contraparte or cand.rut_contraparte.strip().upper() == rut_contraparte.upper())
                same_abs_amt = abs(abs(float(cand.monto_total or 0.0)) - total_abs) <= 1.0
                if same_rut and same_abs_amt:
                    existe = cand
                    break

            if existe:
                if not existe.rut_contraparte and rut_contraparte:
                    existe.rut_contraparte = rut_contraparte
                # Si era una Nota de Crédito (Tipo 61) previamente importada como POSITIVA, corregirla automáticamente a NEGATIVA
                if is_credit_note and float(existe.monto_total or 0.0) > 0:
                    existe.monto_neto = neto_val
                    existe.monto_iva = iva_val
                    existe.monto_exento = exento_signed
                    existe.monto_total = total_val
                    existe.categoria = cat
                    existe.concepto = concepto
                    existe.observaciones = obs_str
                    updated_nc_count += 1
                else:
                    skipped_count += 1
                continue

            new_mov = CompanyFinancialMovement(
                empresa=company_name,
                tipo_movimiento=tipo_mov,
                categoria=cat,
                fecha=fecha_dt,
                periodo=periodo_str,
                folio_factura=folio_str,
                rut_contraparte=rut_contraparte,
                razon_social=razon_social,
                concepto=concepto,
                monto_neto=neto_val,
                monto_iva=iva_val,
                monto_exento=exento_signed,
                monto_total=total_val,
                cuenta_corriente="CTA. CTE. BCI: FV ASESORIAS",
                observaciones=obs_str
            )
            db.add(new_mov)
            added_count += 1

        if owns_session:
            db.commit()
        else:
            db.flush()
        extra_nc = f", {updated_nc_count} Notas de Crédito corregidas a negativo" if updated_nc_count else ""
        return {
            "status": "success",
            "added": added_count,
            "updated_nc": updated_nc_count,
            "skipped": skipped_count,
            "message": f"{filename_context} procesado: {added_count} nuevos{extra_nc}, {skipped_count} omitidos (duplicados)."
        }

    except Exception as e:
        if owns_session:
            db.rollback()
        logger.error(f"Error procesando dataframe del SII {filename_context}: {e}")
        return {"status": "error", "message": f"Error interno CSV {filename_context}: {str(e)}"}
    finally:
        if owns_session:
            db.close()
