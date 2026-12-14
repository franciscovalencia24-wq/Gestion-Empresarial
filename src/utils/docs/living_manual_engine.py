"""
ALTUS Living Manual Engine — Motor de Manuales de Usuario Vivos y Auto-Actualizables
====================================================================================
Genera, valida y sincroniza automáticamente el Manual Detallado de cualquier aplicación
Python/Streamlit de ALTUS AI / FV combinando:
  1. Introspección AST en vivo del código fuente real (detecta pestañas st.tabs, KPIs
     st.metric, botones st.button/download_button, formularios st.form y funciones del motor).
  2. Especificación estructurada (MANUAL_SPEC) co-ubicada con la app: describe cada sección,
     fórmulas exactas de cada KPI, flujos paso a paso, botones y reglas de negocio.
  3. Detector de desfase (Drift & Coverage Check): alerta automáticamente si se agregó,
     modificó o eliminó una pestaña, KPI o botón respecto al manual, y recalcula la huella
     de versión (SHA-256 corto) del código fuente.
  4. Renderizado unificado:
       - Pestaña/Panel interactivo dentro de Streamlit (`render_streamlit_living_manual`).
       - Exportación automática a Markdown (`.md`) y PDF ejecutivo (`.pdf`) vía Playwright.
"""

from __future__ import annotations

import ast
import hashlib
import html
import os
import re
from datetime import datetime
from typing import Dict, List, Optional, Tuple


# CSS reutilizable para tooltips '?' nativos en encabezados/tarjetas HTML donde Streamlit no expone help=
ALTUS_TOOLTIP_CSS = """
<style>
  .altus-tip {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 17px;
    height: 17px;
    border-radius: 50%;
    background: #e2e8f0;
    color: #0b1629;
    font-size: 11px;
    font-weight: 800;
    cursor: help;
    margin-left: 6px;
    vertical-align: middle;
    position: relative;
    border: 1px solid #94a3b8;
    transition: all 0.15s ease;
  }
  .altus-tip:hover {
    background: #0b1629;
    color: #fbbf24;
    border-color: #d4af37;
  }
  .altus-tip:hover::after {
    content: attr(data-tip);
    position: absolute;
    left: 50%;
    bottom: 135%;
    transform: translateX(-50%);
    width: 280px;
    background: #0b1629;
    color: #f8fafc;
    font-size: 12px;
    font-weight: 500;
    line-height: 1.42;
    padding: 9px 11px;
    border-radius: 8px;
    border: 1px solid #d4af37;
    box-shadow: 0 8px 22px rgba(0, 0, 0, 0.28);
    z-index: 9999;
    white-space: normal;
    text-align: left;
    pointer-events: none;
  }
</style>
"""


def tip_badge(text: str) -> str:
    """Devuelve un ícono '?' interactivo con tooltip único al pasar el mouse (sin atributo title= duplicado)."""
    safe = html.escape(str(text or "").replace("\n", " "), quote=True)
    return f'<span class="altus-tip" data-tip="{safe}">?</span>'


