# Contratos del núcleo

Estos contratos describen datos y límites entre componentes. No contienen personalidad, razonamiento, decisiones conversacionales ni políticas de herramientas: esas responsabilidades siguen perteneciendo a Alice.

La primera implementación se mantiene deliberadamente pequeña. Los contratos pueden evolucionar antes de conectar PostgreSQL u Ollama, pero cualquier cambio debe conservar las reglas de integridad del proyecto.

## 1. Message

Representa una entrada del transcript original.

Campos mínimos:

- `conversation_id`: conversación a la que pertenece.
- `sequence`: posición estable y ordenable dentro de la conversación.
- `message_id`: identificador estable del mensaje.
- `role`: emisor original (por ejemplo, system, user, assistant o tool).
- `content`: contenido original, sin resumir ni modificar.
- `message_type`: tipo disponible en la fuente (por ejemplo, assistant_final o tool_result).
- `request_id`: petición asociada, si existe.
- `request_status`: estado conocido de esa petición, si existe.
- `created_at`: fecha/hora original, si está disponible.
- `metadata`: metadatos estructurados originales que el adaptador necesite conservar.

Las trazas de herramientas deben conservar identificadores de llamada y referencias a resultados cuando existan. El motor no inventa eventos ausentes ni deduce que una acción tuvo éxito a partir del texto del asistente.

## 2. MessageRange

Rango inclusivo de secuencias dentro de una conversación:

- `conversation_id`
- `start_sequence`
- `end_sequence`

El rango es válido cuando `start_sequence <= end_sequence`. La continuidad se verifica contra el transcript: no basta con que los extremos estén ordenados. No se permite declarar cubierto un rango si faltan entradas intermedias.

## 3. Checkpoint

Representación derivada de un tramo continuo del transcript:

- `checkpoint_id`
- `conversation_id`
- `start_sequence`
- `end_sequence`
- `content`
- `format_version`
- `created_at`
- `validated`

La cobertura no es una estimación ni una decisión semántica: identifica exactamente el tramo procesado y validado. El contenido y sus metadatos de cobertura deben persistirse atómicamente.

Un checkpoint no sustituye ni modifica los mensajes originales. Un checkpoint posterior puede reorganizar la representación, pero no ampliar la cobertura sin procesar el siguiente tramo contiguo.

## 4. ContextRequest y ContextResult

`ContextRequest` contiene lo necesario para preparar una vista de contexto:

- conversación;
- mensaje actual;
- mensajes disponibles ordenados;
- presupuesto máximo y reserva de tokens para instrucciones/herramientas;
- checkpoint válido disponible, si existe;
- fragmentos históricos recuperados explícitamente por el llamador, si existen.

`ContextResult` devuelve:

- mensajes seleccionados en orden;
- checkpoint incluido, si corresponde;
- fragmentos recuperados incluidos;
- estimación de tokens;
- exclusiones con motivo explícito;
- estado que indique si el mensaje actual cabe en el presupuesto y si el resultado completo excede el presupuesto.

El motor prepara una vista técnica. No decide qué información es importante para Alice ni impide que Alice solicite más historial.

## 5. Planificación y validación de checkpoints

La planificación recibe únicamente los mensajes originales posteriores al último checkpoint válido.

- Si no existe checkpoint, comienza en el mensaje pendiente más antiguo disponible.
- Si existe checkpoint, el primer mensaje pendiente debe ser exactamente la secuencia siguiente a su cobertura.
- Los mensajes del lote deben pertenecer a la misma conversación y formar una secuencia contigua, sin IDs ni secuencias duplicadas.
- El tamaño máximo del lote limita cuántos mensajes se procesan; nunca permite saltar mensajes.
- No se filtran requests por estado: completados, fallidos, pendientes e incompletos conservan su posición.
- La validación estructural exige que el checkpoint cubra exactamente el rango solicitado y que los mensajes fuente correspondan a todas las secuencias de ese rango.
- Antes de guardar, el coordinador valida el checkpoint y comprueba que, si existe uno anterior, el nuevo comience inmediatamente después de su cobertura.

### Validación determinista del contenido

`validate_checkpoint_content()` comprueba:

- contenido no vacío;
- que el lote fuente corresponda exactamente al rango y conversación;
- que las referencias explícitas a `message_id` existan en ese lote;
- que las referencias explícitas `[seq:N]` estén dentro del rango.

Las referencias de mensaje se escriben con el formato explícito `(source:m-123)`. Las referencias de secuencia `[seq:12]` siguen validándose por compatibilidad con checkpoints anteriores, aunque el prompt actual no las genera. Si no hay referencias, la validación devuelve una advertencia, no un error, para no rechazar resúmenes concisos que no las necesiten.

**Límite importante:** esta validación determinista comprueba integridad y procedencia explícita; no entiende el significado del lenguaje natural, no demuestra que cada afirmación esté respaldada y no detecta todas las contradicciones. Un resultado válido aquí no equivale a una aprobación semántica. La revisión asistida por modelo queda como siguiente capa, cuando los casos de evaluación demuestren que aporta valor.

## 6. Interfaces externas

El núcleo define interfaces pequeñas, sin implementaciones de infraestructura:

