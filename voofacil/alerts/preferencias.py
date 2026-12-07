"""Validação dos destinatários e do teto de compra."""

import re
from decimal import Decimal

from voofacil.models import Watch
from voofacil.schemas import PriceQuote


def validar_destino(
    canal: str | None, destino: str | None, limite: Decimal | None
) -> str | None:
    destino = (destino or "").strip()
    if canal in (None, "NENHUM"):
        if destino:
            raise ValueError("Escolha E-mail ou Telegram para indicar um destinatário.")
        return None
    if limite is None or not limite.is_finite() or limite <= 0:
        raise ValueError("Informe um preço máximo por viajante para ativar o alerta.")
    if canal == "EMAIL":
        if len(destino) <= 254 and re.fullmatch(
            r"[A-Za-z0-9.!#$%&'*+/=?^_{|}~-]{1,64}@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+",
            destino,
        ):
            return destino
        raise ValueError("Informe um endereço de e-mail válido.")
    if canal == "TELEGRAM":
        if re.fullmatch(r"-?[1-9][0-9]{0,15}", destino):
            return destino
        raise ValueError("Informe o ID numérico do chat do Telegram.")
    raise ValueError("Canal de alerta inválido.")


def validar_passageiros(total: int, criancas: int, bebes: int) -> None:
    adultos = total - criancas - bebes
    if criancas < 0 or bebes < 0 or adultos < 1 or bebes > adultos:
        raise ValueError("Informe ao menos um adulto e no máximo um bebê de colo por adulto.")


def codigo_composicao(composicao: tuple[int, int, int]) -> str:
    return ":".join(str(qtd) for qtd in composicao)


def dentro_do_limite(watch: Watch, quote: PriceQuote) -> bool:
    limite = watch.preco_limite
    if limite is None or not limite.is_finite() or limite <= 0 or quote.moeda != watch.moeda:
        return False
    if watch.preferencia_voo_json and not quote.trechos:
        return False
    if watch.total_passageiros == 1:
        return quote.preco <= limite
    return (
        quote.preco_total is not None
        and quote.composicao_cotada == codigo_composicao(watch.composicao)
        and quote.preco_total <= limite * Decimal(watch.total_passageiros)
    )
