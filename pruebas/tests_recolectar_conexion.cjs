// Sin navegador habitual ni red: Node VM, respuestas ficticias y reloj controlado.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {test} = require('node:test');
const fuente = fs.readFileSync(path.join(__dirname, '../herramientas/locales/recolectar_conexion.js'), 'utf8');
const rutaDetalle = '/trabajadores/ficticio-no-real/detalles/';

function entorno(opciones = {}) {
    let reloj = 0;
    const solicitudes = [], salidas = [];
    const contexto = {
        URL, location: {origin: 'http://127.0.0.1:8000', pathname: '/trabajadores/', ...opciones.location},
        document: {querySelector: () => ({getAttribute: () => opciones.detalle || rutaDetalle})},
        performance: {now: () => reloj}, window: {localStorage: opciones.almacenamiento || {
            datos: new Map(),
            getItem(k) { return this.datos.get(k) ?? null; },
            setItem(k, v) { this.datos.set(k, v); },
            removeItem(k) { this.datos.delete(k); }
        }},
        console: Object.fromEntries(['table', 'info', 'warn'].map(nombre => [nombre, valor => salidas.push(valor)])),
        async fetch(ruta, configuracion) {
            solicitudes.push({ruta, configuracion});
            reloj += 10;
            if (opciones.fetch) return opciones.fetch(ruta, solicitudes.length);
            return respuesta(ruta);
        }
    };
    function respuesta(ruta, cambios = {}) {
        const cabeceras = new Map([
            ['Content-Type', ruta === '/trabajadores/' ? 'text/html; charset=utf-8' : 'application/json'],
            ['Server-Timing', ruta === '/trabajadores/' ? 'app;dur=12.25,orm;desc="21 consultas"' : '']
        ]);
        return {
            status: 200, redirected: false,
            headers: {get: nombre => cabeceras.get(nombre) || null, has: nombre => cabeceras.has(nombre)},
            arrayBuffer: async () => { reloj += 25; return new Uint8Array([1, 2, 3]).buffer; },
            ...cambios
        };
    }
    vm.createContext(contexto);
    return {contexto, solicitudes, salidas, respuesta,
        instalar() { vm.runInContext(fuente, contexto); return contexto.window.agroConexion; }};
}

test('instalar no envia GET ni exporta el detalle; solo origen y pagina acordados', () => {
    const e = entorno();
    e.instalar();
    assert.equal(e.solicitudes.length, 0);
    assert.doesNotMatch(JSON.stringify(e.salidas), /ficticio-no-real/);
    assert.throws(() => e.instalar(), /ya esta instalado/);
    for (const opciones of [
        {location: {origin: 'http://example.invalid'}}, {location: {pathname: '/'}},
        {detalle: 'https://example.invalid/trabajadores/falso/detalles/'},
        {detalle: rutaDetalle + '?extra=1'}, {detalle: rutaDetalle + '#extra'},
        {detalle: '/trabajadores/falso/estado/'}
    ]) {
        const otro = entorno(opciones);
        assert.throws(() => otro.instalar());
        assert.equal(otro.solicitudes.length, 0);
    }
});

test('ocho GET secuenciales; espera el cuerpo completo sin interpretar datos', async () => {
    let terminar;
    const e = entorno({fetch: (ruta, indice) => e.respuesta(ruta, indice === 1 ? {
        arrayBuffer: () => new Promise(resolve => { terminar = resolve; })
    } : {})});
    const api = e.instalar();
    const captura = api.capturar('0-A');
    await Promise.resolve();
    await Promise.resolve();
    assert.equal(e.solicitudes.length, 1);
    await assert.rejects(api.capturar('0-A'), /en curso/);
    terminar(new ArrayBuffer(3));
    const filas = await captura;
    assert.equal(filas.length, 8);
    assert.equal(filas[1].duracion_ms, 35); // 10 fetch + 25 consumo completo.
    assert.deepEqual(e.solicitudes.map(fila => fila.ruta), [
        ...Array(4).fill('/trabajadores/'), ...Array(4).fill('http://127.0.0.1:8000' + rutaDetalle)
    ]);
    for (const {configuracion} of e.solicitudes) {
        assert.equal(configuracion.method, 'GET');
        assert.equal(configuracion.credentials, 'same-origin');
        assert.equal(configuracion.redirect, 'manual');
        assert.equal(configuracion.cache, 'no-store');
        assert.deepEqual(Object.keys(configuracion).sort(), ['cache', 'credentials', 'method', 'redirect']);
    }
});

