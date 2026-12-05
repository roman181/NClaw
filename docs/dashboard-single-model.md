# Einzelmodell-Regel für das Dashboard

Das Dashboard darf ausschließlich das in `MODEL_NAME` konfigurierte lokale Llama-Modell über den privaten Ollama-Endpunkt verwenden.

- `GET /api/agent-models` zeigt höchstens dieses konfigurierte Modell, sofern es lokal installiert ist.
- Die Inferenzroute weist jede abweichende Modellkennung zurück, bevor ein Inferenzclient initialisiert wird.
- Es findet kein Fallback auf ein anderes Modell und kein Aufruf eines Cloud-Dienstes statt.
- Die Modellinventur ist nur lesend; sie lädt oder startet kein Modell.

Standardwert ohne explizite Konfiguration: `llama3.2`.
