# tareas-claude

## Noticias diarias de startups andaluzas en Slack

Cada día a las **05:00 hora de Madrid** se publica en Slack un resumen con las
últimas noticias sobre startups andaluzas.

### Cómo funciona

1. `scripts/fetch_andalusia_startup_news.py` recopila enlaces desde:
   - Feeds RSS de medios especializados (Novobrief, El Referente, Startups.es,
     Emprendedores) y de prensa regional andaluza (Europa Press Andalucía,
     Diario de Sevilla, SUR, Málaga Hoy, Diario de Cádiz, Ideal Granada).
   - Búsqueda web pública en DuckDuckGo (sin API key).
   - *(Opcional)* Feeds RSS de LinkedIn generados con RSS.app o similar,
     configurables mediante el secret `LINKEDIN_RSS_FEEDS`.
2. Filtra por palabras clave de Andalucía y de startup/inversión.
3. Deduplica, ordena por frescura y las publica en un canal de Slack vía
   Incoming Webhook.
4. `.github/workflows/daily-andalusia-startups.yml` lo programa con
   `cron`. Dado que GitHub cron corre en UTC, se dispara a las 03:00 y 04:00
   UTC y un paso *guard* descarta la ejecución cuando en Europe/Madrid no son
   las 05:00, garantizando un único envío diario tanto en horario de verano
   como de invierno.

### Configuración (una sola vez)

1. **Crea un Incoming Webhook de Slack**
   - En Slack → *Apps* → busca `Incoming WebHooks` → *Add to Slack*.
   - Elige el canal donde se publicarán las noticias.
   - Copia la *Webhook URL* (`https://hooks.slack.com/services/…`).

2. **Añade el secret en GitHub**
   - En el repo: `Settings` → `Secrets and variables` → `Actions` → `New repository secret`.
   - Nombre: `SLACK_WEBHOOK_URL`. Valor: la URL del paso anterior.

3. *(Opcional)* **Feeds de LinkedIn**
   - LinkedIn no ofrece RSS oficial. Si quieres incluir publicaciones de
     perfiles o hashtags concretos, genera feeds con
     [RSS.app](https://rss.app/) (o similar) y añádelos al secret
     `LINKEDIN_RSS_FEEDS` separados por comas.
   - Ejemplo: `https://rss.app/feeds/xxx.xml,https://rss.app/feeds/yyy.xml`.

### Probar ahora mismo

En la pestaña *Actions* del repo → *Daily Andalusia Startup News* →
`Run workflow`. El *guard* de hora se ignora para ejecuciones manuales.

### Ajustes rápidos

- Cambiar el número máximo de noticias: variable `MAX_ITEMS` en el workflow.
- Ventana temporal: `LOOKBACK_HOURS` (por defecto 30h, cubre fin de semana
  si se amplía).
- Palabras clave: edita `ANDALUSIA_KEYWORDS` / `STARTUP_KEYWORDS` en
  `scripts/fetch_andalusia_startup_news.py`.

### Ejecutar en local

```bash
pip install -r requirements.txt
export SLACK_WEBHOOK_URL="https://hooks.slack.com/services/…"   # opcional
python scripts/fetch_andalusia_startup_news.py
```

Sin `SLACK_WEBHOOK_URL` el script imprime el payload por stdout para depurar.
