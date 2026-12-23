# Источник UI-ресурсов

- Пакет: `mcp-grafana v2.7.0` (`mcp-grafana-2.7.0/ui/mcp-apps/dist/` из релиза апстрима).
- Renderer: `viz-contract v1.25.0` (manifest/хеш — из релизного dist).
- Дата копирования: 2026-12-11.
- Назначение: MCP resources `ui://grafana/app.html` и `ui://grafana/viz-renderer-<hash>.js` (дизайн `docs/DESIGN_CHARTS_0.2.md`).
- Файлы не редактировать вручную; обновление — отдельным PR с пересчётом sha256 и прогоном `test_resources.py`.

| Файл | Байт | sha256 |
|---|---:|---|
| `app.html` | 1369134 | `f6ce39b750dc228869fa6b94fcab6d82750f417cf16ed84672e7f174e0ae5091` |
| `viz-renderer.js` | 3881496 | `89e104632c22007385e46d1c185e1505f89e832785a75e2d3fd29ec1d500ce0d` |
| `viz-renderer.hash` | 17 | `346f0b3d5116a00918739bfce50e390d8e76fba31340ec1b4e27400b7b882b65` |
| `renderer.manifest.json` | 260 | `9b8b3a3c61d533f3906f094e2b5e7944a681b9d0504f263d4ba4dd550a3890d0` |
