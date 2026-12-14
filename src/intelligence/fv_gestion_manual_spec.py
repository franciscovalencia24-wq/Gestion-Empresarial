"""
Especificación Viva del Manual de Usuario — FV Gestión (Control Financiero y Tributario)
========================================================================================
Sincronizada automáticamente contra src/web/company_management_ui.py mediante living_manual_engine.py.
"""

MANUAL_SPEC = {
    "slug": "FV_Gestion",
    "app_name": "FV Gestión — Control Financiero, Socios e Impuestos F29",
    "organization": "FV Asesorías e Inversiones (Uso Privado Francisco & Natalia)",
    "summary": (
        "Plataforma privada de control financiero, facturación, conciliación bancaria BCI, "
        "cuentas corrientes de socios (Francisco & Natalia) y proyección mensual de IVA F29. "
        "Opera sobre su propia base de datos aislada (`fv_gestion_database.db`) con respaldo automático "
        "en Google Cloud Storage y bloqueo optimista transaccional."
    ),
    "architecture_notes": [
        "Aislamiento físico total: `fv_gestion_database.db` contiene exclusivamente `company_financial_movements` y `company_accounts`, 100% separada de CRM/ALTUS.",
        "Motor SQLite en modo WAL (`Write-Ahead Logging`) + sincronización transaccional pre-escritura con Bóveda Google Cloud Storage.",
        "Respaldo Total en 1 clic (`Respaldo Total (.zip)`) con Excel contable de 5 hojas, JSON íntegro y huella SHA-256.",
    ],
    "kpi_methodology": [
        {
            "kpi": "Ingresos Ventas (Neto de NC)",
            "formula": "Suma de Facturas Emitidas (INGRESO) restando Notas de Crédito (Tipo 61 en negativo)",
            "source": "Tabla `company_financial_movements` de la razón social seleccionada",
        },
        {
            "kpi": "Egresos / Gastos Operativos",
            "formula": "Suma de Facturas de Compra y Gastos (EGRESO) neto de Notas de Crédito recibidas",
            "source": "Registro de compras SII, cartolas importadas y carga manual",
        },
        {
            "kpi": "Utilidad Operacional Neta",
            "formula": "Ingresos Ventas (Neto de NC) - Egresos Operativos",
            "source": "Cálculo contable directo sin incluir retiros/préstamos de socios",
        },
        {
            "kpi": "Saldo BCI Conciliado",
            "formula": "Saldo base verificado en cartola BCI + Entradas posteriores - Salidas posteriores",
            "source": "Tabla `company_accounts` + movimientos con fecha posterior al corte BCI",
        },
        {
            "kpi": "IVA Efectivo a Pagar (F29)",
            "formula": "max(0, IVA Débito del mes - IVA Crédito del mes - Remanente mes anterior)",
            "source": "Cuadro mensual F29 con arrastre real de Remanente de Crédito Fiscal",
        },
    ],
    "sections": [
        {
            "tab_title": "🟢 Facturas Emitidas / Ingresos",
            "purpose": "Registrar, editar y conciliar facturas emitidas, boletas y Notas de Crédito (en negativo).",
            "how_to_use": [
                "Filtra por cliente, período o texto libre en el buscador superior.",
                "Edita montos, cuentas o fechas directamente en la tabla y presiona 'Guardar Cambios Ingresos'.",
                "Toda escritura sincroniza automáticamente contra la Bóveda GCS antes de confirmar.",
            ],
            "controls": [
                {"name": "Guardar Cambios Ingresos", "desc": "Persiste ediciones/eliminaciones con bloqueo optimista en Google Cloud Storage."},
            ],
            "tips": "Las Notas de Crédito (Tipo 61) deben quedar en negativo para que el total facturado y el IVA Débito cuadren exacto con el SII.",
        },
        {
            "tab_title": "🔴 Facturas de Compra / Egresos",
            "purpose": "Controlar compras afectas/exentas, gastos operacionales y categorización rápida.",
            "how_to_use": [
                "Sube el archivo CSV de Compras/Ventas del SII desde el panel lateral o usa la pestaña 'Importador Universal' para cartolas bancarias.",
                "Usa la categorización masiva para clasificar gastos recurrentes en 1 clic.",
            ],
            "controls": [
                {"name": "Guardar Cambios Egresos", "desc": "Guarda cambios de la grilla de gastos en fv_gestion_database.db y GCS."},
            ],
            "tips": "Mantener las categorías limpias facilita la exportación directa del Excel de 5 hojas al contador.",
        },
        {
            "tab_title": "🤝 Socios (Francisco & Natalia)",
            "purpose": "Llevar la cuenta corriente transparente de aportes, préstamos y devoluciones entre la empresa y los socios.",
            "how_to_use": [
                "Revisa el saldo neto individual de Francisco y Natalia en el encabezado.",
                "Registra nuevos préstamos o devoluciones desde el formulario lateral o edita la grilla.",
            ],
            "controls": [
                {"name": "Grilla Socios", "desc": "Separa claramente préstamos/aportes de los gastos operacionales de la empresa."},
            ],
        },
        {
            "tab_title": "🏛️ Impuestos F29",
            "purpose": "Proyectar mes a mes Ventas Netas, Compras Netas, IVA Débito, IVA Crédito y Remanente arrastrado.",
            "how_to_use": [
                "Verifica el período tributario antes del día 20 de cada mes.",
                "Compara 'IVA Efectivo a Pagar' y 'Remanente Acum.' contra la propuesta del SII.",
            ],
            "controls": [
                {"name": "Cuadro F29 Mensual", "desc": "Calcula automáticamente el arrastre de Remanente de Crédito Fiscal mes a mes."},
            ],
        },
        {
            "tab_title": "🏦 Cuentas Corrientes",
            "purpose": "Consolidar entradas, salidas y flujo neto por cada cuenta bancaria (BCI, Banco de Chile, Santander).",
            "how_to_use": [
                "Revisa el flujo neto de cada cuenta para cuadrar contra la cartola bancaria real.",
                "Actualiza la fecha y saldo de corte BCI cuando realices conciliación mensual.",
            ],
            "controls": [
                {"name": "Flujo por Cuenta", "desc": "Agrupa ingresos, egresos, préstamos, devoluciones y reembolsos por cuenta."},
            ],
        },
        {
            "tab_title": "📥 Importador Universal",
            "purpose": "Subir cualquier cartola bancaria o planilla Excel/CSV en formato chileno sin peleas de columnas ni separadores.",
            "how_to_use": [
                "Sube un archivo .xlsx o .csv del banco o de tu contador.",
                "Revisa el mapeo automático de columnas (Fecha, Descripción, Cargo/Abono o Monto) y la vista previa.",
                "Haz clic en 'Confirmar e Importar Movimientos' para guardar con sincronización transaccional GCS.",
            ],
            "controls": [
                {"name": "Confirmar e Importar Movimientos", "desc": "Inserta los movimientos normalizados en fv_gestion_database.db y respalda en GCS."},
            ],
            "tips": "Soporta encabezados decorativos en las primeras 20 filas, montos '$ 145.000', fechas 'DD/MM/YYYY' y columnas separadas Cargo/Abono.",
        },
        {
            "tab_title": "📖 Manual",
            "purpose": "Manual Vivo auto-actualizable con leyenda metodológica y descarga PDF A4 en 1 clic.",
            "how_to_use": [
                "Consulta el paso a paso de cualquier pestaña o la fórmula exacta de los KPIs.",
                "Descarga el Manual PDF A4 en 1 clic para referencia rápida de Francisco y Natalia.",
            ],
            "controls": [
                {"name": "Descargar Manual PDF", "desc": "Entrega el manual actualizado en formato A4 en 1 solo clic."},
            ],
        },
    ],
    "changelog": [
        {"date": "2026-12-13", "version": "v2.4", "changes": "SQLite WAL compatible con GCS, botón 1-clic Respaldo Total (.zip), Importador Universal de cartolas chilenas y Manual Vivo AST integrado."},
    ],
}
