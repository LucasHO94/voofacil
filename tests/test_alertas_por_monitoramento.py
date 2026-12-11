from datetime import date, timedelta
from decimal import Decimal
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from voofacil.alerts import dispatcher
from voofacil.alerts.email import _html_email
from voofacil.alerts.mensagem import montar_mensagem
from voofacil.engine.confirmacao import confirmar_candidatos
from voofacil.engine.queries import atualizar_watch, criar_watch_rota
from voofacil.providers.serpapi_google import SerpApiProvider
from voofacil.schemas import Candidato, PriceQuote
from voofacil.worker import executar_varredura


IDA = date.today() + timedelta(days=90)
VOLTA = IDA + timedelta(days=6)
ORIGEM, DESTINO = "BSB", "REC"


def _watch(session, **kwargs):
    return criar_watch_rota(
        session, "Rota de teste", ORIGEM, DESTINO, IDA, IDA, Decimal("350.00"),
        tipo_data_ida="EXATA", tipo_data_volta="EXATA", data_volta_ini=VOLTA,
        passageiros=4, criancas=1, bebes_colo=1, **kwargs,
    )


def _voo(origem, destino, data, preco, **kwargs):
    return {
        "price": preco,
        "flights": [{
            "departure_airport": {"id": origem, "time": f"{data} 07:15"},
            "arrival_airport": {"id": destino, "time": f"{data} 09:25"},
            "airline": "GOL",
        }],
        **kwargs,
    }


@pytest.mark.parametrize("canal", ["EMAIL", "TELEGRAM"])
def test_alerta_cota_os_quatro_e_so_envia_no_teto_ou_abaixo(session, monkeypatch, canal):
    destino = "viajante@example.com" if canal == "EMAIL" else "123456789"
    _watch(session, canal_alerta=canal, destinatario_alerta=destino)
    mensagens, consultas = [], []

    def configurar_canal(**config):
        assert config == ({"destinatario": destino} if canal == "EMAIL" else {"chat_id": destino})

        class Canal:
            nome = canal
            configurado = True

            def enviar(self, msg):
                mensagens.append(msg)
                return True

        return Canal()

    monkeypatch.setattr(
        dispatcher, "EmailChannel" if canal == "EMAIL" else "TelegramChannel", configurar_canal
    )
    preco_total = 1400.01

    def cotar(request):
        params = request.url.params
        consultas.append(params)
        assert (params["adults"], params["children"], params["infants_on_lap"]) == ("2", "1", "1")
        if params.get("departure_token") == "ida":
            voo = _voo(DESTINO, ORIGEM, VOLTA, preco_total)
        else:
            voo = _voo(ORIGEM, DESTINO, IDA, 1000, departure_token="ida")
        return httpx.Response(200, json={
            "best_flights": [voo],
            "search_metadata": {"google_flights_url": "https://www.google.com/travel/flights"},
        })

    def rodada(provider):
        resultado = executar_varredura(session, [provider])
        confirmados = confirmar_candidatos(session, resultado.candidatos, provider)
        enviados = dispatcher.despachar(session, confirmados)
        session.commit()
        return enviados

    with httpx.Client(transport=httpx.MockTransport(cotar)) as client:
        provider = SerpApiProvider(api_key="chave-ficticia", client=client)
        assert rodada(provider) == []
        preco_total = 1400
        enviados = rodada(provider)
        assert len(enviados) == 1
        assert enviados[0].preco_total == Decimal("1400")
        assert enviados[0].confirmado_ao_vivo is True
        assert rodada(provider) == []

    assert len(consultas) == 6
    assert len(mensagens) == 1
    assert "R$ 1.400,00" in mensagens[0].html
    assert "R$ 350,00" in mensagens[0].html
    assert mensagens[0].deep_link == "https://www.google.com/travel/flights"
    if canal == "EMAIL":
        assert 'href="https://www.google.com/travel/flights"' in _html_email(mensagens[0])


def test_email_inclui_busca_da_rota_se_a_fonte_nao_retornar_link(session):
    watch = _watch(session)
    quote = PriceQuote(
        origem=ORIGEM, destino=DESTINO, data_ida=IDA, data_volta=VOLTA,
        preco=Decimal(350), preco_total=Decimal(1400), fonte="SERPAPI",
    )
    msg = montar_mensagem(Candidato(quote=quote, watch_id=watch.id, snapshot_id=1, gatilho="LIMITE"), watch)

    assert msg.deep_link is not None
    url = urlsplit(msg.deep_link)
    assert url.scheme == "https" and url.hostname == "www.google.com"
    busca, = parse_qs(url.query)["q"]
    assert all(dado in busca for dado in (ORIGEM, DESTINO, f"{IDA:%d/%m/%Y}", f"{VOLTA:%d/%m/%Y}"))
    assert "Ver oferta e opções de compra" in _html_email(msg)


def test_edicao_valida_e_preserva_o_destinatario(session):
    watch = _watch(session, canal_alerta="EMAIL", destinatario_alerta="viajante@example.com")
    with pytest.raises(ValueError, match="ID numérico"):
        atualizar_watch(session, watch.id, canal_alerta="TELEGRAM", destinatario_alerta="+55 123")
    assert watch.canal_alerta == "EMAIL"
    atualizar_watch(session, watch.id, preco_limite=Decimal("349.90"))
    assert watch.destinatario_alerta == "viajante@example.com"
    atualizar_watch(session, watch.id, canal_alerta="NENHUM", destinatario_alerta=None)
    assert watch.destinatario_alerta is None
