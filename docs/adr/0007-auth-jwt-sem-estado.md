# ADR 0007 — Autenticação JWT sem estado, token do WebSocket na query

- Status: aceito (2026-12-09)

## Contexto
A API precisa de login com três perfis (viewer < operator < admin). O mapa abre um WebSocket por sessão, e o navegador **não permite** enviar o header `Authorization` numa conexão WebSocket.

## Decisão
- **JWT HS256 de 8 h** (um turno de operação), assinado com `JWT_SECRET`. O token carrega `sub`, `email` e `role`; a API valida a assinatura e a expiração, sem consultar o banco a cada requisição.
- **Senhas com argon2** (`argon2-cffi`). Quando o e-mail não existe, a API ainda calcula um hash de mentira, para "usuário desconhecido" e "senha errada" levarem o mesmo tempo e terem a mesma resposta (não revela quais e-mails existem).
- **Perfis garantidos no servidor** (`require_viewer/operator/admin`). O front só esconde botões.
- **WebSocket**: o token vai em `?token=`. Token inválido fecha a conexão com o código 4401.
- **Limite de tentativas de login**: 10 por minuto por IP, em memória.

## Consequências
- ✅ Sem consulta ao banco para autenticar, e a API escala horizontalmente sem sessão compartilhada.
- ❌ **Não há revogação**: um token roubado vale até expirar, e remover um usuário não derruba o token dele. Mitigação aceitável para este escopo: a validade é de 8 h. Em produção real: tokens curtos (15 min) com refresh token revogável, ou uma lista de revogação.
- ❌ Um token na URL pode aparecer em logs de proxy. Por isso a API **não registra a query string** nos logs de acesso, e o certo em produção é TLS (`wss://`), que protege a URL em trânsito.
- ❌ O limite de login é por instância (memória). Com várias instâncias, ele deveria ir para o Redis ou para o proxy reverso.
- ❌ `JWT_SECRET=change-me` é o padrão de desenvolvimento: a API avisa no log e o `.env.example` manda trocar.

## Alternativas consideradas
- **Sessão em cookie + tabela de sessões:** permite revogar, mas exige estado compartilhado e cuidado com CSRF; o WebSocket também precisaria do cookie.
- **Token em subprotocolo do WebSocket** (`Sec-WebSocket-Protocol`): evita a URL, mas é um truque menos conhecido e mais frágil com proxies.