- **TranscriptReader:** leer mensajes originales por conversación y rango.
- **CheckpointStore:** obtener el último checkpoint validado y persistir uno nuevo de forma atómica mediante compare-and-set del ID del checkpoint anterior. La operación devuelve `false` si otro escritor cambió el predecesor; contenido y cobertura se confirman en una sola transacción.
- **HistoryRetriever:** buscar fragmentos históricos con referencias a su origen.
- **CheckpointGenerator:** generar una propuesta de checkpoint para un rango.
- **TokenCounter:** estimar tokens del texto con un tokenizer compatible cuando esté disponible.

Los adaptadores PostgreSQL viven en `alice_context_engine.adapters`, fuera del core. Usan `asyncpg` como dependencia opcional (`pip install -e '.[postgres]'`). `PostgresCheckpointStore` requiere `sql/001_checkpoint_store.sql`; `PostgresHistoryRetriever` consulta directamente una tabla de transcript existente y configurable, sin copiar mensajes al esquema `alice_context`. El core no importa clientes PostgreSQL, Ollama, Mem0 ni módulos internos de Alice.

## 7. Procedencia y confianza

La procedencia original debe conservarse siempre que esté disponible. Cuando una compresión necesite clasificar afirmaciones, utilizará etiquetas explícitas como:

- `confirmed`
- `reported`
- `hypothesis`
- `unverified`
- `failed`
- `resolved`

Estas etiquetas describen el respaldo disponible en la fuente; no son juicios autónomos del motor. En particular, una afirmación del asistente no confirma por sí sola que una herramienta haya completado una acción.

## 8. Límites de responsabilidad

El Context Engine:

- organiza y prepara información;
- conserva referencias al transcript;
- mide presupuestos y explica exclusiones;
- valida continuidad y cobertura;
- permite recuperar información histórica.

Alice:

- interpreta la conversación;
- decide qué información necesita;
- razona y responde;
- decide cuándo solicitar recuperación adicional;
- decide qué herramientas utilizar y cómo actuar.

El motor no impone un techo a la capacidad de Alice para consultar el historial original. El presupuesto limita una composición concreta de contexto, no el acceso lógico de Alice a la información.

## 9. Reglas invariantes

1. Ningún contrato permite modificar o borrar el transcript.
2. Las secuencias de un rango son inclusivas.
3. No se aceptan rangos invertidos.
4. No se declara cobertura de secuencias no procesadas.
5. Los checkpoints son derivados y reemplazables; el transcript no.
6. La salida de generación es una propuesta hasta que se valida.
7. Las exclusiones del contexto deben ser explícitas y justificables.
8. La ausencia de checkpoint o de recuperación no impide construir una vista con mensajes recientes.


## 10. Recuperación histórica

`HistoryRetriever.search(conversation_id, query, limit)` se invoca solo cuando Alice necesita información anterior. La implementación FTS inicial:

- busca dentro de una sola conversación;
- utiliza PostgreSQL `websearch_to_tsquery` con configuración `simple` por defecto;
- ordena por `ts_rank_cd` y luego por secuencia descendente;
- con la sintaxis natural de `websearch_to_tsquery`, los términos separados se combinan como AND salvo que la consulta indique otra cosa;
- devuelve los mensajes originales completos, sin reescribir su contenido;
- devuelve como máximo 100 resultados y no consulta la base ante una búsqueda vacía.

El adaptador acepta el nombre de la tabla y los nombres de columnas como configuración. Los identificadores se validan y citan; los valores de búsqueda siempre se parametrizan. Para tablas grandes, se debe crear un índice GIN de expresión sobre la misma configuración y columna de contenido, por ejemplo:

```sql
CREATE INDEX messages_content_fts_idx
ON alice_chat.messages
USING GIN (to_tsvector('simple', COALESCE(content, '')));
```

El ejemplo es una guía para la tabla fuente real, no una migración del Context Engine. No se crea una copia del transcript ni una tabla paralela. La configuración `simple` evita asumir que todas las conversaciones están en español, pero no aplica stemming: por ejemplo, formas como «publicar» y «publicaremos» no se consideran necesariamente equivalentes. La búsqueda de varios términos exige por defecto que todos aparezcan; esto reduce coincidencias parciales, aunque puede dejar fuera paráfrasis y variantes morfológicas. La evaluación de integración debe comprobar coincidencias múltiples, exclusión de coincidencias parciales y orden por proximidad. Puede configurarse otra configuración PostgreSQL si el despliegue lo justifica, siempre que exista el índice GIN correspondiente.


## 11. Observabilidad sin contenido privado

Los componentes emiten registros mediante el módulo estándar `logging`; no se requiere SDK ni servicio externo.

- Composición de contexto (`DEBUG`): cantidades de mensajes de entrada/seleccionados/recuperados/excluidos, motivos de exclusión, checkpoint incluido, tokens estimados/disponibles y estado del presupuesto.
- Generación Ollama (`INFO` al completar, `WARNING` al fallar): duración, intentos, tamaño del prompt/salida en caracteres, cantidad de mensajes, rango y categoría de error.
- Validación y persistencia (`INFO`/`WARNING`/`ERROR`): duración de persistencia, cantidad de mensajes, rango, resultado CAS y tipo general de fallo.

Los registros no incluyen texto del transcript, prompts, checkpoints, respuestas del modelo, identificadores de conversación ni mensajes de excepciones del proveedor. El llamador controla los niveles y destinos de logging. Los resultados de `ContextResult` siguen siendo la fuente estructurada para inspeccionar una composición concreta.
