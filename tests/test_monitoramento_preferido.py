from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal

import httpx
from sqlalchemy import select

from voofacil.engine.agendamento import consulta_propria_devida, excluir_horario, garantir_horarios_padrao
from voofacil.engine.orcamento import ha_orcamento_serpapi, registrar_chamada_serpapi
from voofacil.engine.queries import criar_watch_rota
from voofacil.models import HorarioAgendado
from voofacil.providers.serpapi_google import SerpApiProvider
from voofacil.schemas import PreferenciasVoo
from voofacil.worker import executar_varredura


def _criar(session, hoje):
    ida = hoje + timedelta(days=60)
    volta = ida + timedelta(days=6)
    watch = criar_watch_rota(
        session, "Rota de teste", "BSB", "REC", ida, ida, Decimal("350"),
        tipo_data_ida="EXATA", tipo_data_volta="EXATA", data_volta_ini=volta,
        passageiros=4, criancas=1, bebes_colo=1, horarios_proprios="08:00,19:00",
        preferencias_voo=PreferenciasVoo(
            horario_ida=time(8), horario_volta=time(15),
            companhia="G3", somente_direto=True, tolerancia_minutos=60,
        ),
    )
    return watch, ida, volta


def _voo(origem, destino, dia, partida, preco, **extra):
    return {
        "price": preco,
        "flights": [{
            "departure_airport": {"id": origem, "time": f"{dia} {partida}"},
            "arrival_airport": {"id": destino, "time": f"{dia} 18:50"},
            "flight_number": "G3 1100",
            "airline": "GOL",
        }],
        **extra,
    }


def test_filtro_confere_os_dois_trechos_e_classifica_alternativa(session):
    watch, ida, volta = _criar(session, date.today())
    consultas = []

    def consultar(request):
        params = request.url.params
        consultas.append(dict(params))
        assert params["stops"] == "1"
        assert params["include_airlines"] == "G3"
        if not params.get("departure_token"):
            voos = [
                _voo("BSB", "REC", ida, "12:00", 200, departure_token="horario-incompativel"),
                _voo("BSB", "REC", ida, "08:00", 1400, departure_token="preferido"),
            ]
        else:
            assert params["departure_token"] == "preferido"
            voos = [
                _voo("REC", "BSB", volta, "18:00", 990),
                _voo("REC", "BSB", volta, "15:25", 1400),
            ]
        return httpx.Response(200, json={"best_flights": voos})

    with httpx.Client(transport=httpx.MockTransport(consultar)) as client:
        resultado = executar_varredura(session, [SerpApiProvider("chave-ficticia", client)])
    q = resultado.candidatos[0].quote
    assert q.categoria == "ALTERNATIVA"
    assert q.preco_total == Decimal(1400)
    assert [t.partida.time() for t in q.trechos] == [time(8), time(15, 25)]
    assert len(consultas) == 2
    assert watch.ultima_consulta_status == "COTADO"


def test_horario_proprio_as_oito_e_dezenove_e_retentativa(session):
    watch, _, _ = _criar(session, date.today())
    inicio = datetime(2027, 1, 5, 11, 15, tzinfo=timezone.utc)
    assert consulta_propria_devida(watch, inicio)
    watch.ultima_consulta = inicio
    watch.ultima_consulta_status = "COTADO"
    assert consulta_propria_devida(watch, inicio)
    watch.ultima_consulta_automatica = inicio
    watch.ultima_consulta_automatica_status = "COTADO"
    assert not consulta_propria_devida(watch, inicio + timedelta(hours=4))
    assert consulta_propria_devida(watch, inicio.replace(hour=22))
    watch.ultima_consulta_automatica_status = "FALHA"
    assert not consulta_propria_devida(watch, inicio + timedelta(minutes=44))
    assert consulta_propria_devida(watch, inicio + timedelta(minutes=45))


def test_protege_as_quatro_buscas_diarias_do_monitoramento_proprio(session, monkeypatch):
    hoje = date.today()
    _criar(session, hoje)
    monkeypatch.setattr("voofacil.engine.orcamento.settings.serpapi_orcamento_dia", 8)
    for _ in range(4):
        registrar_chamada_serpapi(session, hoje)
    assert not ha_orcamento_serpapi(session, hoje)
    assert ha_orcamento_serpapi(session, hoje, prioritario=True)


def test_pausar_agendamento_excluindo_todos_os_horarios_funciona(session):
    garantir_horarios_padrao(session)
    ids = session.scalars(select(HorarioAgendado.id)).all()
    assert ids
    for id_horario in ids:
        excluir_horario(session, id_horario)
    garantir_horarios_padrao(session)
    assert session.scalars(select(HorarioAgendado.id)).all() == []
