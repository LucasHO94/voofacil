"""Persistência das cotações coletadas — transforma PriceQuote em PriceSnapshot."""
from __future__ import annotations

import json

from voofacil.models import PriceSnapshot, Watch
from voofacil.schemas import PriceQuote


def persistir_quotes(
    session, watch: Watch, quotes: list[PriceQuote], *, automatica: bool | None = None,
) -> list[PriceSnapshot]:
    """Grava as cotações de uma varredura como snapshots (série temporal).

    Cada observação é registrada — mesmo preço repetido é amostra legítima da
    série. Retorna os snapshots criados (ainda não commitados).
    """
    snapshots = []
    for q in quotes:
        snap = PriceSnapshot(
            watch_id=watch.id,
            origem=q.origem,
            destino=q.destino,
            data_ida=q.data_ida,
            data_volta=q.data_volta,
            preco=q.preco,
            preco_total=q.preco_total,
            composicao_cotada=q.composicao_cotada,
            origem_volta_iata=q.origem_volta,
            trechos_json=json.dumps([t.model_dump(mode='json') for t in q.trechos]) if q.trechos else None,
            categoria=q.categoria,
            moeda=q.moeda,
            cia=q.cia,
            escalas=q.escalas,
            fonte=q.fonte,
            deep_link=q.deep_link,
            consulta_automatica=automatica,
            expires_at=q.expires_at,
        )
        session.add(snap)
        snapshots.append(snap)
    session.flush()
    return snapshots
