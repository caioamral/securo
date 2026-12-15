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
4. Na parte de acesso aos dados, **desligue** a Data API e o RLS automático: o Securo fala direto com o banco e não usa nenhum dos dois.
5. Clique em **Create new project** e espere uns 2 minutos.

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
2. **Name:** `securo` (sugestão; se já existir um bucket com esse nome, use outro, em minúsculo, e anote: o Render vai pedir esse nome como `STORAGE_S3_BUCKET`). Deixe **Public bucket desligado** (privado).
3. Clique em **Create bucket**.

### 1.4 Copiar as chaves dos anexos

1. Ainda em Storage, abra a configuração **S3** (em **Storage > Settings**, ou **Project Settings > Storage**; o painel às vezes muda de lugar).
2. Em **S3 Connection**, confira que o acesso S3 está ligado e copie:
   - **Endpoint**, algo como `https://abcdefghijkl.storage.supabase.co/storage/v1/s3`: é o **`STORAGE_S3_ENDPOINT_URL`**;
   - **Region**, algo como `us-east-1`: é o **`STORAGE_S3_REGION`**.
3. Em **S3 Access Keys**, clique em **New access key**, dê o nome `securo` e crie. Copie na hora (o segredo só aparece uma vez):
   - **Access key ID**: é o **`STORAGE_S3_ACCESS_KEY`**;
   - **Secret access key**: é o **`STORAGE_S3_SECRET_KEY`**.

Agora você tem os valores que o Render vai pedir (o nome do bucket do passo 1.3 é o `STORAGE_S3_BUCKET`):

| Nome no Render | De onde veio |
|---|---|
| `DATABASE_URL` | passo 1.2 |
| `STORAGE_S3_BUCKET` | passo 1.3, o nome do bucket (por exemplo `securo`) |
| `STORAGE_S3_ENDPOINT_URL` | passo 1.4, Endpoint |
| `STORAGE_S3_REGION` | passo 1.4, Region |
| `STORAGE_S3_ACCESS_KEY` | passo 1.4, Access key ID |
| `STORAGE_S3_SECRET_KEY` | passo 1.4, Secret access key |

---

## Parte 2: Render (o app)

O repositório já traz o arquivo `render.yaml`, que diz ao Render o que criar: o serviço do app e o Redis, os dois no plano grátis. Você só cola os valores da tabela do passo 1.4.

### 2.1 Criar a conta e ligar ao GitHub

