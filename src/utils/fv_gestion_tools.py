"""
Utilidades Exclusivas de Productividad y Respaldo para FV Gestión (fv_gestion_database.db)
==========================================================================================
AISLAMIENTO ESTRICTO: Este módulo JAMÁS se conecta a crm_database.db ni a sistemas de ALTUS.
Incluye:
  1) Respaldo Total en 1 Clic (.zip): Excel Contable 5 hojas + JSON de movimientos/cuentas + Certificado SHA-256.
  2) Importador Universal de Cartolas Bancarias / Planillas Chilenas (Excel multi-hoja / CSV, encabezados sucios,
     separadores ; / , / tab, montos chilenos '$ 145.000', columnas Cargo/Abono o Monto único, fechas DD/MM/YYYY).
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import unicodedata
import zipfile
from datetime import datetime
from typing import Dict, List, Optional, Tuple

import pandas as pd


def _norm_key(s: str) -> str:
    txt = unicodedata.normalize("NFD", str(s or "").strip().lower())
    txt = "".join(ch for ch in txt if unicodedata.category(ch) != "Mn")
    return re.sub(r"[^a-z0-9]+", " ", txt).strip()


def parse_cl_amount(val, default: float = 0.0) -> float:
    """Parsea montos en cualquier formato bancario/tributario chileno ('$ 145.000', '-12.500', '(45.000)', '120,50')."""
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return default
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip()
    if not s or s.lower() in ("nan", "none", "-", "n/d", ""):
        return default
    neg = False
    if s.startswith("(") and s.endswith(")"):
        neg = True
        s = s[1:-1].strip()
    if "-" in s:
        neg = True
    m = re.search(r"\d[\d\.,\s]*", s)
    if not m:
        return default
    num_s = m.group(0).replace(" ", "")
    if "." in num_s and "," in num_s:
        if num_s.rfind(",") > num_s.rfind("."):
            num_s = num_s.replace(".", "").replace(",", ".")
        else:
            num_s = num_s.replace(",", "")
    elif "," in num_s:
        parts = num_s.split(",")
        if len(parts) == 2 and len(parts[1]) == 3:
            num_s = num_s.replace(",", "")
        else:
            num_s = num_s.replace(",", ".")
    elif "." in num_s:
        parts = num_s.split(".")
        if len(parts) > 2 or (len(parts) == 2 and len(parts[1]) == 3):
            num_s = num_s.replace(".", "")
    try:
        out = float(num_s)
        return -abs(out) if neg else out
    except Exception:
        return default


def _safe_iso_ymd(y: int, mo: int, d: int) -> Optional[str]:
    try:
        return datetime(y, mo, d).strftime("%Y-%m-%d")
    except ValueError:
        return None


def parse_cl_date_iso(val) -> str:
    """Normaliza fechas bancarias o SII (DD/MM/YYYY, DD-MM-YYYY, YYYY-MM-DD, '12 dic 2026') a YYYY-MM-DD real."""
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return datetime.today().strftime("%Y-%m-%d")
    if hasattr(val, "strftime"):
        try:
            return val.strftime("%Y-%m-%d")
        except Exception:
            pass
    s = str(val).strip()
    if not s or s.lower() in ("nan", "nat", "none"):
        return datetime.today().strftime("%Y-%m-%d")
    m_iso = re.match(r"^(\d{4})[-/](\d{1,2})[-/](\d{1,2})", s)
    if m_iso:
        ok = _safe_iso_ymd(int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3)))
        if ok:
            return ok
    m_cl = re.match(r"^(\d{1,2})[-/](\d{1,2})[-/](\d{2,4})", s)
    if m_cl:
        d, mo, y = int(m_cl.group(1)), int(m_cl.group(2)), int(m_cl.group(3))
        if y < 100:
            y += 2000
        ok = _safe_iso_ymd(y, mo, d)
        if ok:
            return ok
    meses = {"ene": 1, "feb": 2, "mar": 3, "abr": 4, "may": 5, "jun": 6, "jul": 7, "ago": 8, "sep": 9, "set": 9, "oct": 10, "nov": 11, "dic": 12}
    m_tx = re.search(r"(\d{1,2})\s+(?:de\s+)?([a-zñ]{3,})\s+(?:de\s+)?(\d{4})", _norm_key(s))
    if m_tx and m_tx.group(2)[:3] in meses:
        ok = _safe_iso_ymd(int(m_tx.group(3)), meses[m_tx.group(2)[:3]], int(m_tx.group(1)))
        if ok:
            return ok
    return datetime.today().strftime("%Y-%m-%d")


def list_bank_excel_sheets(file_bytes: bytes, filename: str) -> List[str]:
    if os.path.splitext(str(filename or "").lower())[1] not in (".xlsx", ".xls"):
        return []
    try:
        return list(pd.ExcelFile(io.BytesIO(file_bytes)).sheet_names)
    except Exception:
        return []


def read_any_bank_file(file_bytes: bytes, filename: str, sheet_name: Optional[str] = None) -> Tuple[pd.DataFrame, Dict]:
    """Lee cualquier cartola bancaria o planilla contable (.xlsx, .xls, .csv) saltando filas de encabezado decorativo."""
    ext = os.path.splitext(str(filename or "").lower())[1]
    if ext == ".csv":
        used_enc = "utf-8-sig"
        text = None
        for enc in ("utf-8-sig", "utf-8", "latin-1", "cp1252"):
            try:
                text = file_bytes.decode(enc)
                used_enc = enc
                break
            except Exception:
                continue
        if text is None:
            text = file_bytes.decode("latin-1", errors="ignore")
            used_enc = "latin-1"

        lines_raw = [ln for ln in text.splitlines() if ln.strip()]
        # Detectar separador y saltar filas de encabezado decorativo bancario
        best_sep = ";"
        hdr_idx = 0
        for r_i, ln in enumerate(lines_raw[:25]):
            for sep_cand in (";", ",", "\t", "|"):
                parts = [p.strip() for p in ln.split(sep_cand) if p.strip()]
                text_parts = [p for p in parts if re.search(r"[a-zA-ZáéíóúñÁÉÍÓÚÑ]", p)]
                if len(text_parts) >= 3:
                    best_sep = sep_cand
                    hdr_idx = r_i
                    break
            else:
                continue
            break

        cleaned_csv = "\n".join(lines_raw[hdr_idx:])
        df = pd.read_csv(io.StringIO(cleaned_csv), sep=best_sep, engine="python", dtype=str, on_bad_lines="skip")
        df = df.dropna(how="all").reset_index(drop=True)
        df.columns = [str(c).strip() for c in df.columns]
        return df, {"format": f"CSV ({used_enc}, sep='{best_sep}', encabezados fila {hdr_idx + 1})", "header_row": hdr_idx}

    raw_df = pd.read_excel(io.BytesIO(file_bytes), sheet_name=sheet_name or 0, header=None, dtype=str)
    hdr_row = 0
    for r_i in range(min(20, len(raw_df))):
        non_empty = [str(v).strip() for v in raw_df.iloc[r_i].tolist() if pd.notna(v) and str(v).strip()]
        text_cells = [c for c in non_empty if re.search(r"[a-zA-ZáéíóúñÁÉÍÓÚÑ]", c)]
        if len(text_cells) >= 3:
            hdr_row = r_i
            break
    df = pd.read_excel(io.BytesIO(file_bytes), sheet_name=sheet_name or 0, header=hdr_row, dtype=str)
    df = df.dropna(how="all").reset_index(drop=True)
    df.columns = [str(c).strip() for c in df.columns]
    return df, {"format": f"Excel (hoja '{sheet_name or 0}', encabezados fila {hdr_row + 1})", "header_row": hdr_row}


BANK_SYNONYMS: Dict[str, List[str]] = {
    "fecha": ["fecha", "fecha contable", "fecha transaccion", "fecha docto", "fec", "date"],
    "descripcion": ["descripcion", "glosa", "detalle", "concepto", "movimiento", "observacion", "razon social", "proveedor", "cliente"],
    "contraparte": ["contraparte", "razon social", "proveedor", "cliente", "beneficiario", "destinatario", "nombre"],
    "rut": ["rut", "rut proveedor", "rut cliente", "rut emisor"],
    "documento": ["folio", "nro documento", "numero", "n documento", "documento", "comprobante"],
    "monto": ["monto", "monto total", "total", "valor", "importe"],
    "abono": ["abono", "abonos", "deposito", "haber", "ingreso", "credito", "entrada"],
    "cargo": ["cargo", "cargos", "giro", "debe", "egreso", "debito", "salida"],
    "tipo": ["tipo", "tipo movimiento", "naturaleza"],
    "categoria": ["categoria", "rubro", "cuenta contable", "clasificacion"],
}


def suggest_gestion_column_mapping(columns: List[str]) -> Dict[str, str]:
    norm_cols = {c: _norm_key(c) for c in columns}
    mapping: Dict[str, str] = {}
    used = set()
    for field, syns in BANK_SYNONYMS.items():
        best = ""
        for c, nc in norm_cols.items():
            if c in used:
                continue
            if nc in syns:
                best = c
                break
        if not best:
            for c, nc in norm_cols.items():
                if c in used:
                    continue
                if any(s in nc for s in syns if len(s) >= 3):
                    best = c
                    break
        mapping[field] = best
        if best:
            used.add(best)
    return mapping


def preview_gestion_import_rows(
    df: pd.DataFrame,
    mapping: Dict[str, str],
    default_account: str,
    default_cat: str = "Importación Cartola / Planilla",
    con_iva: bool = False,
) -> List[Dict]:
    """Convierte filas crudas heterogéneas en movimientos normalizados listos para CompanyFinancialMovement."""
    def _cell(row, field: str, default: str = "") -> str:
        col = mapping.get(field) or ""
        if not col or col not in row.index:
            return default
        v = row[col]
        return default if pd.isna(v) else str(v).strip()

    rows: List[Dict] = []
    for _, row in df.iterrows():
        desc = _cell(row, "descripcion")
        contra = _cell(row, "contraparte") or desc[:60]
        if not desc and not contra:
            continue

        abono = abs(parse_cl_amount(_cell(row, "abono"), 0.0)) if mapping.get("abono") else 0.0
        cargo = abs(parse_cl_amount(_cell(row, "cargo"), 0.0)) if mapping.get("cargo") else 0.0
        monto_raw = parse_cl_amount(_cell(row, "monto"), 0.0) if mapping.get("monto") else 0.0

        tipo_raw = _cell(row, "tipo").upper()
        if abono > 0 and cargo == 0:
            tipo, total = "INGRESO", abono
        elif cargo > 0 and abono == 0:
            tipo, total = "EGRESO", cargo
        elif monto_raw != 0:
            if "INGR" in tipo_raw or "VENT" in tipo_raw or "ABON" in tipo_raw:
                tipo, total = "INGRESO", abs(monto_raw)
            elif "EGR" in tipo_raw or "GAST" in tipo_raw or "COMP" in tipo_raw or "CARG" in tipo_raw:
                tipo, total = "EGRESO", abs(monto_raw)
            else:
                tipo = "INGRESO" if monto_raw > 0 else "EGRESO"
                total = abs(monto_raw)
        else:
            continue

        if total <= 0:
            continue

        fecha_iso = parse_cl_date_iso(_cell(row, "fecha"))
        if con_iva:
            neto = round(total / 1.19)
            iva = round(total - neto)
        else:
            neto = round(total)
            iva = 0.0

        rows.append({
            "fecha": fecha_iso,
            "periodo": fecha_iso[:7],
            "tipo": tipo,
            "categoria": _cell(row, "categoria") or default_cat,
            "descripcion": desc or contra,
            "entidad_relacionada": contra or "Sin especificar",
            "rut_entidad": _cell(row, "rut"),
            "nro_documento": _cell(row, "documento"),
            "monto_neto": float(neto),
            "iva": float(iva),
            "monto_total": float(round(total)),
            "cuenta_bancaria": default_account,
        })
    return rows


def build_fv_gestion_backup_zip_bytes(
    empresa_sel: str,
    excel_bytes: bytes,
    df_all: pd.DataFrame,
    accounts_list: List[Dict],
) -> bytes:
    """
    Paquete de Respaldo Total en 1 Clic (.zip) para FV Gestión (sin vendor lock-in):
    Excel Contable 5 hojas + JSON de movimientos + JSON de cuentas + Certificado SHA-256.
    """
    slug = "FV" if "FV" in empresa_sel else "ALTUS"
    mov_records = []
    if df_all is not None and not df_all.empty:
        df_copy = df_all.copy()
        for col in df_copy.columns:
            df_copy[col] = df_copy[col].apply(lambda x: str(x) if hasattr(x, "isoformat") else (None if pd.isna(x) else x))
        mov_records = df_copy.to_dict(orient="records")

    mov_json = json.dumps(mov_records, ensure_ascii=False, indent=2).encode("utf-8")
    acc_json = json.dumps(accounts_list, ensure_ascii=False, indent=2).encode("utf-8")
    digest = hashlib.sha256(mov_json + acc_json).hexdigest()

    cert = (
        f"CERTIFICADO DE RESPALDO TOTAL — FV GESTIÓN\n"
        f"==========================================\n"
        f"Razón Social: {empresa_sel}\n"
        f"Fecha emisión: {datetime.now().strftime('%d/%m/%Y %H:%M:%S')}\n"
        f"Base de datos aislada: fv_gestion_database.db\n"
        f"Movimientos respaldados: {len(mov_records)}\n"
        f"Cuentas bancarias respaldadas: {len(accounts_list)}\n"
        f"Huella de integridad SHA-256: {digest}\n\n"
        f"Incluye Excel contable de 5 hojas + respaldo abierto en JSON (cero cautiverio tecnológico).\n"
    ).encode("utf-8")

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(f"Gestion_{slug}_{datetime.now().strftime('%Y%m%d')}.xlsx", excel_bytes)
        zf.writestr(f"movimientos_{slug.lower()}.json", mov_json)
        zf.writestr(f"cuentas_{slug.lower()}.json", acc_json)
        zf.writestr("CERTIFICADO_RESPALDO_SHA256.txt", cert)
    return buf.getvalue()
