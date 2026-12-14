# Manual de Usuario Vivo — FV Gestión — Control Financiero, Socios e Impuestos F29

> **Organización / Plataforma:** FV Asesorías e Inversiones (Uso Privado Francisco & Natalia)  
> **Versión sincronizada al código:** `Build #082041699E` · Última actualización del programa: `2026-12-13 23:31`  
> **Estado de sincronización AST:** ✅ 100% Sincronizado · **Cobertura Tooltips `?`:** `100.0%` (company_management_ui.py)

## 1. Propósito y Alcance del Sistema
Plataforma privada de control financiero, facturación, conciliación bancaria BCI, cuentas corrientes de socios (Francisco & Natalia) y proyección mensual de IVA F29. Opera sobre su propia base de datos aislada (`fv_gestion_database.db`) con respaldo automático en Google Cloud Storage y bloqueo optimista transaccional.

### Seguridad, Aislamiento y Respaldo
- Aislamiento físico total: `fv_gestion_database.db` contiene exclusivamente `company_financial_movements` y `company_accounts`, 100% separada de CRM/ALTUS.
- Motor SQLite en modo WAL (`Write-Ahead Logging`) + sincronización transaccional pre-escritura con Bóveda Google Cloud Storage.
- Respaldo Total en 1 clic (`Respaldo Total (.zip)`) con Excel contable de 5 hojas, JSON íntegro y huella SHA-256.

## 2. Leyenda Metodológica — Cómo se Calculan los KPIs
Cada indicador numérico del sistema sigue una fórmula transparente y auditable:

| KPI / Indicador | Fórmula Exacta de Cálculo | Fuente de Datos / Supuesto |
| :--- | :--- | :--- |
| **Ingresos Ventas (Neto de NC)** | `Suma de Facturas Emitidas (INGRESO) restando Notas de Crédito (Tipo 61 en negativo)` | Tabla `company_financial_movements` de la razón social seleccionada |
| **Egresos / Gastos Operativos** | `Suma de Facturas de Compra y Gastos (EGRESO) neto de Notas de Crédito recibidas` | Registro de compras SII, cartolas importadas y carga manual |
| **Utilidad Operacional Neta** | `Ingresos Ventas (Neto de NC) - Egresos Operativos` | Cálculo contable directo sin incluir retiros/préstamos de socios |
| **Saldo BCI Conciliado** | `Saldo base verificado en cartola BCI + Entradas posteriores - Salidas posteriores` | Tabla `company_accounts` + movimientos con fecha posterior al corte BCI |
| **IVA Efectivo a Pagar (F29)** | `max(0, IVA Débito del mes - IVA Crédito del mes - Remanente mes anterior)` | Cuadro mensual F29 con arrastre real de Remanente de Crédito Fiscal |

## 3. Guía Detallada Módulo por Módulo

### 3.1. 🟢 Facturas Emitidas / Ingresos
**¿Para qué sirve?** Registrar, editar y conciliar facturas emitidas, boletas y Notas de Crédito (en negativo).

**Flujo paso a paso:**
1. Filtra por cliente, período o texto libre en el buscador superior.
2. Edita montos, cuentas o fechas directamente en la tabla y presiona 'Guardar Cambios Ingresos'.
3. Toda escritura sincroniza automáticamente contra la Bóveda GCS antes de confirmar.

**Controles, botones y lógica interna:**
- **Guardar Cambios Ingresos:** Persiste ediciones/eliminaciones con bloqueo optimista en Google Cloud Storage.

> **Recomendación operativa:** Las Notas de Crédito (Tipo 61) deben quedar en negativo para que el total facturado y el IVA Débito cuadren exacto con el SII.

### 3.2. 🔴 Facturas de Compra / Egresos
**¿Para qué sirve?** Controlar compras afectas/exentas, gastos operacionales y categorización rápida.

**Flujo paso a paso:**
1. Sube el archivo CSV de Compras/Ventas del SII desde el panel lateral o usa la pestaña 'Importador Universal' para cartolas bancarias.
2. Usa la categorización masiva para clasificar gastos recurrentes en 1 clic.

**Controles, botones y lógica interna:**
- **Guardar Cambios Egresos:** Guarda cambios de la grilla de gastos en fv_gestion_database.db y GCS.

