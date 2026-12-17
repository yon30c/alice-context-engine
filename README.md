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
2. Construir una vista de contexto dentro del presupuesto; el contador de tokens se inyecta mediante una interfaz para usar después un tokenizer compatible con el modelo.
3. Conservar completos el mensaje actual y los turnos recientes seleccionados.
4. Incorporar un checkpoint válido y recuperación histórica solo si aportan información útil.
5. Si hace falta liberar espacio, podar trazas antiguas de herramientas de forma determinista, manteniendo unidas las llamadas y sus resultados mediante sus identificadores.
6. Si aún hace falta, generar y validar un checkpoint incremental.
7. Persistirlo únicamente si es válido; si falla, usar el último estado válido y continuar.

## Plan de trabajo

- **Fase 0 — Contratos y límites:** modelos neutrales e interfaces, sin acoplamiento a Alice ni a infraestructura.
- **Fase 1 — Núcleo determinista:** selección de mensajes, presupuesto y poda segura sin LLM.
- **Fase 2 — Checkpoints:** cobertura continua, validación, persistencia atómica y reanudación.
- **Fase 3 — Compresión asistida:** generación desacoplada, límites y fallos controlados.
- **Fase 4 — Recuperación histórica:** búsqueda FTS bajo demanda con procedencia.
- **Fase 5 — Robustez:** pruebas, métricas y evaluación.
- **Fase 6 — Integración:** adaptador pequeño y reversible hacia Alice.

No se avanza de fase para ocultar problemas de una anterior.

## Desarrollo local

Instalar el paquete en modo editable y ejecutar las pruebas del núcleo:

```bash
python -m pip install -e .
python -m unittest discover -s tests -v
```

El constructor recibe un `TokenCounter` por inyección. Las pruebas usan un contador simple y reproducible; la integración deberá aportar un tokenizer compatible con el modelo real.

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

Fase 0: contratos y puertos mínimos implementados. Fase 1: completada y verificada en Debian. Fase 2: completada; 43 pruebas superadas en Debian, incluida concurrencia real contra PostgreSQL. Fase 3: constructor de prompts, adaptador Ollama, validación de procedencia y evaluador semántico con siete casos sintéticos implementados. 63 pruebas y compilación superadas en Debian; pendiente ejecutar la evaluación local y revisar manualmente el informe. El esquema `alice_context` es independiente del transcript de Alice. No hay integración con el repositorio principal.
