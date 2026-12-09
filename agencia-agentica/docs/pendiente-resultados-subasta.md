# Pendiente (a futuro): seguimiento de resultados de subastas

Pedido el 2026-11-26. Se construye junto con el scraper en la nube. Solo Florida (sin Texas).

1. Antes de buscar propiedades nuevas, revisar las que ya están guardadas con fecha de subasta pasada y sin resultado.
2. Extraer: estatus final (Sold, Redeemed, Cancelled, Postponed, Struck Off, No Bid; "No disponible" si el sitio la quitó), precio de venta, comprador, fecha de resultado y surplus (venta − oferta inicial).
3. No volver a revisar las que ya tienen resultado (`resultado_revisado`). Registrar cuántas se revisaron y cuántas cambiaron.
4. Parser `parse_resultado(page_source, origin)`: en realtaxdeed.com el resultado está en la página del caso (elementos con SALESTATUS, SALERESULT, BIDAMT, SURPLUS, BIDDER, SOLD, REDEEMED); realforeclose.com tiene otro formato. Falta verificarlo contra páginas reales.
5. Vistas: vendidas, redimidas, sin vender, canceladas/pospuestas, pendientes de revisar, con resultado, y venta mayor que oferta.
6. Columnas y ficha: resultado, precio de venta, surplus (verde vendida, azul redimida, gris sin postores, rojo cancelada).
7. Métricas: totales por resultado, precio y surplus promedio, % vendidas sobre subastas pasadas.
8. Opción "revisar resultados anteriores primero" (activable).
9. El mismo navegador y sesión revisa resultados y luego busca nuevas.

## Cómo encaja en lo ya construido

`td_propiedades` ya tiene `estatus`, `precio_venta` y `comprador_tipo`. Faltan `fecha_resultado`, `surplus` y `resultado_revisado` (una migración nueva). Hoy hay 2.200 propiedades como "Subasta pasada" sin resultado: son las primeras a revisar. La especificación original está escrita sobre SQLite y tkinter; en la nube equivale a la tabla anterior, el chat y la futura página de sampling.
