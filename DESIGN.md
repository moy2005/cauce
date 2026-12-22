# Sistema de diseño

Cómo se ve y se comporta la interfaz de Cauce. El producto está en `PRODUCT.md`; la decisión de usar plantillas de Django, HTMX y CSS propio, en [ADR 0009](docs/adr/0009-interfaz-django-htmx-svg.md).

Para ver todos los componentes y estados: con `DEBUG` activo, abrir `/dev/componentes/` (en Docker, http://localhost:8010/dev/componentes/).

## Dirección: plano técnico

La interfaz se lee como un diagrama de ingeniería sobre papel: tinta azul, filetes finos, cuadrícula sutil donde hay grafos y datos en letra monoespaciada.

- Papel claro y hojas con filete; sin sombras ni degradados.
- Barra lateral de tinta: separa la navegación del trabajo.
- **El estado manda.** Verde completado, ámbar en curso, rojo falló, gris pendiente o saltado. Cada estado lleva siempre ícono y texto; el color nunca va solo.
- **El agua es la acción.** El color agua solo marca el botón principal, los enlaces y el foco.
- Datos técnicos (claves de nodo, plugins, JSON, identificadores) en IBM Plex Mono; todo lo demás en IBM Plex Sans.
- Textos en frase normal, nunca en mayúsculas.

## Archivos

| Archivo | Contenido |
|---|---|
| `ui/static/css/main.css` | Orden de capas: `tokens, base, layout, components, screens` |
| `ui/static/css/tokens.css` | **Único lugar con valores de color**, tamaños, espacios y tiempos |
| `ui/static/css/base.css` | Letra, reinicio, foco, enlace «Saltar al contenido», movimiento reducido |
| `ui/static/css/layout.css` | Barra lateral, barra superior en pantallas estrechas, páginas sin barra |
| `ui/static/css/components.css` | Componentes reutilizables y grafo |
| `ui/static/css/screens.css` | Reglas propias de cada pantalla |
| `ui/templates/cotton/` | Componentes de plantilla (`<c-button>`, `<c-status>`…) |
| `src/cauce/shared/templatetags/ui.py` | Tabla única de estados: tono, ícono y texto |

Sin compilación: CSS nativo con `@layer` y anidamiento. HTMX 2.0.11 y las fuentes están dentro del proyecto, sin CDN.

**Cuidado con las capas:** una capa posterior gana sin importar la especificidad. Una regla de `layout` no puede cambiar un componente; va en `components` o en `screens`.

## Marca: Cauce

- **Nombre:** un cauce es por donde corre el agua sin desbordarse. Elegido el 20/12/2026.
- **Icono:** una C abierta formada por un flujo con tres nodos: inicio (arriba), unión (izquierda) y destino resaltado en agua (abajo). Sobre un cuadro de tinta con esquinas redondeadas. Se lee a 16 px.
  - `ui/static/brand/cauce-icon.svg`: pestaña del navegador. Original en `logo/cauce-logo.svg`.
  - `cauce-icon-180.png`: iPhone y iPad.
  - `cauce-icon-192.png`, `cauce-icon-512.png` y `cauce-icon-maskable-512.png`: Android e instalación (`cauce.webmanifest`). La versión «maskable» deja el dibujo en el 80 % central.
  - Los PNG se generan desde el SVG con `rsvg-convert`; si el icono cambia, se vuelven a generar.
- **Logotipo:** icono + «Cauce» como texto en IBM Plex Sans 650 (componente `<c-logo>`). Nítido y legible por lectores de pantalla.
- **Lema:** «Automatiza procesos entre servicios con flujos que no se rompen.»

## Color

Modo claro en la versión 1.0; el oscuro queda para una fase posterior.

| Token | Uso | Valor |
|---|---|---|
| `--color-ink` | Texto principal, barra lateral | `#10223A` |
| `--color-ink-2` | Texto secundario | `#4A5668` |
| `--color-canvas` | Fondo de página (papel) | `#F7F5F0` |
| `--color-surface` | Paneles, tablas, campos | `#FFFFFF` |
| `--color-panel` | Encabezados de tabla, bloques de código | `#EFECE5` |
| `--color-line` | Filetes | `#D9D6CE` |
| `--color-grid` | Cuadrícula del grafo y de la portada | `#E9E6DF` |
| `--color-control` | Bordes de campos y aristas del grafo | `#7E7C75` |
| `--color-accent` | Botón principal, enlaces, foco | `#1B6E7E` |
| `--color-ok` / `-soft` | Completado, activo | `#24683F` / `#E2F0E6` |
| `--color-run` / `-soft` | En curso, reintentando | `#845300` / `#FAEBCF` |
| `--color-fail` / `-soft` | Falló, tiempo agotado, acción peligrosa | `#A8201A` / `#FBE4E1` |
| `--color-idle` / `-soft` | Pendiente, en cola, saltado, cancelado | `#555D69` / `#ECEDEE` |

`tests/unit/test_design_tokens.py` comprueba en cada cambio:

- Texto ≥ 4.5:1 sobre papel, hoja y panel; también cada estado sobre su propio fondo suave.
- Bordes de campos y anillo de foco ≥ 3:1.
- Ningún color fuera de `tokens.css` (salvo `theme-color`, que no admite variables).
- Ninguna variable CSS sin definir.
- Plantillas sin `style=`, `on…=`, `<style>` ni `<script>` en línea (prepara la CSP estricta de la fase 10).

## Letra

| Uso | Letra | Tamaño |
|---|---|---|
| Interfaz | IBM Plex Sans variable (100–700) | 16 px base |
| Datos técnicos | IBM Plex Mono 400 y 500 | 0.92 em |
| Título de página | Plex Sans 600 | 28 px |
| Rótulos | Plex Sans 600 | 14 px, color secundario |

Licencia OFL en `ui/static/fonts/OFL-IBM-Plex.txt`. Solo el subconjunto latino (incluye acentos y ñ).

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
| `<c-panel title>` | Hoja con encabezado y acciones (`<c-slot name="actions">`) | Encabezado `h2` o `h3` |
| `<c-page-head title subtitle>` | Encabezado de página con ruta y acciones | Un solo `h1` por página |
| `<c-empty icon title>` | Estado vacío con acciones | Explica qué hacer, no solo «no hay datos» |
| `<c-dialog id title>` | Confirmaciones | `<dialog>` nativo; se abre con `commandfor`/`command`, sin JavaScript propio; se cierra con Esc o clic fuera |
| `<c-icon name label>` | Íconos de trazo propio (24 px) | Decorativos ocultos a lectores; con `label` se anuncian |
| `<c-logo size>` | Marca | — |

Clases de pantalla (en `screens.css`): `.card` y `.card--wide` para acceso y cuenta sobre el fondo de plano; `.secret` para valores que se muestran una sola vez (tokens y enlaces de invitación), seleccionables con un clic; `.matrix` para la tabla de permisos por rol. `.provider-list` para elegir proveedor de credencial o tipo de paso (tarjetas con ícono, nombre y descripción). `.step-list` para pasos y conexiones de un flujo, `.split--wide` para ponerlas lado a lado y `.problem-list` para los problemas del grafo. Un secreto ya guardado se muestra solo como `••••` y sus últimos 4 caracteres; sus campos son `type="password"` y nunca se rellenan al volver a mostrar el formulario.

## Grafo

El grafo es SVG generado en el servidor (`workflows/_graph.html`): capas por camino más largo a partir del orden de Kahn y heurística del baricentro para reducir cruces. En el editor, cada nodo es un enlace a su formulario; los pasos con problemas se marcan como fallidos. En una ejecución, cada nodo dice su estado con color, ícono y texto; el paso elegido lleva un aro, y las conexiones que no se tomaron se ven tenues.

- Nodo: tarjeta de 180 × 56 con clave en monoespaciada, plugin debajo y el ícono de estado arriba a la derecha.
- Estados: borde y fondo suave del color del estado; en curso, el borde late (se detiene con «reducir movimiento»); pendiente, borde punteado; falló, borde grueso.
- Aristas: curvas Bézier con flecha; rama de error en línea discontinua; aristas no tomadas en color de filete.
- Etiquetas de arista cortas («si falla», «condición») sobre un halo del color del fondo; la condición completa va en el `<title>` de la arista y en la lista de conexiones.
- El grafo se dibuja a su tamaño real (`.graph--natural`): uno chico no se agranda y uno ancho se desplaza en horizontal en lugar de encogerse.
- Cada SVG lleva `<title>` y `<desc>` con el resumen de estados para lectores de pantalla.

## Pantallas estrechas

Por debajo de 56 rem la barra lateral se convierte en barra superior con un menú en `popover` nativo (sin JavaScript). Las tablas tienen un ancho mínimo y se desplazan en horizontal en vez de aplastar columnas.

## Estados obligatorios en cada vista

Vacío (con acción para empezar), cargando, error con acción siguiente, sin permiso y datos extremos. El catálogo incluye una tabla con nombres de una letra, correos largos sin espacios y cifras grandes.

## Accesibilidad

WCAG 2.2 AA: contraste comprobado por pruebas, foco visible en agua, enlace «Saltar al contenido», un `h1` por página, navegación con `aria-current`, movimiento reducido respetado y estados que no dependen del color.
