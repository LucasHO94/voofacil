"""Controle da sessão de administração do painel de produção."""

from datetime import datetime, timedelta, timezone
from hashlib import sha256
from hmac import compare_digest
from secrets import randbelow, token_hex
from time import monotonic

import streamlit as st
from sqlalchemy import text

from voofacil.alerts.email import EmailChannel
from voofacil.alerts.mensagem import Mensagem
from voofacil.config import settings
from voofacil.db import SessionLocal
from voofacil.models import EnvioCodigoAcesso


def _reservar_envio(agora: datetime) -> bool:
    with SessionLocal.begin() as session:
        if session.get_bind().dialect.name == "postgresql":
            session.execute(text("SELECT pg_advisory_xact_lock(635941028)"))
        envio = session.get(EnvioCodigoAcesso, agora.date())
        if envio is None:
            session.add(EnvioCodigoAcesso(dia=agora.date(), quantidade=1, ultimo_envio=agora))
            return True
        ultimo = envio.ultimo_envio
        if ultimo.tzinfo is None:
            ultimo = ultimo.replace(tzinfo=timezone.utc)
        if envio.quantidade >= 6 or agora - ultimo < timedelta(minutes=2):
            return False
        envio.quantidade += 1
        envio.ultimo_envio = agora
        return True


def _resumo_codigo(sal: str, codigo: str) -> str:
    return sha256(f"{sal}:{codigo}".encode()).hexdigest()


def _enviar_codigo(email_informado: str, destinatario: str, estado) -> None:
    if not destinatario or not compare_digest(
        email_informado.strip().casefold().encode(), destinatario.casefold().encode()
    ):
        return
    canal = EmailChannel(destinatario=destinatario)
    if not canal.configurado or not _reservar_envio(datetime.now(timezone.utc)):
        return
    codigo = f"{randbelow(100_000_000):08d}"
    msg = Mensagem(
        assunto="Código de acesso ao VooFácil",
        html=f"Seu código de acesso é <b>{codigo}</b>. Ele vale por 10 minutos.",
        deep_link=None,
    )
    if canal.enviar(msg):
        sal = token_hex(16)
        estado["voofacil_codigo"] = {
            "sal": sal, "resumo": _resumo_codigo(sal, codigo),
            "ate": monotonic() + 600, "tentativas": 0,
        }


def _conferir_codigo(codigo: str, estado, agora: float) -> bool:
    desafio = estado.get("voofacil_codigo")
    if not desafio or agora >= desafio["ate"] or desafio["tentativas"] >= 5:
        estado.pop("voofacil_codigo", None)
        return False
    desafio["tentativas"] += 1
    if not compare_digest(desafio["resumo"], _resumo_codigo(desafio["sal"], codigo.strip())):
        return False
    estado.pop("voofacil_codigo", None)
    estado["voofacil_acesso_ate"] = agora + 8 * 3600
    return True


def permitir_painel() -> bool:
    if not settings.sqlalchemy_url.startswith("postgres"):
        return True
    if st.session_state.get("voofacil_acesso_ate", 0) > monotonic():
        if st.sidebar.button("Sair da administração"):
            st.session_state.pop("voofacil_acesso_ate", None)
            st.rerun()
        return True

    st.title("✈️ VooFácil")
    st.write("Monitore passagens, acompanhe o preço da viagem e receba alertas no seu limite.")
    st.subheader("Acesse seus monitoramentos")
    destinatario = (settings.alert_email_to or settings.smtp_user).strip()
    with st.form("solicitar_codigo_voofacil"):
        email = st.text_input("E-mail da administração", max_chars=254)
        if st.form_submit_button("Enviar código de acesso"):
            _enviar_codigo(email, destinatario, st.session_state)
            st.info("Se o e-mail estiver autorizado, o código chegará na sua caixa de entrada.")
    with st.form("validar_codigo_voofacil"):
        codigo = st.text_input("Código de acesso", type="password", max_chars=8)
        if st.form_submit_button("Entrar"):
            if _conferir_codigo(codigo, st.session_state, monotonic()):
                st.rerun()
            st.error("Código inválido ou expirado. Você pode pedir um novo código.")
    return False
