# Securo online de graça: Render + Supabase

Este guia coloca o Securo na internet sem custo, com os dados no Supabase e o app no Render. Não precisa de terminal: tudo é feito clicando nos painéis dos dois sites. A decisão e os limites estão no [ADR 0095](adr/0095-free-hosting-on-render-and-supabase.md).

**Como fica:**

```
Você / Claude / Pluggy
        │  https://securo-xxxx.onrender.com   (um endereço só)
        ▼
 Render: 1 serviço grátis (o app inteiro: telas, API, tarefas, MCP)
   + Redis grátis do próprio Render
        │
        ▼
 Supabase: banco de dados (Postgres) e anexos (Storage)
```

**Tempo:** cerca de 40 minutos, quase todo esperando o primeiro deploy.

**Antes de começar, tenha à mão** um gerenciador de senhas (ou um bloco de notas seguro): você vai copiar quatro valores secretos do Supabase e colar no Render. Nunca cole esses valores em chat, e-mail ou arquivo do repositório.

---

## Parte 1: Supabase (banco e anexos)

### 1.1 Criar o projeto

1. Entre em [supabase.com](https://supabase.com) e crie uma conta (pode entrar com o GitHub).
2. Clique em **New project**.
3. Preencha:
   - **Name:** `securo`
   - **Database Password:** clique em **Generate a password**. Confira que a senha tem só letras e números (se tiver símbolos como `@`, `:`, `/`, `?` ou `#`, gere outra). **Guarde essa senha** no gerenciador de senhas.
   - **Region:** **East US (North Virginia)**. O Render vai ficar na mesma região; os dois perto um do outro deixam o app rápido.
4. Clique em **Create new project** e espere uns 2 minutos.

### 1.2 Copiar o endereço do banco (`DATABASE_URL`)

1. No topo do projeto, clique em **Connect**.
2. Escolha a aba de string de conexão e o tipo **Session pooler** (não use "Direct connection": ela não funciona no Render grátis, e não use "Transaction pooler").
3. Copie o endereço do tipo **URI**. Ele se parece com:
   ```
   postgresql://postgres.abcdefghijkl:[YOUR-PASSWORD]@aws-0-us-east-1.pooler.supabase.com:5432/postgres
   ```
4. Faça duas trocas nele:
   - troque o começo `postgresql://` por `postgresql+asyncpg://`;
   - troque `[YOUR-PASSWORD]` (com os colchetes) pela senha do passo 1.1.
5. O resultado é o seu **`DATABASE_URL`**:
   ```
   postgresql+asyncpg://postgres.abcdefghijkl:SuaSenha123@aws-0-us-east-1.pooler.supabase.com:5432/postgres
   ```
   Guarde no gerenciador de senhas.

Não precisa criar tabelas nem ligar extensões: o app faz isso sozinho no primeiro start.

### 1.3 Criar o lugar dos anexos (Storage)

1. No menu da esquerda, abra **Storage** e clique em **New bucket**.
2. **Name:** `securo` (exatamente assim, minúsculo). Deixe **Public bucket desligado** (privado).
3. Clique em **Create bucket**.

### 1.4 Copiar as chaves dos anexos

1. Ainda em Storage, abra a configuração **S3** (em **Storage > Settings**, ou **Project Settings > Storage**; o painel às vezes muda de lugar).
2. Em **S3 Connection**, confira que o acesso S3 está ligado e copie:
   - **Endpoint**, algo como `https://abcdefghijkl.storage.supabase.co/storage/v1/s3`: é o **`STORAGE_S3_ENDPOINT_URL`**;
   - **Region**, algo como `us-east-1`: é o **`STORAGE_S3_REGION`**.
3. Em **S3 Access Keys**, clique em **New access key**, dê o nome `securo` e crie. Copie na hora (o segredo só aparece uma vez):
   - **Access key ID**: é o **`STORAGE_S3_ACCESS_KEY`**;
   - **Secret access key**: é o **`STORAGE_S3_SECRET_KEY`**.

Agora você tem os cinco valores que o Render vai pedir:

| Nome no Render | De onde veio |
|---|---|
| `DATABASE_URL` | passo 1.2 |
| `STORAGE_S3_ENDPOINT_URL` | passo 1.4, Endpoint |
| `STORAGE_S3_REGION` | passo 1.4, Region |
| `STORAGE_S3_ACCESS_KEY` | passo 1.4, Access key ID |
| `STORAGE_S3_SECRET_KEY` | passo 1.4, Secret access key |

---

## Parte 2: Render (o app)

O repositório já traz o arquivo `render.yaml`, que diz ao Render o que criar: o serviço do app e o Redis, os dois no plano grátis. Você só cola os cinco valores.

### 2.1 Criar a conta e ligar ao GitHub

1. Entre em [render.com](https://render.com) e crie a conta com **GitHub**.
2. Quando o Render pedir acesso aos repositórios, libere o `securo` (pode ser só ele).

### 2.2 Criar tudo pelo Blueprint

1. No painel do Render, clique em **New** > **Blueprint**.
2. Escolha o repositório `securo` e a branch `main`.
3. Dê um nome ao Blueprint (por exemplo `securo`). O Render mostra o que vai criar:
   - **securo** (web service, Free);
   - **securo-redis** (Key Value, Free).
4. O Render pede os valores marcados como secretos. Cole os cinco da tabela acima, cada um no campo de mesmo nome.
5. Clique em **Deploy Blueprint** (ou **Apply**).

### 2.3 Esperar o primeiro deploy

- O Render monta a imagem (de 10 a 15 minutos) e depois liga o app. No primeiro start, o app cria as tabelas no Supabase, o que leva mais alguns minutos no plano grátis.
- Acompanhe em **securo** > **Logs**. Está pronto quando aparecer `starting the API on port` e o status virar **Live**.
- O endereço do app aparece no topo da página do serviço: `https://securo-xxxx.onrender.com`.

### 2.4 Criar a sua conta (logo em seguida!)

1. Abra o endereço do app. Ele leva à página de primeira configuração.
2. Crie a sua conta de administrador.

**Faça isso assim que o app ficar Live.** Até a primeira conta existir, qualquer pessoa que abrir o endereço poderia criá-la. Depois dela, ninguém mais se cadastra: o `render.yaml` desliga o cadastro aberto.

### 2.5 Guardar a chave do app (`SECRET_KEY`)

O Render gerou sozinho uma chave que assina os logins e os tokens do Claude e protege as senhas de banco salvas no app.

1. Em **securo** > **Environment**, ache `SECRET_KEY` e clique para revelar.
2. Copie para o gerenciador de senhas.

Se essa variável for apagada, o app se recusa a ligar (de propósito, para não perder o acesso às credenciais salvas). Com a cópia, é só colar de volta.

---

## Parte 3: manter tudo acordado

No plano grátis, o Render desliga o app depois de 15 minutos sem visitas (e ele leva cerca de 1 minuto para voltar), e o Supabase pausa o projeto depois de uma semana sem uso. Para que o sync bancário e as tarefas de hora em hora rodem sempre, o próprio Supabase vai chamar o app a cada 10 minutos. O app, acordado, usa o banco o tempo todo, e assim um mantém o outro ligado.

1. No Supabase, abra **SQL Editor** e clique em **New query**.
2. Cole o texto abaixo, **trocando o endereço** pelo do seu app (passo 2.3):

   ```sql
   create extension if not exists pg_cron with schema pg_catalog;
   create extension if not exists pg_net with schema extensions;

   select cron.schedule(
     'securo-acordado',
     '*/10 * * * *',
     $$ select net.http_get('https://securo-xxxx.onrender.com/api/health') $$
   );
   ```
3. Clique em **Run**. Deve aparecer um número (o id da tarefa).

Para conferir depois de uns 20 minutos, rode no SQL Editor:

```sql
select status, return_message, start_time
from cron.job_run_details order by start_time desc limit 5;
```

As linhas devem dizer `succeeded`. Se um dia quiser desligar: `select cron.unschedule('securo-acordado');`.

O plano grátis do Render dá 750 horas por mês, o suficiente para um serviço ligado o mês inteiro.

---

## Depois de pronto

- **Bancos (Pluggy):** em **Configurações Admin > Conexões bancárias**, cole o client id e o client secret da Pluggy. Se você vai trazer dados do Securo local, **conecte o banco só depois de restaurar** (veja a seção abaixo).
- **Atualizações:** o app online só muda quando você publica; veja [Atualizar o app online](#atualizar-o-app-online-primeiro-no-local-depois-no-render).
- **Seus dados atuais:** veja [Trazer seus dados do Securo local](#trazer-seus-dados-do-securo-local).
- **Claude:** em **Agentes > Conexões > Acesso MCP externo**, o app já mostra o endereço `https://securo-xxxx.onrender.com/mcp` e gera o token que o Claude usa (próxima fase do plano).

## Trazer seus dados do Securo local

Contas, transações, categorias, regras, orçamentos, metas, recorrentes e anexos vêm num backup. As conexões com o banco não vêm (elas guardam senhas e sessões), então o banco é conectado de novo no app online. **A ordem importa: primeiro restaurar, depois conectar o banco.** Assim o app reconhece as contas restauradas e não cria nenhuma de novo.

1. **No Securo local**, abra **Backups**, escolha **Configuração e dados** e clique em **Baixar ZIP**.
2. **No app online**, abra **Backups**, envie o arquivo em **Arquivo ZIP de backup**, deixe o destino em **Novo workspace** e clique em **Restaurar**. Seus dados entram num workspace novo, chamado "(restored)", sem mexer no que já existe.
3. **Troque para o workspace "(restored)"** no seletor de workspace, no topo do menu.
4. **Confira** os saldos e a quantidade de transações contra o Securo local.
5. **Conecte o banco nesse workspace**, em **Contas**, como no app local. O app reconhece cada conta restaurada (mesmo tipo, moeda e últimos 4 dígitos) e liga a conexão a ela, em vez de criar outra. As transações que o banco mandar de novo ficam com a categoria, as notas e as divisões que você já deu; só as novas entram.
6. **Confira de novo:** o número de contas deve ser o mesmo de antes. Se aparecer uma conta repetida (por exemplo, o banco mudou o nome e o app não teve certeza), ela vem vazia de categorias; me avise antes de apagar qualquer coisa.

O workspace que o app criou na primeira configuração fica vazio; pode deixá-lo assim.

## Atualizar o app online: primeiro no local, depois no Render

O app online **não atualiza sozinho** a cada merge (o `render.yaml` desliga o deploy automático). Toda mudança passa antes pelo Securo do seu computador:

1. **A mudança entra na `main`** como sempre: PR, revisão, merge.
2. **Teste no local.** Atualize e reconstrua o Securo do seu computador:
   ```
   git checkout main && git pull origin main && docker compose up --build -d
   ```
   (Com migration, antes `docker compose run --rm migrate`; se a PR mexe no worker, depois `docker compose restart celery-worker`.) Abra o app e confira o que mudou.
3. **Se a mudança traz migration** (a PR avisa), baixe antes um backup do app online pela tela de backup. No Render, a migration roda no banco real assim que o app liga.
4. **Publique.** No Render, abra **securo** e clique em **Manual Deploy > Deploy latest commit**. Ele publica a versão da `main` que você testou. Acompanhe em **Logs** até o status voltar a **Live** (uns 15 minutos).
5. **Confira online** o mesmo que conferiu no local.

Se algo der errado depois de publicar: em **securo > Events**, ache o deploy anterior e clique em **Rollback** para voltar à versão de antes. O rollback não desfaz uma migration; nesse caso, restaure o backup do passo 3.

Juntar várias PRs e publicar de uma vez também economiza os minutos de build.

## O que esperar do plano grátis

- **Builds:** o Render dá 500 minutos de build por mês, e cada deploy leva uns 10. Por isso o deploy é manual (veja abaixo). Se os minutos acabarem, o app segue no ar com a última versão até o mês seguinte.
- **Uma instância só.** Não aumente o número de instâncias: as tarefas agendadas rodariam em dobro.
- **Backups:** o disco do Render grátis é apagado a cada reinício, então backups agendados dentro do app se perdem. Baixe os backups pela tela de backup do app e guarde no seu computador ou na nuvem.
- **Redis:** o Redis grátis perde o que tem quando reinicia. Isso não perde dados financeiros (eles estão no Supabase); no máximo uma tarefa na fila espera a próxima rodada de hora em hora.
- **Memória:** 512 MB. Se os logs do Render mostrarem que o app foi encerrado por falta de memória, a alternativa é o plano B (uma VM grátis na Oracle Cloud).

## Se algo der errado

| Sintoma nos logs do Render | O que fazer |
|---|---|
| `password authentication failed` | A senha no `DATABASE_URL` está errada. Em **securo > Environment**, corrija e salve (o app reinicia). |
| `Can't load plugin: sqlalchemy.dialects:postgresql` ou erro de driver | O `DATABASE_URL` não começa com `postgresql+asyncpg://`. |
| `Network is unreachable` ao conectar no banco | Foi usada a "Direct connection". Troque pelo endereço do **Session pooler** (passo 1.2). |
| `max clients reached` | Crie em **Environment** a variável `DB_POOL_SIZE` com `2` e `DB_MAX_OVERFLOW` com `1`. |
| `SignatureDoesNotMatch` ou erro ao anexar arquivo | Gere outra chave S3 no Supabase (passo 1.4) e confira que o endpoint termina em `/storage/v1/s3`. |
| O Render não aceita o plano Free no Blueprint | Crie o serviço à mão: **New > Web Service**, repositório `securo`, runtime **Docker**, Dockerfile `./deploy/single/Dockerfile`, plano **Free**, health check `/api/health`, e as mesmas variáveis do `render.yaml`. O Redis: **New > Key Value**, plano **Free**. |

Limites conferidos em dezembro de 2026, nas páginas dos fornecedores: [Render grátis](https://render.com/docs/free), [Render Key Value](https://render.com/docs/key-value), [Blueprint do Render](https://render.com/docs/blueprint-spec), [S3 do Supabase](https://supabase.com/docs/guides/storage/s3/authentication), [pausa do Supabase](https://supabase.com/docs/guides/platform/free-project-pausing). Eles podem mudar.
