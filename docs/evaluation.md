# Evaluación semántica

La evaluación usa conversaciones sintéticas reproducibles y el modelo Ollama configurado localmente. No utiliza conversaciones reales, no persiste checkpoints y no modifica el historial.

## Ejecutar

Desde la raíz del repositorio, con el paquete instalado y Ollama disponible:

```bash
python scripts/evaluate_checkpoints.py
```

Para guardar el informe:

```bash
python scripts/evaluate_checkpoints.py --output evaluation/results.md
```

El modelo predeterminado es `alice-mimo-v2.6:latest`. Se puede cambiar con `--model` o mediante `ALICE_CONTEXT_OLLAMA_MODEL`. También están disponibles `--base-url`, `--timeout`, `--max-output-tokens` y `--retries`.

## Qué comprueba

Cada caso incluye criterios esperados para revisión humana. La suite cubre cambios de decisión, preferencias indirectas y su evolución por contexto, contradicciones, acciones de herramientas no ejecutadas o fallidas, correcciones del usuario, compromisos con estados pendientes/completados y conversaciones largas con información importante mezclada con charla trivial.

El script registra latencia, salida y hallazgos de `validate_checkpoint_content`. Esta validación solo comprueba contenido no vacío, cobertura y referencias de procedencia. **No determina si el checkpoint entendió correctamente la conversación.** Los criterios se dejan como lista de revisión manual para no fingir que una coincidencia de palabras es un evaluador semántico fiable. La evaluación debe comprobar especialmente que una intención o compromiso futuro no se convierta en una acción completada, que las correcciones explícitas prevalezcan y que las preferencias se conserven dentro de su ámbito.

Los errores de generación se anotan por caso y la evaluación continúa con el siguiente. No se imprime ni registra contenido de conversaciones reales.