test('orden 0-A -> 60 -> 0-B; conserva mismo detalle y primeras/medianas separadas', async () => {
    const e = entorno(), api = e.instalar();
    await assert.rejects(api.capturar('60'));
    for (const bloque of ['0-A', '60', '0-B']) {
        await api.capturar(bloque);
        // Cambiar el DOM no debe cambiar el detalle elegido para esta comparacion.
        e.contexto.document.querySelector = () => ({getAttribute: () => '/trabajadores/otro-ficticio/detalles/'});
    }
    assert.equal(e.solicitudes.length, 24);
    assert.equal(e.solicitudes.filter(fila => fila.ruta.includes('otro-ficticio')).length, 0);
    assert.equal(api.resultados().length, 24);
    assert.equal(api.resumen().length, 6);
    for (const fila of api.resumen()) {
        assert.equal(fila.primera_ms, 35);
        assert.equal(fila.mediana_posteriores_ms, 35);
        assert.equal(fila.primera_app_ms, fila.endpoint === 'Personal' ? 12.25 : null);
        assert.equal(fila.mediana_app_posteriores_ms, fila.endpoint === 'Personal' ? 12.25 : null);
    }
    assert.equal(api.resultados()[0].orm, 21);
    assert.equal(api.resultados()[4].orm, null);
    const copia = api.resultados(); copia[0].estado = 999;
    assert.equal(api.resultados()[0].estado, 200);
    await assert.rejects(api.capturar('0-B'));
    assert.equal(e.solicitudes.length, 24);
    const exportado = JSON.stringify([api.resultados(), api.resumen(), e.salidas]);
    assert.doesNotMatch(exportado, /ficticio-no-real|127\.0\.0\.1|\/trabajadores\/|Uint8Array/);
});

test('errores, redirecciones y diagnostico activo detienen sin reintento ni datos sensibles', async () => {
    const casos = [
        {status: 401}, {status: 403}, {status: 500}, {status: 0}, {redirected: true},
        {headers: {get: () => 'text/plain', has: () => false}},
        {headers: {get: () => 'app;dur=1,diag_total;dur=2', has: () => false}},
        {headers: {get: () => null, has: nombre => nombre === 'X-Agro-Diagnostico'}}
    ];
    for (const cambio of casos) {
        let consumido = false;
        const e = entorno({fetch: ruta => e.respuesta(ruta, {...cambio,
            arrayBuffer: async () => { consumido = true; return new ArrayBuffer(0); }})});
        const api = e.instalar();
        const captura = await api.capturar('0-A');
        assert.equal(captura.incompleto, true);
        assert.equal(captura.estado, cambio.status ?? 200);
        assert.equal(consumido, true);
        assert.equal(e.solicitudes.length, 1);
        assert.equal(api.resultados().length, 0);
        await assert.rejects(api.capturar('0-A'));
        assert.equal(e.solicitudes.length, 1);
    }
    const e = entorno({fetch: () => { throw new Error('SECRETO https://example.invalid/cuenta'); }});
    const resultado = await e.instalar().capturar('0-A');
    assert.doesNotMatch(JSON.stringify([resultado, e.salidas]), /SECRETO|example\.invalid/);
    assert.equal(e.solicitudes.length, 1);
});

