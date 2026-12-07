"""Controle da sessão de administração do painel de produção."""

from datetime import datetime, timedelta, timezone
from hashlib import sha256
from hmac import compare_digest
from re import fullmatch
from secrets import randbelow, token_hex, token_urlsafe
from time import monotonic

import streamlit as st
from sqlalchemy import delete, text

from voofacil.alerts.email import EmailChannel
from voofacil.alerts.mensagem import Mensagem
from voofacil.config import settings
from voofacil.db import SessionLocal
from voofacil.models import EnvioCodigoAcesso, SessaoPainel


_COOKIE = "__Host-voofacil_admin"
_PRAZO_SESSAO = timedelta(days=30)
_COOKIE_COMPONENTE = st.components.v2.component(
    "voofacil_cookie_sessao",
    js="""
export default function({data}) {
    const {nome, token, prazo} = data;
    if (token !== "" && !/^[A-Za-z0-9_-]{43}$/.test(token)) return;
    document.cookie = nome + "=" + token + "; Path=/; Max-Age=" + prazo
        + "; Secure; SameSite=Strict";
}
""",
)


def _resumo_sessao(token: str, destinatario: str) -> str:
    return sha256(f"{destinatario.casefold()}:{token}".encode()).hexdigest()


def _criar_sessao(destinatario: str, agora: datetime) -> str:
    token = token_urlsafe(32)
    with SessionLocal.begin() as session:
        session.execute(delete(SessaoPainel).where(SessaoPainel.expira_em <= agora))
        session.add(SessaoPainel(
            resumo=_resumo_sessao(token, destinatario), expira_em=agora + _PRAZO_SESSAO,
        ))
    return token


def _sessao_valida(token: str | None, destinatario: str, agora: datetime) -> bool:
    if not destinatario or not token or not fullmatch(r"[A-Za-z0-9_-]{43}", token):
        return False
    with SessionLocal() as session:
        registro = session.get(SessaoPainel, _resumo_sessao(token, destinatario))
        if registro is None:
            return False
        validade = registro.expira_em
        if validade.tzinfo is None:
            validade = validade.replace(tzinfo=timezone.utc)
        return validade > agora


def _encerrar_sessao(token: str, destinatario: str) -> None:
    with SessionLocal.begin() as session:
        session.execute(delete(SessaoPainel).where(
            SessaoPainel.resumo == _resumo_sessao(token, destinatario)
        ))


def _gravar_cookie(token: str) -> None:
    prazo = int(_PRAZO_SESSAO.total_seconds()) if token else 0
    _COOKIE_COMPONENTE(data={"nome": _COOKIE, "token": token, "prazo": prazo}, height=1)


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
    return True


def permitir_painel() -> bool:
    if not settings.sqlalchemy_url.startswith("postgres"):
        return True
    estado = st.session_state
    destinatario = (settings.alert_email_to or settings.smtp_user).strip()
    agora = datetime.now(timezone.utc)
    token = estado.get("voofacil_token_sessao") or st.context.cookies.get(_COOKIE)
    if _sessao_valida(token, destinatario, agora):
        if st.sidebar.button("Sair da administração"):
            _encerrar_sessao(token, destinatario)
            estado.pop("voofacil_token_sessao", None)
            estado["voofacil_cookie_pendente"] = ""
            st.rerun()
        if estado.pop("voofacil_cookie_pendente", None) == token:
            _gravar_cookie(token)
        return True
    estado.pop("voofacil_token_sessao", None)
    if estado.pop("voofacil_cookie_pendente", None) == "":
        _gravar_cookie("")

    st.title("✈️ VooFácil")
    st.write("Monitore passagens, acompanhe o preço da viagem e receba alertas no seu limite.")
    st.subheader("Acesse seus monitoramentos")
    st.caption("Este navegador mantém o acesso por até 30 dias.")
    with st.form("solicitar_codigo_voofacil"):
        email = st.text_input("E-mail da administração", max_chars=254)
        if st.form_submit_button("Enviar código de acesso"):
            _enviar_codigo(email, destinatario, st.session_state)
            st.info("Se o e-mail estiver autorizado, o código chegará na sua caixa de entrada.")
    with st.form("validar_codigo_voofacil"):
        codigo = st.text_input("Código de acesso", type="password", max_chars=8)
        if st.form_submit_button("Entrar"):
            if _conferir_codigo(codigo, estado, monotonic()):
                token = _criar_sessao(destinatario, agora)
                estado["voofacil_token_sessao"] = token
                estado["voofacil_cookie_pendente"] = token
                st.rerun()
            st.error("Código inválido ou expirado. Você pode pedir um novo código.")
    return False
