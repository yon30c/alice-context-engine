# Alice Context Engine

Motor independiente para administrar el contexto que se entrega a un modelo conversacional.

El proyecto nace para resolver una responsabilidad concreta: decidir **qué parte del historial debe estar activa, qué información conviene recuperar y cómo mantener contexto compacto sin perder la conversación original**.

No es un agente conversacional ni reemplaza a Alice. Alice conserva la personalidad, el razonamiento, las decisiones y la ejecución de herramientas. Context Engine prepara y mantiene el contexto que Alice necesita.

## Objetivo principal

Construir un componente pequeño, fiable y comprobable de forma independiente que transforme un historial conversacional persistente en un contexto útil para cada nueva petición, respetando límites de tokens y sin descartar información de la fuente original.

## Objetivos

1. **Preservar el historial completo.** El transcript original es la fuente de verdad y nunca se reemplaza por resúmenes.
2. **Construir contexto activo.** Seleccionar instrucciones, mensaje actual, turnos recientes completos y el material histórico pertinente.
3. **Comprimir de forma segura.** Crear checkpoints incrementales cuando sea necesario, con cobertura explícita y verificable.
4. **Recuperar bajo demanda.** Permitir buscar conversaciones anteriores y devolver fragmentos con su secuencia y procedencia.
5. **Respetar presupuestos.** Medir/estimar tokens y reducir contexto de forma controlada; nunca truncar silenciosamente el mensaje actual.
6. **Degradar con elegancia.** Si la generación o validación de un checkpoint falla, continuar con el último checkpoint válido y los turnos recientes.
7. **Separar responsabilidades.** Mantener la lógica central desacoplada de PostgreSQL, pgvector, Mem0 y Ollama mediante adaptadores.
8. **Ser observable sin filtrar privacidad.** Registrar tamaños, latencias, rangos, estados y errores sin volcar contenido privado a los logs.
9. **Integrarse después con Alice.** La primera etapa se desarrolla y prueba sin modificar el repositorio principal de Alice.

## Fuera de alcance

- Responder al usuario o definir la personalidad de Alice.
- Decidir qué herramientas ejecutar o enrutar tareas.
- Ejecutar trabajos autónomos o convertirse en otro agente.
- Reemplazar el transcript o tratar un resumen como registro histórico.
- Crear una base de datos paralela para duplicar las conversaciones de Alice.
- Introducir frameworks de agentes o infraestructura innecesaria.
- Cambiar el modelo o aumentar su ventana de contexto como solución inicial.

## Principios de diseño

- **Transcript inmutable; contexto reconstruible.**
- **Poda determinista antes de pedirle al modelo que resuma.**
- **Compresión incremental:** procesar rangos continuos, del más antiguo al más reciente.
- **Cobertura exacta:** un checkpoint solo declara cubiertas las secuencias que realmente procesó y superó la validación.
- **Persistencia atómica:** contenido y metadatos de cobertura se guardan juntos; una salida inválida nunca avanza la cobertura.
- **Trazabilidad:** distinguir hechos confirmados, afirmaciones del asistente, hipótesis, resultados fallidos y datos no verificados cuando la fuente permita hacerlo.
- **Fallo no bloqueante:** el mantenimiento del contexto no debe impedir una respuesta conversacional.
- **KISS:** implementar solo lo necesario y justificar cada componente adicional.

## Flujo conceptual

1. Recibir el historial y la petición actual.
2. Construir una vista de contexto dentro del presupuesto.
3. Conservar completos el mensaje actual y los turnos recientes seleccionados.
4. Incorporar un checkpoint válido y recuperación histórica solo si aportan información útil.
5. Si hace falta liberar espacio, podar resultados antiguos de herramientas de forma determinista.
6. Si aún hace falta, generar y validar un checkpoint incremental.
7. Persistirlo únicamente si es válido; si falla, usar el último estado válido y continuar.

## Plan de trabajo

### Fase 1 — Contratos y núcleo
- Definir modelos neutrales para mensajes, rangos, checkpoints y contexto.
- Implementar selección de mensajes, cálculo de presupuesto y validación de cobertura sin depender de servicios externos.
- Añadir pruebas unitarias del núcleo.

### Fase 2 — Persistencia y generación
- Adaptador de transcript/checkpoints para PostgreSQL.
- Adaptador de generación compatible con Ollama.
- Recuperación histórica mediante búsqueda de texto completo; embeddings/Mem0 serán opcionales y no bloquearán el núcleo.

### Fase 3 — Robustez
- Manejo de límites de entrada/salida, errores temporales y fallos permanentes.
- Validación de checkpoints, persistencia atómica y reanudación segura.
- Métricas y logs sin contenido privado.

### Fase 4 — Integración con Alice
- Adaptador fino hacia las tablas y contratos existentes de Alice.
- Sustituir la construcción/resumen de contexto anterior solo después de validar el módulo de forma independiente.
- No modificar Alice durante las fases anteriores.

## Criterios de aceptación

El motor estará listo para integrarse cuando pueda demostrar que:

- Nunca modifica ni elimina mensajes del transcript original.
- Nunca declara cubierta una secuencia que no haya procesado y validado.
- No pierde mensajes por estados de petición intercalados (completados, fallidos o pendientes).
- Nunca trunca silenciosamente el mensaje actual.
- Puede construir contexto aunque el resumidor no esté disponible.
- Un checkpoint inválido o fallido no invalida el último checkpoint válido.
- La recuperación histórica conserva referencias a secuencia y origen.
- Sus componentes centrales se prueban sin Ollama ni PostgreSQL.
- La integración con Alice requiere un adaptador pequeño, sin trasladar la lógica del motor al gateway.

## Estado

Diseño inicial. Aún no hay implementación ni integración con Alice.