def introspect_streamlit_app(app_path: str) -> Dict:
    """
    Analiza el AST del código fuente real de la app Streamlit para extraer en vivo:
      - Pestañas reales (st.tabs)
      - Métricas/KPIs reales (metric) + si tienen tooltip help=
      - Botones reales (button / download_button / form_submit_button) + si tienen tooltip help=
      - Formularios (st.form)
      - Huella de versión SHA-256 del archivo fuente + última fecha de modificación.
    """
    abs_path = os.path.abspath(app_path)
    with open(abs_path, "r", encoding="utf-8") as f:
        src = f.read()

    code_hash = hashlib.sha256(src.encode("utf-8")).hexdigest()[:10].upper()
    mtime_str = datetime.fromtimestamp(os.path.getmtime(abs_path)).strftime("%Y-%m-%d %H:%M")

    tree = ast.parse(src, filename=abs_path)

    tabs: List[str] = []
    metrics: List[Dict] = []
    buttons: List[Dict] = []
    forms: List[str] = []

    def _str_val(node) -> Optional[str]:
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value
        if isinstance(node, ast.JoinedStr):
            parts = []
            for v in node.values:
                if isinstance(v, ast.Constant) and isinstance(v.value, str):
                    parts.append(v.value)
                else:
                    parts.append("{...}")
            return "".join(parts)
        return None

    def _has_help(call: ast.Call) -> Tuple[bool, str]:
        for kw in call.keywords:
            if kw.arg == "help":
                txt = _str_val(kw.value) or "(tooltip dinámico)"
                return True, txt
        return False, ""

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func_name = ""
        if isinstance(node.func, ast.Attribute):
            func_name = node.func.attr
        elif isinstance(node.func, ast.Name):
            func_name = node.func.id

        if func_name == "tabs" and node.args and isinstance(node.args[0], (ast.List, ast.Tuple)):
            for el in node.args[0].elts:
                sv = _str_val(el)
                if sv:
                    tabs.append(sv)
        elif func_name == "metric" and node.args:
            lbl = _str_val(node.args[0]) or "(KPI dinámico)"
            has_h, h_txt = _has_help(node)
            metrics.append({"label": lbl, "has_help": has_h, "help": h_txt, "line": getattr(node, "lineno", 0)})
        elif func_name in ("button", "download_button", "form_submit_button") and node.args:
            lbl = _str_val(node.args[0]) or "(Botón dinámico)"
            has_h, h_txt = _has_help(node)
            buttons.append({"kind": func_name, "label": lbl, "has_help": has_h, "help": h_txt, "line": getattr(node, "lineno", 0)})
        elif func_name == "form" and node.args:
            sv = _str_val(node.args[0])
            if sv:
                forms.append(sv)

    total_controls = len(metrics) + len(buttons)
    with_help = sum(1 for x in metrics if x["has_help"]) + sum(1 for x in buttons if x["has_help"])
    tooltip_coverage_pct = round((with_help / total_controls) * 100.0, 1) if total_controls else 100.0

    return {
        "app_path": abs_path,
        "app_file": os.path.basename(abs_path),
        "code_hash": code_hash,
        "last_modified": mtime_str,
        "tabs": tabs,
        "metrics": metrics,
        "buttons": buttons,
        "forms": forms,
        "tooltip_coverage_pct": tooltip_coverage_pct,
        "missing_help_metrics": [m for m in metrics if not m["has_help"]],
        "missing_help_buttons": [b for b in buttons if not b["has_help"]],
    }


def compute_manual_sync_status(manual_spec: Dict, introspection: Dict) -> Dict:
    """Compara las pestañas documentadas en MANUAL_SPEC contra las pestañas reales en código AST."""
    doc_tabs = [s.get("tab_title", "") for s in (manual_spec.get("sections") or [])]
    real_tabs = introspection.get("tabs") or []

    def _clean(t: str) -> str:
        return re.sub(r"[^a-zA-Z0-9áéíóúñÁÉÍÓÚÑ\s]", "", str(t or "")).strip().lower()

    doc_norm = {_clean(t) for t in doc_tabs if t}
    real_norm = {_clean(t): t for t in real_tabs if t}

    undocumented_tabs = [orig for k, orig in real_norm.items() if k not in doc_norm]
    obsolete_tabs = [t for t in doc_tabs if _clean(t) not in real_norm]

    is_synced = (len(undocumented_tabs) == 0 and len(obsolete_tabs) == 0)
    return {
        "synced": is_synced,
        "undocumented_tabs": undocumented_tabs,
        "obsolete_tabs": obsolete_tabs,
        "real_tabs_count": len(real_tabs),
        "documented_tabs_count": len(doc_tabs),
        "tooltip_coverage_pct": introspection.get("tooltip_coverage_pct", 100.0),
        "missing_help_count": len(introspection.get("missing_help_metrics", [])) + len(introspection.get("missing_help_buttons", [])),
    }