> **Recomendación operativa:** Mantener las categorías limpias facilita la exportación directa del Excel de 5 hojas al contador.

### 3.3. 🤝 Socios (Francisco & Natalia)
**¿Para qué sirve?** Llevar la cuenta corriente transparente de aportes, préstamos y devoluciones entre la empresa y los socios.

**Flujo paso a paso:**
1. Revisa el saldo neto individual de Francisco y Natalia en el encabezado.
2. Registra nuevos préstamos o devoluciones desde el formulario lateral o edita la grilla.

**Controles, botones y lógica interna:**
- **Grilla Socios:** Separa claramente préstamos/aportes de los gastos operacionales de la empresa.

### 3.4. 🏛️ Impuestos F29
**¿Para qué sirve?** Proyectar mes a mes Ventas Netas, Compras Netas, IVA Débito, IVA Crédito y Remanente arrastrado.

**Flujo paso a paso:**
1. Verifica el período tributario antes del día 20 de cada mes.
2. Compara 'IVA Efectivo a Pagar' y 'Remanente Acum.' contra la propuesta del SII.

**Controles, botones y lógica interna:**
- **Cuadro F29 Mensual:** Calcula automáticamente el arrastre de Remanente de Crédito Fiscal mes a mes.

### 3.5. 🏦 Cuentas Corrientes
**¿Para qué sirve?** Consolidar entradas, salidas y flujo neto por cada cuenta bancaria (BCI, Banco de Chile, Santander).

**Flujo paso a paso:**
1. Revisa el flujo neto de cada cuenta para cuadrar contra la cartola bancaria real.
2. Actualiza la fecha y saldo de corte BCI cuando realices conciliación mensual.

**Controles, botones y lógica interna:**
- **Flujo por Cuenta:** Agrupa ingresos, egresos, préstamos, devoluciones y reembolsos por cuenta.

### 3.6. 📥 Importador Universal
**¿Para qué sirve?** Subir cualquier cartola bancaria o planilla Excel/CSV en formato chileno sin peleas de columnas ni separadores.

**Flujo paso a paso:**
1. Sube un archivo .xlsx o .csv del banco o de tu contador.
2. Revisa el mapeo automático de columnas (Fecha, Descripción, Cargo/Abono o Monto) y la vista previa.
3. Haz clic en 'Confirmar e Importar Movimientos' para guardar con sincronización transaccional GCS.

**Controles, botones y lógica interna:**
- **Confirmar e Importar Movimientos:** Inserta los movimientos normalizados en fv_gestion_database.db y respalda en GCS.

> **Recomendación operativa:** Soporta encabezados decorativos en las primeras 20 filas, montos '$ 145.000', fechas 'DD/MM/YYYY' y columnas separadas Cargo/Abono.

### 3.7. 📖 Manual
**¿Para qué sirve?** Manual Vivo auto-actualizable con leyenda metodológica y descarga PDF A4 en 1 clic.

**Flujo paso a paso:**
1. Consulta el paso a paso de cualquier pestaña o la fórmula exacta de los KPIs.
2. Descarga el Manual PDF A4 en 1 clic para referencia rápida de Francisco y Natalia.

**Controles, botones y lógica interna:**
- **Descargar Manual PDF:** Entrega el manual actualizado en formato A4 en 1 solo clic.

## 4. Inventario Vivo Auto-Detectado del Código Fuente
- **Archivo fuente analizado:** `company_management_ui.py` (Hash `082041699E`)
- **Pestañas activas detectadas (7):** `🟢 Facturas Emitidas / Ingresos`, `🔴 Facturas de Compra / Egresos`, `🤝 Socios (Francisco & Natalia)`, `🏛️ Impuestos F29`, `🏦 Cuentas Corrientes`, `📥 Importador Universal`, `📖 Manual`
- **KPIs (`st.metric`) detectados:** `9` · **Botones interactivos:** `22` · **Formularios:** `0`
- **Cobertura de ayuda contextual (`?` tooltips):** `100.0%`


## 5. Historial de Actualizaciones del Programa
- **`2026-12-13` (v2.4):** SQLite WAL compatible con GCS, botón 1-clic Respaldo Total (.zip), Importador Universal de cartolas chilenas y Manual Vivo AST integrado.
