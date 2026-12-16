// AgroKODIT PWA v46: respuesta visual de acciones y consultas.
const CACHE_PUBLICA = 'agrokodit-publica-v46';
const BASE = new URL(self.registration.scope);
const publica = new URL('pwa/entregas/', BASE).href;
const publicaQR = new URL('pwa/mi-qr/', BASE).href;
const preferencia = new URL('pwa/preferencia-publica/', BASE).href;
const recursos = [
    'css/identidad.css', 'css/estilos.css', 'css/movil.css', 'css/planillera.css', 'css/tema.css', 'css/perfiles.css', 'js/tema.js', 'js/navegacion.js', 'js/planillera.js', 'js/lector_qr.js', 'js/formato_rut.js',
    'js/envios_creacion.js', 'js/cuadrillas.js', 'js/jornada_offline.js', 'js/bines.js', 'js/sesion.js', 'js/plazo.js',
    'js/interfaz_movil.js', 'js/mi_qr.js', 'vendor/jsQR.js', 'pwa/registro.js',
].map(ruta => new URL('static/administracion/' + ruta +
    (ruta === 'js/interfaz_movil.js' ? '?v=foco-1' : ruta === 'js/jornada_offline.js' ? '?v=entregas-3' : ruta === 'js/plazo.js' ? '?v=salida-1' : ruta === 'js/lector_qr.js' ? '?v=r2' : ['js/planillera.js','css/planillera.css','js/lector_qr.js'].includes(ruta) ? '?v=r11' : ruta === 'css/identidad.css' ? '?v=identidad-1' : ['js/cuadrillas.js','js/bines.js'].includes(ruta) ? '?v=bin-1' : ruta === 'js/envios_creacion.js' ? '?v=creacion-1' : ruta === 'js/sesion.js' ? '?v=sesion-7' : ruta === 'js/mi_qr.js' ? '?v=qr-r2' : ruta === 'pwa/registro.js' ? '?v=arranque-1' : ruta === 'css/perfiles.css' ? '?v=perfiles-3' : ruta === 'js/formato_rut.js' ? '?v=busqueda-2' : ['css/tema.css','css/estilos.css','css/movil.css'].includes(ruta) ? '?v=tema-neutro-2' : ruta === 'js/navegacion.js' ? '?v=campo-2' : ruta === 'js/tema.js' ? '?v=tema-1' : ''), BASE).href);
recursos.push(publica,
    'https://cdn.jsdelivr.net/npm/bootstrap@5.3.8/dist/css/bootstrap.min.css',
    'https://cdn.jsdelivr.net/npm/bootstrap@5.3.8/dist/js/bootstrap.bundle.min.js',
    'https://cdn.jsdelivr.net/npm/bootstrap-icons@1.11.1/font/bootstrap-icons.css',
    'https://cdn.jsdelivr.net/npm/bootstrap-icons@1.11.1/font/fonts/bootstrap-icons.woff2?dd67030699838ea613ee6dbda90effa6',
    'https://cdn.jsdelivr.net/npm/bootstrap-icons@1.11.1/font/fonts/bootstrap-icons.woff?dd67030699838ea613ee6dbda90effa6');