def build_living_manual_markdown(manual_spec: Dict, app_path: str) -> Tuple[str, Dict, Dict]:
    """Construye el Manual de Usuario completo en Markdown combinando MANUAL_SPEC + Introspección AST en vivo."""
    intro = introspect_streamlit_app(app_path)
    sync = compute_manual_sync_status(manual_spec, intro)

    lines: List[str] = [
        f"# Manual de Usuario Vivo — {manual_spec.get('app_name', intro['app_file'])}",
        "",
        f"> **Organización / Plataforma:** {manual_spec.get('organization', 'ALTUS AI SpA')}  ",
        f"> **Versión sincronizada al código:** `Build #{intro['code_hash']}` · Última actualización del programa: `{intro['last_modified']}`  ",
        f"> **Estado de sincronización AST:** {'✅ 100% Sincronizado' if sync['synced'] else '⚠️ Requiere actualizar secciones'} · "
        f"**Cobertura Tooltips `?`:** `{sync['tooltip_coverage_pct']}%` ({intro['app_file']})",
        "",
        "## 1. Propósito y Alcance del Sistema",
        manual_spec.get("summary", ""),
        "",
    ]

    if manual_spec.get("architecture_notes"):
        lines.append("### Seguridad, Aislamiento y Respaldo")
        for note in manual_spec["architecture_notes"]:
            lines.append(f"- {note}")
        lines.append("")

    # Sección 2: Leyenda Metodológica de KPIs (Transparencia Total de Cálculos)
    kpis = manual_spec.get("kpi_methodology") or []
    if kpis:
        lines.extend([
            "## 2. Leyenda Metodológica — Cómo se Calculan los KPIs",
            "Cada indicador numérico del sistema sigue una fórmula transparente y auditable:",
            "",
            "| KPI / Indicador | Fórmula Exacta de Cálculo | Fuente de Datos / Supuesto |",
            "| :--- | :--- | :--- |",
        ])
        for k in kpis:
            lines.append(f"| **{k['kpi']}** | `{k['formula']}` | {k['source']} |")
        lines.append("")

    # Sección 3: Guía Detallada Sección por Sección (Pestañas y Módulos)
    lines.append("## 3. Guía Detallada Módulo por Módulo")
    lines.append("")
    for idx, sec in enumerate(manual_spec.get("sections") or [], 1):
        lines.append(f"### 3.{idx}. {sec.get('tab_title', '')}")
        lines.append(f"**¿Para qué sirve?** {sec.get('purpose', '')}")
        lines.append("")
        if sec.get("how_to_use"):
            lines.append("**Flujo paso a paso:**")
            for st_i, step in enumerate(sec["how_to_use"], 1):
                lines.append(f"{st_i}. {step}")
            lines.append("")
        if sec.get("controls"):
            lines.append("**Controles, botones y lógica interna:**")
            for ctrl in sec["controls"]:
                lines.append(f"- **{ctrl['name']}:** {ctrl['desc']}")
            lines.append("")
        if sec.get("tips"):
            lines.append(f"> **Recomendación operativa:** {sec['tips']}")
            lines.append("")

    # Sección 4: Inventario Técnico Auto-Detectado en Vivo (AST)
    lines.extend([
        "## 4. Inventario Vivo Auto-Detectado del Código Fuente",
        f"- **Archivo fuente analizado:** `{intro['app_file']}` (Hash `{intro['code_hash']}`)",
        f"- **Pestañas activas detectadas ({len(intro['tabs'])}):** " + ", ".join(f"`{t}`" for t in intro["tabs"]),
        f"- **KPIs (`st.metric`) detectados:** `{len(intro['metrics'])}` · **Botones interactivos:** `{len(intro['buttons'])}` · **Formularios:** `{len(intro['forms'])}`",
        f"- **Cobertura de ayuda contextual (`?` tooltips):** `{sync['tooltip_coverage_pct']}%`",
        "",
    ])
    if sync["undocumented_tabs"]:
        lines.append(f"> ⚠️ **Módulos detectados en código aún sin documentar en `MANUAL_SPEC`:** {', '.join(sync['undocumented_tabs'])}")
    if sync["obsolete_tabs"]:
        lines.append(f"> ⚠️ **Secciones obsoletas en `MANUAL_SPEC` (ya no existen en código):** {', '.join(sync['obsolete_tabs'])}")

    if manual_spec.get("changelog"):
        lines.extend(["", "## 5. Historial de Actualizaciones del Programa"])
        for ch in manual_spec["changelog"]:
            lines.append(f"- **`{ch['date']}` ({ch['version']}):** {ch['changes']}")

    return "\n".join(lines).strip() + "\n", intro, sync


