// Sesión real en VM, DOM y reloj controlados: sin red, cookies ni bases de datos.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const fuente = fs.readFileSync(path.join(__dirname, '../administracion/static/administracion/js/sesion.js'), 'utf8');
const vaciar = () => new Promise(resolve => setImmediate(resolve));

function entorno({planillera = false, publica = false, sinAlmacenamiento = false} = {}) {
    const eventos = {}, navegaciones = [], llamadas = [], tareas = new Map();
    const almacenamiento = new Map(), sesionLocal = new Map(), mensajes = [];
    let canal;
    let tiempo = 10000, siguiente = 0;
    const clases = new Set();
    class Nodo {
        constructor(tag = 'div') {
            this.tagName = tag; this.hijos = []; this.hidden = false; this.eventos = {};
            this.classList = {toggle() {}};
        }
        setAttribute(nombre, valor) { this[nombre] = valor; }
        append(...hijos) { this.hijos.push(...hijos); }
        addEventListener(nombre, funcion) { this.eventos[nombre] = funcion; }
        querySelector(selector) { return this.hijos.find(n => selector.startsWith('.') ? n.className === selector.slice(1) : n.tagName === selector); }
        remove() { cuerpo.hijos = cuerpo.hijos.filter(n => n !== this); }
    }
    const cuerpo = new Nodo(); cuerpo.dataset = {cuentaActiva: publica ? 'no' : 'si', enviosCuenta: '1'};
    const doc = {
        body: cuerpo, hidden: false,
        currentScript: {dataset: {estado: '/sesion/estado/', login: '/accounts/login/', entregas: '/pwa/entregas/', qr: '/pwa/mi-qr/'}},
        documentElement: {classList: {add: c => clases.add(c), remove: c => clases.delete(c), contains: c => clases.has(c)}},
        createElement: tag => new Nodo(tag),
        querySelector: s => s === '[data-publica="si"]' && publica ? {} : null,
        getElementById: id => id === 'jornadaOffline' && planillera ? {} : null,
        addEventListener: (nombre, funcion) => { eventos[nombre] = funcion; },
        dispatchEvent: evento => { eventos[evento.type]?.(evento); return !evento.defaultPrevented; },
    };
    const navigator = {onLine: true};
    const ventana = {performance: {getEntriesByType: () => [{type: 'navigate'}]},
        addEventListener: (nombre, funcion) => { eventos[nombre] = funcion; }};
    ventana.top = ventana;
    class Evento {
        constructor(type, opciones = {}) { Object.assign(this, {type}, opciones); }
        preventDefault() { this.defaultPrevented = true; }
    }
    vm.runInNewContext(fuente, {
        document: doc, window: ventana, navigator, URL, CustomEvent: Evento, AbortController, TypeError,
        localStorage: {
            getItem: k => { if (sinAlmacenamiento) throw new Error('Almacenamiento bloqueado'); return almacenamiento.get(k) || null; },
            setItem: (k, v) => { if (sinAlmacenamiento) throw new Error('Almacenamiento bloqueado'); almacenamiento.set(k, v); },
        },
        sessionStorage: {
            getItem: k => sesionLocal.get(k) || null,
            setItem: (k, v) => sesionLocal.set(k, v),
            removeItem: k => sesionLocal.delete(k),
        },
        BroadcastChannel: class {
            constructor() { canal = this; }
            postMessage(valor) { mensajes.push(valor); }
        },
        Date: {now: () => tiempo},
        location: {origin: 'https://ensayo.invalid', pathname: '/trabajadores/', search: '?estado=inactivos', replace: destino => navegaciones.push(destino)},
        fetch: (url, opciones) => new Promise((resolve, reject) => {
            llamadas.push({url, opciones, resolve, reject});
            opciones.signal.addEventListener('abort', () => reject(Object.assign(new Error('Abort ficticio'), {name: 'AbortError'})));
        }),
        setTimeout: (f, ms) => { const id = ++siguiente; tareas.set(id, {f, vence: tiempo + ms}); return id; },
        clearTimeout: id => tareas.delete(id), setInterval(f) { eventos.periodica = f; },
    });
    const avanzar = ms => {
        tiempo += ms;
        for (const [id, tarea] of [...tareas]) if (tarea.vence <= tiempo) { tareas.delete(id); tarea.f(); }
    };
    const disparar = (nombre, datos = {}) => eventos[nombre]?.(datos);
    const resolver = (indice, {status = 200, cuenta = '1', destino = '/', tipo = 'application/json', body} = {}) => llamadas[indice].resolve({
        status, ok: status === 200, headers: {get: nombre => nombre === 'Content-Type' ? tipo : null},
        json: async () => body || ({autenticado: true, cuenta, destino}),
    });
    return {doc, ventana, navigator, clases, cuerpo, navegaciones, llamadas, avanzar, disparar, resolver,
        almacenamiento, sesionLocal, mensajes, senal: valor => canal.onmessage({data: valor}),
        aviso: () => cuerpo.hijos.find(n => n.className === 'sesion-aviso')};
}

