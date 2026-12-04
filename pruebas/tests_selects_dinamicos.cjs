/* Script real en VM; promesas controladas, sin navegador, red ni base de datos. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const codigo = fs.readFileSync(path.join(__dirname, '../administracion/static/administracion/js/selects_dinamicos.js'), 'utf8');
const turno = () => new Promise(resolve => setImmediate(resolve));

class Nodo {
    constructor(tag = 'div') {
        this.tagName = tag.toUpperCase(); this.style = {}; this.children = [];
        this.options = []; this.value = ''; this.disabled = false; this.hidden = false;
        this.eventos = {}; this.atributos = {}; this.textContent = ''; this.scrolls = 0;
    }
    addEventListener(tipo, accion) { (this.eventos[tipo] ||= []).push(accion); }
    disparar(tipo) { (this.eventos[tipo] || []).forEach(accion => accion.call(this, {target: this})); }
    click() { this.disparar('click'); }
    setAttribute(nombre, valor) { this.atributos[nombre] = String(valor); }
    getAttribute(nombre) { return this.atributos[nombre] ?? null; }
    removeAttribute(nombre) { delete this.atributos[nombre]; }
    scrollIntoView() { this.scrolls++; }
    append(...nodos) {
        this.children.push(...nodos);
        if (this.tagName === 'SELECT') this.options.push(...nodos);
    }
    replaceChildren(...nodos) {
        this.children = []; this.options = []; this.value = '';
        this.append(...nodos);
    }
    set innerHTML(html) {
        this.html = html;
        if (this.tagName === 'SELECT') {
            this.options = [...html.matchAll(/<option value="([^"]*)">([^<]*)<\/option>/g)]
                .map(m => ({value: m[1], textContent: m[2]}));
            this.value = this.options[0]?.value || '';
        }
    }
    get innerHTML() { return this.html || ''; }
}
function entorno(nivel) {
    const nodos = Object.fromEntries(['select-predio', 'select-huerto', 'select-cuartel', 'div-huerto', 'div-cuartel']
        .map(id => [id, new Nodo(id.startsWith('select') ? 'select' : 'div')]));
    const formulario = new Nodo('form'), solicitudes = [];
    for (const nombre of ['predio', 'huerto', 'cuartel']) {
        const select = nodos['select-' + nombre];
        select.form = formulario;
        select.innerHTML = '<option value="">Sin asignar</option><option value="A">A</option><option value="B">B</option>';
    }
    nodos['select-cuartel'].name = 'cuartel_id';
    const fetch = url => new Promise((resolve, reject) => {
        solicitudes.push({url, fallar: () => reject(new Error('Red ficticia')),
            responder(datos, status = 200) {
                resolve(new Response(JSON.stringify(datos), {status, headers: {'Content-Type': 'application/json'}}));
            }});
    });
    vm.runInNewContext(codigo, {fetch, Option: function(texto, valor) { return {textContent: texto, value: String(valor)}; },
        document: {getElementById: id => nodos[id], createElement: tag => new Nodo(tag),
            addEventListener: (tipo, accion) => { assert.equal(tipo, 'DOMContentLoaded'); accion(); }}});
    const padre = nodos[nivel === 'huertos' ? 'select-predio' : 'select-huerto'];
    const destino = nodos[nivel === 'huertos' ? 'select-huerto' : 'select-cuartel'];
    const contenedor = nodos[nivel === 'huertos' ? 'div-huerto' : 'div-cuartel'];
    const opciones = () => destino.options.filter(o => o.value).map(o => o.value);
    const elegir = valor => { padre.value = valor; padre.disparar('change'); return solicitudes.at(-1); };
    const reintento = () => contenedor.children.find(n => n.tagName === 'BUTTON');
    return {nodos, formulario, padre, destino, contenedor, solicitudes, opciones, elegir, reintento};
}

(async () => {
    let casos = 0;
    for (const nivel of ['huertos', 'cuarteles']) {
        let e = entorno(nivel), a = e.elegir('A'), b = e.elegir('B');
        b.responder([{id: 'B-actual', nombre: 'Actual'}]); await turno();
        a.responder([{id: 'A-antiguo', nombre: 'Anterior'}]); await turno();
        assert.deepEqual(e.opciones(), ['B-actual'], nivel + ': descartar respuesta A posterior a B');
        casos++;

        e = entorno(nivel); a = e.elegir('A'); b = e.elegir('B'); const ultima = e.elegir('A');
        ultima.responder([{id: 'A-nuevo', nombre: 'Actual'}]); await turno();
        b.responder([{id: 'B-antiguo', nombre: 'Anterior'}]); a.responder([{id: 'A-antiguo', nombre: 'Anterior'}]); await turno();
        assert.deepEqual(e.opciones(), ['A-nuevo'], nivel + ': distinguir dos solicitudes para el mismo valor A');
        assert.equal(e.destino.getAttribute('aria-busy'), 'false');
        casos++;

        e = entorno(nivel); a = e.elegir('A'); e.elegir('');
        a.responder([{id: 'A-antiguo', nombre: 'Anterior'}]); await turno();
        assert.deepEqual(e.opciones(), []); assert.equal(e.contenedor.style.display, 'none');
        assert.equal(e.destino.disabled, true); assert.equal(e.destino.getAttribute('aria-busy'), 'false');
        casos++;

        e = entorno(nivel); a = e.elegir('A'); b = e.elegir('B');
        a.fallar(); await turno();
        assert.equal(e.destino.getAttribute('aria-busy'), 'true', 'El error viejo no termina la carga vigente');
        assert.equal(e.reintento().hidden, true);
        b.responder([{id: 'B-actual', nombre: 'Actual'}]); await turno();
        assert.deepEqual(e.opciones(), ['B-actual']); assert.equal(e.destino.disabled, false);
        casos++;

        e = entorno(nivel); a = e.elegir('A'); b = e.elegir('B');
        b.responder([{id: 'B-confirmado', nombre: 'Actual'}]); await turno();
        a.fallar(); await turno();
        assert.deepEqual(e.opciones(), ['B-confirmado']);
        assert.equal(e.destino.getAttribute('aria-busy'), 'false');
        assert.equal(e.destino.disabled, false); assert.equal(e.reintento().hidden, true);
        casos++;

        e = entorno(nivel); a = e.elegir('A');
        a.fallar(); await turno();
        assert.equal(e.reintento().hidden, false); assert.equal(e.destino.disabled, true);
        assert.equal(e.destino.getAttribute('aria-busy'), 'false'); assert.equal(e.padre.value, 'A');
        e.reintento().click();
        assert.equal(e.reintento().hidden, true);
        e.solicitudes.at(-1).responder([{id: 'reintento', nombre: 'Disponible'}]); await turno();
        assert.deepEqual(e.opciones(), ['reintento']); assert.equal(e.destino.disabled, false);
        casos++;

        e = entorno(nivel); a = e.elegir('A'); a.responder({error: 'No autorizado'}, 403); await turno();
        assert.equal(e.reintento().hidden, false); assert.deepEqual(e.opciones(), []);
        assert.equal(e.destino.disabled, true);
        casos++;

        e = entorno(nivel); a = e.elegir('A'); e.formulario.disparar('reset'); e.padre.value = '';
        a.responder([{id: 'A-antiguo', nombre: 'Anterior'}]); await turno();
        assert.deepEqual(e.opciones(), []); assert.equal(e.contenedor.style.display, 'none');
        assert.equal(e.destino.getAttribute('aria-busy'), 'false');
        casos++;

        e = entorno(nivel); e.destino.innerHTML = '<option value="anterior">Anterior</option>'; e.destino.value = 'anterior';
        e.elegir('A');
        assert.equal(e.destino.value, ''); assert.equal(e.destino.disabled, true);
        assert.equal(e.destino.getAttribute('aria-busy'), 'true');
        assert.equal(e.nodos['select-cuartel'].value, '', 'Nunca enviar el cuartel anterior durante otra carga');
        casos++;
    }
    const e = entorno('cuarteles'), cuarteles = e.elegir('A');
    e.nodos['select-predio'].value = 'B'; e.nodos['select-predio'].disparar('change');
    cuarteles.responder([{id: 'cuartel-anterior', nombre: 'Anterior'}]); await turno();
    assert.deepEqual(e.opciones(), []); assert.equal(e.contenedor.style.display, 'none');
    assert.equal(e.destino.disabled, true); casos++;
    console.log('Selectores: ' + casos + ' casos correctos; orden inverso, A/B/A, vaciar, reset, errores, reintento, carga y cadena predio/huerto/cuartel.');
})().catch(error => { console.error(error); process.exitCode = 1; });