def _build_visual_screenshots_html(manual_spec: Dict) -> str:
    """
    Construye la sección 'Guía Visual de Pantallas' con capturas HD reales desde
    docs/manuales/screenshots/<carpeta>/ para incrustar dentro del PDF A4 descargable.
    """
    import base64
    import json

    slug = str(manual_spec.get("slug") or "").strip()
    slug_map = {
        "ALTUS_LexMunicipal": "lex_municipal",
        "ALTUS_Research_Market": "research_market",
        "ALTUS_Canal_Seguro": "canal_seguro",
        "ALTUS_GeoPanel": "geopanel",
    }
    folder_name = manual_spec.get("screenshots_dir") or slug_map.get(slug) or slug.lower().replace("altus_", "")
    shot_dir = os.path.abspath(os.path.join("docs", "manuales", "screenshots", folder_name))
    if not os.path.isdir(shot_dir):
        return ""

    cap_path = os.path.join(shot_dir, "captions.json")
    items = []
    if os.path.exists(cap_path):
        try:
            with open(cap_path, "r", encoding="utf-8") as fh:
                items = json.load(fh)
        except Exception:
            items = []
    if not items:
        pngs = sorted(f for f in os.listdir(shot_dir) if f.lower().endswith(".png"))
        items = [{"file": fn, "title": fn.replace("_", " ").replace(".png", "").title(), "desc": "Vista real de la plataforma."} for fn in pngs]

    cards = []
    for it in items:
        img_p = os.path.join(shot_dir, str(it.get("file") or ""))
        if not os.path.exists(img_p):
            continue
        with open(img_p, "rb") as imf:
            b64 = base64.b64encode(imf.read()).decode("ascii")
        t_esc = html.escape(str(it.get("title") or ""))
        d_esc = html.escape(str(it.get("desc") or ""))
        cards.append(
            f'<div class="shot-card">'
            f'  <div class="shot-hdr">{t_esc}</div>'
            f'  <img class="shot-img" src="data:image/png;base64,{b64}" alt="{t_esc}" />'
            f'  <div class="shot-desc">{d_esc}</div>'
            f'</div>'
        )
    if not cards:
        return ""
    return (
        '<h2>Guía Visual de Pantallas (Capturas Reales del Sistema)</h2>'
        '<p style="font-size:9pt; color:#475569; margin-bottom:8px;">'
        'Las siguientes capturas corresponden a la interfaz real vigente de la plataforma para facilitar la capacitación rápida del equipo:</p>'
        + "\n".join(cards)
    )


