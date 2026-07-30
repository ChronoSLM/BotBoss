# BotBoss (Devboss)

BotBoss (precedentemente Devboss) è un **orchestratore locale e Multi-Agente** per lavori di sviluppo assistiti dall'Intelligenza Artificiale. 

Lavora su repository Git nel tuo workspace, crea branch dedicati e sfrutta una rete di agenti (Planner, Implementer ReAct, Reviewer, Tester) per completare il task in autonomia. Può essere controllato via:
- **Web Dashboard HTML (Live Terminal Streaming)**
- **Telegram Bot** (per gestirlo da smartphone)
- **Command Line Interface (CLI)**

## Installazione

```powershell
python -m pip install -e .
```

Verifica che la CLI risponda:

```powershell
devboss version
devboss doctor
```

## Architettura Multi-Agente
- **PlannerAgent**: Scompone task complessi in sub-task più piccoli (V4).
- **ImplementerAgent (ReAct)**: Agente iterativo equipaggiato con veri tool (`read_file`, `write_file`, `list_dir`, `run_bash`). Esplora la repository, comprende il codice e applica le patch in loop finché non ha terminato (V6).
- **TesterAgent & ReviewerAgent**: Controllano il codice generato (anche tramite check configurabili, es. `npm run test`) e chiedono iterazioni se trovano errori.

## Funzionalità Principali
- **Dashboard Web & Live Terminal (V7)**: Esegui `devboss server` e apri il browser. Avrai una chat interattiva per dialogare con BotBoss, vedere la lista dei progetti e persino osservare il **Terminale Live** quando l'agente esegue comandi Bash!
- **Auto-Scaffolding (V5)**: Se chiedi un progetto che non esiste, BotBoss lo crea da zero nel tuo workspace.
- **RAG & Memoria (V2)**: Il bot accumula memoria a lungo termine dei tuoi progetti, usando ChromaDB per recuperare pattern precedenti e non commettere due volte gli stessi errori.
- **Bot Telegram**: Chatbot integrato per supervisionare il codice dal telefono.

## Configurazione

Copia `config.example.yaml` in `config.yaml` e modifica solo la copia locale.
Non mettere token reali nel file di esempio.

I campi piu importanti sono:

```yaml
workspace:
  root_dir: "C:/path/to/your/workspace"
  allow_create_project: true

llm:
  enabled: true
  use_local_agent: true  # Usa il nuovo ImplementerAgent ReAct invece di chiamare comandi esterni
  planner_model: "gpt-4o"

checks:
  commands:
    - "npm run lint"
    - "npm run build"

telegram:
  enabled: false
  bot_token_env: "DEVBOSS_TELEGRAM_BOT_TOKEN"
  allowed_chat_ids: []
  allow_first_chat_auth: false
```

## Dashboard Web

Per avviare la bellissima UI web con streaming WebSocket e terminale integrato (V7):
```powershell
python -m devboss.server
```
Apri il browser all'indirizzo che compare nella console.

## Uso CLI

Esegui un task su una repo:

```powershell
devboss run "sistema il login" --repo C:\path\to\workspace\MiaRepo
```

Controlla una repo senza modificare codice:

```powershell
devboss status --repo C:\path\to\workspace\MiaRepo
devboss check --repo C:\path\to\workspace\MiaRepo
```

Se `workspace.root_dir` e configurato, puoi passare anche un path relativo alla
workspace.

## Uso Telegram

Imposta il token del bot in una variabile d'ambiente locale:

```powershell
$env:DEVBOSS_TELEGRAM_BOT_TOKEN="123456:telegram-token"
devboss telegram
```

Configurazione consigliata:

```yaml
telegram:
  enabled: true
  bot_token_env: "DEVBOSS_TELEGRAM_BOT_TOKEN"
  allowed_chat_ids:
    - 123456789
  allow_first_chat_auth: false
  require_approval_for_run: true
```

Per scoprire il tuo `chat_id` durante il setup puoi abilitare temporaneamente:

```yaml
telegram:
  allowed_chat_ids: []
  allow_first_chat_auth: true
```

Poi avvia `devboss telegram`, scrivi al bot e copia il `chat_id` stampato in
console dentro `allowed_chat_ids`. Dopo il setup rimetti
`allow_first_chat_auth: false`.

Comandi Telegram principali:

```text
/projects - scegli una repo
/run <task> - prepara un lavoro
/approve - avvia il task preparato
/cancel - annulla il task in attesa
/status - mostra stato progetto o run attivo
/check - esegue i controlli configurati
/diff - mostra file modificati e mini diff redatto
/report - mostra l'ultimo report
/stop - ferma il bot Telegram
```

## Safety

Devboss e pensato per uso supervisionato:

- blocca l'esecuzione se la repo non e Git;
- blocca l'esecuzione se la repo ha modifiche non committate;
- crea un branch `devboss/<task>`;
- ferma il run se vengono toccati path protetti come `.env`, `secrets`,
  `credentials`, `node_modules` o `.git`;
- blocca comandi configurati che contengono stringhe vietate come `rm -rf`,
  `git reset --hard`, deploy o publish;
- passa il prompt a Codex via stdin, non sulla command line;
- conserva prompt, diff, check e review negli artifact locali;
- redige token e righe sensibili prima di salvare report, memoria o messaggi
  Telegram.

Importante: Antigravity resta uno strumento che puo modificare file. Usa
Devboss su branch dedicati, controlla il diff e fai commit solo dopo review.

## Artifact e memoria

Per default gli artifact sono salvati fuori dalla repo:

```yaml
artifacts:
  root_dir: "~/.devboss/artifacts"

memory:
  root_dir: "~/.devboss/memory"
```

Se imposti path relativi alla repo, aggiungili al `.gitignore`.

## Test

```powershell
python -m pytest
```

La suite copre CLI, orchestratore, Telegram, safety, memoria, Ollama e casi E2E
con agenti fake.
