// Service worker real en VM, CacheStorage simulado y ninguna conexión de red.
const assert = require('assert');
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const codigo = fs.readFileSync(path.join(__dirname, '../administracion/static/administracion/pwa/service-worker.js'), 'utf8');
const plantilla = fs.readFileSync(path.join(__dirname, '../administracion/templates/administracion/base.html'), 'utf8');
const versionTema = plantilla.match(/href="{% static 'administracion\/css\/tema\.css' %}([^"]*)"/)[1];
const urlTema = new URL('static/administracion/css/tema.css' + versionTema, 'https://ensayo.invalid/').href;

function entorno(fuente = codigo) {
    const almacenes = new Map(), eventos = {}, llamadas = [];
    let fallo = null, navegacion = null, activaciones = 0;
    const cache = nombre => {
        if (!almacenes.has(nombre)) almacenes.set(nombre, new Map());
        const mapa = almacenes.get(nombre);
        return {match: async url => mapa.get(String(url))?.clone(), put: async (url, r) => mapa.set(String(url), r.clone())};
    };
    const caches = {open: async nombre => cache(nombre), keys: async () => [...almacenes.keys()],
        match: async (url, opciones) => cache(opciones.cacheName).match(url)};
    const fetch = async peticion => {
        const url = typeof peticion === 'string' ? peticion : peticion.url;
        if (!(peticion instanceof Request) || peticion.mode === 'navigate') {
            if (navegacion instanceof Error) throw navegacion;
            return navegacion.clone();
        }
        llamadas.push(url);
        assert.strictEqual(peticion.credentials, 'omit');
        assert.strictEqual(peticion.redirect, 'error');
        await new Promise(resolve => setTimeout(resolve, 1));
        if (fallo && url.includes(fallo)) return new Response('<html>Error de intermediario ficticio</html>', {headers: {'Content-Type': 'text/html'}});
        const ruta = new URL(url).pathname;
        if (ruta === '/pwa/entregas/') return new Response('<div id="jornadaOffline" data-publica="si"></div><div id="contenidoAplicacion"></div>', {headers: {'Content-Type': 'text/html'}});
        if (ruta === '/pwa/mi-qr/') return new Response('<div id="miQR" data-publica="si"></div>', {headers: {'Content-Type': 'text/html'}});
        return new Response('recurso público ficticio', {headers: {'Content-Type': ruta.endsWith('.js') ? 'application/javascript' : ruta.endsWith('.css') ? 'text/css' : 'font/woff2'}});
    };
    const self = {registration: {scope: 'https://ensayo.invalid/'}, clients: {claim: async () => {}},
        skipWaiting: async () => { activaciones++; }, addEventListener: (tipo, funcion) => { eventos[tipo] = funcion; }};
    vm.runInNewContext(fuente, {self, caches, fetch, URL, Request, Response, Map, Set, Promise, Error});
    async function mensaje(type, origen = 'https://ensayo.invalid/planillera/') {
        let tarea, resultado;
        eventos.message({data: {type}, source: {url: origen, postMessage: r => { resultado = r; }},
            ports: [{postMessage: r => { resultado = r; }}], waitUntil: p => { tarea = p; }});
        if (tarea) await tarea;
        return resultado;
    }
    async function abrir(ruta = '/') {
        let tarea;
        eventos.fetch({request: {url: 'https://ensayo.invalid' + ruta, method: 'GET', mode: 'navigate'}, respondWith: p => { tarea = p; }});
        return tarea;
    }
    async function recurso(url) {
        let tarea;
        eventos.fetch({request: new Request(url), respondWith: p => { tarea = p; }});
        return tarea;
    }
    return {almacenes, llamadas, caches, mensaje, abrir, recurso, fallo: valor => { fallo = valor; }, red: valor => { navegacion = valor; }, activaciones: () => activaciones};
}

