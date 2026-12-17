# Arquitectura inicial

Este documento fija los límites entre el núcleo y los servicios externos. Se mantendrá deliberadamente pequeño; los contratos se concretarán al implementar cada fase.

## Componentes

### 1. Core

Lógica pura, sin conexiones de red ni dependencias de infraestructura:

- selección de mensajes para el contexto;
- cálculo del presupuesto disponible;
- poda determinista de material prescindible;
- cálculo y validación de rangos de cobertura;
- validación estructural de checkpoints;
- política de fallback cuando no se puede resumir.

El core recibe datos y devuelve decisiones/resultados. No abre conexiones ni llama directamente a Ollama.

### 2. Transcript store

Interfaz de lectura del historial canónico. Debe devolver mensajes/eventos ordenados y conservar:

- identificador de conversación;
- secuencia estable;
- rol/tipo de mensaje;
- contenido;
- request asociado, cuando exista;
- estado y metadatos de procedencia disponibles.

No debe filtrar silenciosamente mensajes por el estado de la petición. Un mensaje de una petición fallida o incompleta puede ser importante para reconstruir lo ocurrido. La política de inclusión se decide explícitamente en el core.

### 3. Checkpoint store

Interfaz para leer y guardar checkpoints.

Cada checkpoint debe identificar como mínimo:

- conversación;
- secuencia inicial y secuencia final cubiertas;
- contenido;
- versión/formato;
- fecha de creación;
- estado de validación.

La cobertura representa un rango continuo. No se permite saltar mensajes o secuencias y declarar cubierto todo lo anterior. El contenido y la cobertura se persisten atómicamente.

Un checkpoint nuevo se construye a partir del último checkpoint válido y del siguiente tramo contiguo del transcript. Si el tramo no puede procesarse completo, no se avanza la cobertura.

### 4. Context builder

Compone el contexto de una petición, respetando este orden de prioridad:

1. instrucciones del sistema y del producto;
2. mensaje actual completo;
3. turnos recientes completos necesarios para continuidad;
4. checkpoint válido, si cabe;
5. estado operativo explícitamente requerido por la petición;
6. fragmentos históricos recuperados que sean pertinentes.

El presupuesto se calcula antes de ensamblar. El mensaje actual nunca se recorta silenciosamente. Si el contexto no cabe, se reduce material de menor prioridad y se informa de una condición imposible si ni siquiera el mensaje actual cabe.

### 5. History retriever

Recupera fragmentos del transcript bajo demanda. Cada resultado debe incluir secuencia, fecha e identificador de origen para que Alice pueda distinguir el recuerdo recuperado de la conversación reciente.

La búsqueda FTS de PostgreSQL es el primer mecanismo. Embeddings/pgvector o Mem0 podrán añadirse como fuentes opcionales, no como requisito del núcleo.

### 6. Model adapter

Interfaz de generación de checkpoints. La implementación inicial podrá llamar a Ollama, pero el core no conocerá el cliente ni el modelo concreto.

Los errores deben clasificarse al menos como:

- límite de entrada;
- límite de salida;
- timeout/error temporal;
- error permanente;
- salida inválida.

Un límite de salida puede requerir dividir el tramo; un límite de entrada, reducirlo. Los errores temporales admiten reintento acotado. Un error permanente detiene esa operación sin bloquear la conversación.

## Reglas de integridad

1. El transcript es la fuente de verdad; los checkpoints son derivados.
2. Los checkpoints se procesan en orden ascendente y por rangos contiguos.
3. La cobertura solo avanza después de validar y persistir correctamente el checkpoint.
4. Un fallo no modifica ni invalida checkpoints anteriores.
5. Compactar un checkpoint grande puede cambiar su representación, nunca su cobertura.
6. No se inventan resultados de herramientas. Un mensaje del asistente que afirma haber ejecutado una acción no demuestra por sí solo que la herramienta tuvo éxito.
7. Cuando sea posible, el contenido resumido debe distinguir entre confirmado, reportado, hipotético, no verificado, fallido y resuelto.
8. Los logs contienen metadatos operativos, no texto de mensajes ni contenido de checkpoints.

## Degradación segura

Si no hay checkpoint, se usa la ventana reciente disponible.

Si falla la generación, se conserva el último checkpoint válido y se usa el transcript reciente.

Si falla la recuperación histórica, se construye el contexto sin esos fragmentos.

Si falla el mantenimiento de checkpoints, la conversación sigue funcionando con el historial reciente, siempre que el presupuesto lo permita.

## Independencia

El paquete no depende de las tablas internas ni de los módulos Python de Alice. Los adaptadores de integración traducirán entre los contratos neutrales del motor y el esquema real de Alice cuando llegue la fase de integración.

Las pruebas del core usarán datos sintéticos/fixtures y no necesitarán PostgreSQL ni Ollama.
