---
name: qa-numeros
description: QA de números antes/depois. Use SEMPRE que uma mudança puder alterar um valor que o app mostra ou grava (receita/despesa, saldo, fatura, orçamento, relatório, previsão, câmbio, período, fuso, categorização, regra, migration que altera dados) e antes de abrir ou atualizar a PR. Roda o mesmo mundo fixo na main e na branch, compara tudo e obriga a explicar cada diferença.
---

# QA de números: antes × depois

Testes dizem "o resultado esperado pelo teste continua igual". Esta skill responde outra pergunta: **o que mudou nos números que a pessoa vê, e faz sentido?** Toda diferença precisa de explicação; nenhuma é aceita só porque "o teste passa".

## Quando usar

Qualquer mudança em: `app/services/_query_filters.py`; serviços de relatório, dashboard, orçamento, saldo, fatura, forecast, plano de caixa, câmbio (`*_service.py` do mapa em `docs/map/`); `amount`, `amount_primary`, `amount_account`; o que conta como receita, despesa, transferência ou período; fuso e `app_today()`; regras e categorização; migration ou backfill que toca dados; ferramentas MCP que devolvem valores. Na dúvida, rode: leva um minuto.

Não precisa quando a mudança só mexe em texto, estilo ou rota sem número.

### Qual prova pesa mais

`demo` e `edge` são mundos fixos e fictícios: só pegam o que alguém lembrou de montar, e numa mudança que não toca esses casos dão "Nenhuma diferença" por construção. Por isso:

- **Mudança que só muda como se calcula** (cache, desempenho, refatoração, ordem de leitura): a prova principal é o snapshot de produção antes e depois (passo 9). `demo` e `edge` entram como complemento barato, e "Nenhuma diferença" neles não vale como evidência sozinha.
- **Mudança que muda a regra de um número** (o que conta como receita, despesa, saldo, período, categoria): `demo` e `edge` continuam obrigatórios, com um cenário novo no `edge` que exercite a regra (moeda estrangeira, estorno, divisão com pessoa etc.); sem esse cenário a execução não testa nada. O snapshot de produção confirma depois.
- Na PR, diga o que o cenário cobre e o que não cobre.

## Roteiro

1. **Preveja.** Antes de rodar, escreva em uma linha: "espero que mude X em Y, e nada mais". Sem previsão não há como saber se o resultado surpreendeu.
2. **Antes (main).** Worktree limpo da main, medido com a ferramenta da branch (a main pode não tê-la):
   ```bash
   git fetch origin main && git worktree add ../securo-qa-main origin/main   # se ainda não existir
   cd backend
   python scripts/qa_snapshot.py --into ../../securo-qa-main --out /tmp/qa/antes.json \
       --runner "uv run --project $PWD pytest"
   ```
3. **Depois (branch).** `python scripts/qa_snapshot.py --out /tmp/qa/depois.json` (use `uv run python ...` se o Python do sistema não tiver as dependências). Gera um arquivo por cenário: `demo` (a vida fictícia da demo, 6 meses, cartões, parcelas, recorrências, metas) e `edge` (casos de borda: outra moeda, transferência com e sem categoria, estorno, virada de mês, fechamento de fatura, categoria com entrada e saída separadas).
4. **Compare.** `python scripts/qa_diff.py /tmp/qa/antes-edge.json /tmp/qa/depois-edge.json --out /tmp/qa/relatorio-edge.md` (e o mesmo para `demo`). Sai com código 1 se houver diferença não explicada ou invariante quebrado.
5. **Explique cada diferença**, uma a uma:
   - **Esperada**: diga a regra que a causa e confira com **um cálculo independente** (à mão, ou uma consulta direta ao banco), não com o próprio código novo. Marque com `--allow 'leitura:caminho*'` e repita o diff.
   - **Suspeita** (fora da previsão, de outra tela, de outra moeda, de outro mês, de sinal contrário): investigue até a causa. Corrija o código ou refine a previsão; **nunca** "ajuste" o snapshot para passar.
   - Diferença **faltando** (você esperava mudança e não veio): o cenário não cobre o caso. Acrescente o caso em `backend/tests/qa_support/scenarios.py` (no `edge`) e repita antes e depois.
