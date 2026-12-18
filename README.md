# TORINHO · Sistema Industrial, Comercial y Contable

Sistema web empresarial para la fábrica y distribuidora de embutidos **TORINHO** (La Paz, Bolivia), construido con **Django 5 + Tabler + HTMX + Alpine.js + PostgreSQL + django-q2**.

## Módulos Implementados
- **Usuarios y Permisos (`accounts`):** acceso por correo y contraseña, 7 roles operativos y matriz editable de permisos por módulo vía HTMX.
- **Inventarios y Compras (`inventory`):**
  - Materia Prima e Insumos (50 ítems: 5 cortes de carne + 45 aditivos), control de lotes **FEFO** (fechas de vencimiento), alertas rojas de reposición y Kardex valorado (CPP).
  - Compras MP con modalidades tributarias: **Con Factura (`87 % Inventario / 13 % Crédito Fiscal`)**, **Sin Factura con Impuesto `11 %` (`8 % IUE + 3 % IT`)** y **RAU / Simplificado (`100 %`)**.
  - Producto Terminado (8 grupos × presentaciones), stock físico vs. reservado, costo CPP y Kardex PT.
- **Recetas y Producción (`production`):** fórmulas versionadas (lotes de 60 kg), simulador HTMX de faltantes, **autorización exclusiva de Contabilidad** para cambios/sustituciones de recetas y órdenes de producción con control de merma de proceso y asiento automático.
- **Comercial y Despacho (`sales`):** clientes con listas de precios y límite de crédito, mapa GPS (Leaflet + Esri), pedidos por fecha de despacho, consolidado diario, salidas especiales (`promoción`, `bonificación`, `cambio`, `merma`), emisión de Notas de Venta (`NV-XXXXX`) y **ticket térmico portátil 58 mm** (`RawBT` Android + impresión navegador).
- **Tesorería (`treasury`):** Cuentas por Cobrar (CxC) con conciliación de deudores, Cuentas por Pagar (CxP) a proveedores y Arqueo de Caja Diario.
- **Contabilidad Integrada (`accounting`):** Plan de Cuentas, Libro Diario con partida doble estricta (`Debe = Haber`), validación/reversión, **Libro Mayor en Cuentas en T**, **4 Estados Financieros** (Balance General, Estado de Resultados, Flujo de Caja y Bancos, Saldos CxC/CxP), Resumen Tributario, Cierre Mensual de Períodos y exportación **Excel (`.xlsx`)**.
- **Panel Gerencial (`dashboard`) y Auditoría (`core`):** 5 dashboards interactivos (ApexCharts), bitácora global inmutable, alertas asíncronas HTMX y respaldo `pg_dump`.

## Instalación Local (Windows / PostgreSQL)

```powershell
# 1. Crear entorno virtual e instalar dependencias
python -m venv venv
.\venv\Scripts\pip install -r requirements.txt

# 2. Configurar variables de entorno
Copy-Item .env.example .env
# Editar .env con tu usuario y contraseña de PostgreSQL

# 3. Crear base de datos PostgreSQL y aplicar migraciones
.\venv\Scripts\python init_pg.py
.\venv\Scripts\python manage.py migrate

# 4. Cargar datos de demostración (opcional)
.\venv\Scripts\python manage.py seed_torinho
.\venv\Scripts\python manage.py seed_fase2
.\venv\Scripts\python manage.py seed_fase3
.\venv\Scripts\python manage.py seed_fase4

# 5. Levantar servidor web (y worker asíncrono en otra terminal)
.\venv\Scripts\python manage.py runserver 0.0.0.0:8000
.\venv\Scripts\python manage.py qcluster
```

## Cuentas Demo
- **Administrador:** `admin@torinho.bo` / `admin123`
- **Contabilidad:** `contabilidad@torinho.bo` / `conta123`
- **Producción:** `produccion@torinho.bo` / `prod123`
- **Despacho y Notas:** `despacho@torinho.bo` / `despacho123`
- **Ejecutiva de Ventas:** `maria@torinho.bo` / `ventas123`
