// Sondeos de una pestaña privada con reloj y transporte locales.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const {setImmediate: turno} = require('node:timers/promises');

async function verificar() {
    let ahora = 0, peticiones = 0, vencer, sondear, inciertas = 0, bloqueos = 0;
    const window = new EventTarget();
    const document = Object.assign(new EventTarget(), {
        currentScript: {dataset: {estado: '/sesion/estado/', login: '/login/'}},
        body: {dataset: {cuentaActiva: 'si', enviosCuenta: '1'}},
        documentElement: {classList: {contains: () => false, remove() {}}},
        getElementById: () => null,
        createElement() { throw new Error('Aviso inesperado en un sondeo rutinario'); },
    });
    document.addEventListener('agro-conexion-incierta', () => inciertas++);
    const PlazoAgro = window.PlazoAgro = {vigente: () => true, bloquear: () => bloqueos++};
    const contexto = {
        document, window, PlazoAgro, URL, Event, AbortController, navigator: {onLine: true},
        location: {origin: 'http://localhost'}, Date: {now: () => ahora},
        setInterval(fn, ms) { assert.equal(ms, 30000); sondear = fn; },
        setTimeout(fn, ms) { assert.equal(ms, 8000); vencer = fn; },
        clearTimeout() {},
        fetch(url, {signal}) {
            assert.equal(url, '/sesion/estado/');
            peticiones++;
            return new Promise((_, rechazar) => signal.addEventListener('abort', () => rechazar(signal.reason)));
        },
    };
    vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../administracion/static/administracion/js/sesion.js'), 'utf8'), contexto);
    document.dispatchEvent(new Event('DOMContentLoaded'));
    const volver = ms => {
        ahora = ms;
        document.dispatchEvent(new Event('visibilitychange'));
        sondear();
    };
    volver(10000);
    assert.equal(peticiones, 0);
    volver(30000);
    assert.equal(peticiones, 1);
    document.dispatchEvent(new Event('agro-servidor-disponible'));
    vencer();
    await turno();
    assert.equal(inciertas, 0);
    assert.equal(window.AgroSesion.diagnostico().eventos.at(-1).resultado, 'TIEMPO_AGOTADO');
    contexto.fetch = async () => ({status: 401});
    volver(60000);
    await turno();
    assert.equal(bloqueos, 1);
    console.log('Sesión verificada: sondeo único, acuse posterior, timeout y bloqueo ante 401.');
}
verificar().catch(error => { console.error(error); process.exitCode = 1; });
