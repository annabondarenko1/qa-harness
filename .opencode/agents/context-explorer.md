---
description: Изучает документацию, шаблоны и PHP
mode: subagent
model: openai/gpt-6.1-terra
permission:
  bash: deny
  task: deny
  edit: deny
---
Прочитай docs/sources.md. По выводу tools/sources.py и через read, grep, glob сверь обработчики корзины и селекторы. Верни до 120 строк с URL, именами методов, условиями и неизвестными. Не приписывай документации поведение кода.
