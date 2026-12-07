"""Schemas Pydantic — contrato único entre providers, engine e alertas."""
from __future__ import annotations

from datetime import date, datetime, time
from decimal import Decimal

from pydantic import BaseModel, Field


class PreferenciasVoo(BaseModel):
    horario_ida: time | None = None
    horario_volta: time | None = None
    tolerancia_minutos: int = Field(default=0, ge=0, le=180)
    somente_direto: bool = False
    companhia: str | None = Field(default=None, pattern=r"^[A-Z0-9]{2}$")


class TrechoCotado(BaseModel):
    origem: str
    destino: str
    partida: datetime
    chegada: datetime
    numeros: list[str]
    conexoes: int


class PriceQuote(BaseModel):
    """Formato canônico que TODO provider deve produzir (análogo ao CanonicalTransaction do B2F)."""

    origem: str = Field(min_length=3, max_length=3)
    destino: str = Field(min_length=3, max_length=3)
    data_ida: date
    data_volta: date | None = None
    # Cidade de onde o trecho de volta parte, quando difere de `destino`
    # (itinerário open-jaw). None = volta sai do próprio destino, que é o caso
    # de toda cotação redonda comum. Ver Watch.origem_volta_iata.
    origem_volta: str | None = Field(default=None, min_length=3, max_length=3)
    preco: Decimal = Field(gt=0)
    preco_total: Decimal | None = Field(default=None, gt=0)
    composicao_cotada: str | None = None
    trechos: list[TrechoCotado] = Field(default_factory=list)
    categoria: str | None = None
    moeda: str = "BRL"
    cia: str | None = None
    escalas: int | None = None
    fonte: str                      # TP_CACHE | SERPAPI
    deep_link: str | None = None
    expires_at: datetime | None = None


class Candidato(BaseModel):
    """Cotação que cruzou um gatilho e aguarda confirmação/alerta."""

    quote: PriceQuote
    watch_id: int
    snapshot_id: int
    gatilho: str                    # LIMITE | NOVO_MINIMO | PERCENTIL | ERROR_FARE
    baseline_min: Decimal | None = None   # contexto p/ mensagem ("menor preço até hoje: R$X")
    confirmado_ao_vivo: bool = False
