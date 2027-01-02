---
name: deploy-do-dia
description: Deploy diário do Securo no Render, 1x por dia com todas as PRs mergeadas no dia. Use SOMENTE quando o mantenedor pedir "deploy do dia" (/deploy-do-dia). Lista as PRs desde o último deploy, soma os diffs de números declarados, tira snapshot de produção pelo MCP antes e depois, deploya a HEAD da main e compara o salto com a soma. Nunca roda sozinha nem em horário fixo.
---

# Deploy do dia

Cada deploy no Render Free custa ~11 MiB de egress da Supabase (aquecimento de cache), e várias PRs são mergeadas por dia. Por isso **não há deploy por PR**: o mantenedor chama esta rotina ao fechar o dia, e ela publica a `main` inteira uma vez. Sem horário automático.

Isto substitui, na prática, o "chame `trigger_deploy` ao mergear" do `docs/pr-guide.md`: PR mergeada espera o deploy do dia. Exceções, **só a pedido do mantenedor**: correção urgente de número errado em produção, migration que precisa ir separada, hotfix de indisponibilidade.

Serviço: `securo`, `srv-dcdjl6uk1f9s738r9dqg`, workspace `tea-d4mtvhnpm1nc73d83u70`.

## Regras que valem sempre

- **Flag nova nunca liga no mesmo deploy em que sobe**, salvo pedido explícito do mantenedor. A flag liga num deploy seguinte (e variável de ambiente é agrupada, ver abaixo).
- **Variável de ambiente entra agrupada neste deploy**, nunca em restart separado. Se há variável a mudar, use `update_environment_variables` com o deploy do passo 3 (ou deixe para ele), nunca um restart avulso.
- Nada de corrigir direto na `main`, redeployar ou ligar flag para testar quando algo não bater (passo 7).
- Não deploye sem passar pelos passos 1 e 2.

## Passos (nesta ordem)

### 1. Último deploy e PRs desde então

1. Descubra o último commit deployado. Fonte principal: a memória do projeto, nota `project_ultimo_deploy_commit` (leia com `memory_list`/`memory_read`). Confira com `mcp__Render__list_deploys` (último `live` do serviço, campo do commit). Se os dois divergirem, pare e pergunte qual vale.
2. Atualize a `main` local (`git fetch origin main`) e liste os commits `<ultimo>..origin/main`. Cada commit `(#N)` é uma PR mergeada; pegue o corpo de cada uma com `gh api repos/caioamral/securo/pulls/N`.
3. De cada PR, leia a seção **"Verificação de números"** (a do template do `docs/pr-guide.md`; aceite também o título "Impacto em números"): a previsão do que devia mudar, número a número, e se há flag nova, migration, variável de ambiente. PR com label `skip` (só documentação) não pesa, mas liste.
4. **Some os diffs esperados** em uma tabela: tela/ferramenta MCP, número, diff esperado, PR de origem. Marque os **controles** (o que não deve mudar).
5. **Se alguma PR que mexe em número (regra de "Quando usar" da skill `qa-numeros`) estiver sem diff declarado, PARE e avise o mantenedor antes de deployar**, dizendo qual PR e o que falta.
6. Liste também: flags novas (o que ligar depois, não agora), migrations novas, variáveis de ambiente a mudar, CI não verde na `main`. A CI da `main` roda só na rodada automática diária: **não dispare outra**, mesmo que haja commits depois dela (o que entrou por PR já passou na CI da PR). Confira a última rodada (`gh api "repos/caioamral/securo/actions/workflows/ci.yml/runs?branch=main&event=schedule&per_page=1"`): se estiver vermelha, ou se não houver rodada nas últimas 36 h, pare e avise.

Se não houver nenhuma PR nova além das `skip`, diga isso e pergunte se ainda assim deseja deployar (normalmente não).

### 2. Snapshot pré-deploy (minutos antes)

Pelas ferramentas MCP do Securo (`mcp__Securo-5b4f_MCP__*`; se o servidor MCP estiver fora, diga e pare), leia **só os números que as PRs da lista podem mexer, mais os controles**. **Não leia tudo "por garantia"**: cada leitura fria monta a tela inteira na memória do servidor (512 MB no plano Free, dividido com o worker), e parte não é devolvida. Em 22/12/2026, um snapshot com cerca de 125 leituras deixou o processo perto do limite e ele caiu por falta de memória minutos depois.

Monte a lista pela tabela, juntando as linhas de todas as PRs (os nomes das telas são os do passo 9 da skill `qa-numeros`):

