# Pull requests neste fork

Como abrir, descrever, mergear e registrar uma pull request neste fork. O [`AGENTS.md`](../AGENTS.md) manda ler este arquivo antes de abrir ou mergear uma PR.


Valem para as pull requests abertas neste repositório (caioamral/securo).

## Texto da pull request

- Escreva o título e a descrição em **português**. O título segue o commit convencional (`feat:`, `fix:`, ...), com o resumo em português.
- A descrição começa pela parte **de negócio** e só depois vem a parte técnica, nesta ordem:

```markdown
## Resumo
O que muda para quem usa o Securo, em uma ou duas frases.

## Funcionalidade
Nome da funcionalidade criada ou alterada (ex.: Plano de caixa, Orçamento vs. realizado)
e onde ela fica no app (página, menu, aba).

## Regras de negócio
- Regras novas ou alteradas: o que passa a ser calculado, considerado, bloqueado ou
  permitido, com um exemplo concreto quando ajudar.
- "Nenhuma" quando não houver.

## Mudanças de UX/UI
O que muda na tela, com **antes e depois** lado a lado (capturas reais do app ou, se não
der para rodar a tela, um mockup). "Nenhuma" quando a mudança não toca a interface.

| Antes | Depois |
|---|---|
| ![antes](...) | ![depois](...) |

## Verificação de números
Obrigatória quando a mudança pode alterar um valor que o app mostra ou grava (skill `qa-numeros`, ADR 0116). Se o valor aparece na produção, registre também a previsão feita antes do merge e a conferência depois do deploy (passo 9 da skill).
A previsão do que devia mudar, os cenários rodados (`demo`, `edge`, outros) e a tabela antes/depois do
`qa_diff.py` com a explicação de cada diferença; "Nenhuma diferença" (com os cenários) quando nada mudou;
"Não se aplica" quando a mudança não toca cálculo.

## Verificação de performance
Obrigatória quando a mudança acrescenta consulta, leitura pesada ou tela (regra de performance acima). Antes do merge: consultas por rota ou tela, antes e depois, e o teste que as fixa; resultado do `perf_probe.py --compare`. Depois do deploy, só se a rota ficou mais pesada: `Server-Timing` com o cache quente contra o valor da main medido antes do merge, registrado em comentário na PR. "Não se aplica" quando a mudança não toca consulta nem rota.

## Detalhes técnicos
Arquivos e serviços principais, migrations, endpoints novos ou alterados, decisões (ADR).

## Como testar
Passos para verificar.

### Testes rodados
**Por tarefa, rode só os testes relevantes e os tangentes. Não rode a suíte inteira do backend nem a do frontend** (nem sugira ao mantenedor rodá-las): a suíte completa é do CI, que roda em toda PR e, na `main`, uma vez por dia (e à mão, em Actions → CI → Run workflow).
- **Relevantes**: os testes do que você mudou (o serviço, a rota, o componente, a migration).
- **Tangentes**: tudo o que lê ou mostra o mesmo número ou comportamento por outro caminho. Mudou um cálculo? Rode também onde ele aparece: relatórios, dashboard, plano de caixa, orçamento, fechamento do mês, MCP, notificações, exportação. Ache-os procurando o nome da função ou do serviço em `backend/tests/` e no mapa do `AGENTS.md`, e no frontend os testes das telas e dos componentes que o exibem.
- **Lint e tipos** do que tocou: `ruff check .`, `ty check .`, `npm run lint`, `npm run build`, e os scripts de CI pertinentes (`check_doc_paths.py`, `check_migration_chain.py`).
- **Outros**: verificação manual no app, preview por cliente MCP, Postgres, Playwright, `qa-numeros` quando o valor mostrado pode mudar, ditos por extenso.
Na descrição, liste exatamente os arquivos ou pastas de teste que rodou e o resultado de cada um, separando relevantes de tangentes. Escreva "Suíte completa: não rodada (fica para o CI)" quando for o caso, e "Não rodado" com o motivo para o que ficou de fora. Só escreva "suíte inteira" se de fato a rodou, com o total. Não escreva só "testes passam".

## Checklist
(o checklist de `.github/PULL_REQUEST_TEMPLATE.md`, marcando o que foi feito)
```

