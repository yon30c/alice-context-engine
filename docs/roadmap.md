# Roadmap — Alice Context Engine

Este roadmap convierte en decisiones de ingeniería los aprendizajes que extrajimos de otros agentes. No vamos a copiar sus arquitecturas ni incorporar sus frameworks: aprovecharemos patrones útiles y los adaptaremos a un motor pequeño, local, privado y compatible con Alice.

## Principios

1. El historial original permanece íntegro y es la fuente de verdad.
2. El contexto enviado al modelo es una vista temporal y reconstruible.
3. La poda determinista se ejecuta antes de solicitar compresión al modelo.
4. La compresión es incremental, verificable y recuperable.
5. La recuperación histórica ocurre bajo demanda; no cargamos toda la memoria en cada turno.
6. Los fallos de mantenimiento nunca deben bloquear por sí solos la conversación.
7. El núcleo se prueba sin servicios externos; PostgreSQL y Ollama se conectan mediante adaptadores.
8. No introducimos infraestructura ni abstracciones sin una necesidad demostrada.

## Fase 0 — Contratos y límites

**Objetivo:** fijar qué administra el motor y qué pertenece a Alice.

- Definir modelos neutrales para mensajes, eventos, rangos, checkpoints y contexto.
- Definir interfaces para transcript, checkpoints, recuperación y generación.
- Separar historial, contexto activo, memoria duradera y estado operativo.
- Establecer metadatos de procedencia y estados de confianza.
- Definir presupuesto y prioridades de inclusión.

**Aprendizajes:** Letta inspira la separación entre contexto activo, memoria externa, experiencias históricas y memoria duradera. OpenClaw refuerza que el historial original debe permanecer separado de la vista compactada.

**Entregable:** contratos y modelos mínimos, sin acoplamiento a Alice ni a infraestructura concreta.

## Fase 1 — Núcleo determinista de contexto

**Objetivo:** construir contexto útil y seguro sin depender de un LLM.

- Conservar el primer turno como ancla y el turno actual completo; si falta presupuesto, omitir turnos completos antiguos antes que los recientes, con exclusiones explícitas.
- Si un checkpoint no cabe, restaurar sus mensajes fuente antes de aplicar la selección normal.
- Calcular presupuesto considerando instrucciones y herramientas.
- Podar resultados antiguos de herramientas cuando sea seguro y necesario.
- Proteger pares de llamada a herramienta y resultado mediante sus identificadores, incluso si aparecen bajo distintos request_id; nunca dejar trazas partidas.
- No eliminar mensajes de usuario ni respuestas finales únicamente por antigüedad.
- No truncar silenciosamente el mensaje actual.
- Definir un resultado explícito si el mensaje actual excede por sí solo el presupuesto.
- Construir fallback con la ventana reciente cuando no exista checkpoint.

**Aprendizajes:** Hermes Agent aporta pruning determinista, protección de pares tool-call/tool-result y compresión preventiva. OpenClaw muestra que pruning puede operar sin generación. OpenHands inspira conservar el comienzo relevante y una ventana reciente, sin condensar indiscriminadamente toda la conversación.

**Entregable:** core puro que recibe mensajes y presupuesto y devuelve contexto, exclusiones justificadas y consumo estimado.

## Fase 2 — Checkpoints incrementales e integridad

**Objetivo:** comprimir progresivamente sin perder ni declarar cubierta información no procesada.

- Crear checkpoints sobre rangos continuos y contiguos.
- Procesar desde el rango más antiguo pendiente hacia adelante.
- Registrar secuencia inicial y final cubiertas.
- No asumir que todos los mensajes de un rango son elegibles por el estado de su request.
- Representar explícitamente mensajes de requests fallidos, pendientes o incompletos; nunca saltarlos silenciosamente.
- Validar la salida antes de persistirla.
- Guardar contenido y metadatos de cobertura atómicamente.
- No avanzar cobertura ante salida vacía, inválida, incompleta o fallida.
- Permitir compactar un checkpoint grande como operación separada, sin cambiar su cobertura.
- Mantener el último checkpoint válido si una operación nueva falla.

