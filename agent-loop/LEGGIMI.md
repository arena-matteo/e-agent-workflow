# Agent Loop 1.0 — riepilogo in italiano

Suite complementare ad **agent-workflow 2.0.x**: aggiunge tre template/metodi e una piccola riga di comando (`wfx`) **attorno** ad agent-workflow, senza modificarlo (nessun file di agent-workflow viene toccato, nessun suo codice viene importato, nessuno schema esteso). La documentazione completa è in inglese, come quella di agent-workflow: [README.md](./README.md), [ARCHITECTURE.md](./ARCHITECTURE.md), [INTEGRATION_GUIDE.md](./INTEGRATION_GUIDE.md), [INTEGRATED_LOOP_EXAMPLE.md](./INTEGRATED_LOOP_EXAMPLE.md).

## I tre template

| Template | Pattern | A cosa serve |
| --- | --- | --- |
| **Memory Bank** (`skills/memory-bank/`, agente *Memory Keeper*) | Memory Bank / context files | Tiene la conoscenza del progetto in piccole voci Markdown (`memory-bank/`) e consegna a ogni task un **context pack congelato**, con digest SHA-256, già pronto da incollare negli envelope di agent-workflow (`artifacts`, `facts`, vincoli, percorsi protetti, comandi di verifica). Si modifica solo con proposte approvate da una persona. |
| **Reflection Loop** (`skills/reflection-loop/`, agenti *Evaluator* e *Optimizer*) | Evaluator–Optimizer / Reflection | Legge ciò che agent-workflow ha consegnato (un **dossier** costruito dai report e dalle evidenze), fa code review e valutazione dei test rispetto ai criteri approvati, e un **gate** raccomanda accetta / itera / escala. I problemi aperti diventano un **change seed** per il percorso di modifica di agent-workflow; le lezioni diventano proposte per il Memory Bank. |
| **Orchestrator** (`skills/orchestrator/`, agente *Orchestrator*) | Orchestrator–Workers + promptizer integrato | Unico punto d'ingresso: **ottimizza la richiesta** grezza in un pacchetto per il Promptizer (obiettivo unico, scope, vincoli dal Memory Bank, criteri di accettazione verificabili), calcola a che punto è il ciclo, dice **chi agisce ora e con quale testo esatto** (`wfx orch next`), registra le decisioni umane. |

Il ciclo orchestrato: **Memory Bank → agent-workflow → Evaluator–Optimizer → (iterazione o chiusura) → Memory Bank aggiornato**.

## Perché non disturba agent-workflow

1. Usa solo l'interfaccia pubblica (`wf status --json`, `wf next --json`, `wf validate`) come processo figlio.
2. Tutto ciò che è nuovo sono file *sidecar* a sola creazione e con revisioni (`context/`, `reflection/`, `orchestration/` nella cartella del task, più `memory-bank/`), con JSON Schema; `wf status` e `wf next` li ignorano finché nessun envelope li indicizza.
3. La conoscenza entra come artefatto indicizzato con SHA-256 reale (pack congelato nella cartella del task): `wf validate --check-files` continua a funzionare e l'approvazione umana del piano copre anche il contesto usato.
4. I cancelli restano umani: approvazione del piano (`wf approve`), decisione del ciclo (`wfx orch decide`), approvazione di una modifica al Memory Bank (`wfx mb approve`), chiusura (`wfx orch close`). Nulla parte da solo.
5. Lo stato è **derivato** dai file, non memorizzato: chiunque, da un'altra macchina, ottiene la stessa risposta da `wfx orch status`. È ciò che rende il metodo utilizzabile da un team remoto.

## Come si usa (in breve)

```text
python skills/wfx/wfx.py doctor
python skills/wfx/wfx.py mb init --project-name "Nome progetto"
#   compila le voci di memory-bank/ (Memory Keeper o tu), poi:
python skills/wfx/wfx.py mb lint
python skills/wfx/wfx.py mb index --apply
python skills/wfx/wfx.py orch init mio-task --request "…la richiesta…"
python skills/wfx/wfx.py orch next mio-task
```

`orch next` ripete sempre: fase, chi agisce, testo da incollare, comandi. Si procede fino a `closed`. Installazione: copiare `agents/`, `instructions/`, `skills/` accanto a quelli di agent-workflow (dettagli, layout GitHub e `.gitattributes` in [INTEGRATION_GUIDE.md](./INTEGRATION_GUIDE.md)).

## Cosa è verificato

- Test unitari di ogni modulo e un **test di integrazione dell'intero ciclo contro il vero `wf` 2.0.0** (Memory Bank → catena agent-workflow orchestrata → review → seconda iterazione dal percorso di modifica → accettazione → aggiornamento del Memory Bank → chiusura).
- Il test verifica anche che `wf status` / `wf next` non cambiano, che il pack congelato resiste a modifiche del Memory Bank ma non a manomissioni, e che l'albero del template agent-workflow è identico byte per byte prima e dopo.
- `examples/demo-project/` è un'esecuzione reale del ciclo, rivalidata con il vero `wf validate --check-files` a ogni esecuzione dei test.
- Con i file della suite installati accanto a quelli di agent-workflow: `wf adopt`, `wf doctor`, `wf upgrade`, `wf uninstall` li ignorano; un solo caso richiede attenzione (`wf render-agents --harness copilot`, vedi la guida).

## Limiti da conoscere

- I ruoli sono modelli linguistici: i test verificano i contratti attorno a loro (file, schemi, cancelli), non la qualità del loro giudizio; nei test i ruoli sono interpretati da sostituti deterministici.
- Le approvazioni registrano nome e dichiarazione, legate al contenuto esatto, ma **non autenticano la persona** (stesso limite di `wf approve`).
- Il ramo di certificazione delle modifiche (`certify`, riserve) è coperto da test unitari con uno stato `wf` simulato, non end-to-end con `certify_change.py`.
- La suite di test completa passa con Python 3.9 e 3.12 (Windows) contro agent-workflow 2.0.0, compresi i test di integrazione che usano il vero `wf`; altre piattaforme e versioni di agent-workflow non sono state provate.
- L'hook di guardia opzionale di agent-workflow nega `wf approve` ma non conosce i comandi umani di `wfx`: se serve lo stesso controllo, aggiungere un hook proprio (non modificare quello di agent-workflow).