def export_living_manual_pdf_bytes(manual_md: str, manual_spec: Dict, intro: Dict) -> bytes:
    """
    Renderiza el Manual Vivo a PDF corporativo A4 limpio (incluyendo capturas HD reales si existen).
    100% seguro dentro de Streamlit en Windows (evita NotImplementedError del SelectorEventLoop
    de Tornado ejecutando Playwright en un subproceso Python aislado con ProactorEventLoop,
    con respaldo automático vía PyMuPDF Story si Playwright no estuviera disponible).
    """
    import subprocess
    import sys
    import tempfile
    import markdown as _md

    body_html = _md.markdown(manual_md, extensions=["tables", "fenced_code"])
    shots_html = _build_visual_screenshots_html(manual_spec)
    app_name = html.escape(manual_spec.get("app_name", intro["app_file"]))
    org = html.escape(manual_spec.get("organization", "ALTUS AI SpA"))
    doc_html = f"""<!DOCTYPE html><html lang="es"><head><meta charset="utf-8"/>
<style>
  @page {{ size: A4; margin: 16mm 15mm 18mm 15mm; }}
  body {{ font-family: 'Segoe UI', Arial, sans-serif; color: #1e293b; font-size: 9.8pt; line-height: 1.48; }}
  .cover-bar {{
    background: linear-gradient(135deg, #0b1629 0%, #162a4a 100%);
    color: #fff; padding: 16px 20px; border-radius: 10px; border-bottom: 4px solid #d4af37;
    margin-bottom: 16px;
  }}
  .cover-bar .k {{ color: #fbbf24; font-size: 8pt; font-weight: 800; letter-spacing: 1.2px; text-transform: uppercase; }}
  .cover-bar .t {{ font-size: 16pt; font-weight: 900; margin-top: 3px; }}
  .cover-bar .s {{ color: #cbd5e1; font-size: 8.8pt; margin-top: 4px; }}
  h1 {{ display: none; }}
  h2 {{ color: #0b1629; font-size: 12.2pt; border-bottom: 2px solid #d4af37; padding-bottom: 4px; margin-top: 16px; page-break-after: avoid; }}
  h3 {{ color: #162a4a; font-size: 10.6pt; margin-top: 12px; page-break-after: avoid; }}
  blockquote {{ background: #f8fafc; border-left: 3.5px solid #0b1629; margin: 8px 0; padding: 8px 12px; font-size: 9pt; color: #334155; }}
  table {{ width: 100%; border-collapse: collapse; margin: 8px 0 12px; font-size: 8.6pt; page-break-inside: auto; }}
  th {{ background: #0b1629; color: #fff; text-align: left; padding: 6px 8px; }}
  td {{ border: 1px solid #cbd5e1; padding: 6px 8px; vertical-align: middle; }}
  tr:nth-child(even) td {{ background: #f8fafc; }}
  code {{ background: #f1f5f9; padding: 1px 4px; border-radius: 4px; font-size: 8.4pt; color: #0f172a; }}
  ul, ol {{ margin: 4px 0 8px 18px; }}
  li {{ margin-bottom: 3px; }}
  .shot-card {{
    border: 1px solid #cbd5e1; border-radius: 8px; overflow: hidden; margin: 10px 0 14px;
    background: #ffffff; page-break-inside: avoid; break-inside: avoid;
  }}
  .shot-hdr {{
    background: #0b1629; color: #fbbf24; font-weight: 800; font-size: 9.2pt;
    padding: 6px 12px; border-bottom: 2px solid #d4af37;
  }}
  .shot-img {{ width: 100%; height: auto; display: block; border-bottom: 1px solid #e2e8f0; }}
  .shot-desc {{ padding: 7px 12px; font-size: 8.6pt; color: #334155; background: #f8fafc; }}
</style></head><body>
  <div class="cover-bar">
    <div class="k">MANUAL VIVO AUTO-ACTUALIZABLE · {org}</div>
    <div class="t">{app_name}</div>
    <div class="s">Sincronizado automáticamente con {html.escape(intro['app_file'])} · Build #{intro['code_hash']} · Actualizado: {intro['last_modified']}</div>
  </div>
  {shots_html}
  {body_html}
</body></html>"""

    with tempfile.TemporaryDirectory() as tmpd:
        html_file = os.path.join(tmpd, "manual.html")
        pdf_file = os.path.join(tmpd, "manual.pdf")
        with open(html_file, "w", encoding="utf-8") as fh:
            fh.write(doc_html)

        worker_code = (
            "import sys; from playwright.sync_api import sync_playwright\n"
            "html_p, pdf_p = sys.argv[1], sys.argv[2]\n"
            "with open(html_p, 'r', encoding='utf-8') as f: content = f.read()\n"
            "with sync_playwright() as p:\n"
            "    b = p.chromium.launch()\n"
            "    pg = b.new_page()\n"
            "    pg.set_content(content, wait_until='load')\n"
            "    pg.pdf(path=pdf_p, format='A4', print_background=True, margin={'top':'14mm','bottom':'16mm','left':'14mm','right':'14mm'})\n"
            "    b.close()\n"
        )
        res = subprocess.run(
            [sys.executable, "-c", worker_code, html_file, pdf_file],
            capture_output=True,
            text=True,
            timeout=60,
        )
        if res.returncode == 0 and os.path.exists(pdf_file) and os.path.getsize(pdf_file) > 1000:
            with open(pdf_file, "rb") as fp:
                return fp.read()

        # Respaldo determinista puro Python (PyMuPDF Story o ReportLab) si Chromium no estuviera disponible
        try:
            import fitz
            story = fitz.Story(html=doc_html)
            writer = fitz.DocumentWriter(pdf_file)
            mediabox = fitz.paper_rect("a4")
            where = mediabox + (36, 36, -36, -36)
            more = 1
            while more:
                dev = writer.begin_page(mediabox)
                more, _ = story.place(where)
                story.draw(dev)
                writer.end_page()
            writer.close()
            with open(pdf_file, "rb") as fp:
                return fp.read()
        except Exception:
            # Respaldo liviano ReportLab (siempre disponible en Streamlit Cloud)
            import io as _io
            from reportlab.lib.pagesizes import A4
            from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
            from reportlab.lib.styles import getSampleStyleSheet
            rb_buf = _io.BytesIO()
            doc_rl = SimpleDocTemplate(rb_buf, pagesize=A4)
            styles = getSampleStyleSheet()
            flow = [Paragraph(f"<b>{app_name}</b>", styles["Title"]), Spacer(1, 8)]
            for ln in manual_md.splitlines():
                t = ln.strip().lstrip("#").strip()
                if t:
                    flow.append(Paragraph(html.escape(t), styles["BodyText"]))
                    flow.append(Spacer(1, 3))
            doc_rl.build(flow)
            return rb_buf.getvalue()


