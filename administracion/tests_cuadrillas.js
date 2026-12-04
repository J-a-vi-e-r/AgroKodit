// Comprobar protección visual sin navegador, red ni bases de datos.
const assert = require('assert');
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const codigo = fs.readFileSync(path.join(__dirname, 'static/administracion/js/cuadrillas.js'), 'utf8');
const envios = fs.readFileSync(path.join(__dirname, 'static/administracion/js/envios_creacion.js'), 'utf8');
let casos = 0;
function preparar(cerrada) {
    function nodo(tag) {
        const atributos = new Map();
        return {tagName: tag.toUpperCase(), dataset: {}, style: {}, hijos: [], innerHTML: '', disabled: false,
            getAttribute(nombre) { return atributos.get(nombre) ?? null; },
            setAttribute(nombre, valor) { atributos.set(nombre, String(valor)); },
            removeAttribute(nombre) { atributos.delete(nombre); },
            append(...hijos) { this.hijos.push(...hijos); },
        };
    }
    const botones = ['bin', 'cerrar'].map(value => Object.assign(nodo('button'), {name: 'accion', value, disabled: cerrada}));
    const identidad = Object.assign(nodo('input'), {name: 'entrega_uuid', value: 'a1cb8115-6a5d-4dc2-9332-1961c38f6ad4'});
    const csrf = Object.assign(nodo('input'), {name: 'csrfmiddlewaretoken', value: 'token-ficticio'});
    const cuadrilla = Object.assign(nodo('input'), {name: 'cuadrilla', value: 'grupo-ficticio'});
    // Solo los campos compensatorios del submitter; UUID y CSRF ya existen.
    const campos = [];
    const eventos = {}, documento = {}, relojes = new Map();
    const formulario = Object.assign(nodo('form'), {id: 'bines',
        dataset: {reintentoSeguro: 'si', revisarEnvio: '/planillera/'},
        matches(selector) { return selector === 'form[data-envio-creacion="tradicional"]'; },
        checkValidity() { return true; },
        querySelector(selector) { return selector === '[data-estado-envio]' ? this.hijos.find(h => h.dataset.estadoEnvio !== undefined) : null; },
        append(campo) {
            this.hijos.push(campo);
            if (campo.tagName === 'INPUT') campos.push(campo);
            campo.remove = () => { this.hijos.splice(this.hijos.indexOf(campo), 1); campos.splice(campos.indexOf(campo), 1); };
        },
    });
    botones.forEach(boton => { boton.type = 'submit'; });
    Object.defineProperty(formulario, 'elements', {get() {
        const elementos = [identidad, csrf, cuadrilla, ...botones, ...campos];
        elementos.namedItem = nombre => elementos.find(campo => campo.name === nombre);
        return elementos;
    }});
    const history = {state: null, replaceState(valor) { this.state = valor; }};
    const contexto = vm.createContext({URL, history, location: new URL('http://ensayo.invalid/planillera/'),
        setTimeout(fn) { const id = relojes.size + 1; relojes.set(id, fn); return id; },
        clearTimeout(id) { relojes.delete(id); },
        document: {body: {dataset: {enviosCuenta: 'ficticia'}},
            querySelector(selector) { return selector === '.formBinCuadrilla' ? formulario : null; },
            querySelectorAll() { return []; }, getElementById() { return null; }, createElement: nodo,
            addEventListener(nombre, accion) { (documento[nombre] ||= []).push(accion); }},
        window: {matchMedia() { return {matches: true}; }, addEventListener(nombre, accion) { eventos[nombre] = accion; }},
    });
    // Mismo orden que base.html: componente compartido y comportamiento de bines.
    vm.runInContext(envios, contexto);
    vm.runInContext(codigo, contexto);
    documento.DOMContentLoaded.forEach(fn => fn());
    function enviar(submitter = botones[0]) {
        const evento = {target: formulario, submitter, defaultPrevented: false,
            preventDefault() { this.defaultPrevented = true; }, stopImmediatePropagation() { this.detenido = true; }};
        for (const fn of documento.submit) { fn(evento); if (evento.detenido) break; }
        return evento;
    }
    return {formulario, eventos, botones, campos, identidad, csrf, history, enviar};
}
const abierta = preparar(false);
assert.strictEqual(abierta.enviar().defaultPrevented, false);
assert.strictEqual(abierta.campos[0].value, 'bin');
assert.strictEqual(abierta.campos[0].name, 'accion');
assert.ok(abierta.botones.every(boton => boton.disabled));
assert.strictEqual(abierta.csrf.disabled, false);
assert.strictEqual(abierta.identidad.disabled, false);
assert.strictEqual(abierta.history.state.agroCreacion.ids.entrega_uuid, abierta.identidad.value);
casos++;
assert.strictEqual(abierta.enviar().defaultPrevented, true);
assert.strictEqual(abierta.campos.length, 1, 'Un doble clic no añade otra acción');
casos++;
const teclado = preparar(false);
assert.strictEqual(teclado.enviar(null).defaultPrevented, false, 'Enter conserva la acción por defecto');
assert.strictEqual(teclado.campos[0].value, 'bin');
assert.strictEqual(teclado.enviar(null).defaultPrevented, true, 'Enter repetido queda bloqueado');
casos++;
abierta.eventos.pageshow({persisted: true});
assert.strictEqual(abierta.campos.length, 0);
assert.ok(abierta.botones.every(boton => !boton.disabled));
assert.strictEqual(abierta.history.state.agroCreacion.ids.entrega_uuid, abierta.identidad.value);
assert.ok(abierta.formulario.querySelector('[data-estado-envio]').textContent.includes('Revisa el listado'));
assert.strictEqual(abierta.campos.length, 0, 'Restaurar no reenvía automáticamente');
casos++;
const uuidOriginal = abierta.identidad.value;
assert.strictEqual(abierta.enviar().defaultPrevented, false, 'Reintento manual con el mismo UUID y acción');
assert.strictEqual(abierta.identidad.value, uuidOriginal);
assert.strictEqual(abierta.campos.length, 1);
casos++;
abierta.eventos.pageshow({persisted: true});
abierta.identidad.value = '7be949f8-736b-4c8b-b12f-d1ace994386a';
assert.strictEqual(abierta.enviar().defaultPrevented, true, 'Un resultado incierto no se reintenta con otro UUID');
casos++;
const cerrada = preparar(true);
cerrada.eventos.pageshow({persisted: true});
assert.ok(cerrada.botones.every(boton => boton.disabled));
casos++;
console.log('Cuadrillas: doble envío bloqueado, acción POST conservada y jornada cerrada permanece desactivada.');

