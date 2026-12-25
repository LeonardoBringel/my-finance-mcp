# my-finance-mcp

Servidor MCP somente leitura sobre o banco do my-finance. Expõe os dados
financeiros a clientes MCP sem conseguir alterar nada: a engine abre toda
conexão em modo read-only e o role `my_finance_mcp` só tem `SELECT` nas
tabelas necessárias.

Rotas HTTP:

- `GET /health`: liveness, responde `{"status": "ok"}` sem tocar no banco.
- `GET /ready`: readiness, confere se o banco responde com uma revisão de
  schema suportada.
- `POST /mcp`: endpoint MCP (Streamable HTTP, sem sessão, respostas em
  JSON). Só aceita os hosts de `MCP_ALLOWED_HOSTS` e as origens de
  `MCP_ALLOWED_ORIGINS`.

## Pré-requisitos

- Python 3.13
- [uv](https://docs.astral.sh/uv/)
- Docker e Docker Compose, para rodar no homelab
- Acesso de superusuário ao PostgreSQL do my-finance, para criar o role

## Desenvolvimento

Copie `.env.sample` para `.env` e preencha os valores `change-me`. Sem uma
configuração válida o serviço não sobe: ele encerra com código 1 e loga uma
linha por variável inválida.

| Alvo           | O que faz                                        |
| -------------- | ------------------------------------------------ |
| `make install` | Instala as dependências com `uv sync`            |
| `make run`     | Sobe o servidor com `uvicorn --factory`          |
| `make test`    | Roda a suíte com `pytest`                        |
| `make lint`    | Confere a formatação com `black` e `isort`       |

Para rodar os mesmos gates a cada commit, instale o hook do pre-commit:

```bash
uv run pre-commit install
```

### Testar o endpoint MCP localmente

Para chamar `/mcp` pelo `localhost`, libere o host no `.env`:

```bash
MCP_ALLOWED_HOSTS=localhost:*
```

Com o servidor rodando (`make run`), abra o MCP Inspector e conecte em
`http://localhost:8000/mcp` com o transporte Streamable HTTP:

```bash
npx @modelcontextprotocol/inspector
```

O endpoint exige um token pessoal (veja "Token pessoal"). No Inspector,
adicione em Authentication o header `Authorization` com o valor
`Bearer <token>`.

## Role do banco

O script `deploy/db/create_role.sql` cria o role `my_finance_mcp` e converge
os grants. Pode ser rodado de novo sem efeito colateral. Sem a variável
`mcp_password`, ele só imprime o uso e sai sem alterar nada.

```bash
psql -v ON_ERROR_STOP=1 -v mcp_password="$MCP_DB_PASSWORD" -d finance -f deploy/db/create_role.sql
```

## Deploy

O serviço entra na rede `my-finance_finance_net` do my-finance e publica a
porta só em `127.0.0.1:8010`, para ser alcançado pelo proxy local.

```bash
docker compose up -d --build
```

```bash
curl http://127.0.0.1:8010/ready
```

## Token pessoal

O `/mcp` só aceita requisições com um token pessoal no header
`Authorization: Bearer <token>`. O token é emitido por usuário do my-finance,
com o container em execução:

```bash
docker exec -it my-finance-mcp my-finance-mcp-token issue --username <username>
```

O token sai sozinho no stdout. O resumo, com o id do usuário e a data de
expiração, vai para o stderr. Copie o token na emissão: ele não fica
guardado em lugar nenhum e não é mostrado de novo.

`--days <n>` define a validade em dias, de 1 até `MCP_TOKEN_MAX_DAYS`. Sem
`--days`, o token vale `MCP_TOKEN_MAX_DAYS` dias, que é também o teto. Um
valor fora dessa faixa encerra com código 2 e não emite nada.

```bash
docker exec -it my-finance-mcp my-finance-mcp-token issue --username <username> --days 30
```

## Configurar o Claude Code

Guarde o token na variável `MY_FINANCE_MCP_TOKEN` e registre o servidor:

```bash
claude mcp add --transport http my-finance https://finance-mcp.<tailnet>.ts.net/mcp --header "Authorization: Bearer ${MY_FINANCE_MCP_TOKEN}"
```

## Revogar tokens

- **Um usuário:** o token carrega o `token_version` do usuário no momento da
  emissão. Incrementar o `token_version` invalida todos os tokens dele. O
  my-finance já faz isso na troca de senha.
- **Todos os usuários:** troque `MCP_TOKEN_SECRET` no `.env` e suba o serviço
  de novo. Os tokens assinados com o segredo antigo deixam de valer.

Depois de revogar, emita um novo token com `my-finance-mcp-token issue`.

## Limite de chamadas

Cada usuário pode fazer até `RATE_LIMIT_PER_MINUTE` chamadas de tool em
qualquer janela de 60 s (padrão 30, de 1 a 600). A conta é por usuário e soma
todos os tokens e todas as tools dele. Acima disso, o agente recebe um erro com
o tempo de espera:

```text
RATE_LIMITED: Limite de 30 chamadas por minuto atingido. Tente de novo em 12 segundos.
```

A chamada recusada não conta na janela; a que foi aceita e terminou em erro
conta. As contagens ficam em memória, então reiniciar o serviço as zera.

## Logs

O serviço escreve um objeto JSON por linha no stderr. Toda linha tem
`timestamp`, `level`, `logger` e `message`, e as linhas de uma requisição têm o
mesmo `request_id`. As principais são:

| `message`      | Campos                                                             |
| -------------- | ------------------------------------------------------------------ |
| `tool call`    | `tool`, `status`, `code` (só em erro), `duration_ms`, `user_id`, `jti` |
| `http request` | `method`, `path`, `status_code`, `duration_ms`, `client_ip`        |
| `mcp client`   | `client_name`, `client_version`                                    |

O `request_id` volta no header `X-Request-ID` de toda resposta. O cliente pode
mandar o próprio id nesse header, com até 64 letras sem acento, números ou
hífens. Para ver tudo o que aconteceu numa requisição:

```bash
docker logs my-finance-mcp 2>&1 | jq -c 'select(.request_id == "<request-id>")'
```

O log não traz valores, descrições, categorias, textos de busca, tokens nem
segredos. De uma exceção saem o tipo e a pilha, sem a mensagem. Quando o banco
recusa uma leitura, por falta de permissão ou de uma tabela, o log traz o motivo
do PostgreSQL, que não inclui os valores da consulta. `LOG_LEVEL=DEBUG` vale só
para o código do projeto e mostra também as requisições bem-sucedidas a
`/health` e `/ready`.

## Tracing

O tracing é opcional e vem desligado. Com ele, cada mensagem MCP vira um span
OpenTelemetry, enviado por OTLP/HTTP a um coletor, com spans internos para as
consultas ao banco (`db.query`) e a descriptografia (`decrypt`). Os spans levam
o nome da tool, a duração, o código de erro, o id numérico do usuário e o
`request_id`, sem dado financeiro.

| Variável                      | O que define                                                  |
| ----------------------------- | ------------------------------------------------------------- |
| `TRACING_ENABLED`             | `true` liga o tracing                                         |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | URL base do coletor; o serviço acrescenta `/v1/traces`        |
| `OTEL_EXPORTER_OTLP_HEADERS`  | Opcional e secreta: headers `chave=valor` separados por vírgula |

Vírgula dentro de um valor vai como `%2C`, e `%` como `%25`.

Exemplo de `.env` para o [Langfuse](https://langfuse.com/integrations/native/opentelemetry):

```bash
TRACING_ENABLED=true
OTEL_EXPORTER_OTLP_ENDPOINT=https://langfuse.<tailnet>.ts.net/api/public/otel
OTEL_EXPORTER_OTLP_HEADERS=Authorization=Bearer <secret-key>,langfuse-project-id=<project-id>,x-langfuse-ingestion-version=4
```

Não use `127.0.0.1` nem `localhost` no endpoint: de dentro do container, esses
endereços apontam para o próprio container, não para o host. Use um endereço
que o container alcance, como o da tailnet.

Se o coletor estiver fora do ar, as tools respondem normalmente e os spans são
descartados depois de alguns segundos de tentativas.
