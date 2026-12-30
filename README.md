# Terror HN: videos automáticos para TikTok

Publica 5 videos al día (10:17 a. m., 12:47, 3:17, 5:47 y 8:17 p. m. de Honduras): escribe la historia, la narra, arma el video y lo sube.

## Puesta en marcha

1. **Claves** (las tres tienen opción gratis):
   - Gemini: aistudio.google.com, "Get API key"
   - Pixabay: pixabay.com/api/docs (con sesión iniciada, la clave sale en esa página)
   - Buffer: conecta tu TikTok y crea la clave en publish.buffer.com/settings/api,
     con permisos para leer la cuenta, crear publicaciones y `assets:write` / `assets:read`
2. **Guárdalas en GitHub**, en el repositorio: Settings > Secrets and variables > Actions > Secrets:
   `GEMINI_API_KEY`, `PIXABAY_API_KEY`, `BUFFER_API_KEY`. Nunca las escribas en el código.
3. **Prueba sin publicar**: Actions > Video de terror > Run workflow, con "¿Publicar?" en `no`.
   Al terminar, descarga el video desde "Artifacts".
4. **Publica uno a mano**: lo mismo, con `si`.
5. **Enciende el automático**: Settings > Secrets and variables > Actions > Variables:
   crea `ACTIVO` con valor `si`. Para apagarlo, cámbialo a `no`.

`PEXELS_API_KEY` es opcional: Pexels pausó las claves nuevas. Sin claves de video se usan escenas dibujadas.

Si GitHub se salta un horario, un repaso cada 20 minutos lo recupera (hasta 2 h 20 min después).

## Videos especiales

`especiales.json` pone un video ya hecho en un turno (hora en UTC). Ese turno no crea uno nuevo.

## Tablero

`index.html` muestra el estado y las vistas de cada video. Para tener un enlace fijo: Settings > Pages > Deploy from a branch > `main` / `(root)`.

## Cambios comunes

- Temas: edita `temas.txt` (H = Honduras, M = mundo).
- Horas y cantidad: líneas `cron` de `.github/workflows/terror.yml`. Están en UTC: hora de Honduras + 6.
- Voz, estilo, música y hashtags: sección AJUSTES de `generador.py`.
- `historial.json` evita repetir temas; no lo borres.
