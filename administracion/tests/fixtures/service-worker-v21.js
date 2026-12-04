// Reproducci?n p?blica de la versi?n anterior, exclusivamente para pruebas locales.
// AgroKODIT PWA v21: estilos responsivos por perfil; IndexedDB v1 intacta.
const CACHE_PUBLICA = 'agrokodit-publica-v21';
const BASE = new URL(self.registration.scope);
const publica = new URL('pwa/entregas/', BASE).href;
const publicaQR = new URL('pwa/mi-qr/', BASE).href;
const recursos = [
    'css/estilos.css', 'css/movil.css', 'css/planillera.css', 'css/tema.css', 'css/perfiles.css', 'js/tema.js', 'js/navegacion.js', 'js/planillera.js', 'js/lector_qr.js', 'js/formato_rut.js',
    'js/cuadrillas.js', 'js/jornada_offline.js', 'js/reportes_jornada.js', 'js/confirmar_eliminacion.js',
    'js/interfaz_movil.js', 'js/mi_qr.js', 'vendor/jsQR.js', 'pwa/registro.js',
].map(ruta => new URL('static/administracion/' + ruta +
    (['js/jornada_offline.js', 'js/planillera.js', 'js/cuadrillas.js', 'js/reportes_jornada.js', 'css/planillera.css'].includes(ruta) ? '?v=reportes-1' : ruta === 'css/perfiles.css' ? '?v=perfiles-2' : ruta === 'js/formato_rut.js' ? '?v=busqueda-2' : ruta === 'js/lector_qr.js' ? '?v=camara-1' : ruta === 'css/tema.css' ? '?v=jornada-5' : ['js/navegacion.js', 'js/mi_qr.js'].includes(ruta) ? '?v=secciones-3' : ruta === 'js/tema.js' ? '?v=tema-1' : ''), BASE).href);
recursos.push(publica,
    'https://cdn.jsdelivr.net/npm/bootstrap@5.3.8/dist/css/bootstrap.min.css',
    'https://cdn.jsdelivr.net/npm/bootstrap@5.3.8/dist/js/bootstrap.bundle.min.js',
    'https://cdn.jsdelivr.net/npm/bootstrap-icons@1.11.1/font/bootstrap-icons.css',
    'https://cdn.jsdelivr.net/npm/bootstrap-icons@1.11.1/font/fonts/bootstrap-icons.woff2?dd67030699838ea613ee6dbda90effa6',
    'https://cdn.jsdelivr.net/npm/bootstrap-icons@1.11.1/font/fonts/bootstrap-icons.woff?dd67030699838ea613ee6dbda90effa6');
const recursosQR = recursos.filter(url => !/css\/planillera\.css|js\/(planillera|lector_qr|cuadrillas|jornada_offline|formato_rut|reportes_jornada)\.js|vendor\/jsQR\.js|pwa\/entregas\//.test(url));
recursosQR.push(publicaQR, new URL('static/administracion/vendor/qrcode.js', BASE).href);
const permitidos = new Set([...recursos, ...recursosQR]);
self.addEventListener('activate', evento => { evento.waitUntil(self.clients.claim()); });
self.addEventListener('fetch', evento => {
    const url = new URL(evento.request.url);
    if (evento.request.method !== 'GET') return;
    if (evento.request.mode === 'navigate' && url.origin === BASE.origin) {
        evento.respondWith(fetch(evento.request, {cache: 'no-store'}).catch(async error => {
            const propio = url.pathname === new URL('mi-qr/', BASE).pathname;
            if (!propio && ![BASE.pathname, new URL('planillera/', BASE).pathname].includes(url.pathname)) throw error;
            const destino = propio ? publicaQR : publica;
            let copia = await caches.match(destino, {cacheName: CACHE_PUBLICA});
            // El inicio de una PWA de temporero puede usar solo la carcasa QR.
            if (!copia && url.pathname === BASE.pathname) copia = await caches.match(publicaQR, {cacheName: CACHE_PUBLICA});
            if (!copia) throw error;
            return copia;
        }));
    } else if (permitidos.has(url.href)) {
        evento.respondWith(caches.match(url.href, {cacheName: CACHE_PUBLICA}).then(copia => copia || fetch(evento.request)));
    }
    // Ninguna respuesta de API, sesión, CSRF o página privada entra al caché.
});
self.addEventListener('message', evento => {
    if (!evento.data || !evento.source || typeof evento.source.url !== 'string' || new URL(evento.source.url).origin !== BASE.origin) return;
    if (evento.data.type === 'ACTUALIZAR_AGROKODIT') evento.waitUntil(self.skipWaiting());
    if (['PREPARAR_PUBLICA', 'PREPARAR_QR_PROPIO'].includes(evento.data.type) && evento.ports[0]) evento.waitUntil((async () => {
        try {
            const cache = await caches.open(CACHE_PUBLICA);
            // Omitir credenciales incluso al solicitar la plantilla pública.
            const lista = evento.data.type === 'PREPARAR_PUBLICA' ? recursos : recursosQR;
            // Cada versión tiene su caché: completar lo que falte, sin descargarlo en cada visita.
            const faltantes = [];
            for (const url of lista) if (!await cache.match(url)) faltantes.push(url);
            if (faltantes.length) await cache.addAll(faltantes.map(url => new Request(url, {credentials: 'omit', cache: 'reload', mode: 'cors'})));
            evento.ports[0].postMessage({ok: true});
        } catch (error) { evento.ports[0].postMessage({ok: false}); }
    })());
});