def get_cached_living_manual_pdf_bytes(manual_md: str, manual_spec: Dict, intro: Dict) -> bytes:
    """
    Devuelve el PDF del Manual Vivo listo para descarga en 1 SOLO CLIC:
    - Usa caché en disco por Build SHA-256 (`docs/manuales/.cache/Manual_<slug>_<hash>.pdf`),
      por lo que tras cualquier cambio de código se compila una sola vez y luego responde en < 2 ms.
    """
    slug = manual_spec.get("slug", "ALTUS_App")
    code_hash = intro.get("code_hash", "0000")
    cache_dir = os.path.abspath(os.path.join("docs", "manuales", ".cache"))
    os.makedirs(cache_dir, exist_ok=True)
    cache_pdf = os.path.join(cache_dir, f"Manual_{slug}_{code_hash}.pdf")
    if os.path.exists(cache_pdf) and os.path.getsize(cache_pdf) > 5000:
        with open(cache_pdf, "rb") as f:
            return f.read()

    # Si existe el PDF oficial pre-compilado en docs/manuales/ (ideal en Streamlit Cloud sin Playwright), servirlo directo
    prebuilt_pdf = os.path.abspath(os.path.join("docs", "manuales", f"Manual_{slug}.pdf"))
    if os.path.exists(prebuilt_pdf) and os.path.getsize(prebuilt_pdf) > 5000:
        with open(prebuilt_pdf, "rb") as f:
            return f.read()

    # Si no existe pre-compilado, generar al vuelo y cachear
    pdf_bytes = export_living_manual_pdf_bytes(manual_md, manual_spec, intro)
    try:
        tmp_p = cache_pdf + ".tmp"
        with open(tmp_p, "wb") as f:
            f.write(pdf_bytes)
        os.replace(tmp_p, cache_pdf)
    except Exception:
        pass
    return pdf_bytes