const recursosQR = recursos.filter(url => !/css\/planillera\.css|js\/(planillera|lector_qr|cuadrillas|jornada_offline|formato_rut|bines)\.js|vendor\/jsQR\.js|pwa\/entregas\//.test(url));
recursosQR.push(publicaQR, new URL('static/administracion/vendor/qrcode.js', BASE).href);
const permitidos = new Set([...recursos, ...recursosQR]);
const preparaciones = new Map();

async function recursoValido(respuesta, url) {
    if (!respuesta || !respuesta.ok || respuesta.redirected) return false;
    const tipo = (respuesta.headers.get('Content-Type') || '').toLowerCase();
    if (url === publica || url === publicaQR) {
        if (!tipo.includes('text/html')) return false;
        const texto = await respuesta.clone().text();
        // No guardar páginas del túnel, de login ni páginas privadas como carcasa.
        return url === publica ? texto.includes('id="jornadaOffline"') && texto.includes('data-publica="si"')
            : texto.includes('id="miQR"') && texto.includes('data-publica="si"');
    }
    const ruta = new URL(url).pathname;
    if (ruta.endsWith('.js')) return /javascript|ecmascript/.test(tipo);
    if (ruta.endsWith('.css')) return tipo.includes('text/css');
    if (/\.woff2?$/.test(ruta)) return /font|woff|octet-stream/.test(tipo);
    return false;
}

async function verificar(lista) {
    for (const url of lista) {
        if (!await recursoValido(await caches.match(url, {cacheName: CACHE_PUBLICA}), url)) return false;
    }
    return true;
}

function preparar(lista) {
    const clave = lista === recursos ? 'planillera' : 'qr';
    if (preparaciones.has(clave)) return preparaciones.get(clave);
    const tarea = (async () => {
        const cache = await caches.open(CACHE_PUBLICA);
        const resultados = await Promise.allSettled(lista.map(async url => {
            if (await recursoValido(await cache.match(url), url)) return;
            const respuesta = await fetch(new Request(url, {credentials: 'omit', cache: 'reload', mode: 'cors', redirect: 'error'}));
            if (!await recursoValido(respuesta, url)) throw new Error('Recurso público no válido');
            await cache.put(url, respuesta);
        }));
        if (resultados.some(resultado => resultado.status === 'rejected')) throw new Error('Descarga incompleta');
        if (!await verificar(lista)) throw new Error('Preparación incompleta');
    })().finally(() => preparaciones.delete(clave));
    preparaciones.set(clave, tarea);
    return tarea;
}

async function respaldoPublico(url, sinRespuesta = false) {
    const propio = url.pathname === new URL('mi-qr/', BASE).pathname;
    const planillera = url.pathname === new URL('planillera/', BASE).pathname;
    let orden = propio ? [[publicaQR, recursosQR]] : [[publica, recursos]];
    if (!propio && !planillera) {
        const guardada = await caches.match(preferencia, {cacheName: CACHE_PUBLICA});
        const ultimo = guardada && await guardada.text();
        orden = ultimo === 'qr' ? [[publicaQR, recursosQR], [publica, recursos]] : [[publica, recursos], [publicaQR, recursosQR]];
    }
    for (const [pantalla, lista] of orden) {
        if (await verificar(lista)) return caches.match(pantalla, {cacheName: CACHE_PUBLICA});
    }
    const mensaje = sinRespuesta
        ? 'No pudimos conectar con AgroKODIT. El modo sin conexión aún no está preparado en este dispositivo.'
        : 'AgroKODIT no está disponible en este momento.';
    return new Response('<!doctype html><html lang="es"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>AgroKODIT</title><body><h1>AgroKODIT</h1><p>' + mensaje + '</p><p>Los registros pendientes se conservan. No borres el almacenamiento.</p><a href="' + BASE.pathname + '">Reintentar</a></body></html>', {status: 503, headers: {'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store'}});
}

self.addEventListener('activate', evento => { evento.waitUntil(self.clients.claim()); });
self.addEventListener('fetch', evento => {
    const url = new URL(evento.request.url);
    if (evento.request.method !== 'GET') return;
    if (permitidos.has(url.href)) {
        evento.respondWith(caches.match(url.href, {cacheName: CACHE_PUBLICA}).then(copia => copia || fetch(evento.request)));
    } else if (evento.request.mode === 'navigate' && url.origin === BASE.origin) {
        const arranque = [BASE.pathname, new URL('planillera/', BASE).pathname, new URL('mi-qr/', BASE).pathname].includes(url.pathname);
        evento.respondWith((async () => {
            let respuesta;
            try {
                respuesta = await fetch(evento.request, {cache: 'no-store'});
            } catch (error) {
                if (!arranque) throw error;
                return respaldoPublico(url, true);
            }
            if (arranque && respuesta.status >= 500) return respaldoPublico(url);
            if (arranque && respuesta.ok && (respuesta.headers.get('Content-Type') || '').includes('text/html')) {
                const texto = await respuesta.clone().text().catch(() => '');
                if (!texto.includes('id="contenidoAplicacion"') && !texto.includes('id="formLogin"')) return respaldoPublico(url);
            }
            return respuesta;
        })());
    }
    // Ninguna respuesta de API, sesión, CSRF o página privada entra al caché.
});
self.addEventListener('message', evento => {
    if (!evento.data || !evento.source || typeof evento.source.url !== 'string' || new URL(evento.source.url).origin !== BASE.origin) return;
    if (evento.data.type === 'ACTUALIZAR_AGROKODIT') evento.waitUntil((async () => {
        // Completar los recursos antes del relevo; conservar el modo preparado anterior.
        for (const nombre of await caches.keys()) {
            if (!/^agrokodit-publica-v\d+$/.test(nombre)) continue;
            if (await caches.match(publica, {cacheName: nombre})) await preparar(recursos);
            if (await caches.match(publicaQR, {cacheName: nombre})) await preparar(recursosQR);
        }
        await self.skipWaiting();
    })().catch(() => evento.source.postMessage({type: 'ACTUALIZACION_AGROKODIT_FALLIDA'})));
    if (['PREPARAR_PUBLICA', 'VERIFICAR_PUBLICA', 'PREPARAR_QR_PROPIO', 'PREFERIR_PLANILLERA'].includes(evento.data.type) && evento.ports[0]) evento.waitUntil((async () => {
        try {
            const esQR = evento.data.type === 'PREPARAR_QR_PROPIO';
            const lista = esQR ? recursosQR : recursos;
            if (['PREPARAR_PUBLICA', 'PREPARAR_QR_PROPIO'].includes(evento.data.type)) await preparar(lista);
            const ok = await verificar(lista);
            if (ok && evento.data.type !== 'VERIFICAR_PUBLICA') {
                // Solo una preferencia de pantalla pública: sin identidad ni permisos.
                await (await caches.open(CACHE_PUBLICA)).put(preferencia, new Response(esQR ? 'qr' : 'planillera'));
            }
            evento.ports[0].postMessage({ok, verificado: ok, protocolo: 2});
        } catch (error) { evento.ports[0].postMessage({ok: false}); }
    })());
});