1. Entre em [render.com](https://render.com) e crie a conta com **GitHub**.
2. Quando o Render pedir acesso aos repositórios, libere o `securo` (pode ser só ele).

### 2.2 Criar tudo pelo Blueprint

1. No painel do Render, clique em **New** > **Blueprint**.
2. Escolha o repositório `securo` e a branch `main`.
3. Dê um nome ao Blueprint (por exemplo `securo`). O Render mostra o que vai criar:
   - **securo** (web service, Free);
   - **securo-redis** (Key Value, Free).
4. O Render pede os valores marcados como secretos. Cole os da tabela acima, cada um no campo de mesmo nome.
   `RESEND_API_KEY` e `EMAIL_FROM` também aparecem: são dos e-mails de aviso, opcionais. Pode deixar em branco (veja [E-mails de aviso](#e-mails-de-aviso-opcional)).
5. Clique em **Deploy Blueprint** (ou **Apply**).

### 2.3 Esperar o primeiro deploy

> **Região:** o Supabase e o Render devem estar na mesma região (East US / N. Virginia, `virginia`). Em outra região cada consulta ao banco leva dezenas de milissegundos e as telas ficam lentas. Com `REQUEST_TIMING_ENABLED` ligado (o `render.yaml` liga), o log mostra `timing database round trip: ... median=2ms`; acima de uns 10 ms, confira as regiões.

- O Render monta a imagem (de 10 a 15 minutos) e depois liga o app. No primeiro start, o app cria as tabelas no Supabase, o que leva mais alguns minutos no plano grátis.
- Acompanhe em **securo** > **Logs**. Está pronto quando aparecer `starting the API on port` e o status virar **Live**.
- O endereço do app aparece no topo da página do serviço: `https://securo-xxxx.onrender.com`.

### 2.4 Criar a sua conta (logo em seguida!)

1. Abra o endereço do app. Ele leva à página de primeira configuração.
2. Crie a sua conta de administrador.

**Faça isso assim que o app ficar Live.** Até a primeira conta existir, qualquer pessoa que abrir o endereço poderia criá-la. Depois dela, ninguém mais se cadastra: o `render.yaml` desliga o cadastro aberto.

### 2.5 Guardar a chave do app (`SECRET_KEY`)

O Render gerou sozinho uma chave que assina os logins e os tokens do Claude e protege as senhas de banco salvas no app.

1. Em **securo** > **Environment**, procure `SECRET_KEY`. Se o Render deixar revelar o valor, copie para o gerenciador de senhas.
2. Se o Render não mostrar o valor, tudo bem: ele continua guardado lá. O que não pode acontecer é a variável ser apagada ou trocada. Se for trocada, todo mundo é desconectado e as senhas de banco salvas no app deixam de abrir (basta conectar o banco de novo).

Se essa variável for apagada, o app se recusa a ligar (de propósito, para não perder o acesso às credenciais salvas).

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
- **Claude:** em **Agentes > Conexões > Acesso MCP externo**, o app mostra o endereço `https://securo-xxxx.onrender.com/mcp` e gera o token que o Claude usa. O token vale para a **sua conta** e para o **workspace que estava ativo** quando você o criou: se você arquivar esse workspace ou mudar de workspace, crie outro. Ele age com o seu papel (dono); as alterações passam por uma segunda confirmação (`propose_*`). Cole o token só no formulário seguro, nunca no chat.

## E-mails de aviso (opcional)

O Securo pode mandar por e-mail os avisos do sino (orçamento estourado, conta não lançada, conexão que parou etc.), pelo [Resend](https://resend.com). O plano grátis dele (3.000 e-mails por mês, 100 por dia) sobra para uso pessoal.

1. Crie a conta no Resend e, em **API Keys**, crie uma chave com permissão **Sending access**.
2. Remetente: sem domínio próprio, use `Securo <onboarding@resend.dev>`, que só entrega para o e-mail da sua conta no Resend (use esse mesmo e-mail na sua conta do Securo). Para mandar a outros endereços, verifique um domínio seu em **Domains** e use um endereço dele.
3. No Render, em **securo > Environment**, preencha:
   - `RESEND_API_KEY`: a chave do passo 1;
   - `EMAIL_FROM`: o remetente do passo 2;
   - `EMAIL_ENABLED`: `true`;
   - `NOTIFICATION_EMAIL_ENABLED`: `true`.
   Salve com **Save, rebuild, and deploy**.
4. No app, em **Notificações > Preferências**, ligue a chave **E-mail** dos avisos que você quer receber. Ninguém recebe e-mail de aviso que não ligou.

Com `EMAIL_ENABLED` ligado, o "Esqueci minha senha" da tela de entrada também passa a funcionar.

## Trazer seus dados do Securo local

Contas, transações, categorias, regras, orçamentos, metas, recorrentes e anexos vêm num backup. As conexões com o banco não vêm (elas guardam senhas e sessões), então o banco é conectado de novo no app online. **A ordem importa: primeiro restaurar, depois conectar o banco.** Assim o app reconhece as contas restauradas e as linhas que o banco manda de novo, e não cria nada em dobro.

**Antes de começar:** o plano grátis tem 512 MB de memória, e restaurar ou ler o histórico de um banco grande junto com o worker pode estourar esse limite (o Render mostra "Ran out of memory" em **Events** e o app volta sozinho). Por isso, durante a migração, desligue o worker:

- Em **securo > Environment**, crie `SINGLE_RUN_WORKER` com o valor `false` e salve com **Save and deploy** (não precisa de "rebuild"). Espere ficar **Live**.
- Ao terminar tudo (passo 9), apague essa variável, ou ponha `true`, e salve com **Save and deploy**. O worker liga de novo, e a sincronização de hora em hora volta.

1. **No Securo local**, abra **Backups**, escolha **Configuração e dados** e clique em **Baixar ZIP**.
2. **No app online**, abra **Backups**, envie o arquivo em **Arquivo ZIP de backup**, deixe o destino em **Novo workspace** e clique em **Restaurar**. Seus dados entram num workspace novo, chamado "(restored)", sem mexer no que já existe. Não use o destino "Workspace atual" no plano grátis: ele apaga e regrava tudo numa vez só e pesa mais.
3. **Troque para o workspace "(restored)"** no seletor de workspace, no topo do menu. Em **Contas** devem aparecer as mesmas contas do local.
4. **Confira** a quantidade de transações contra o Securo local.
5. **Conecte os bancos um por vez**, em **Contas**, esperando cada um terminar antes de começar o próximo. Deixe os que têm mais histórico (muitos milhares de linhas) por último.
6. **Durante a leitura, não clique em nada**: nem em sincronizar, nem em tentar de novo. Se o app cair (erro 502 ou "Não foi possível falar com o servidor"), espere ele voltar sozinho e olhe **Contas** antes de repetir qualquer coisa. Conectar de novo uma conta que já foi ligada cria contas repetidas.
7. O app reconhece cada conta restaurada (mesmo tipo, moeda e últimos 4 dígitos; se duas contas do mesmo banco terminam igual, o nome desempata) e liga a conexão a ela. As transações que o banco manda de novo (pelo mesmo código ou pela mesma data, valor e texto) ficam com a categoria, as notas e as divisões que você já deu; só as novas entram.
8. **Confira de novo:** o número de contas é o mesmo de antes, e o de transações por conta é o do backup mais só as novas. Se alguma conta aparecer repetida, **não apague nada**; veja a tabela de problemas abaixo.
9. Religue o worker (veja acima).

**Dados antigos não se apagam do app:** um workspace só pode ser **arquivado** (some da lista e para de sincronizar, mas os dados ficam no banco). O espaço ocupado é pequeno perto dos 500 MB do Supabase grátis.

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
- **Memória:** 512 MB, e o app (API, worker e agendador) usa uns 370 MB parado. Operações pesadas e únicas (restaurar um backup, ler o histórico inteiro de um banco) podem estourar o limite: faça-as com o worker desligado (`SINGLE_RUN_WORKER=false`, veja acima). Se mesmo no uso do dia a dia os eventos mostrarem "Ran out of memory", crie em **Environment** a variável `SINGLE_WORKER_EVERY_HOURS` com o valor `6` e salve com **Save and deploy**: o worker passa a ligar a cada 6 horas por 15 minutos (`SINGLE_WORKER_WINDOW_MINUTES`), faz as tarefas pendentes e desliga, deixando a memória para as telas. A sincronização automática dos bancos passa a ser a cada 6 horas; o botão de sincronizar continua funcionando a qualquer hora. Se ainda assim faltar memória, a alternativa é o plano B (uma VM grátis na Oracle Cloud).
- **Processador:** o plano grátis dá um décimo de um núcleo, e relatórios, recorrências, parcelamentos e o painel são calculados a partir das transações. Com `VIEW_CACHE_ENABLED=true` (já no Blueprint; num serviço criado antes, crie a variável em **Environment** e salve com **Save and deploy**), o app guarda o resultado de cada tela até algum dado mudar: a tela abre na hora na segunda visita, e depois de uma mudança (uma sincronização, uma edição sua) o app recalcula em segundo plano as telas que você abriu nos últimos dias.

## Se algo der errado

| Sintoma nos logs do Render | O que fazer |
|---|---|
| `password authentication failed` | A senha no `DATABASE_URL` está errada. Em **securo > Environment**, corrija e salve (o app reinicia). |
| `Can't load plugin: sqlalchemy.dialects:postgresql` ou erro de driver | O `DATABASE_URL` não começa com `postgresql+asyncpg://`. |
| `Network is unreachable` ao conectar no banco | Foi usada a "Direct connection". Troque pelo endereço do **Session pooler** (passo 1.2). |
| `max clients reached` | Crie em **Environment** a variável `DB_POOL_SIZE` com `2` e `DB_MAX_OVERFLOW` com `1`. |
| `SignatureDoesNotMatch` ou erro ao anexar arquivo | Gere outra chave S3 no Supabase (passo 1.4) e confira que o endpoint termina em `/storage/v1/s3`. |
| Em **Events**: `Ran out of memory (used over 512MB)` | O app passou dos 512 MB. Ele reinicia sozinho em um ou dois minutos. Se foi numa restauração ou ao conectar um banco, repita com o worker desligado (`SINGLE_RUN_WORKER=false`) e sem abrir outras telas. |
| Em **Events**: `HTTP health check failed (timed out after 5 seconds)` logo depois de um deploy | O arranque (migrations, worker e API juntos) demorou. Costuma aparecer uma vez e o Render registra `Service recovered` em seguida. Só é problema se não voltar em 2 ou 3 minutos. |
| O app mostra erro 502 ou "Não foi possível falar com o servidor" | O app está reiniciando (depois de uma queda ou de acordar do sono). Espere um ou dois minutos. Seus dados estão no Supabase e nada se perdeu. |
| Depois de conectar o banco, uma conta ou as transações aparecem em dobro | Não apague nada. Baixe um backup do app online e compare com o do local: o número de transações por conta deve ser o do backup mais só as novas. A versão atual do app evita isso; se acontecer, abra uma issue com o nome e o tipo das contas repetidas. |
| O Render não aceita o plano Free no Blueprint | Crie o serviço à mão: **New > Web Service**, repositório `securo`, runtime **Docker**, Dockerfile `./deploy/single/Dockerfile`, plano **Free**, health check `/api/health`, e as mesmas variáveis do `render.yaml`. O Redis: **New > Key Value**, plano **Free**. |

Limites conferidos em dezembro de 2026, nas páginas dos fornecedores: [Render grátis](https://render.com/docs/free), [Render Key Value](https://render.com/docs/key-value), [Blueprint do Render](https://render.com/docs/blueprint-spec), [S3 do Supabase](https://supabase.com/docs/guides/storage/s3/authentication), [pausa do Supabase](https://supabase.com/docs/guides/platform/free-project-pausing). Eles podem mudar.