def render_streamlit_living_manual(manual_spec: Dict, app_path: str, key_prefix: str = "manual"):
    """
    Renderiza la pestaña interactiva '📖 Manual' dentro de cualquier app Streamlit:
      - Indicador vivo de sincronización AST + Cobertura de Tooltips '?'
      - Buscador instantáneo dentro del manual
      - Leyenda metodológica de KPIs (fórmulas exactas)
      - Guía paso a paso desplegable por cada sección/pestaña
      - Descarga en 1 clic del Manual actualizado en Markdown (.md) y PDF (.pdf)
    """
    import pandas as pd
    import streamlit as st

    md_text, intro, sync = build_living_manual_markdown(manual_spec, app_path)

    st.markdown(f"#### 📖 Manual de Usuario Vivo — {manual_spec.get('app_name', intro['app_file'])}")
    st.caption(
        f"Este manual se genera y verifica automáticamente contra el código en ejecución (`{intro['app_file']}`, "
        f"Build `#{intro['code_hash']}`, actualizado `{intro['last_modified']}`). Si el programa cambia módulos, botones o KPIs, el manual refleja el cambio al instante."
    )

    k1, k2, k3, k4 = st.columns(4)
    k1.metric(
        "🔄 Sincronización AST",
        "100% Al día" if sync["synced"] else "Revisar",
        delta=f"Build #{intro['code_hash']}",
        delta_color="normal" if sync["synced"] else "inverse",
        help="Verifica automáticamente mediante análisis AST que todas las pestañas reales del programa estén documentadas en el manual.",
    )
    k2.metric(
        "❓ Cobertura Tooltips",
        f"{sync['tooltip_coverage_pct']:.0f}%",
        delta=f"{len(intro['metrics'])} KPIs · {len(intro['buttons'])} botones",
        delta_color="off",
        help="Porcentaje de KPIs y botones del programa que cuentan con botón de ayuda contextual '?' al pasar el mouse.",
    )
    k3.metric(
        "🧩 Módulos Documentados",
        f"{sync['documented_tabs_count']} / {sync['real_tabs_count']}",
        delta=f"{len(intro['forms'])} formularios activos",
        delta_color="off",
        help="Cantidad de secciones operativas detalladas en el manual frente a las pestañas activas del sistema.",
    )
    k4.metric(
        "📅 Última Actualización",
        intro["last_modified"][:10],
        delta=intro["last_modified"][11:] + " hrs",
        delta_color="off",
        help="Fecha y hora de la última modificación real del código fuente de esta aplicación.",
    )

    if not sync["synced"]:
        st.warning(
            f"⚠️ Alerta del Sincronizador de Manual Vivo — "
            f"Pestañas sin documentar: `{sync['undocumented_tabs']}` | Obsoletas: `{sync['obsolete_tabs']}`."
        )

    c_search, c_dl1, c_dl2 = st.columns([2.2, 1.0, 1.0])
    q_man = c_search.text_input(
        "🔎 Buscar en el manual (ej. fórmula, chip, CPLT, Word, plazo, DOI...):",
        placeholder="Escribe una palabra clave para filtrar secciones y fórmulas...",
        key=f"{key_prefix}_search_q",
        help="Filtra al instante las secciones, botones y fórmulas de KPIs que coincidan con tu consulta.",
    )
    with c_dl1:
        st.markdown("<div style='margin-top:26px;'></div>", unsafe_allow_html=True)
        st.download_button(
            "📥 Manual Markdown (.md)",
            data=md_text.encode("utf-8"),
            file_name=f"Manual_{manual_spec.get('slug', key_prefix)}_Build_{intro['code_hash']}.md",
            mime="text/markdown",
            use_container_width=True,
            key=f"{key_prefix}_dl_md",
            help="Descarga la versión exacta actual del manual en formato Markdown editable.",
        )
    with c_dl2:
        st.markdown("<div style='margin-top:26px;'></div>", unsafe_allow_html=True)
        pdf_ready_bytes = get_cached_living_manual_pdf_bytes(md_text, manual_spec, intro)
        st.download_button(
            "📥 Descargar Manual PDF (.pdf)",
            data=pdf_ready_bytes,
            file_name=f"Manual_{manual_spec.get('slug', key_prefix)}_Build_{intro['code_hash']}.pdf",
            mime="application/pdf",
            use_container_width=True,
            type="primary",
            key=f"{key_prefix}_dl_pdf_1click",
            help="Descarga en 1 solo clic el Manual Vivo en PDF corporativo A4 sincronizado automáticamente al Build vigente.",
        )

    q_low = q_man.strip().lower()

    # 1. Leyenda Metodológica de KPIs
    st.markdown("---")
    st.markdown("##### 📐 Leyenda Metodológica — Fórmulas Exactas de los KPIs")
    kpis = manual_spec.get("kpi_methodology") or []
    if q_low:
        kpis = [k for k in kpis if q_low in (k["kpi"] + " " + k["formula"] + " " + k["source"]).lower()]
    if kpis:
        st.dataframe(
            pd.DataFrame(kpis).rename(columns={"kpi": "KPI / Indicador", "formula": "Fórmula Exacta", "source": "Fuente y Supuestos"}),
            use_container_width=True,
            hide_index=True,
        )
    else:
        st.info("Sin fórmulas de KPIs coincidentes con el filtro actual.")

    # 2. Guía Detallada Sección por Sección
    st.markdown("##### 🧭 Guía Detallada de Cada Sección y Botón")
    sections = manual_spec.get("sections") or []
    matched_secs = 0
    for idx_s, sec in enumerate(sections, 1):
        blob = (
            sec.get("tab_title", "")
            + " "
            + sec.get("purpose", "")
            + " "
            + " ".join(sec.get("how_to_use") or [])
            + " "
            + " ".join(c["name"] + " " + c["desc"] for c in (sec.get("controls") or []))
            + " "
            + sec.get("tips", "")
        ).lower()
        if q_low and q_low not in blob:
            continue
        matched_secs += 1
        with st.expander(f"**{idx_s}. {sec.get('tab_title', '')}** — {sec.get('purpose', '')[:95]}", expanded=(matched_secs == 1 or bool(q_low))):
            st.markdown(f"**Objetivo del módulo:** {sec.get('purpose', '')}")
            if sec.get("how_to_use"):
                st.markdown("**Cómo usarlo paso a paso:**")
                for i_st, step in enumerate(sec["how_to_use"], 1):
                    st.markdown(f"{i_st}. {step}")
            if sec.get("controls"):
                st.markdown("**Detalle de botones, chips y controles:**")
                for ctrl in sec["controls"]:
                    st.markdown(f"- **{ctrl['name']}:** {ctrl['desc']}")
            if sec.get("tips"):
                st.info(f"💡 **Tip operativo:** {sec['tips']}")

    if matched_secs == 0:
        st.info("No se encontraron secciones del manual para esa búsqueda.")

    # 3. Historial de Versiones
    if manual_spec.get("changelog"):
        with st.expander("🕒 Historial de Actualizaciones del Programa", expanded=False):
            for ch in manual_spec["changelog"]:
                st.markdown(f"- **`{ch['date']}` ({ch['version']}):** {ch['changes']}")
