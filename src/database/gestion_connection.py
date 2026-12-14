"""
Conexión de Base de Datos EXCLUSIVA e INDEPENDIENTE para FV Gestión (fv-gestion.streamlit.app).

ARQUITECTURA DE AISLAMIENTO ESTRICTO:
- Esta aplicación de gestión de cuentas es totalmente independiente del CRM, OmniAdvisor
  y los sistemas de ALTUS.
- Su archivo SQLite físico dedicado es `data/fv_gestion_database.db` (en GCS:
  `gs://<bucket>/fv_gestion_database.db`) y contiene ÚNICAMENTE las tablas
  `company_financial_movements` y `company_accounts`.
- NUNCA debe conectarse a `crm_database.db`.
"""

import os
import logging
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import NullPool

from src.database.connection import force_recover_db
from src.database.models import CompanyAccount, CompanyFinancialMovement

logger = logging.getLogger("fv_gestion_db")

GESTION_DB_FILENAME = "fv_gestion_database.db"
GESTION_DB_PATH = os.getenv("FV_GESTION_DB_PATH", os.path.join("data", GESTION_DB_FILENAME))
GESTION_BACKUP_PREFIX = "backups/fv_gestion/"
GESTION_DATABASE_URL = os.getenv("FV_GESTION_DATABASE_URL", f"sqlite:///{GESTION_DB_PATH}")

# Asegurar que exista el directorio contenedor
if GESTION_DATABASE_URL.startswith("sqlite:///"):
    _db_path = GESTION_DATABASE_URL.replace("sqlite:///", "")
    if _db_path:
        _db_abs = os.path.abspath(_db_path)
        _parent = os.path.dirname(_db_abs)
        if _parent and _parent != _db_abs:
            os.makedirs(_parent, exist_ok=True)
        force_recover_db(_db_abs)

gestion_engine = create_engine(
    GESTION_DATABASE_URL,
    echo=False,
    poolclass=NullPool if GESTION_DATABASE_URL.startswith("sqlite") else None,
    connect_args={"timeout": 30} if GESTION_DATABASE_URL.startswith("sqlite") else {},
)

if GESTION_DATABASE_URL.startswith("sqlite"):
    @event.listens_for(gestion_engine, "connect")
    def _set_gestion_sqlite_pragmas(dbapi_conn, _connection_record):
        try:
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA journal_mode=WAL;")
            cur.execute("PRAGMA synchronous=NORMAL;")
            cur.execute("PRAGMA busy_timeout=5000;")
            cur.close()
        except Exception:
            pass

GestionSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=gestion_engine)

GESTION_TABLES = [
    CompanyFinancialMovement.__table__,
    CompanyAccount.__table__,
]


def init_gestion_db():
    """Crea ÚNICAMENTE las tablas de gestión de cuentas dentro de fv_gestion_database.db."""
    try:
        for tbl in GESTION_TABLES:
            tbl.create(bind=gestion_engine, checkfirst=True)
    except Exception as e:
        logger.error(f"Error inicializando tablas de FV Gestión: {e}")


def get_gestion_db():
    """Generador de sesión exclusiva para FV Gestión."""
    db = GestionSessionLocal()
    try:
        yield db
    finally:
        db.close()
