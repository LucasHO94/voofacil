# VooFácil — monitor de passagens aéreas

Bot pessoal que monitora preços de passagens aéreas (rota específica ou
origem → região/país inteiro), guarda o histórico e alerta por e-mail ou Telegram quando o preço cotado
é igual ou menor que o máximo configurado.

Projeto independente — não compartilha código, banco ou repositório com
nenhum outro projeto do workspace.

## 1. Instalação

```bash
python -m venv .venv
.venv\Scripts\pip install -e ".[dev]"
copy .env.example .env
```

Edite o `.env` com suas chaves (nenhuma é obrigatória para começar — o app
degrada graciosamente sem elas, só não varre/alerta):

| Variável | Onde conseguir | Obrigatória? |
|---|---|---|
| `TP_TOKEN` | Cadastro grátis em [travelpayouts.com](https://www.travelpayouts.com) (programa de afiliados Aviasales) → token no painel | Sim, para varrer preços |
| `SERPAPI_KEY` | Cadastro em [serpapi.com](https://serpapi.com) (free tier 250 buscas/mês) | Não — sem ela, os alertas saem sem confirmação ao vivo |
| `TELEGRAM_TOKEN` / `TELEGRAM_CHAT_ID` | Fale com `@BotFather` no Telegram (`/newbot`), depois mande `/start` ao bot e leia seu `chat_id` em `https://api.telegram.org/bot<TOKEN>/getUpdates` | Não — sem ela, sem alerta no Telegram |
| `SMTP_USER` / `SMTP_PASSWORD` / `ALERT_EMAIL_TO` | Uma senha de app do Gmail (não a senha normal da conta) | Não — sem ela, sem alerta por e-mail |

**Nunca** commite o `.env` nem o banco (`data/*.db`) — já protegidos pelo
`.gitignore`. Antes de qualquer `git push`, rode `git ls-files` e confira.

## 2. Uso do dia a dia

### Painel (criar/ver monitoramentos)

```bash
.venv\Scripts\streamlit run voofacil\app\Painel.py
```

Abre em `http://localhost:8501` (ou a porta configurada). Lá dá para criar
watches de rota específica ou de região, ver o histórico de preços em
gráfico e a lista de alertas enviados. O botão "Varrer agora" roda uma
varredura pontual — a varredura periódica de verdade é o worker (seção 3).

### Linha de comando (alternativa ao painel)

```bash
.venv\Scripts\python scripts\seed_watch.py rota GRU LIS 2026-09-01 2026-09-30 --limite 3500
.venv\Scripts\python scripts\seed_watch.py regiao GRU europa 2026-09-01 2026-11-30 --limite 4000
.venv\Scripts\python scripts\seed_watch.py listar
```

Regiões disponíveis: `brasil_capitais`, `nordeste`, `america_sul`, `europa`,
`america_norte`, `asia` (editável em `scripts/seed_watch.py`, dict `REGIOES`).
Só a região `europa` tem `kgmid` cadastrado para a busca ampla via SerpApi
Explore (`ARRIVAL_AREA_ID`); as demais funcionam com a lista curada, só sem
o Explore diário.

## 3. Rodando a varredura periódica

O worker é um **processo separado** do painel — nunca roda dentro do
Streamlit. Duas formas de operar, escolha uma:

> **Antes de tudo, o modelo mental certo:** o horário que você configura é um
> **"não antes de"**, não um compromisso de pontualidade. Detalhes em
> "Como o worker decide se roda (modelo catch-up)", mais abaixo.

### Opção A — Windows Task Scheduler (recomendada para uso contínuo)

```powershell
.\scripts\instalar_tarefas_windows.ps1
```

Cria **uma única** tarefa agendada (`VooFacil-Poll`) rodando
`python -m voofacil.worker --auto` a cada `agendamento_poll_minutos` minutos
(15 por padrão) indefinidamente. A cada execução o worker consulta o banco e
decide sozinho se algum horário ficou para trás desde a última execução (ver
"Como o worker decide se roda" abaixo) — a tarefa em si nunca muda, só o
banco. Por padrão só roda com você logado (sem senha, sem admin). Para rodar
mesmo desconectado, use
`-RodarDesconectado` (pede senha da sua conta e precisa de PowerShell como
administrador). Para remover: `.\scripts\instalar_tarefas_windows.ps1 -Remover`.

Veja/gerencie em `taskschd.msc` → pasta `VooFacil`.

### Opção B — Worker como daemon (rodar manualmente ou via serviço)

```bash
.venv\Scripts\python -m voofacil.worker            # fica rodando: poll a cada agendamento_poll_minutos, chama job_auto()
.venv\Scripts\python -m voofacil.worker --auto      # roda job_auto() uma vez (mesma decisão do poll) e sai
.venv\Scripts\python -m voofacil.worker --once      # varredura única, sai (ignora o banco — sempre roda)
.venv\Scripts\python -m voofacil.worker --once-explore   # busca ampla única, sai (idem)
```

Use esta opção se preferir manter um terminal/serviço próprio ligado (ex.:
numa VPS Linux com `systemd`/`screen`, em vez do Task Scheduler do Windows).
`--once`/`--once-explore` continuam existindo tal qual antes — não dependem
do banco nem do horário atual, servem para teste manual e para o botão
"Varrer agora" do painel.

### Mudando os horários

Os horários de varredura e de busca ampla (explore) agora são **editáveis
direto no painel Streamlit, na aba Agendamento** — adicionar, remover,
ativar/desativar e alterar hora/minuto não exige mexer em código nem
reiniciar nada, tanto localmente quanto na nuvem (o painel e o worker
compartilham o mesmo banco). Cada horário na aba mostra também o carimbo
**"última: DD/MM HH:MM"** (ou "ainda não rodou") — é olhando para ele que
você confirma, com os próprios olhos, que a automação está viva.

O `.env` (`SCAN_HORARIOS`/`EXPLORE_HORARIO`) só serve de **semente inicial**:
na primeira vez que o worker roda (`garantir_horarios_padrao`), se a tabela
de horários estiver totalmente vazia para aquele tipo (VARREDURA ou
EXPLORE), ela é populada a partir do `.env`. Depois disso o banco manda — se
você apagar tudo de propósito pelo painel, não volta a semear sozinho.

```bash
# .env — só usado para semear o banco na primeira execução
SCAN_HORARIOS=06:00,12:30,21:00   # CSV "HH:MM,HH:MM,..." — seed inicial da VARREDURA
SCAN_DIAS_SEMANA=*                 # "*"=todos os dias, ou "mon,tue,wed,thu,fri" (NÃO editável pelo painel)
EXPLORE_HORARIO=05:00              # seed inicial do EXPLORE
```

`SCAN_DIAS_SEMANA` é a única parte do agendamento antigo que continua vindo
só do `.env` — dia da semana não é editável pelo painel de propósito.

O padrão de horários semeado (madrugada/meio-dia/noite) só reflete um
espalhamento ao longo do dia — **não há evidência forte de que uma hora
específica tenha preço menor**. A pesquisa que embasou este projeto indica
que dia da semana e antecedência da compra pesam mais do que a hora exata da
busca; o espalhamento serve pra fisgar quedas de preço que aparecem/somem ao
longo do dia e para não concentrar todas as chamadas de API no mesmo
horário.

### Como o worker decide se roda (modelo catch-up)

Tanto a nuvem (GitHub Actions, ver `.github/workflows/worker.yml`) quanto o
modo daemon local usam o **mesmo mecanismo de poll**: rodam
`voofacil.worker.job_auto()` de tempos em tempos — nos disparos do GitHub
Actions na nuvem ou a cada
`agendamento_poll_minutos` no daemon local — e é o `job_auto()` que decide,
olhando o banco, se dispara a varredura e/ou o explore. Quando não há nada
devido, ele sai rápido sem gastar nenhuma chamada de API.

**O cron do GitHub Actions não é confiável — e isso não é opinião, é medição.**
Em repositório free/público a plataforma descarta a maior parte dos
agendamentos de alta frequência: dos **96 disparos/dia** que o `*/15` pede,
o histórico deste repo mostra que chegam de **4 a 7**, em horários
imprevisíveis, com 1 a 3 horas entre execuções.

Por isso o worker **não pergunta "estou no horário agora?"**. A pergunta
antiga era essa (o horário BRT de agora está a ±N minutos de algum horário
agendado?) e o resultado medido foi **zero varreduras em 4 dias**: com ~5
polls por dia caindo em minutos aleatórios contra janelas que somavam ~112
dos 1440 minutos do dia, a resposta era praticamente sempre "não" e toda
execução logava `nada agendado para agora`. A automação inteira estava morta
sem que nada acusasse erro.

A pergunta certa é **"algum horário PASSOU desde a última vez que eu
rodei?"** — o mesmo modelo do `Persistent=true` do systemd-timer ou do
misfire handling do APScheduler. Cada `HorarioAgendado` guarda um carimbo
`ultima_execucao`; `horarios_devidos()` devolve os que têm ocorrência mais
recente posterior a esse carimbo, e `marcar_executados()` carimba depois que
a varredura de fato rodou. Consequências práticas:

- **Horários pendentes compartilham uma rodada.** Se as consultas das 09:00
  e 12:00 estiverem pendentes às 13:00, a próxima rodada faz uma única busca.
  Uma oferta que expire entre as consultas pode passar despercebida.
- **Nada acumula.** A comparação é sempre contra a ocorrência *mais recente*
  do horário, então cada horário dispara no máximo uma vez por dia — um
  worker parado o dia inteiro não gera uma enxurrada de execuções atrasadas.
- **O horário que você configura no painel é um "não antes de"**, não um
  compromisso de pontualidade: o atraso pode ir de minutos a algumas horas.
  Se você precisa de pontualidade real, rode o worker como daemon/Task
  Scheduler (opções A e B acima), onde o poll é seu e não do GitHub.
- Aumentar ou diminuir `agendamento_poll_minutos` afeta só a **latência** da
  recuperação, nunca a corretude — não existe mais janela de tolerância a
  ajustar (a antiga `AGENDAMENTO_TOLERANCIA_MINUTOS` deixou de existir).

## 4. Alertas de preço

No cadastro ou na edição de um monitoramento, informe o máximo por viajante,
selecione **E-mail** ou **Telegram** e indique o destinatário. Para o Telegram,
use o ID numérico da conversa e inicie o chat com o bot. O servidor usa as
credenciais já configuradas para o canal escolhido. Monitoramentos antigos
podem continuar com os destinatários globais e podem ser alterados no painel.

Em **Voo preferido e horários de cotação**, um monitoramento de rota pode
restringir companhia, conexões e horário de partida. A tolerância de horário
admite alternativas próximas, identificadas como tal na cotação. Os números
e horários dos trechos são guardados com o preço.

Uma rota pode informar até dois horários próprios no fuso de Brasília, por
exemplo `08:00,19:00`. Em **Agendamento → Por monitoramento**, você pode editar
esses horários e conferir quando ocorreu a última consulta. Apague os horários
próprios para voltar a usar a varredura geral. **Horários gerais** mostra os
horários ativos ou pausados e as últimas execuções registradas pelo worker.
**Agendamento** também registra a última consulta automática separadamente.
Uma varredura manual preserva os horários pendentes. Em **Histórico**, passe
o cursor por uma cotação para ver se veio do agendador ou de uma busca manual.
O worker recupera o horário mais recente no próximo
disparo da infraestrutura. Cada rota com horários próprios pode usar até
quatro buscas diárias e 150 no mês, sujeitas ao teto global da SerpApi.
O acompanhamento termina na data da ida ou pode ser pausado no painel.

O fluxo **Testes do VooFacil** verifica Python 3.12 e 3.14. Faça backup antes de
executar a versão atual contra um banco existente. A migração aditiva registra
a revisão em `voofacil_schema_version`.

Publique o painel com acesso privado. No Streamlit Community Cloud, use
**Settings → Sharing → Only specific people can view this app** antes de
conectar o banco de produção. O painel abre com a sessão da conta Streamlit.
O e-mail dos alertas é configurado no monitoramento.

Para quatro viajantes com máximo de R$ 350, o alerta usa o total de até
R$ 1.400, inclusive. Em rotas com mais de um passageiro, o total precisa vir
de uma cotação com a composição cadastrada. A Travelpayouts pode contribuir
com o histórico, mas a sua tarifa individual do cache não dispara alertas
de grupo. Depois de uma entrega bem-sucedida, a mesma viagem só gera novo aviso
no mesmo canal com uma oferta mais barata.

Use **Ver oferta** junto à última cotação para abrir a busca do provedor.
O alerta por e-mail inclui o mesmo tipo de link, com os horários e números de
voo quando informados pelo provedor. O valor atual aparece na página da oferta.

O detector de oportunidades também mantém as regras de análise do histórico.
Camadas avaliadas em ordem (a primeira que disparar vence):

1. **ERROR_FARE** — preço ≤ 50% da média histórica (tarifa-erro, alerta imediato)
2. **LIMITE** — preço ≤ limite fixo que você definiu no watch
3. **NOVO_MINIMO** — preço abaixo do menor já registrado (com margem de 2% contra ruído)
4. **PERCENTIL** — preço entre os 25% mais baratos do histórico da rota+mês (só ativa após ~20 amostras, indicado sobretudo para watches de região sem limite fixo)

Cada rota tem cooldown de 12h: não alerta de novo a menos que o preço caia
ainda mais. Todo alerta tenta confirmação ao vivo via SerpApi antes de sair
(se configurada e dentro do orçamento) — sem confirmação, o alerta avisa
que o preço é de cache e pode ter mudado.

### Orçamento da SerpApi (mensal + diário)

A SerpApi é chamada em 3 pontos — não só quando acha um preço bom:

1. **Confirmação de candidato** (`confirmar_candidatos`) — só quando o
   detector já sinalizou um preço bom, antes de alertar.
2. **Varredura regular multi-fonte** (`sweep()`, watches ROTA) — em
   **toda** varredura, para comparar Travelpayouts + Google Flights lado a
   lado ("estilo Skyscanner"), independente do preço.
3. **Busca ampla diária** (`executar_explore`, watches REGIAO) — 1x/dia
   por região cadastrada, também independente do preço.

Por isso existem DOIS limites, aplicados juntos (basta um estourar para
bloquear): `serpapi_orcamento_mes` (free tier, padrão 250/mês) e
`serpapi_orcamento_dia` (padrão 8/dia — evita que uma varredura com muitos
watches ROTA gaste o mês inteiro em poucos dias). Sem orçamento, a SerpApi
simplesmente some da rodada — o alerta continua saindo, só sem confirmação
ao vivo.

Esses parâmetros (cooldown, margens, orçamento mensal/diário) ficam em
`voofacil/config.py` e podem ser sobrescritos no `.env`
(`SERPAPI_ORCAMENTO_MES`, `SERPAPI_ORCAMENTO_DIA`).

## 5. Diagnóstico

- **"Falha calendar ... TP_TOKEN ausente"**: normal sem token configurado; a
  varredura roda mas não traz cotações.
- **Endpoints da Travelpayouts podem ter migrado de versão** — antes de
  confiar no monitoramento, rode:
  ```bash
  .venv\Scripts\python scripts\smoke_tp.py GRU LIS
  ```
  Se nenhum endpoint responder, o cliente em `voofacil/providers/travelpayouts.py`
  precisa ser adaptado à API nova (ver comentários no topo do arquivo).
- **Testes**: `.venv\Scripts\python -m pytest -q` (tudo offline, sem chamar
  APIs reais).
