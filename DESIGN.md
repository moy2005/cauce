# Sistema de diseño

Cómo se ve y se comporta la interfaz de Cauce. El producto está en `PRODUCT.md`; la decisión de usar plantillas de Django, HTMX y CSS propio, en [ADR 0009](docs/adr/0009-interfaz-django-htmx-svg.md).

## Dirección

Una herramienta de trabajo para cualquier persona, no solo para quien programa.

- **Fondo blanco y neutro.** Solo destacan la acción principal y los estados.
- **Ciruela es la acción.** Marca el botón principal, los enlaces, el foco y la portada.
- **El estado manda.** Verde completado, ámbar en curso, rojo falló, gris pendiente o saltado. Cada estado lleva siempre ícono y texto; el color nunca va solo.
- **Sin líneas de color** en menú, avisos ni recuadros. La opción activa se marca con un fondo gris.
- **Sin cajas dentro de cajas.** Las secciones se separan con espacio y título.
- **Palabras comunes.** «Arranque automático» y no «disparadores»; «cuentas conectadas» y no «credenciales». El término técnico aparece solo donde hace falta para configurar algo.
- Textos en frase normal, nunca en mayúsculas.
- Datos técnicos (JSON, direcciones, claves) en IBM Plex Mono; todo lo demás en Schibsted Grotesk.

## Archivos

| Archivo | Contenido |
|---|---|
| `ui/static/css/main.css` | Orden de capas: `tokens, base, layout, components, screens, landing` |
| `ui/static/css/tokens.css` | **Único lugar con valores de color**, tamaños, espacios y tiempos |
| `ui/static/css/base.css` | Letra, reinicio, foco, enlace «Saltar al contenido», movimiento reducido |
| `ui/static/css/layout.css` | Menú lateral, barra superior en pantallas estrechas, páginas sin menú |
| `ui/static/css/components.css` | Componentes reutilizables y grafo |
| `ui/static/css/screens.css` | Reglas propias de cada pantalla |
| `ui/static/css/landing.css` y `ui/static/js/portada.js` | Portada y su ejemplo animado; sin JavaScript se ve terminado |
| `ui/templates/cotton/` | Componentes de plantilla (`<c-button>`, `<c-status>`…) |
| `src/cauce/shared/templatetags/ui.py` | Tabla única de estados: tono, ícono y texto |

Sin compilación: CSS nativo con `@layer` y anidamiento. HTMX 2.0.11 y las fuentes están dentro del proyecto, sin CDN.

**Cuidado con las capas:** una capa posterior gana sin importar la especificidad. Una regla de `layout` no puede cambiar un componente; va en `components` o en `screens`.

## Marca: Cauce

- **Nombre:** un cauce es por donde corre el agua sin desbordarse. Elegido el 20/12/2026.
- **Icono:** una C abierta con un punto en cada extremo: donde empieza y donde termina un flujo. En la pestaña y en el celular va en blanco sobre ciruela; en las pantallas, del color del texto y siempre junto al nombre.
  - `ui/static/brand/cauce-icon.svg`: pestaña del navegador. Original en `logo/cauce-logo.svg`.
  - `cauce-icon-180.png`: iPhone y iPad.
  - `cauce-icon-192.png`, `cauce-icon-512.png` y `cauce-icon-maskable-512.png`: Android e instalación (`cauce.webmanifest`). La versión «maskable» deja el dibujo en el 80 % central.
  - Los PNG salen del SVG; si el icono cambia, se vuelven a generar.
- **Lema:** «Deja que las tareas repetitivas se hagan solas.»

## Color

Modo claro en la versión 1.0; el oscuro queda para una fase posterior.

| Token | Uso | Valor |
|---|---|---|
| `--color-ink` / `-2` | Texto principal y secundario | `#1B1A1D` / `#5D5A62` |
| `--color-canvas`, `--color-surface` | Fondo de página, campos y diálogos | `#FFFFFF` |
| `--color-panel` | Menú, diagrama, estados vacíos, bloques de código | `#F6F5F7` |
| `--color-line` | Separadores | `#E4E2E6` |
| `--color-control` | Bordes de campos y conexiones del diagrama | `#86828C` |
| `--color-rail-current` | Opción activa del menú | `#E3E0E6` |
| `--color-accent` / `-soft` | Botón principal, enlaces, foco | `#8A1F57` / `#FAF1F5` |
| `--color-hero` | Fondo de la portada | `#4B1232` |
| `--color-ok` / `-soft` | Completado, activo | `#1C6B40` / `#E3F3E9` |
| `--color-run` / `-soft` | En curso, reintentando | `#805000` / `#FCEFD5` |
| `--color-fail` / `-soft` | Falló, tiempo agotado, acción peligrosa | `#B3261E` / `#FCE8E6` |
| `--color-idle` / `-soft` | Pendiente, en cola, saltado, cancelado | `#5D5A62` / `#F0EFF2` |

`tests/unit/test_design_tokens.py` comprueba en cada cambio:

- Texto ≥ 4.5:1 sobre fondo, superficie y panel; también cada estado sobre su propio fondo suave.
- Bordes de campos y anillo de foco ≥ 3:1.
- Ningún color fuera de `tokens.css` (salvo `theme-color`, que no admite variables).
- Ninguna variable CSS sin definir.
- Plantillas sin `style=`, `on…=`, `<style>` ni `<script>` en línea (prepara la CSP estricta de la fase 10).

## Letra

