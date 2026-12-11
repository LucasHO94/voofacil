"""Engine e sessão SQLAlchemy.

Dois modos, escolhidos pela DATABASE_URL:
- SQLite local (dev): 1 escritor (worker) + leitores (UI) no mesmo arquivo.
- Postgres/Neon (nuvem): estado compartilhado entre o worker (GitHub Actions)
  e o painel (Streamlit Cloud). O Neon faz scale-to-zero e acorda na conexão,
  então usamos pool_pre_ping + connect_timeout para tolerar o cold start.
"""
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import sessionmaker

from voofacil.config import settings

_url = settings.sqlalchemy_url
if _url.startswith("sqlite"):
    engine = create_engine(
        _url,
        echo=False,
        connect_args={"check_same_thread": False},
    )
else:
    # Postgres (Neon e afins): reconexão resiliente ao cold start do serverless
    engine = create_engine(
        _url,
        echo=False,
        pool_pre_ping=True,
        connect_args={"connect_timeout": 10},
    )

SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


VERSAO_SCHEMA = 5


def init_db() -> None:
    """Aplica DDL aditivo e registra a revisão na mesma transação."""
    from voofacil.models import Base

    with engine.begin() as conn:
        if conn.dialect.name == "postgresql":
            conn.execute(text("SELECT pg_advisory_xact_lock(635941024)"))
        conn.execute(text(
            "CREATE TABLE IF NOT EXISTS voofacil_schema_version (versao INTEGER PRIMARY KEY)"
        ))
        versao = conn.scalar(text("SELECT max(versao) FROM voofacil_schema_version")) or 0
        if versao >= VERSAO_SCHEMA:
            return
        Base.metadata.create_all(conn)
        _migrar_colunas_novas(conn)
        conn.execute(text("INSERT INTO voofacil_schema_version (versao) VALUES (:versao)"),
                     {"versao": VERSAO_SCHEMA})


def _migrar_colunas_novas(conn) -> None:
    timestamp_tz = "TIMESTAMP" if conn.dialect.name == "sqlite" else "TIMESTAMP WITH TIME ZONE"
    colunas_novas = {
        "watch": [
            ("arrival_area_id", "VARCHAR(40)"),
            ("tipo_data_ida", "VARCHAR(10)"),
            ("tipo_data_volta", "VARCHAR(10)"),
            ("flexibilidade_dias", "INTEGER"),
            ("data_volta_ini", "DATE"),
            ("data_volta_fim", "DATE"),
            ("mes_especifico", "INTEGER"),
            ("preco_minimo", "NUMERIC(12,2)"),
            ("preco_aproximado", "NUMERIC(12,2)"),
            # Itinerário open-jaw e tamanho do grupo (ver voofacil/models.py).
            # Ambas entram sem DEFAULT e sem NOT NULL: as linhas já existentes
            # em produção ficam com NULL, lido como "volta do próprio destino"
            # e "1 passageiro" — ver Watch.total_passageiros.
            ("origem_volta_iata", "VARCHAR(3)"),
            ("passageiros", "INTEGER"),
            ("criancas", "INTEGER"),
            ("bebes_colo", "INTEGER"),
            ("canal_alerta", "VARCHAR(10)"),
            ("destinatario_alerta", "VARCHAR(254)"),
            ("preferencia_voo_json", "TEXT"),
            ("horarios_proprios", "VARCHAR(80)"),
            ("horarios_alterados_em", timestamp_tz),
            ("ultima_consulta", timestamp_tz),
            ("ultima_consulta_status", "VARCHAR(24)"),
            ("ultima_consulta_automatica", timestamp_tz),
            ("ultima_consulta_automatica_status", "VARCHAR(24)"),
        ],
        "price_snapshot": [
            ("preco_total", "NUMERIC(12,2)"),
            ("composicao_cotada", "VARCHAR(24)"),
            ("origem_volta_iata", "VARCHAR(3)"),
            ("trechos_json", "TEXT"),
            ("categoria", "VARCHAR(12)"),
            ("consulta_automatica", "BOOLEAN"),
        ],
        "alerta": [("preco_total", "NUMERIC(12,2)")],
        "horario_agendado": [
            # Modelo catch-up do agendamento (ver voofacil/engine/agendamento.py).
            ("ultima_execucao", timestamp_tz),
            ("ultima_execucao_confirmada", timestamp_tz),
        ],
    }

    inspetor = inspect(conn)
    for tabela, colunas in colunas_novas.items():
        existentes = {coluna["name"] for coluna in inspetor.get_columns(tabela)}
        for nome, tipo in colunas:
            if nome not in existentes:
                conn.execute(text(f"ALTER TABLE {tabela} ADD COLUMN {nome} {tipo}"))