- **Label `validada`, posto por quem faz o merge**: quando o mantenedor pedir o merge, o agente que mergeia põe o label `validada` logo depois do merge (`gh api -X POST repos/caioamral/securo/issues/<N>/labels -f 'labels[]=validada'`), desde que tenha rodado os testes relevantes e tangentes daquela PR, listados com o resultado em "Testes rodados", e a verificação de números (`qa-numeros`) quando a PR pode mudar um valor. Se faltou algo, rode antes do merge; se não der, não ponha o label e diga ao mantenedor o que ficou de fora. PR com o label `skip` não recebe `validada`. A seção "Testes rodados" é o registro do que foi conferido em cada PR, então ela precisa estar correta e completa.
- **Label `skip`, posto por quem abre a PR**: ao abrir (ou atualizar) a PR, se ela mexe só em documentação (`AGENTS.md`, `README.md`, `CONTRIBUTING.md`, `docs/`) e não muda `backend/`, `frontend/`, `alembic/`, `deploy/`, `render.yaml`, `.github/workflows/` nem uma capacidade importante (MCP, administração), ponha o label `skip` logo depois de criá-la: `gh api -X POST repos/caioamral/securo/issues/<N>/labels -f 'labels[]=skip'`. Elas não precisam de deploy. Na dúvida, não ponha: o mantenedor decide. Se um commit posterior tocar algo fora de documentação, tire o label (`gh api -X DELETE repos/caioamral/securo/issues/<N>/labels/skip`). O label `validada` é posto no merge, como descrito acima.
- Capturas de tela: tire com o Playwright (`deviceScaleFactor: 2`), do mesmo estado da tela antes (na main) e depois (na branch). **Obrigatórias em toda PR que muda a interface** (tela, componente, texto visível, layout): sem captura, a PR não está pronta. Podem ser da demo pública (`DEMO_ENABLED`) ou de dados fictícios; não precisam ser dados reais. Faça o máximo para anexá-las, gastando o mínimo possível: um script Playwright curto e reaproveitável, só as telas tocadas, um estado por imagem, sem iterar em ajustes visuais. Se não der para rodar a tela, use um mockup e diga por quê. Publique as imagens na branch `pr-assets` (órfã, só imagens, uma pasta por PR, ex.: `pr-assets/<branch>/antes.png`) e use na PR o link `https://raw.githubusercontent.com/caioamral/securo/<sha do commit em pr-assets>/<caminho>`. Nunca comite capturas na branch da funcionalidade.

## README

- O README continua em **inglês**, mesmo com a PR em português.
- Quando a PR cria uma funcionalidade ou muda o que uma faz, atualize a lista **Features** do README (a mesma que vem do upstream): acrescente ou ajuste a linha da funcionalidade, com o estado atual e os links das PRs que a fizeram. Um interruptor opcional novo entra também em **Optional capabilities**. Correções acrescentam só o parágrafo do changelog.
- **Toda PR ganha um parágrafo novo no Changelog** (seção This fork → Changelog do README), no topo, nunca reescrevendo os anteriores:

```markdown
**AAAA-MM-DD · [#N](https://github.com/caioamral/securo/pull/N) · Nome da funcionalidade: o que mudou.** Um parágrafo curto dizendo o que muda para quem usa o app (a regra nova, a tela nova, o que deixou de acontecer).
```

  - A data é a do dia em que a PR foi aberta, em UTC. Se o merge sair em outro dia, corrija a data antes do merge.
  - O número da PR só existe depois que ela é aberta: abra a PR e depois faça o commit com o parágrafo já com o número certo.
- Na descrição da PR, em "Detalhes técnicos", diga o que mudou no README.

## Merge

