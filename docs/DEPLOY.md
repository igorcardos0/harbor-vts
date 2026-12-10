# Deploy — Harbor VTS

O sistema roda em duas partes: o **back end** (Kafka, PostGIS, API, serviços) num servidor Linux com Docker, e o **front end** como site estático. Também dá para rodar tudo no mesmo servidor.

```mermaid
flowchart LR
  U[Navegador] -->|arquivos estáticos| V[Vercel]
  U -->|HTTPS: /api, wss: /ws| C[Caddy]
  subgraph VPS
    C --> API[api] --> DB[(PostGIS)]
    API --> K[(Kafka)]
    SIM[simulator] --> K --> PR[processor] --> DB
    K --> AL[alerts] --> DB
  end
```

Por que dividir: a Vercel serve o front com CDN e uma URL curta; o back end precisa de processos de longa duração (Kafka, consumidores, WebSocket), que ela não hospeda. O WebSocket vai **direto** ao servidor, porque as reescritas da Vercel não repassam o upgrade de WebSocket.

## Variáveis de ambiente (arquivo `.env` na raiz)

| Variável | Para que serve | Observação |
|---|---|---|
| `POSTGRES_PASSWORD` | senha do banco | obrigatória, string longa e aleatória |
| `JWT_SECRET` | assina os tokens | obrigatória, `openssl rand -hex 32` |
| `SEED_ROLES` | contas criadas na migração | `viewer`, `viewer,operator,admin` ou `none` |
| `SEED_PASSWORD` | senha das contas do seed | só vale se `SEED_ROLES` não for `none` |
| `SITE_ADDRESS` | domínio para o HTTPS | sem ele, o Caddy serve HTTP na porta 80 |
| `CORS_ORIGINS` | origens que podem chamar a API | lista separada por vírgula (o domínio do front) |
| `GUEST_LOGIN` | liga `POST /auth/guest` | `true` para a demo pública |
| `FRONT_URL` | a raiz do servidor redireciona para lá | use quando o front está na Vercel |
| `SIM_VESSELS` | navios simulados | padrão 40 |

## 1. Back end no servidor

```bash
cp .env.example .env        # preencha os segredos acima
make prod-up                # constrói as imagens e sobe tudo
```

- Só o Caddy publica portas (80/443). Kafka e banco ficam na rede interna.
- Com `SITE_ADDRESS` apontando para um nome que resolve para o servidor, o Caddy obtém o certificado Let's Encrypt sozinho. Sem domínio próprio, o nome `<ip-com-hifens>.sslip.io` funciona (por exemplo `167-233-36-74.sslip.io`).
- A migração (`alembic upgrade head`) e o seed rodam num contêiner de uma execução só, antes da API subir.
- Atualizar: envie o código novo e rode `make prod-up` de novo. Os volumes de dados são mantidos.
- Parar: `make prod-down` (mantém os volumes).

## 2. Front end na Vercel

Projeto com a raiz em `apps/web` (o `vercel.json` já define instalação, build e o fallback de SPA). Variáveis do projeto:

| Variável | Valor |
|---|---|
| `VITE_API_URL` | URL pública do back end, sem barra no final |
| `VITE_GUEST_LOGIN` | `true` para mostrar o botão "Continue as guest" |
| `VITE_DEMO_ROLES` | `none` para esconder as contas de demonstração |

Depois do primeiro deploy, coloque o domínio da Vercel em `CORS_ORIGINS` no servidor e reinicie a API. Sem isso o navegador bloqueia as chamadas.

## 3. Contas

- **Visitantes** não precisam de conta: `GUEST_LOGIN=true` libera um token `viewer` de 2 horas, sem linha no banco.
- **Administrador**: crie no servidor, com a senha digitada num prompt oculto:

```bash
docker exec -it harbor-vts-prod-api-1 python -m harbor_api.create_user you@example.com admin
```

## 4. Verificação depois do deploy

```bash
curl https://SEU-HOST/api/health                      # {"status":"ok"}
curl -X POST https://SEU-HOST/api/auth/guest          # 200 com GUEST_LOGIN=true
```

Abra o front, entre como visitante e confira que o contador de navios sobe e que o mapa se mexe (WebSocket funcionando).

## Rollback

Imagens são reconstruídas a partir do código: para voltar, envie o commit anterior e rode `make prod-up`. Migrações são só aditivas neste projeto, então voltar o código não exige desfazer o banco.

## Limites conhecidos

- Uma instância de cada serviço, sem alta disponibilidade (Kafka com um único nó).
- O limite de tentativas de login é por instância, em memória (ADR 0007).
- Não há backup automático do banco: os dados da demo são simulados e podem ser recriados.
