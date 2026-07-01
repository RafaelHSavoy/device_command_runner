# Device Command Runner

App Streamlit que busca dispositivos de rede no Postgres e executa comandos em paralelo via shell-service.

## Configuração

1. Copie `.env.example` para `.env` e preencha:
   - `DATABASE_URL` — string de conexão do Postgres (formato SQLAlchemy: `postgresql+psycopg2://...`)
   - `CRYPTO_KEY` — chave AES-GCM (16, 24 ou 32 bytes) usada para descriptografar as credenciais dos dispositivos
   - `SHELL_SERVICE_URL` — (opcional) endpoint do shell-service

O arquivo `.env` nunca deve ser commitado (já está no `.gitignore` e `.dockerignore`).

## Rodando com Docker (recomendado)

```bash
docker compose up --build -d
```

Acesse http://localhost:8501

## Rodando localmente

```bash
python -m venv venv
source venv/bin/activate
pip install -r requirements.txt
streamlit run main.py
```

## Notas de segurança

- A query SQL em `fetch_data()` é estática — nenhum input do usuário é interpolado em SQL. Os filtros da interface (busca, modelo) são aplicados em memória no DataFrame. Se um dia for necessário filtrar no SQL, use parâmetros bind (`text(...).bindparams(...)`), nunca f-string/concatenação.
- A chave de criptografia vem de variável de ambiente (`CRYPTO_KEY`); não há mais chave hardcoded no código.
- O container roda como usuário sem privilégios, com filesystem read-only e `no-new-privileges`.
- Prints de debug que expunham senhas descriptografadas nos logs foram removidos.
# device_command_runner
