"""Links de cotação compartilhados entre o painel e os alertas."""

from urllib.parse import urlencode, urlsplit

from voofacil.models import PriceSnapshot
from voofacil.schemas import PriceQuote


def link_da_oferta(cotacao: PriceQuote | PriceSnapshot) -> str:
    link = (cotacao.deep_link or "").strip()
    try:
        url = urlsplit(link)
        if url.scheme == "https" and url.hostname and url.username is None:
            return link
    except ValueError:
        pass

    busca = f"Voos de {cotacao.origem} para {cotacao.destino} em {cotacao.data_ida:%d/%m/%Y}"
    if cotacao.data_volta:
        # No snapshot o campo do open-jaw é persistido como origem_volta_iata.
        origem_volta = (
            cotacao.origem_volta_iata if isinstance(cotacao, PriceSnapshot) else cotacao.origem_volta
        )
        busca += f", volta de {origem_volta or cotacao.destino} para {cotacao.origem} em {cotacao.data_volta:%d/%m/%Y}"
    query = urlencode({"q": busca, "hl": "pt-BR", "curr": cotacao.moeda})
    return f"https://www.google.com/travel/flights?{query}"