| Uso | Letra | Tamaño |
|---|---|---|
| Interfaz | Schibsted Grotesk variable (400–900) | 16 px base |
| Datos técnicos | IBM Plex Mono 400 y 500 | 0.92 em |
| Título de página | Schibsted Grotesk 650 | 28 px |
| Rótulos | Schibsted Grotesk 600 | 14 px, color secundario |

Licencias OFL en `ui/static/fonts/`. Solo el subconjunto latino (incluye acentos y ñ).

## Componentes

| Componente | Uso | Notas de accesibilidad |
|---|---|---|
| `<c-button variant size icon label href>` | Acciones. Variantes `primary`, `secondary`, `ghost`, `danger` | `type="button"` por defecto; solo ícono exige `label` (nombre accesible). Muestra un indicador de carga mientras HTMX espera |
| `<c-field label name type hint error required multiline mono>` | Campos de texto | Error unido al campo con `aria-describedby`; los opcionales dicen «(opcional)» |
| `<c-select label name :options value>` | Listas de opciones | Igual que `c-field` |
| `<c-check label name checked>` | Casillas | Etiqueta clicable |
| `<c-status state>` | Estado de paso, ejecución o flujo | Ícono + texto + color; la tabla de estados vive en `ui.py` |
| `<c-tag icon>` | Plugin, clave de nodo, disparador | Monoespaciada |
| `<c-notice tone title>` | Avisos `info`, `ok`, `warn`, `err` | `role="alert"` en errores, `role="status"` en el resto |
| `<c-panel title>` | Sección con encabezado y acciones (`<c-slot name="actions">`) | Encabezado `h2` o `h3` |
| `<c-page-head title subtitle>` | Encabezado de página con ruta y acciones | Un solo `h1` por página |
| `<c-empty icon title>` | Estado vacío con acciones | Explica qué hacer, no solo «no hay datos» |
| `<c-dialog id title>` | Confirmaciones | `<dialog>` nativo; se abre con `commandfor`/`command`, sin JavaScript propio; se cierra con Esc o clic fuera |
| `<c-icon name label>` | Íconos de trazo propio (24 px) | Decorativos ocultos a lectores; con `label` se anuncian |
| `<c-logo>` | Marca | — |

Clases de pantalla (en `screens.css`): `.card` y `.card--wide` para acceso y cuenta; `.secret` para valores que se muestran una sola vez (tokens y enlaces de invitación), seleccionables con un clic; `.matrix` para la tabla de permisos por rol. `.provider-list` para elegir proveedor de credencial y `.pick-list` para elegir un paso o un tipo de paso. `.flow-head` lleva el nombre del flujo, sus pestañas y sus acciones; `.editor` pone el diagrama junto al panel (`.editor-panel`), y por debajo de 72 rem muestra uno a la vez. `.row-pair` son filas de nombre y valor: nunca se pide JSON a una persona. `.schedule` muestra solo los campos de la opción elegida, sin JavaScript. Un secreto ya guardado se muestra solo como `••••` y sus últimos 4 caracteres; sus campos son `type="password"` y nunca se rellenan al volver a mostrar el formulario.

### Código de 6 dígitos (`<c-code>`)

Un solo campo real con seis cuadros dibujados encima, para que pegar y el autocompletado del teléfono funcionen. Se envía solo al completarse. Escribir da un pulso corto a cada cuadro; revisar, una ola; acertar, verde en cascada; fallar, una sacudida, el motivo y el campo vacío listo para otro intento. Leer lo copiado solo ocurre con «Pegar código» o, si la persona ya dio ese permiso, al volver a la página.

## Grafo

El grafo es SVG generado en el servidor (`workflows/_graph_svg.html`): capas por camino más largo a partir del orden de Kahn y heurística del baricentro para reducir cruces. En el editor, cada nodo es un enlace que abre su panel, cada conexión lleva un «+» para agregar un paso ahí, el dibujo va de arriba abajo para que un flujo normal quepa sin desplazarse; los pasos con problemas se marcan como fallidos. En una ejecución, cada nodo dice su estado con color, ícono y texto; el paso elegido lleva un aro, y las conexiones que no se tomaron se ven tenues.

- Nodo: tarjeta de 180 × 56 con nombre, tipo de paso debajo y el ícono de estado arriba a la derecha.
- Estados: borde y fondo suave del color del estado; en curso, el borde late (se detiene con «reducir movimiento»); pendiente, borde punteado; falló, borde grueso.
- Aristas: curvas Bézier con flecha; rama de error en línea discontinua; aristas no tomadas en color de filete.
- Etiquetas de arista cortas («si falla», «sí», «no») sobre un halo del color del fondo; la condición completa va en el `<title>` de la arista y en la lista de conexiones.
- El grafo se dibuja a su tamaño real (`.graph--natural`): uno chico no se agranda y uno ancho se desplaza en horizontal en lugar de encogerse.
- Cada SVG lleva `<title>` y `<desc>` con el resumen de estados para lectores de pantalla.

## Pantallas estrechas

Por debajo de 56 rem el menú lateral se convierte en barra superior con un menú en `popover` nativo (sin JavaScript). Las tablas tienen un ancho mínimo y se desplazan en horizontal en vez de aplastar columnas.

## Estados obligatorios en cada vista

Vacío (con acción para empezar), cargando, error con acción siguiente, sin permiso y datos extremos.

## Accesibilidad

WCAG 2.2 AA: contraste comprobado por pruebas, foco visible en ciruela, enlace «Saltar al contenido», un `h1` por página, navegación con `aria-current`, movimiento reducido respetado y estados que no dependen del color.
