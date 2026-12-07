from datetime import datetime, timedelta, timezone
from unittest.mock import Mock

from sqlalchemy.orm import sessionmaker

from voofacil.app import acesso


def test_codigo_so_pode_ser_usado_uma_vez_na_sessao():
    estado = {"voofacil_codigo": {
        "sal": "teste", "resumo": acesso._resumo_codigo("teste", "12345678"),
        "ate": 700, "tentativas": 0,
    }}
    assert not acesso._conferir_codigo("12345678", {}, 101)
    assert not acesso._conferir_codigo("12345670", estado, 101)
    assert acesso._conferir_codigo("12345678", estado, 102)
    assert "voofacil_codigo" not in estado
    assert not acesso._conferir_codigo("12345678", estado, 103)


def test_codigo_expira_e_quinta_tentativa_invalida_a_sessao():
    for tentativas, agora in [(0, 700), (5, 101)]:
        estado = {"voofacil_codigo": {
            "sal": "teste", "resumo": acesso._resumo_codigo("teste", "12345678"),
            "ate": 700, "tentativas": tentativas,
        }}
        assert not acesso._conferir_codigo("12345678", estado, agora)
        assert "voofacil_codigo" not in estado


def test_limite_global_dos_codigos_prevalece_entre_sessoes(session, monkeypatch):
    monkeypatch.setattr(acesso, "SessionLocal", sessionmaker(bind=session.get_bind()))
    agora = datetime(2027, 2, 1, tzinfo=timezone.utc)
    assert acesso._reservar_envio(agora)
    assert not acesso._reservar_envio(agora + timedelta(seconds=119))
    for n in range(1, 6):
        assert acesso._reservar_envio(agora + timedelta(minutes=2 * n))
    assert not acesso._reservar_envio(agora + timedelta(minutes=20))
    assert acesso._reservar_envio(agora + timedelta(days=1))


def test_formulario_nao_envia_codigo_a_destinatario_arbitrario(monkeypatch):
    canal = Mock()
    monkeypatch.setattr(acesso, "EmailChannel", canal)
    estado = {}
    acesso._enviar_codigo("outro@example.com", "admin@example.com", estado)
    canal.assert_not_called()
    assert not estado


def test_sessao_persiste_sem_estado_da_aba_e_e_revogada_ao_sair(session, monkeypatch):
    monkeypatch.setattr(acesso, "SessionLocal", sessionmaker(bind=session.get_bind()))
    agora = datetime(2027, 2, 1, tzinfo=timezone.utc)
    admin = "admin@example.com"
    token = acesso._criar_sessao(admin, agora)

    assert acesso._sessao_valida(token, admin, agora + timedelta(days=29))
    assert not acesso._sessao_valida(token, "outro@example.com", agora)
    assert not acesso._sessao_valida("token-incorreto", admin, agora)
    assert not acesso._sessao_valida(token, admin, agora + timedelta(days=30))

    acesso._encerrar_sessao(token, admin)
    assert not acesso._sessao_valida(token, admin, agora + timedelta(days=1))
