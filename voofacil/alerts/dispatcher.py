"""Despacho de candidatos aprovados pelos canais configurados + registro em `alerta`."""
from __future__ import annotations

import logging

from sqlalchemy import select
from typing import Protocol

from voofacil.alerts.email import EmailChannel
from voofacil.alerts.mensagem import Mensagem, montar_mensagem
from voofacil.alerts.telegram import TelegramChannel
from voofacil.alerts.preferencias import dentro_do_limite
from voofacil.models import Alerta, Gatilho, PriceSnapshot, Watch
from voofacil.schemas import Candidato

log = logging.getLogger(__name__)


class Canal(Protocol):
    nome: str

    def enviar(self, msg: Mensagem) -> bool: ...


def canais_padrao() -> list[Canal]:
    """Só canais efetivamente configurados no .env entram na lista."""
    canais: list[Canal] = []
    tg = TelegramChannel()
    if tg.configurado:
        canais.append(tg)
    em = EmailChannel()
    if em.configurado:
        canais.append(em)
    return canais


def _canais_do_watch(watch: Watch) -> list[Canal]:
    if watch.canal_alerta is None:
        return canais_padrao()
    if not watch.destinatario_alerta:
        return []
    if watch.canal_alerta == "EMAIL":
        canal = EmailChannel(destinatario=watch.destinatario_alerta)
    elif watch.canal_alerta == "TELEGRAM":
        canal = TelegramChannel(chat_id=watch.destinatario_alerta)
    else:
        return []
    return [canal] if canal.configurado else []


def _ja_enviado(session, cand: Candidato, canal: str) -> bool:
    q = cand.quote
    stmt = (
        select(Alerta.id)
        .join(PriceSnapshot, PriceSnapshot.id == Alerta.snapshot_id)
        .where(
            Alerta.watch_id == cand.watch_id,
            Alerta.canal == canal,
            PriceSnapshot.origem == q.origem,
            PriceSnapshot.destino == q.destino,
            PriceSnapshot.data_ida == q.data_ida,
            PriceSnapshot.data_volta == q.data_volta,
            PriceSnapshot.origem_volta_iata == q.origem_volta,
            PriceSnapshot.composicao_cotada == q.composicao_cotada,
            PriceSnapshot.categoria == q.categoria,
            Alerta.preco_total <= q.preco_total if q.preco_total is not None
            else Alerta.preco <= q.preco,
        )
        .limit(1)
    )
    return session.scalar(stmt) is not None


def despachar(
    session, candidatos: list[Candidato], canais: list[Canal] | None = None
) -> list[Alerta]:
    """Envia cada candidato por cada canal; registra Alerta por envio bem-sucedido.

    O primeiro envio por viagem e canal exige cotação dentro do teto. Depois,
    um novo aviso exige um preço menor. Falhas de envio podem ser retentadas.
    """
    enviados: list[Alerta] = []
    for cand in candidatos:
        watch = session.get(Watch, cand.watch_id, populate_existing=True, with_for_update=True)
        if not watch or not watch.ativo or not dentro_do_limite(watch, cand.quote):
            continue
        destinos = canais if canais is not None else _canais_do_watch(watch)
        if not destinos and watch.canal_alerta != "NENHUM":
            log.warning("Nenhum canal de alerta disponível para o watch %s", watch.id)
        cand = cand.model_copy(update={"gatilho": Gatilho.LIMITE.value})
        msg = montar_mensagem(cand, watch)
        for canal in destinos:
            if _ja_enviado(session, cand, canal.nome):
                continue
            ok = canal.enviar(msg)
            if not ok:
                log.warning("Envio falhou: canal=%s watch=%s", canal.nome, cand.watch_id)
                continue
            alerta = Alerta(
                watch_id=cand.watch_id,
                snapshot_id=cand.snapshot_id,
                gatilho=cand.gatilho,
                preco=cand.quote.preco,
                preco_total=cand.quote.preco_total,
                confirmado_ao_vivo=cand.confirmado_ao_vivo,
                canal=canal.nome,
            )
            session.add(alerta)
            enviados.append(alerta)
    session.flush()
    return enviados