- **Só mergeie com o CI verde no último commit da PR**: todos os checks do workflow CI concluídos com sucesso (os pulados por não se aplicarem contam como verdes). Com algum job vermelho, ainda na fila ou rodando, não mergeie: corrija a causa ou espere terminar e diga ao mantenedor o que falta. O deploy do dia vem só depois dos merges, então ele também espera o CI da main.
- Quando o mantenedor pedir o merge, use sempre **squash**, com o título da PR como título do commit. O GitHub exclui a branch mergeada sozinho Logo depois, ponha o label `validada` (regra acima).
- Depois do merge, remova o que você criou localmente: as worktrees (`git worktree remove`) e as branches locais (`git branch -D`), incluindo as de capturas de tela. A branch remota o GitHub já exclui. Não apague nada que você não criou.
- Ao fim de cada PR, diga ao mantenedor o que conferir **em produção** depois do deploy do dia: a tela e o passo, em uma ou duas linhas. O mantenedor não usa mais o Securo local (Docker): não peça `docker compose up` nem outro passo de teste local.
- Deploy em produção (Render): **1x por dia, com todas as PRs mergeadas no dia**, pela rotina `/deploy-do-dia` (`.claude/skills/deploy-do-dia/SKILL.md`), chamada pelo mantenedor ao fechar o dia. Cada deploy no Render Free custa ~11 MiB de egress da Supabase em aquecimento de cache, por isso **não chame `trigger_deploy` ao mergear uma PR** e não peça ao mantenedor para disparar o deploy dela: ela espera o deploy do dia. O `autoDeployTrigger` do `render.yaml` fica `off`, então nada publica sozinho. PR com o label `skip` não precisa de deploy. Flag nova nunca liga no deploy em que sobe, e variável de ambiente entra agrupada nesse deploy, nunca em restart separado. Só com pedido do mantenedor há deploy fora do dia: correção urgente de número errado em produção, migration que precisa ir separada, hotfix de indisponibilidade. Ao abrir uma PR, inscreva-se nela com `subscribe_pr_activity` para acompanhar o CI e o merge; o merge, com o CI verde, é o último passo da PR.

## Backlog (registro do que muda no Securo)

O mantenedor mantém o quadro "Backlog do Securo" (artefato do Claude, `https://claude.ai/artifact/W1p4WaAU6wfmVMTEzRSMZT`) com o que foi feito no app. Quem faz a mudança registra um card em **Feito**, sem precisar que o mantenedor peça.

- **Vira card**: uma mudança que o mantenedor percebe no uso do Securo: capacidade nova ou melhorada (inclusive do MCP), regra de negócio corrigida que mudou um número exibido, relatório ou tela melhorada, configuração ou decisão que muda como o app funciona (ligar o e-mail, mudar o dia de fechamento do cartão), ajuste de dados relevante (importar um extrato, acertar faturas).
- **Não vira card**: investigação que não mudou nada; refatoração, teste ou lint sem efeito visível (a não ser um problema que o mantenedor queira acompanhar, como um teste quebrado na main); passos intermediários de algo maior, que entram no card do todo; melhorias do próprio quadro.
- **Um card por mudança, não por PR**: várias PRs do mesmo assunto ficam em um card só, com os links nas notas. Se a coisa evolui depois, atualize o card existente e acrescente a data nas notas, em vez de criar outro. Nem toda mudança passa por PR: ajustes de dados e de configuração também ganham card.
- **Conteúdo**: o título diz o que mudou para quem usa, não o que foi mexido no código. As notas têm uma ou duas linhas do que mudou, a causa quando era um erro, e os links das PRs. Tipo (`feature` para capacidade, `fix` para correção, `manual` para tarefa feita à mão), prioridade, etiquetas das áreas já existentes no quadro (Dívidas, Cartões e faturas, Ativos e investimentos, Orçamento, Relatórios, Caixa e planejamento e as demais) e a data de conclusão em UTC.
- **Como**: o estado do quadro fica em JSON dentro da página (`<script id="state">`, com `items` e `log`). Edite com `edit_version` no artefato, `shared_live` igual ao `read` que `get_artifact` devolve, inserindo o item e uma linha `Criado: ... (Feito)` no `log`. Se a publicação der conflito, o mantenedor salvou pelo quadro ao mesmo tempo: leia de novo e refaça a edição.
- **Id do card**: a edição por `edit_version` não passa pelo código do quadro, então nada confere o id. Antes de inserir, procure o maior número de id no `items` (ids como `i107`) e use o seguinte, e deixe o `"n"` do fim do JSON em um número acima do id usado (o quadro usa `n` ao criar card pela tela). Ids repetidos já causaram dois cards `i107`. Se mesmo assim houver repetido, o quadro renumera o segundo ao abrir e registra no `log`, o que pode quebrar menções a esse id nas notas de outros cards.