// El formulario administrativo conserva las selecciones compatibles y excluye otros cuarteles.
const eventosGestion = {};
const selector = {value: '1', addEventListener(nombre, accion) { this[nombre] = accion; }};
const filas = ['1', '2'].map(cuartel => ({dataset: {cuartel}, casilla: {checked: true}, querySelector() { return this.casilla; }}));
const sinCandidatos = {};
const modalidad = {value: 'INDIVIDUAL', addEventListener(nombre, accion) { this[nombre] = accion; }, setCustomValidity(valor) { this.error = valor; },
    getAttribute() { return null; }, setAttribute(nombre, valor) { this[nombre] = valor; }};
const ayudas = ['INDIVIDUAL', 'COLECTIVO_BIN'].map(pago => ({dataset: {ayudaPago: pago}, hidden: false}));
const avisoModalidad = {hidden: true, textContent: 'El pago colectivo requiere BIN.'};
const formularioActual = {elements: {namedItem(nombre) { return nombre === 'modalidad_pago' ? modalidad : null; }},
    querySelectorAll(selector) {
        if (selector === '.candidatoCuadrilla') return filas;
        if (selector === '[data-ayuda-pago]') return ayudas;
        if (selector === '[data-ayuda-campo]') return [{id: 'crear_ayuda_modalidad_pago', dataset: {ayudaCampo: 'modalidad_pago'}}];
        throw new Error('Selector no representado en el montaje: ' + selector);
    }, querySelector(nombre) {
    if (nombre === '[name="cuartel"]') return selector;
    if (nombre === '[name="modalidad_pago"]') return modalidad;
    if (nombre === 'script[type="application/json"]') return {textContent: '{"1":"BIN","2":"KG"}'};
    return nombre === '.sinCandidatosCuadrilla' ? sinCandidatos : avisoModalidad;
}};
const modalActual = {dataset: {}, querySelector() { return {addEventListener() {}}; }, addEventListener() {}};
vm.runInNewContext(fs.readFileSync(path.join(__dirname, 'static/administracion/js/gestion_cuadrillas.js'), 'utf8'), {
    document: {
        readyState: 'loading',
        querySelectorAll() { return [formularioActual]; },
        getElementById(id) {
            return id === 'modalEditarCuadrilla' ? modalActual : {};
        },
        addEventListener(nombre, accion) { eventosGestion[nombre] = accion; },
    },
});
eventosGestion.DOMContentLoaded();
assert.strictEqual(filas[0].casilla.checked, true);
assert.strictEqual(filas[0].casilla.disabled, false);
assert.strictEqual(filas[1].hidden, true);
assert.strictEqual(filas[1].casilla.checked, false);
selector.value = '2'; selector.change();
assert.strictEqual(filas[0].casilla.disabled, true);
assert.strictEqual(filas[0].casilla.checked, false);
assert.strictEqual(filas[1].hidden, false);
selector.value = ''; selector.change();
assert.strictEqual(sinCandidatos.hidden, false);
casos++;
assert.strictEqual(modalidad['aria-describedby'], 'crear_ayuda_modalidad_pago');
assert.strictEqual(ayudas[0].hidden, false);
assert.strictEqual(ayudas[1].hidden, true);
selector.value = '2'; selector.change(); modalidad.value = 'COLECTIVO_BIN'; modalidad.change();
assert.strictEqual(avisoModalidad.hidden, false);
assert.strictEqual(modalidad.error, avisoModalidad.textContent);
assert.strictEqual(ayudas[0].hidden, true);
assert.strictEqual(ayudas[1].hidden, false);
selector.value = '1'; selector.change();
assert.strictEqual(avisoModalidad.hidden, true);
assert.strictEqual(modalidad.error, '');
casos++;
console.log('Gestión administrativa: filtro por cuartel y selección de integrantes correctos.');
console.log('Cuadrillas: ' + casos + ' casos correctos con los módulos actuales; acción, UUID, teclado, retorno y jornada cerrada.');