test('mediana de tres posteriores sin mezclar primera ni promediar', async () => {
    const e = entorno(), api = e.instalar();
    const reloj = [999, 40, 20, 30, 888, 7, 9, 8].flatMap((ms, i) => [2000 * i, 2000 * i + ms]);
    e.contexto.performance.now = () => reloj.shift();
    await api.capturar('0-A');
    const resumen = api.resumen();
    assert.equal(resumen[0].primera_ms, 999);
    assert.equal(resumen[0].mediana_posteriores_ms, 30);
    assert.equal(resumen[1].primera_ms, 888);
    assert.equal(resumen[1].mediana_posteriores_ms, 8);
});

test('fallo despues de muestras parciales no provoca reintentos ni admite siguiente bloque', async () => {
    const e = entorno({fetch: (ruta, numero) => {
        if (numero === 4) throw new Error('contenido privado simulado');
        return e.respuesta(ruta);
    }});
    const api = e.instalar(), parcial = await api.capturar('0-A');
    assert.equal(parcial.incompleto, true);
    assert.equal(parcial.motivo, 'error_red_o_lectura');
    assert.equal(parcial.muestras.length, 3);
    assert.equal(api.resultados().length, 0);
    await assert.rejects(api.capturar('60'));
    assert.equal(e.solicitudes.length, 4);
    assert.doesNotMatch(JSON.stringify([parcial, e.salidas]), /contenido privado/);
});

const CLAVE = 'agrokodit.comparacion-conexiones.v1';

test('persiste solo metricas y fase; las claves offline permanecen intactas', async () => {
    const e = entorno(), almacen = e.contexto.window.localStorage;
    almacen.setItem('agrokodit.offline.pendientes', 'NO TOCAR');
    const api = e.instalar();
    await api.capturar('0-A');
    const punto = JSON.parse(almacen.getItem(CLAVE));
    assert.equal(punto.version, 1);
    assert.equal(punto.fase, '60');
    assert.equal(punto.estado, 'lista');
    assert.equal(punto.completados, 1);
    assert.equal(punto.muestras.length, 8);
    assert.equal(almacen.getItem('agrokodit.offline.pendientes'), 'NO TOCAR');
    assert.doesNotMatch(JSON.stringify([punto, api.exportar()]), /ficticio-no-real|127\.0\.0\.1|\/trabajadores\/|cookie|token/);
});

test('recarga conserva metricas pero interrumpe sin fijar otro detalle ni enviar GET', async () => {
    const primero = entorno(), api = primero.instalar();
    await api.capturar('0-A');
    const segundo = entorno({almacenamiento: primero.contexto.window.localStorage, detalle: '/trabajadores/otro/detalles/'});
    segundo.contexto.document.querySelector = () => { throw new Error('No seleccionar otra persona'); };
    const restaurado = segundo.instalar();
    assert.equal(restaurado.estado().estado, 'interrumpida');
    assert.equal(restaurado.exportar().motivo, 'referencia_perdida');
    assert.equal(restaurado.resultados().length, 8);
    assert.equal(segundo.solicitudes.length, 0);
    await assert.rejects(restaurado.capturar('60'));
    assert.equal(segundo.solicitudes.length, 0);
});

test('perdida durante un bloque conserva parciales sin repetir ni inventar un bloque completo', async () => {
    let terminar;
    const e = entorno({fetch: (ruta, indice) => e.respuesta(ruta, indice === 4 ? {
        arrayBuffer: () => new Promise(resolve => { terminar = resolve; })
    } : {})});
    const api = e.instalar(), captura = api.capturar('0-A');
    while (!terminar) await Promise.resolve();
    const guardado = JSON.parse(e.contexto.window.localStorage.getItem(CLAVE));
    assert.equal(guardado.estado, 'en_curso');
    assert.equal(guardado.muestras.length, 3);
    const otro = entorno(); otro.contexto.window.localStorage.setItem(CLAVE, JSON.stringify(guardado));
    const restaurado = otro.instalar();
    assert.equal(restaurado.exportar().muestras.length, 3);
    assert.equal(restaurado.resultados().length, 0);
    await assert.rejects(restaurado.capturar('0-A'));
    assert.equal(otro.solicitudes.length, 0);
    terminar(new ArrayBuffer(0)); await captura;
});

