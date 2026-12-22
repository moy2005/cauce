# 0009. Interfaz con plantillas de Django, HTMX y SVG generado en el servidor

**Estado:** aceptada · **Fecha:** 2026-12-20

## Contexto

La propuesta original sugiere React Flow o HTMX + Mermaid para mostrar el grafo. La persona dueña del proyecto eligió formularios + SVG (20/12/2026). El proyecto lo mantiene una persona, Docta ya usa Django + HTMX con buenos resultados, y Render gratuito tiene 512 MB: no conviene sumar un servidor de Node ni un paso de compilación.

## Decisión

- Todo el HTML se genera en Django. Componentes con django-cotton; HTMX 2 alojado en el proyecto para actualizar fragmentos.
- CSS propio con `@layer`, anidamiento y tokens; sin preprocesador ni compilación.
- El grafo es SVG generado en Python: capas desde el orden topológico y baricentro para reducir cruces. Durante una ejecución, HTMX refresca solo el SVG cada 1.5 s y deja de hacerlo al terminar.
- Diálogos y menús con elementos nativos (`<dialog>`, `popover`, `commandfor`).
- El editor de flujos usa formularios generados desde el JSON Schema de cada plugin; sin arrastrar y soltar en la 1.0.

## Alternativas

- **React Flow:** editor vistoso y familiar, pero exige toolchain de JavaScript, duplica validaciones en el navegador y desplaza el foco del proyecto (backend).
- **Mermaid en el navegador:** rápido de integrar, pero no permite colores por estado ni interacción por nodo sin trucos, y carga ~1 MB de JavaScript.

## Consecuencias

- Una sola fuente de verdad para permisos, validación y textos: Django.
- Sin JavaScript propio por ahora; el presupuesto es menos de 150 líneas.
- El dibujo del grafo es código Python probado con pruebas de propiedades (sin nodos superpuestos).
- Editar arrastrando nodos no es posible en 1.0; queda como mejora posterior.
- **Fase 9:** el sondeo manda la huella de lo que ya se ve; si nada cambió, la respuesta es 204 y la página no se toca. Así no se pierden el foco, el desplazamiento ni las animaciones. Si cambió, llegan juntos el grafo, los pasos y el panel. Cuando solo falta esperar, se pregunta cada 5 s.
- Una política CSP estricta (fase 10) es sencilla: no hay estilos ni scripts en línea, y una prueba lo vigila.