| A PR mexe em | Leia |
|---|---|
| Receita, despesa, categorias | painel, categorias, Renda × Consumo, relatório de receitas × despesas, orçado × realizado |
| Cartão e faturas | contas, faturas dos cartões (`get_card_bills`) |
| Parcelamentos | `get_installments`, faturas |
| Assinaturas e hábitos | `get_card_recurring` |
| Dívidas e empréstimos | `get_debt_overview`, cronograma do empréstimo |
| Ativos, caixinhas, aportes | ativos e aportes só dos ativos afetados, Renda × Consumo |
| Previsão de caixa | `get_cash_plan`, livre para gastar |
| Pessoas e divisões | saldos dos grupos |
| Só desempenho, tela ou texto | nada além dos controles |

- **Controles:** no máximo duas leituras pesadas (plano de caixa, dívidas, fluxo de caixa, Renda × Consumo, livre para gastar) além das que a tabela já pede.
- **Cada tela uma vez.** Um mês que já vem dentro de outra resposta não se pede de novo (Renda × Consumo traz os meses anteriores). Transações: só as do período em disputa, para achar o que o sync trouxe.
- **PR grande** (sync com o upstream, mudança em `_query_filters.py`): a lista é mais larga; junte todas as linhas que ela alcança e diga o que ficou de fora.

Guarde em arquivo no scratchpad da sessão, com: hora, "hoje" do servidor, commit da `main`, commit atualmente em produção e a lista de leituras (o passo 5 repete exatamente as mesmas). Leituras grandes (`get_cash_plan`) vão para disco e se comparam com `jq`.

Anote junto as **transações novas do sync** que entrarem entre as duas leituras (liste-as), porque dado novo pode entrar durante o dia e o sync pode reescrever dados.

### 3. Deploy da HEAD da main

`mcp__Render__trigger_deploy` no serviço `securo`, sem fixar commit (HEAD da `main`). Informe o id do deploy e o commit. Só aqui entram, no mesmo deploy, as variáveis de ambiente agrupadas aprovadas. **Não ligue flag nova.**

### 4. Confirmar o serviço

- `mcp__Render__list_deploys`/`get_deploy` até o deploy ficar `live` (sem esperar com sleep longo; confira em intervalos).
- Health do serviço (`get_service`) e `mcp__Render__list_logs` do deploy: migrations aplicadas **sem erro** (procure o `alembic`/`migrate`, `Traceback`, `ERROR`) e a revisão esperada.
- Se o deploy falhou ou o health não fecha, pare e mostre os logs. Não redeploye por conta própria.

### 5. Snapshot pós-deploy e comparação

Tire as mesmas leituras do passo 2, e só elas, logo depois do `live` (com o cache quente se for preciso reabrir a tela uma vez). **Compare o salto pré × pós com a soma dos diffs declarados**, nunca com valores de dias antes: dado novo pode ter entrado durante o dia. Separe o que não vem do código: transações novas do sync entre as duas leituras, "hoje" andando, dados que o sync reescreve (ex.: dia de fechamento do cartão). Explique cada diferença com cálculo independente; controles precisam ficar iguais.

### 6. Resumo ao mantenedor (curto)

- **Subiu**: commit, id do deploy, PRs (número e título).
- **Conferiu item a item**: tabela esperado × observado, com OK/diferença.
- **Pendências**: flags para ligar (num deploy seguinte), QA que depende de sync bancário, variáveis de ambiente pendentes, lembretes a criar (por exemplo a medição da `NUMBER_HISTORY_ENABLED`), o que conferir na produção.

Só depois de tudo conferido, **registre o deploy** (abaixo).

### 7. Se o salto não bater com a soma

**Pare.** Mostre a diferença não explicada com evidência (valores pré, pós, esperado, leitura que prova, transações novas do sync, causa candidata). Aguarde a decisão do mantenedor. Não corrija direto na `main`, não redeploye, não ligue flag para testar. O deploy já feito fica como está; **registre-o mesmo assim** como "deployado, com diferença em aberto", para a próxima rodada saber de onde partir.

## Registro do último deploy

A cada deploy `live` (conferido ou com diferença em aberto), atualize a memória do projeto (nota `project_ultimo_deploy_commit`, com `memory_str_replace`) com: commit completo e abreviado, data, id do deploy no Render, PRs incluídas, status (conferido / diferença em aberto) e flags ainda por ligar. A memória do projeto sobrevive ao container; arquivo local fora do repositório não sobreviveria.

Último deploy conhecido na criação desta rotina: `07cc03a`, de 20/12/2026.