6. **Olhe além do número** (a tabela do diff mostra tudo isto; leia com estas perguntas):
   - *Conjuntos*: entraram ou saíram linhas num total? Um total igual pode esconder uma troca (`added`/`removed`).
   - *Classificação*: algo mudou de receita para despesa, para transferência, ou para fora do cálculo?
   - *Datas e períodos*: algo caiu em outro mês, outra fatura, outro dia (virada de mês, fechamento do cartão, fuso)?
   - *Moedas*: valor por moeda e `amount_primary` mudaram de forma coerente? Uma moeda mexeu e a outra não?
   - *Telas que deveriam concordar* (dashboard × relatório × orçamento × MCP): se uma mudou e a outra não, é bug ou é regra deliberada? Os invariantes cobrem os casos conhecidos; acrescente um quando achar um novo (`backend/tests/qa_support/invariants.py`).
   - *Forma*: campo novo, removido ou renomeado (aparece como `added`/`removed`); a MCP e o frontend ainda entendem?
   - *Contagens e ordem*: itens a mais ou a menos; listas reordenadas.
   - *Dados gravados*: migration ou backfill? Compare contagem e soma das tabelas afetadas antes e depois (consulta direta), e se é reversível.
   - *Interface*: se a tela mudou, capturas antes/depois (o `docs/pr-guide.md` descreve o fluxo `pr-assets`), incluindo moeda, modo privacidade e idioma quando o formato mudou.
   - *Desempenho*: se mexeu em consulta pesada, compare o tempo da leitura nos dois checkouts e o número de queries.
7. **Registre na PR** a seção "Verificação de números": previsão, cenários rodados, a tabela das diferenças (ou o trecho relevante do relatório) com a explicação de cada linha, e "Nenhuma diferença" quando for o caso, dizendo quais cenários rodaram.
8. **Limpe**: `git worktree remove ../securo-qa-main` (você o criou) e apague os arquivos de /tmp/qa.
9. **Depois do deploy, confira na produção** (PR que mexe em número que a produção mostra; o deploy do Render é o do dia, pela `/deploy-do-dia`, ver o `docs/pr-guide.md`). Os mundos `demo` e `edge` só cobrem os casos que alguém lembrou de montar; os dados reais mostram o resto. O roteiro:
   - **Antes do deploy, tire o snapshot de produção** (no deploy do dia é o passo 2 da `/deploy-do-dia`; a previsão número a número vai na PR, antes do merge): leia pelo MCP do Securo **todos os números que a mudança pode mexer** e salve num arquivo no scratchpad, com o "hoje" do servidor anotado, o código (commit da main) e a **previsão** escrita número a número. Não se limite ao que a mudança toca direto: procure quem mais lê o mesmo serviço (`grep` do nome da função e o mapa do `AGENTS.md`) e confira se esqueceu alguma tela. A lista de partida, a filtrar pelo que a mudança alcança: faturas dos cartões (`get_card_bills`), parcelamentos (`get_installments`), painel inicial e previsão de caixa (`get_dashboard_snapshot`, `get_cash_plan`), assinaturas e hábitos (`get_card_recurring`), dívidas (`get_debt_overview`), Renda × Consumo, livre para gastar, relatórios (`get_cash_flow`, orçamento vs. realizado, categorias), orçamentos e fechamento do mês, agendadas (`list_recurring_transactions`), contas e saldos, notificações. Marque como **controles** o que NÃO deve mudar (inclusive `get_cashflow_forecast`, que tem código próprio), para provar que nada vazou.
   - **Depois do deploy `live`**: leia as mesmas telas e compare com o resumo e com a previsão. Separe o que não vem do código: lançamentos novos do sync (liste as transações novas entre as duas leituras), o "hoje" andando e dados que o sync pode reescrever (ex.: dia de fechamento do cartão).
   - **Explique cada diferença com um cálculo independente**; uma que a previsão não cobria (como a folga de orçamento que some quando a parcela entra na mesma categoria) precisa de causa achada, não só de "faz sentido". Diga na PR ou ao mantenedor o que ficou sem conferir.
   - Leituras grandes (`get_cash_plan`) vão para disco; compare com `jq`, não de memória.

## Limites da ferramenta (diga na PR se importarem)

- Os dois mundos são pequenos e fixos; um caso que eles não cobrem não aparece. Acrescente o caso.
- Hoje congelado em 2026-04-28 (`--today` muda). O relógio só é congelado em `app/core/app_clock.py`; código que chama `datetime.now()`/`date.today()` direto (proibido pelo ADR 0009) não é congelado.
- Roda em SQLite como os testes: comportamento que depende do PostgreSQL (`to_char`, semanas ISO, arredondamento do banco) precisa de conferência à parte, com `POSTGRES_TEST_URL`.
- Listas de objetos são ordenadas antes de gravar (empates vêm em ordem de id aleatório): mudança só de ordem não aparece. Se a ordem é o ponto da mudança, confira à mão.
- Fatias de "top N" com empate podem trocar de item entre duas execuções de código diferente; leia essas diferenças com cuidado.

## Arquivos

`backend/scripts/qa_snapshot.py` (gera), `backend/scripts/qa_diff.py` (compara), `backend/tests/qa_support/` (`scenarios.py` mundos, `runner.py` leituras e congelamento do relógio, `invariants.py` regras que sempre valem), `backend/tests/test_qa_snapshot.py`, ADR 0116.