(async () => {
    let casos = 0;
    async function iniciado(opciones) {
        const e = entorno(opciones); e.disparar('DOMContentLoaded');
        assert.equal(e.llamadas.length, 0);
        e.disparar('pageshow', {persisted: true});
        assert.equal(e.llamadas.length, 1); e.resolver(0); await vaciar(); return e;
    }
    {
        const e = entorno(); e.disparar('DOMContentLoaded');
        for (let i = 0; i < 10; i++) { e.avanzar(2100); e.disparar('visibilitychange'); e.disparar('online'); }
        assert.equal(e.llamadas.length, 0, 'Un GET privado ya validó la cuenta; diez regresos breves no repiten la consulta');
        e.avanzar(10000); e.disparar('visibilitychange'); e.avanzar(2600);
        assert.equal(e.clases.size, 0); assert.equal(e.aviso().querySelector('button').hidden, true);
        e.disparar('visibilitychange'); e.disparar('online');
        assert.equal(e.llamadas.length, 1); e.resolver(0); await vaciar(); assert.equal(e.aviso(), undefined); casos++;
    }
    {
        const e = await iniciado(); e.disparar('visibilitychange'); e.disparar('online');
        assert.equal(e.llamadas.length, 1);
        e.doc.hidden = true; e.avanzar(31000); e.disparar('visibilitychange'); assert.equal(e.llamadas.length, 1);
        e.doc.hidden = false; e.disparar('visibilitychange'); assert.equal(e.llamadas.length, 2);
        assert.equal(e.clases.size, 0); e.resolver(1); await vaciar(); casos++;
    }
    {
        const e = entorno(); e.disparar('DOMContentLoaded');
        e.disparar('pagehide', {persisted: false}); assert.equal(e.clases.size, 0);
        e.disparar('pagehide', {persisted: true}); assert.ok(e.clases.has('sesion-verificando'));
        e.disparar('pageshow', {persisted: true}); assert.equal(e.llamadas.length, 1);
        assert.equal(e.aviso().querySelector('button').hidden, true);
        e.resolver(0); await vaciar(); assert.equal(e.clases.size, 0); casos++;
    }
    {
        const e = await iniciado(); e.disparar('pageshow', {persisted: true});
        assert.equal(e.llamadas.length, 2); e.resolver(1, {status: 401}); await vaciar();
        e.disparar('online'); e.disparar('visibilitychange');
        assert.equal(e.navegaciones.length, 1); assert.equal(e.llamadas.length, 2);
        const url = new URL(e.navegaciones[0]); assert.equal(url.pathname, '/accounts/login/');
        assert.equal(url.searchParams.get('next'), '/trabajadores/?estado=inactivos'); casos++;
    }
    for (const restaurada of [false, true]) {
        const e = await iniciado(); e.avanzar(31000);
        e.disparar(restaurada ? 'pageshow' : 'visibilitychange', {persisted: true});
        e.llamadas[1].reject(new TypeError('Red ficticia')); await vaciar();
        assert.equal(e.navegaciones.length, 0); assert.equal(e.clases.has('sesion-verificando'), restaurada);
        assert.equal(e.aviso().querySelector('button').hidden, false);
        e.disparar('visibilitychange'); e.disparar('online');
        assert.equal(e.llamadas.length, 2, 'Backoff sin volver a mostrar errores en cada regreso');
        e.aviso().querySelector('button').eventos.click();
        assert.equal(e.llamadas.length, 3); e.resolver(2); await vaciar(); assert.equal(e.clases.size, 0); casos++;
    }
    {
        const e = await iniciado(); e.avanzar(31000); e.disparar('visibilitychange');
        e.doc.hidden = true; e.disparar('visibilitychange'); await vaciar();
        e.avanzar(9000);
        assert.equal(e.aviso(), undefined); assert.equal(e.navegaciones.length, 0);
        assert.equal(e.ventana.AgroSesion.diagnostico().eventos.at(-1).resultado, 'SUSPENDIDA_AL_OCULTAR');
        e.doc.hidden = false; e.disparar('visibilitychange'); assert.equal(e.llamadas.length, 3);
        e.resolver(2); await vaciar(); casos++;
    }
    for (const [opciones, resultado] of [[{status: 500}, 'HTTP_500'], [{tipo:'text/html'}, 'RESPUESTA_NO_JSON'],
        [{status:302}, 'REDIRECCION'], [{body:{autenticado:true}}, 'RESPUESTA_INVALIDA'],
        [{destino:'https://ajeno.invalid/'}, 'DESTINO_INVALIDO']]) {
        const e = await iniciado(); e.disparar('pageshow', {persisted:true}); e.resolver(1,opciones); await vaciar();
        assert.equal(e.ventana.AgroSesion.diagnostico().eventos.at(-1).resultado, resultado);
        assert.equal(e.navegaciones.length, 0); assert.equal(e.aviso().querySelector('button').hidden, false);
        const datos = JSON.stringify(e.ventana.AgroSesion.diagnostico());
        for (const secreto of ['https://','username','password','csrf','qr_uuid','enviosCuenta']) assert.equal(datos.includes(secreto),false);
        casos++;
    }
    {
        const e = await iniciado(); e.disparar('pageshow',{persisted:true}); e.avanzar(8100); await vaciar();
        assert.equal(e.ventana.AgroSesion.diagnostico().eventos.at(-1).resultado,'TIEMPO_AGOTADO');
        assert.equal(e.aviso().querySelector('button').hidden,false); assert.equal(e.navegaciones.length,0); casos++;
    }
    {
        const e = await iniciado(); e.disparar('pageshow', {persisted: true});
        e.resolver(1, {cuenta: 'otra', destino: '/planillera/'}); await vaciar();
        assert.ok(e.clases.has('sesion-verificando'));
        assert.equal(e.navegaciones[0], 'https://ensayo.invalid/planillera/'); casos++;
    }
    {
        const e = await iniciado({planillera: true}); e.navigator.onLine = false;
        let conservaciones = 0;
        e.doc.addEventListener('agrokodit-sesion-offline', evento => {
            assert.equal(evento.detail.destino, 'https://ensayo.invalid/pwa/entregas/');
            conservaciones++; evento.preventDefault();
        });
        e.disparar('visibilitychange'); e.disparar('visibilitychange');
        assert.equal(conservaciones, 1); assert.equal(e.navegaciones.length, 0); assert.equal(e.llamadas.length, 1); casos++;
    }
    {
        const e = entorno({planillera:true}); e.navigator.onLine = false;
        let conservaciones = 0;
        e.doc.addEventListener('agrokodit-sesion-offline', evento => { conservaciones++; evento.preventDefault(); });
        e.disparar('DOMContentLoaded');
        assert.equal(conservaciones,1); assert.equal(e.llamadas.length,0);
        assert.equal(e.ventana.AgroSesion.diagnostico().eventos.length,0); casos++;
    }
    {
        const e = entorno({planillera: true, publica: true}); e.navigator.onLine = false;
        e.disparar('DOMContentLoaded'); assert.equal(e.llamadas.length, 0);
        assert.equal(e.clases.size, 0); assert.equal(e.navegaciones.length, 0); casos++;
    }
    {
        const e = await iniciado();
        e.disparar('storage', {key: 'clave-ajena', newValue: 'ignorada'});
        assert.equal(e.llamadas.length, 1);
        e.disparar('storage', {key: 'agrokodit-sesion-revision-v1', newValue: 'cambio-1'});
        assert.ok(e.clases.has('sesion-verificando'), 'Otra pestaña invalida y oculta antes de responder');
        assert.equal(e.llamadas.length, 2, 'Se fuerza aunque no hayan pasado 30 segundos');
        e.senal('cambio-1');
        assert.equal(e.llamadas.length, 2, 'Storage y canal no duplican la misma señal');
        e.resolver(1, {cuenta: 'otra', destino: '/planillera/'}); await vaciar();
        assert.equal(e.navegaciones[0], 'https://ensayo.invalid/planillera/');
        assert.ok(e.clases.has('sesion-verificando')); casos++;
    }
    {
        const e = await iniciado(); e.avanzar(31000); e.disparar('visibilitychange');
        e.senal('cambio-durante-consulta');
        assert.ok(e.llamadas[1].opciones.signal.aborted);
        await vaciar();
        assert.equal(e.llamadas.length, 3);
        assert.ok(e.clases.has('sesion-verificando'));
        e.resolver(1); await vaciar();
        assert.ok(e.clases.has('sesion-verificando'), 'La respuesta anterior no descubre la página');
        e.resolver(2, {status: 401}); await vaciar();
        assert.equal(e.navegaciones.length, 1); casos++;
    }
    {
        const e = await iniciado(); e.doc.hidden = true;
        e.senal('cambio-oculta');
        assert.ok(e.clases.has('sesion-verificando')); assert.equal(e.llamadas.length, 1);
        e.doc.hidden = false; e.disparar('visibilitychange');
        assert.equal(e.llamadas.length, 2);
        e.llamadas[1].reject(new TypeError('Red ficticia')); await vaciar();
        assert.ok(e.clases.has('sesion-verificando')); assert.equal(e.navegaciones.length, 0);
        e.aviso().querySelector('button').eventos.click();
        e.resolver(2); await vaciar(); assert.equal(e.clases.size, 0); casos++;
    }
    {
        const e = await iniciado();
        e.almacenamiento.set('agrokodit-sesion-revision-v1', 'cambio-mientras-suspendida');
        e.disparar('visibilitychange');
        assert.ok(e.clases.has('sesion-verificando')); assert.equal(e.llamadas.length, 2);
        e.resolver(1); await vaciar(); assert.equal(e.clases.size, 0);
        assert.equal(e.mensajes.length, 0, 'Una navegación privada ordinaria no avisa ni invalida otras pestañas');
        assert.deepEqual([...e.almacenamiento.keys()], ['agrokodit-sesion-revision-v1']); casos++;
    }
    {
        const e = await iniciado({planillera: true}); let conservaciones = 0;
        e.doc.addEventListener('agrokodit-sesion-caducada', evento => {
            assert.equal(evento.detail.destino, 'https://ensayo.invalid/planillera/');
            conservaciones++; evento.preventDefault();
        });
        e.senal('cuenta-planillera-distinta');
        e.resolver(1, {cuenta: 'otra', destino: '/planillera/'}); await vaciar();
        assert.equal(conservaciones, 1); assert.equal(e.navegaciones.length, 0);
        assert.ok(e.clases.has('sesion-verificando')); casos++;
    }
    {
        const e = entorno({planillera: true, publica: true}); e.navigator.onLine = false;
        e.disparar('DOMContentLoaded');
        e.senal('cambio-de-sesion-con-pendientes');
        assert.ok(e.clases.has('sesion-verificando'), 'La señal no permite seguir capturando bajo una identidad sin comprobar');
        assert.equal(e.llamadas.length, 0); assert.equal(e.navegaciones.length, 0);
        e.navigator.onLine = true; e.disparar('online');
        e.llamadas[0].reject(new TypeError('Red ficticia')); await vaciar();
        assert.ok(e.clases.has('sesion-verificando'), 'Un fallo de red no descubre la carcasa anterior');
        assert.equal(e.navegaciones.length, 0);
        e.aviso().querySelector('button').eventos.click();
        e.resolver(1, {status: 401}); await vaciar();
        assert.equal(new URL(e.navegaciones[0]).pathname, '/accounts/login/'); casos++;
    }
    {
        const e = await iniciado({sinAlmacenamiento: true});
        e.senal('cambio-sin-localstorage');
        assert.ok(e.clases.has('sesion-verificando')); assert.equal(e.llamadas.length, 2);
        e.resolver(1, {status: 401}); await vaciar();
        assert.equal(e.navegaciones.length, 1);
        assert.equal(e.almacenamiento.size, 0); casos++;
    }
    {
        const e = entorno();
        e.disparar('submit', {target: {id: 'formLogin'}, defaultPrevented: false});
        assert.equal(e.sesionLocal.get('agrokodit-sesion-login-v1'), '1');
        e.disparar('DOMContentLoaded');
        assert.equal(e.mensajes.length, 1); assert.equal(typeof e.mensajes[0], 'string');
        assert.equal(e.sesionLocal.size, 0, 'La marca de presentación se consume sin guardar cuenta o permisos');
        assert.deepEqual([...e.almacenamiento.keys()], ['agrokodit-sesion-revision-v1']); casos++;
    }
    console.log('Sesión: ' + casos + ' casos correctos; eventos, restauración, cuenta, errores y offline.');
})().catch(error => { console.error(error); process.exitCode = 1; });
