# 0001. Monolito modular

**Estado:** aceptada · **Fecha:** 2026-12-20

## Contexto

Una persona desarrolla y opera el proyecto, y en línea solo hay un servicio gratuito de Render. Aun así, el dominio tiene partes claramente separables: grafos, plugins, bóveda de secretos, motor y disparadores.

## Decisión

Un solo proyecto Django dividido en módulos (PLAN.md §3). Cada módulo expone `api.py` como única entrada; `import-linter` en CI impide saltarse los límites. El dominio puro (`graphs`, `templating`, estados del motor) no importa Django.

## Alternativas

- **Microservicios** (API, motor, disparadores por separado): más red, despliegues y consistencia distribuida; además Render gratis solo da un servicio que se duerme.
- **Django tradicional sin fronteras:** más rápido al inicio, pero mezcla permisos, secretos y ejecución.

## Consecuencias

- Un despliegue y transacciones simples entre motor y base.
- El motor puede extraerse a otro proceso después: depende del puerto `Dispatcher`, no del servidor web.
- Exige disciplina, verificada en CI.