**Aprendizajes:** OpenClaw inspira checkpoints derivados del historial original. Letta aporta la consolidación selectiva de información fiable y útil. OpenHands inspira condensación por segmentos con trazabilidad.

**Entregable:** motor de cobertura y validación probado con rangos normales, huecos, estados intercalados, fallos y reanudación.

## Fase 3 — Compresión asistida por modelo

**Objetivo:** utilizar Ollama solo cuando la poda determinista no sea suficiente.

- Definir un prompt que preserve hechos, decisiones, cambios, pendientes y procedencia.
- Diferenciar, cuando la fuente lo permita: confirmado, reportado, hipotético, no verificado, fallido y resuelto.
- No interpretar una afirmación del asistente como prueba de que una herramienta tuvo éxito.
- Establecer límites explícitos de entrada, salida, tiempo y reintentos.
- Clasificar errores: límite de entrada, límite de salida, timeout/transitorio, permanente y salida inválida.
- Ante límite de salida, dividir el rango en fragmentos menores.
- Ante límite de entrada, reducir el rango o material auxiliar.
- Ante error transitorio, reintentar de forma acotada con cooldown.
- Ante error permanente, detener la operación sin bloquear la conversación.
- No repetir indefinidamente el mismo prompt fallido.
- Registrar tokens, latencia, tamaño del rango y resultado, nunca contenido privado.
- Validar determinísticamente contenido y referencias de procedencia antes de considerar una propuesta apta para revisión o persistencia.
- Tratar esta validación como filtro de integridad, no como prueba de fidelidad semántica; añadir revisión asistida por modelo solo después de definir casos de evaluación que la justifiquen.

**Aprendizajes:** Hermes aporta límites, reintentos acotados y prevención de ciclos fallidos. OpenHands aporta detección de estancamiento y control de presupuesto. OpenJarvis recuerda elegir una técnica proporcional a la complejidad.

**Entregable:** adaptador de generación desacoplado y pipeline de compresión con fallos controlados.

## Fase 4 — Recuperación histórica bajo demanda

**Objetivo:** encontrar información anterior sin cargar todo el historial en cada petición.

- Implementar una interfaz de recuperación independiente del proveedor.
- Empezar con búsqueda de texto completo de PostgreSQL.
- Devolver mensajes originales coincidentes con conversación, secuencia, fecha y origen, sin alterar su contenido.
- Permitir que el llamador indique el propósito o consulta de recuperación.
- Evitar resultados irrelevantes o duplicados.
- Añadir embeddings/pgvector solo si las pruebas muestran que FTS no basta.
- Mantener Mem0 como memoria duradera separada; no hacerlo requisito del motor.

**Aprendizajes:** Letta inspira recuperar memoria externa según necesidad. OpenJarvis aporta recuperación y procesamiento adecuados al tipo de consulta, con trazabilidad.

**Entregable:** recuperador FTS funcional e interfaz preparada para fuentes semánticas opcionales.

## Fase 5 — Robustez, observabilidad y evaluación

**Objetivo:** demostrar fiabilidad en conversaciones reales y ante fallos.

- Probar rangos con requests completados, fallidos, pendientes e intercalados.
- Probar reinicio durante una compresión y reanudación desde el último checkpoint válido.
- Probar ausencia de checkpoint, fallo de Ollama, timeout, límites y salida inválida.
- Medir tamaño del contexto, tokens estimados/reales, latencia, cobertura y tasa de fallos.
- Registrar métricas de composición, generación Ollama, validación y persistencia mediante `logging` estándar, sin texto conversacional, prompts, checkpoints, IDs de conversación ni detalles de excepciones del proveedor.
- Mantener logs libres de contenido conversacional.
- Crear fixtures reproducibles con escenarios sintéticos o anonimizados.
- Evaluar calidad de recuperación y fidelidad de checkpoints con casos concretos.

**Aprendizajes:** OpenHands aporta métricas de progreso y detección de estancamiento. OpenJarvis aporta trazas y evaluación: no debemos asumir que una salida parece correcta solo porque está bien redactada.

**Entregable:** pruebas del núcleo e integración de adaptadores, con criterios medibles.