(async () => {
    const fuenteAnterior = fs.readFileSync(path.join(__dirname, '../administracion/tests/fixtures/service-worker-v21.js'), 'utf8');
    const anterior = entorno(fuenteAnterior);
    anterior.red(new Error('Sin red simulado, no es el error Android real'));
    await assert.rejects(anterior.abrir(), 'Reproducir fallo de arranque anterior sin recursos');
    anterior.red(new Response('<html>Intermediario ficticio</html>', {status: 502}));
    assert.strictEqual((await anterior.abrir()).status, 502, 'La versión anterior no resuelve respuestas 502');
    const e = entorno();
    assert.strictEqual((await e.mensaje('VERIFICAR_PUBLICA')).ok, false);
    e.fallo('vendor/jsQR.js');
    assert.strictEqual((await e.mensaje('PREPARAR_PUBLICA')).ok, false, 'No aceptar HTML como lector QR');
    assert.strictEqual((await e.mensaje('VERIFICAR_PUBLICA')).ok, false);
    e.red(new Error('Sin red simulado'));
    assert.strictEqual((await e.abrir()).status, 503, 'No arrancar una carcasa incompleta');
    const anteriores = e.llamadas.length;
    e.fallo(null);
    const respuestas = await Promise.all([e.mensaje('PREPARAR_PUBLICA'), e.mensaje('PREPARAR_PUBLICA')]);
    assert.ok(respuestas.every(r => r.ok && r.verificado && r.protocolo === 2));
    assert.ok(e.llamadas.includes(urlTema), 'Preparar la URL exacta del CSS solicitado por base.html');
    assert.strictEqual((await e.recurso(urlTema)).headers.get('Content-Type'), 'text/css', 'Servir el CSS preparado mediante el worker');
    assert.strictEqual(e.llamadas.length - anteriores, 1, 'Reintentar solo el recurso faltante y no duplicar descargas');
    const completas = e.llamadas.length;
    await e.mensaje('PREPARAR_PUBLICA');
    assert.strictEqual(e.llamadas.length, completas, 'No repetir descargas completas');
    assert.ok((await (await e.abrir()).text()).includes('jornadaOffline'));
    assert.ok((await (await e.abrir('/pwa/entregas/')).text()).includes('jornadaOffline'),
        'La navegación explícita a la carcasa preparada debe resolverse sin red');
    await e.mensaje('PREPARAR_QR_PROPIO');
    assert.ok((await (await e.abrir('/pwa/mi-qr/')).text()).includes('miQR'),
        'La carcasa QR pública preparada también debe resolver una navegación sin red');
    assert.strictEqual((await e.recurso(urlTema)).headers.get('Content-Type'), 'text/css', 'La pantalla QR comparte la misma URL del tema');
    assert.ok((await (await e.abrir()).text()).includes('miQR'), 'El icono respeta la última pantalla pública preparada');
    await e.mensaje('PREFERIR_PLANILLERA');
    assert.ok((await (await e.abrir()).text()).includes('jornadaOffline'));
    e.red(new Response('<html>HTTP 502 ficticio</html>', {status: 502}));
    assert.ok((await (await e.abrir()).text()).includes('jornadaOffline'));
    e.red(new Response('<html>Página ajena de intermediario ficticia</html>', {headers: {'Content-Type': 'text/html'}}));
    assert.ok((await (await e.abrir()).text()).includes('jornadaOffline'));
    e.red(new Response('Permiso denegado', {status: 403}));
    assert.strictEqual((await e.abrir()).status, 403);
    e.red(new Response('<div id="contenidoAplicacion">Privado</div>', {headers: {'Content-Type': 'text/html'}}));
    await e.abrir('/planillera/');
    assert.ok([...e.almacenes.values()].every(c => !c.has('https://ensayo.invalid/planillera/')), 'No guardar páginas privadas');
    assert.strictEqual(await e.mensaje('PREPARAR_PUBLICA', 'https://otro.invalid/'), undefined);
    const viejo = await e.caches.open('agrokodit-publica-v21');
    await viejo.put('https://ensayo.invalid/pwa/entregas/', new Response('carcasa pública anterior'));
    const legado = await e.caches.open('agrokodit-publica-v30');
    const urlAntigua = urlTema.replace('?v=barra-2', '?v=jornada-5');
    await legado.put(urlAntigua, new Response('tema anterior', {headers: {'Content-Type': 'text/css'}}));
    await e.mensaje('ACTUALIZAR_AGROKODIT');
    assert.ok([...e.almacenes].some(([nombre, cache]) => nombre !== 'agrokodit-publica-v30' && cache.has(urlTema)), 'La actualización prepara la URL actual en otra versión de caché');
    assert.strictEqual(await (await legado.match(urlAntigua)).text(), 'tema anterior', 'Conservar la caché anterior durante el relevo');
    assert.strictEqual(e.activaciones(), 1);
    assert.strictEqual(await (await viejo.match('https://ensayo.invalid/pwa/entregas/')).text(), 'carcasa pública anterior');
    const roto = entorno();
    await (await roto.caches.open('agrokodit-publica-v21')).put('https://ensayo.invalid/pwa/entregas/', new Response('anterior'));
    roto.fallo('vendor/jsQR.js');
    assert.strictEqual((await roto.mensaje('ACTUALIZAR_AGROKODIT')).type, 'ACTUALIZACION_AGROKODIT_FALLIDA');
    assert.strictEqual(roto.activaciones(), 0, 'No relevar un worker anterior antes de completar los recursos');
    console.log('OK: preparación verificable, recursos incompletos/HTML inválido, reintento, descargas deduplicadas, arranque sin red/502/HTML ajeno, permisos, privacidad y actualización protegida. Sin red ni Atlas.');
})().catch(error => { console.error(error); process.exitCode = 1; });
