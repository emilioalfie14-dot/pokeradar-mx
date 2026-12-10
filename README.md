# PokéRadar MX — MVP

Radar personal de Pokémon TCG en México: lee los comunicados oficiales de The Pokémon Company para
descubrir lanzamientos, vigila tiendas oficiales para detectar restocks, preventas, publicaciones nuevas
y bajas de precio, y te avisa por Telegram (iPhone/computadora) y correo. **No compra nada**: solo detecta y avisa.

## 🎯 v2: carril rápido "LOS QUIERO" + compra asistida

- **`config/wanted.yaml`**: tus productos más buscados. Se reconocen por nombre (inglés/español) en Walmart, Liverpool,
  Gameplanet, Juguetron, Chedraui y Mixup. Para agregar uno, copia un bloque y edítalo (desde GitHub en el iPhone se puede).
- **`python -m pokeradar fastlane`** (en el servidor 24/7): revisa esos productos cada 30–60 s, confirma el stock dos veces
  y avisa con 🚨 en Telegram + push urgente por ntfy + compra asistida.
  - Walmart bloquea sus páginas de producto a servidores; el carril lee su **categoría** (3 páginas) y solo cuenta
    lo que vende Walmart directo.
- **`python -m pokeradar comprador`** (en tu computadora): abre el producto en tu Chrome, lo agrega al carrito y te deja
  en el pago. Nunca paga, nunca escribe tarjeta, no resuelve captchas, máximo 1 pieza.
- Instalación: `deploy/oracle-init.sh` (servidor) y `deploy/instalar-comprador-mac.command` / `...-windows.bat` (compu).
- Prueba sin servidor: Actions → **carril-prueba** → Run workflow.

## Qué revisa y cómo (v0.2)

**Regla global:** solo cuenta lo vendido directamente por la tienda (o por la tienda oficial de la marca).
Los revendedores de Marketplace se descartan en todas las tiendas (`only_first_party: true`).

| Fuente | Qué vigila (verificado contra el sitio real el 1-dic-2026) | Cada | Estado |
|---|---|---|---|
| press.pokemon.com | Anuncios oficiales del JCC (descubre productos nuevos) | 10 min | ✅ |
| Juguetibici | Todo su catálogo Pokémon TCG (Shopify) | 5 min | ✅ |
| Juguetron | API de catálogo VTEX, solo vendedor Juguetron, con existencias reales | 5 min | ✅ |
| ⭐ **Liverpool** | Búsqueda del sitio (todas las páginas), **solo lo que vende Liverpool**; avisa de **todo** producto TCG | 5 min | ✅ |
| Costco | API de catálogo de Costco (SAP), con estado de existencias | 10 min | ✅ |
| ⭐ **Walmart** | Categoría Pokémon TCG, **solo "vendido por Walmart"**; avisa de **todo** producto TCG | 10 min | ✅ |
| ⭐ **Gameplanet** | Sitemap oficial → todas las páginas Pokémon TCG, cada una en cada vuelta (venta directa) | 5 min | ✅ nuevo |
| Soriana | Buscador del sitio, solo venta de Soriana, con existencias | 15 min | ✅ |
| Sam's Club | robots.txt prohíbe su buscador y pide verificación de identidad a robots | — | ⛔ manual |
| **Mercado Libre** | **Solo la tienda oficial de Pokémon** (por `official_store_id`) | 10 min | 🔧 requiere `ml-auth` + `ml-store` |
| Revendedores (The Mex Collector, Wunderbox, Colecciona, Kanto Cards, Mexplay) | Precios de referencia; **solo avisa si hay descuento fuerte** (10%+ abajo del retail o bajan 15%+ su precio) | 20 min | ✅ |
| **Amazon** | **Solo "vendido por Amazon"** vía Keepa (gratis, alertas a tu Telegram) | Keepa | 🔧 configurar Keepa |
| Palacio de Hierro | Cloudflare bloquea cualquier consulta automática; no se evade | — | ⛔ manual (enlace en el dashboard) |

## Instalación (Mac, Linux o Windows con Python 3.11+)

```bash
cd pokeradar-mx
python3 -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                     # y llena Telegram / correo
python -m pytest -q                                      # 15 pruebas deben pasar
python -m pokeradar test-alert                           # te debe llegar una alerta de prueba
```

## Uso

```bash
python -m pokeradar once          # una pasada (la 1.ª de cada tienda solo guarda el estado, sin alertar)
python -m pokeradar run           # radar continuo
python -m pokeradar web           # dashboard en http://localhost:8000 (en otra terminal)
python -m pokeradar watch "https://www.liverpool.com.mx/tienda/pdp/..."   # vigilar una URL oficial
python -m pokeradar target "Black Bolt Elite Trainer" 1000               # precio objetivo
python -m pokeradar report        # reporte diario en pantalla
```

En el iPhone: abre el dashboard en Safari → Compartir → **Agregar a pantalla de inicio**.
Las alertas instantáneas llegan por Telegram (activa las notificaciones del chat con tu bot).

## Dejarlo corriendo 24/7 SIN tu computadora (GitHub Actions, gratis)

1. Crea una cuenta en github.com y un repositorio **público** nuevo (ej. `pokeradar-mx`); súbele el contenido del zip
   (en el iPhone: "Add file → Upload files"). Público = minutos ilimitados gratis. Tus tokens NO quedan públicos:
   van como "Secrets" y la base de datos se guarda en la caché privada de Actions, no en el código.
