// DOM ficticio y temporizadores reales: sin red, cookies ni almacenamiento.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const codigo = fs.readFileSync(path.join(__dirname, '../administracion/static/administracion/js/aviso_uso_datos.js'), 'utf8');

async function main() {
    let casos = 0;
    for (const falta of ['fetch', 'AbortController', null]) {
        let enviar, llamadas = 0, resolver;
        const boton = {disabled: false}, error = {hidden: true}, contenedor = {remove() { this.retirado = true; }};
        const formulario = {action: '/mi-perfil/aviso/', querySelector: () => boton,
            addEventListener: (_, f) => { enviar = f; }, setAttribute() {}, removeAttribute() {}};
        const contexto = {document: {getElementById: id => ({formAvisoUso: formulario, errorAvisoUso: error, avisoUsoDatos: contenedor})[id]},
            fetch: () => { llamadas++; return new Promise(r => { resolver = r; }); },
            AbortController, FormData: class {}, setTimeout, clearTimeout};
        contexto.window = contexto;
        if (falta) delete contexto[falta];
        vm.runInNewContext(codigo, contexto);
        if (falta) {
            assert.equal(enviar, undefined, 'Conservar POST nativo si falta una API');
            assert.equal(boton.disabled, false);
            assert.equal(llamadas, 0);
            casos++;
            continue;
        }
        const evento = {preventDefault() {}};
        const primero = enviar(evento);
        await enviar(evento);
        assert.equal(llamadas, 1, 'Doble envío bloqueado');
        assert.equal(boton.disabled, true);
        resolver({status: 503, ok: false});
        await primero;
        assert.equal(contenedor.retirado, undefined);
        assert.equal(error.hidden, false);
        assert.equal(boton.disabled, false);
        const segundo = enviar(evento);
        resolver({status: 400, ok: false});
        await segundo;
        assert.match(error.textContent, /Mi perfil/);
        const tercero = enviar(evento);
        resolver({status: 200, ok: true, redirected: false, json: async () => ({cerrado: true})});
        await tercero;
        assert.equal(contenedor.retirado, true, 'Retirar solo tras confirmación');
        casos += 3;
    }
    console.log('OK aviso: '+casos+' casos, fallback nativo, doble envío, error, versión antigua y confirmación.');
}
main().catch(error => { console.error(error); process.exitCode = 1; });
