"""Controle de orçamento de chamadas por provedor — mensal e diário.

Sem isto, "confirmar todo candidato ao vivo" ou a varredura multi-fonte
poderiam estourar o free tier em poucos dias de rota volátil. Os contadores
são persistidos (sobrevivem a restart). O teto DIÁRIO existe além do mensal
porque a SerpApi é chamada em 3 pontos independentes do worker (varredura
regular multi-fonte, confirmação de candidato e busca ampla/Explore) — um
teto só mensal (250) permite rajadas grandes num único dia se houver muitos
watches; o diário (padrão 8) evita isso mesmo com folga no mês.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from sqlalchemy import func, select, text

from voofacil.config import settings
from voofacil.models import ContadorApi, ContadorDiarioApi, CotaMonitoramento, Watch


_FUSO_BRASIL = timezone(timedelta(hours=-3))


def _hoje_brasil() -> date:
    return datetime.now(_FUSO_BRASIL).date()


def travar_cota_serpapi(session) -> None:
    if session.get_bind().dialect.name == "postgresql":
        session.execute(text("SELECT pg_advisory_xact_lock(635941025)"))


def ha_cota_do_monitoramento(session, watch: Watch, hoje: date | None = None) -> bool:
    if not watch.horarios_proprios:
        return True
    hoje = hoje or _hoje_brasil()
    for periodo, limite in ((_ano_mes(hoje), 150), (hoje.isoformat(), 4)):
        uso = session.get(CotaMonitoramento, (watch.id, periodo))
        if uso is not None and uso.chamadas >= limite:
            return False
    return True


def registrar_cota_do_monitoramento(session, watch: Watch, hoje: date | None = None) -> None:
    if not watch.horarios_proprios:
        return
    hoje = hoje or _hoje_brasil()
    for periodo in (_ano_mes(hoje), hoje.isoformat()):
        uso = session.get(CotaMonitoramento, (watch.id, periodo))
        if uso is None:
            session.add(CotaMonitoramento(watch_id=watch.id, periodo=periodo, chamadas=1))
        else:
            uso.chamadas += 1
    session.flush()


def _ano_mes(hoje: date | None = None) -> str:
    d = hoje or _hoje_brasil()
    return f"{d.year:04d}-{d.month:02d}"


def consumo_atual(session, provedor: str, hoje: date | None = None) -> int:
    ano_mes = _ano_mes(hoje)
    row = session.scalar(
        select(ContadorApi).where(
            ContadorApi.provedor == provedor, ContadorApi.ano_mes == ano_mes
        )
    )
    return row.chamadas if row else 0


def ha_orcamento(session, provedor: str, limite_mensal: int, hoje: date | None = None) -> bool:
    return consumo_atual(session, provedor, hoje) < limite_mensal


def registrar_chamada(session, provedor: str, hoje: date | None = None) -> int:
    """Incrementa o contador do mês corrente e retorna o total após o incremento."""
    ano_mes = _ano_mes(hoje)
    row = session.scalar(
        select(ContadorApi).where(
            ContadorApi.provedor == provedor, ContadorApi.ano_mes == ano_mes
        )
    )
    if row is None:
        row = ContadorApi(provedor=provedor, ano_mes=ano_mes, chamadas=0)
        session.add(row)
        session.flush()
    row.chamadas += 1
    session.flush()
    return row.chamadas


def _dia_str(hoje: date | None = None) -> str:
    return (hoje or _hoje_brasil()).isoformat()


def consumo_diario(session, provedor: str, hoje: date | None = None) -> int:
    dia = _dia_str(hoje)
    row = session.scalar(
        select(ContadorDiarioApi).where(
            ContadorDiarioApi.provedor == provedor, ContadorDiarioApi.dia == dia
        )
    )
    return row.chamadas if row else 0


def ha_orcamento_diario(session, provedor: str, limite_diario: int, hoje: date | None = None) -> bool:
    return consumo_diario(session, provedor, hoje) < limite_diario


def registrar_chamada_diaria(session, provedor: str, hoje: date | None = None) -> int:
    """Incrementa o contador do dia corrente e retorna o total após o incremento."""
    dia = _dia_str(hoje)
    row = session.scalar(
        select(ContadorDiarioApi).where(
            ContadorDiarioApi.provedor == provedor, ContadorDiarioApi.dia == dia
        )
    )
    if row is None:
        row = ContadorDiarioApi(provedor=provedor, dia=dia, chamadas=0)
        session.add(row)
        session.flush()
    row.chamadas += 1
    session.flush()
    return row.chamadas


def ha_orcamento_serpapi(session, hoje: date | None = None, *, prioritario: bool = False) -> bool:
    """Reserva a franquia do piloto enquanto houver monitoramento próprio ativo."""
    hoje = hoje or _hoje_brasil()
    mensal = settings.serpapi_orcamento_mes
    diario = settings.serpapi_orcamento_dia
    if not prioritario and session.scalar(
        select(Watch.id).where(Watch.ativo, Watch.horarios_proprios.is_not(None), Watch.data_fim > hoje).limit(1)
    ) is not None:
        def uso_proprio(periodo: str) -> int:
            return session.scalar(select(func.sum(CotaMonitoramento.chamadas)).where(
                CotaMonitoramento.periodo == periodo
            )) or 0

        mensal -= max(0, min(150, mensal) - uso_proprio(_ano_mes(hoje)))
        diario -= max(0, min(4, diario) - uso_proprio(hoje.isoformat()))
    return (
        ha_orcamento(session, "SERPAPI", mensal, hoje)
        and ha_orcamento_diario(session, "SERPAPI", diario, hoje)
    )


def registrar_chamada_serpapi(session, hoje: date | None = None) -> None:
    """Incrementa os dois contadores (mensal e diário) da SerpApi juntos —
    chame só depois de uma chamada real bem-sucedida à API."""
    registrar_chamada(session, "SERPAPI", hoje)
    registrar_chamada_diaria(session, "SERPAPI", hoje)