test('fallos de lectura/escritura mantienen memoria e informan sin repetir solicitudes', async () => {
    for (const lecturaFalla of [false, true]) {
        const almacen = {getItem() { if (lecturaFalla) throw new Error('dato privado'); return null; },
            setItem() { throw new Error('dato privado'); }, removeItem() { throw new Error('dato privado'); }};
        const e = entorno({almacenamiento: almacen}), api = e.instalar();
        await api.capturar('0-A');
        assert.equal(api.resultados().length, 8);
        assert.equal(api.estado().persistencia, false);
        assert.equal(api.exportar().muestras.length, 8);
        assert.equal(e.solicitudes.length, 8);
        assert.ok(e.salidas.some(x => typeof x === 'string' && x.includes('memoria')));
        assert.doesNotMatch(JSON.stringify(e.salidas), /dato privado/);
        assert.equal(api.borrar(), false);
        assert.equal(api.resultados().length, 8);
    }
});

test('borrar toca solo la clave propia y no envía solicitudes', async () => {
    const e = entorno(), almacen = e.contexto.window.localStorage;
    almacen.setItem('offline', 'CONSERVAR');
    const api = e.instalar(); await api.capturar('0-A');
    assert.equal(api.borrar(), true);
    assert.equal(almacen.getItem(CLAVE), null);
    assert.equal(almacen.getItem('offline'), 'CONSERVAR');
    assert.equal(e.contexto.window.agroConexion, undefined);
    assert.equal(api.resultados().length, 0);
    await assert.rejects(api.capturar('60'));
    assert.equal(e.solicitudes.length, 8);
});

test('borrar se rechaza durante un envío; no pierde muestras', async () => {
    let terminar, cuerpoListo;
    const listo = new Promise(resolve => { cuerpoListo = resolve; });
    const e = entorno({fetch: (ruta, indice) => e.respuesta(ruta, indice === 1 ? {
        arrayBuffer: () => new Promise(resolve => { terminar = resolve; cuerpoListo(); })
    } : {})});
    const api = e.instalar(), captura = api.capturar('0-A');
    await listo;
    assert.equal(api.borrar(), false);
    assert.equal(e.solicitudes.length, 1);
    terminar(new ArrayBuffer(0)); await captura;
    assert.equal(api.resultados().length, 8);
    assert.equal(e.solicitudes.length, 8);
});

test('serie completa restaurada solo permite exportar, sin nuevos GET', async () => {
    const e = entorno(), api = e.instalar();
    for (const bloque of ['0-A', '60', '0-B']) await api.capturar(bloque);
    const otro = entorno({almacenamiento: e.contexto.window.localStorage}), restaurado = otro.instalar();
    assert.equal(restaurado.estado().estado, 'completa');
    assert.equal(restaurado.exportar().muestras.length, 24);
    assert.equal(restaurado.exportar().resumen.length, 6);
    await assert.rejects(restaurado.capturar('0-A'));
    assert.equal(otro.solicitudes.length, 0);
});

test('almacenamiento corrupto o con datos ajenos se conserva pero no se exporta ni utiliza', async () => {
    for (const contenido of ['{', JSON.stringify({version: 2}), JSON.stringify({version: 1, secreto: 'NO EXPORTAR'})]) {
        const e = entorno(), almacen = e.contexto.window.localStorage;
        almacen.setItem(CLAVE, contenido);
        const api = e.instalar();
        assert.equal(api.estado().estado, 'interrumpida');
        assert.equal(almacen.getItem(CLAVE), contenido);
        assert.doesNotMatch(JSON.stringify(api.exportar()), /NO EXPORTAR/);
        await assert.rejects(api.capturar('0-A'));
        assert.equal(e.solicitudes.length, 0);
    }
});