## Fase 6 — Integración mínima con Alice

**Objetivo:** conectar el motor sin trasladar sus responsabilidades al gateway.

- Crear adaptadores para el esquema y las interfaces reales de Alice.
- Leer el transcript existente sin duplicarlo ni modificarlo.
- Sustituir gradualmente la construcción de contexto anterior.
- Mantener fallback seguro durante la transición.
- Verificar continuidad entre Desktop, Telegram y otros canales a través del mismo historial.
- Retirar componentes antiguos únicamente después de comprobar equivalencia y estabilidad.

**Aprendizajes:** OpenClaw refuerza separar persistencia del historial y contexto operativo. Hermes recuerda que el mantenimiento debe estar subordinado a la conversación, no al revés.

**Entregable:** integración pequeña y reversible. Alice sigue siendo responsable de conversar, razonar y usar herramientas.

## Qué tomamos de cada agente

| Proyecto | Aprendizaje útil | Aplicación | Qué no copiamos |
|---|---|---|---|
| Hermes Agent | Poda previa, protección de trazas, límites y reintentos | Fases 1 y 3 | Su arquitectura completa de agente y herramientas |
| OpenClaw | Transcript persistente separado de compaction; fallback si falla | Fases 0, 2 y 6 | Su runtime y orquestación completa |
| Letta | Contexto activo, memoria externa e histórica separadas; recuperación bajo demanda | Fases 0 y 4 | Su plataforma completa de agentes y memoria |
| OpenHands | Condensación por segmentos, ventana reciente, presupuesto y detección de estancamiento | Fases 1, 2 y 5 | Su event stream y runtime de ejecución |
| OpenJarvis | Técnica proporcional a la tarea, trazabilidad y evaluación | Fases 3, 4 y 5 | Técnicas complejas como requisito para cada conversación |

## Orden inmediato de implementación

No implementaremos todas las fases a la vez:

1. Cerrar contratos mínimos de mensajes, rangos, checkpoints y contexto.
2. Implementar selección y presupuesto deterministas.
3. Implementar cobertura continua y validación de checkpoints.
4. Probar el núcleo con fixtures, incluyendo requests fallidos e intercalados.
5. Solo entonces conectar PostgreSQL y Ollama.

**Regla de avance:** no pasamos a una fase posterior para ocultar problemas de una anterior. Cada fase debe cumplir sus criterios antes de añadir complejidad.

## Estado

- Fase 0: contratos neutrales y puertos mínimos implementados.
- Fase 1: completada y verificada en Debian (`greed`): 17 pruebas unitarias superadas, instalación editable correcta y compilación correcta.
- Fase 2: planificador, validador, coordinador y adaptador PostgreSQL transaccional implementados. El adaptador usa bloqueo de fila y compare-and-set, conserva checkpoints anteriores y actualiza la cabeza dentro de una transacción. 43 pruebas superadas en Debian, incluida la integración real contra PostgreSQL: concurrencia inicial, compare-and-set y avance secuencial verificados.
- Fase 3: completada. Constructor de prompts, adaptador Ollama, filtro determinista de integridad y evaluación semántica con siete escenarios sintéticos implementados y revisados manualmente en Debian.
- Fase 4: completada y verificada en Debian: recuperador PostgreSQL FTS sobre la tabla de transcript existente, sin duplicar el historial. 75 pruebas superadas, incluidas las pruebas de integración PostgreSQL; compilación correcta.
- Fase 5: en progreso. Verificados en Debian 86 tests y compilación correcta, incluidas pruebas de privacidad de la observabilidad. Incluye integración PostgreSQL para concurrencia/CAS, avance secuencial, recuperación tras recrear el pool, rollback ante fallo de inserción y reanudación del rango pendiente después de una interrupción simulada; también límites, timeouts, salidas inválidas y reintentos acotados de Ollama. Se añadieron pruebas FTS de consultas con varios términos, exclusión de coincidencias parciales y ranking por proximidad; pendientes de ejecutar en Debian.
- Fase 6: pendiente.
- Integración con el repositorio principal Alice: aplazada expresamente.