2. En el repo: **Settings → Secrets and variables → Actions → New repository secret** y crea
   `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` (y opcionalmente los de correo y Mercado Libre).
3. Pestaña **Actions** → habilita los workflows → "pokeradar" → **Run workflow** para la primera corrida.
4. Desde ahí corre solo cada ~10 minutos, día y noche. La 1.ª pasada guarda el estado; desde la 2.ª te llegan alertas.

Limitaciones honestas: el cron de GitHub puede retrasarse unos minutos en horas pico, y algunas tiendas
(sobre todo Walmart) pueden bloquear servidores en la nube. Si Walmart aparece como `blocked`, la alternativa
es correr el radar en tu Mac (`python -m pokeradar run`) o en una VM de Oracle Cloud Always Free (`deploy/`).

## Amazon: solo "vendido por Amazon" con Keepa (gratis)

Amazon prohíbe robots en su sitio y su API solo es para afiliados con 10 ventas al mes, así que el radar no lo
consulta directo. Keepa ya vigila Amazon México y separa el precio de **Amazon** del de terceros:
1. Instala la app **Keepa** (iPhone) o entra a keepa.com y crea cuenta gratis; elige Amazon **.com.mx**.
2. En cada producto (ETB, Booster Bundle, etc.): **Track product** → en el renglón **"Amazon"** (no "Nuevo"
   ni "Buy Box") pon tu precio máximo, y activa **"back in stock"** / volver a estar disponible.
3. En **Settings → Notifications** conecta **Telegram** al mismo chat donde recibes PokéRadar.
Así solo te avisa cuando Amazon mismo lo vende y no cuando lo ofrece un revendedor.

## Mercado Libre: solo la tienda oficial de Pokémon

1. Crea una app gratis en https://developers.mercadolibre.com.mx (Redirect URI: `https://www.google.com`).
2. Pon `ML_CLIENT_ID`, `ML_CLIENT_SECRET`, `ML_REDIRECT_URI` en `.env`.
3. `python -m pokeradar ml-auth` → abre la URL, autoriza, pega el `code` que aparece en la barra de direcciones.
4. Abre en Mercado Libre cualquier publicación que diga **Tienda oficial Pokémon** y corre
   `python -m pokeradar ml-store "<URL de esa publicación>"`. El radar lee su `official_store_id` real
   (no confía en el texto "oficial") y desde ahí descarta todo lo demás.
5. En `config/sources.yaml`, `mercadolibre.enabled: true` (y para GitHub Actions, agrega ese ID en
   `official_store_ids` y el secreto `ML_REFRESH_TOKEN` que imprime `ml-auth`).

No pude confirmar desde aquí que exista una tienda oficial de Pokémon en Mercado Libre **México** (en Colombia
sí hay `/tienda/pokemon`). Si `ml-store` dice que la publicación no es de tienda oficial, es que no hay una.

Si la búsqueda `/sites/MLM/search` está restringida para tu app (varios integradores lo reportan desde 2025),
el radar cambia solo a **modo lista de vigilancia**: agrega desde el dashboard URLs de publicaciones (`MLM-…`)
o de productos de catálogo (`/p/MLM…`) y se consultan por la API oficial.
Para marcar una tienda oficial de la marca como grado A, verifica su `official_store_id` a mano y agrégalo en
`verified_brand_official_store_ids` (el radar no confía en que el nombre diga "oficial").

## Dónde dejarlo corriendo gratis

- **Tu Mac/PC encendida**: `python -m pokeradar run` + `python -m pokeradar web`. Lo más simple.
- **Oracle Cloud Always Free** (VM gratis 24/7): copia la carpeta, crea el venv y usa los servicios de
  `deploy/` (systemd) incluidos.

## Cómo evita falsos positivos

- La 1.ª corrida de cada tienda solo registra el estado (no te llegan 200 alertas de golpe).
- "Agotado" necesita 2 lecturas seguidas para confirmarse; un parpadeo no genera un falso "restock".
- Una lectura con error o sin datos (`unknown`) nunca cambia el estado.
- La misma alerta no se repite en 3 h (configurable).
- Solo agrupa productos entre tiendas con evidencia fuerte (GTIN/EAN, o expansión + tipo de producto).

## Agregar una tienda nueva

1. Si usa Shopify o VTEX, solo agrégala en `config/sources.yaml` con `method: shopify` / `vtex` y su dominio en `allowed_domains`.
2. Si no, `method: sitemap_jsonld` con la URL de su sitemap.
3. Para algo distinto, crea una clase en `pokeradar/monitors/` que devuelva `Observation`s y regístrala en `REGISTRY`.

## Estructura

```
config/sources.yaml       tiendas, frecuencias, lista blanca, palabras clave, umbrales
pokeradar/http.py         cliente seguro: lista blanca, robots.txt, límite de frecuencia, detección de bloqueo
pokeradar/monitors/       un módulo por tipo de fuente (noticias, shopify, vtex, sitemap_jsonld, mercadolibre)
pokeradar/classify.py     ¿es TCG?, categoría, prioridad P0–P3, expansión, deduplicación, grado de vendedor A–E
pokeradar/engine.py       detección de cambios y alertas
pokeradar/alerts.py       Telegram, correo, reportes diario/semanal
pokeradar/scheduler.py    frecuencia por tienda, ejecución en paralelo, backoff
pokeradar/web/            dashboard responsive (FastAPI)
tests/                    pruebas end-to-end con respuestas simuladas
```
