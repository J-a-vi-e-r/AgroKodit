// Persistencia real en Edge nuevo; origen efimero y fetch simulado. Nunca Atlas.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const http = require('node:http');
const {iniciar} = require('./navegador_cdp.cjs');

(async () => {
    const fuente = fs.readFileSync(path.join(__dirname, '../herramientas/locales/recolectar_conexion.js'), 'utf8');
    const servidor = http.createServer((req, res) => {
        const paso = new URL(req.url, 'http://localhost').searchParams.get('paso') || '';
        res.writeHead(200, {'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store'});
        res.end(`<body data-paso="${Number(paso)}">Ficcion local <button data-detalle-personal="/trabajadores/ficticio/detalles/">Detalle ficticio</button></body>`);
    });
    await new Promise(resolve => servidor.listen(0, '127.0.0.1', resolve));
    const puerto = servidor.address().port;
    assert.notEqual(puerto, 8000);
    let navegador;
    try {
        navegador = await iniciar();
        const {cdp} = navegador;
        const solicitudes = [], casos = [];
        await cdp.enviar('Network.enable');
        await cdp.enviar('Network.setBlockedURLs', {urls: ['http://127.0.0.1:8000/*', 'https://*']});
        cdp.on('Network.requestWillBeSent', e => solicitudes.push(e.request.url));
        const evaluar = e => cdp.evaluar(e);
        async function pagina(paso) {
            await cdp.enviar('Page.navigate', {url: `http://127.0.0.1:${puerto}/?paso=${paso}`});
            await cdp.hasta(`document.readyState==='complete' && document.body?.dataset.paso==='${paso}'`);
        }
        async function instalar() {
            // Solo se simulan location/fetch; localStorage y Response son los del navegador.
            return evaluar(`(() => {
                const location={origin:'http://127.0.0.1:8000',pathname:'/trabajadores/'};
                window.cantidad=0;window.cuerpos=[];
                const fetch=async ruta=>{window.cantidad++;const respuesta=new Response('Ficcion',{
                    status:200,headers:{'Content-Type':ruta==='/trabajadores/'?'text/html':'application/json',
                    'Server-Timing':ruta==='/trabajadores/'?'app;dur=1,orm;desc="2 consultas"':''}});
                    window.cuerpos.push(respuesta);return respuesta;};
                ${fuente}
                return agroConexion.estado();
            })()`);
        }
        async function comprobar(nombre, expresion) {
            assert.equal(await evaluar(expresion), true, nombre); casos.push(nombre);
        }
        await pagina(1);
        await evaluar(`localStorage.setItem('offline_ficticio','CONSERVAR')`);
        await instalar();
        await comprobar('instalar no hace peticiones', `cantidad===0`);
        await evaluar(`agroConexion.capturar('0-A')`);
        await comprobar('ocho cuerpos nativos consumidos; fase 60 guardada', `cantidad===8 && cuerpos.every(r=>r.bodyUsed) && agroConexion.estado().fase==='60'`);
        await pagina(2); await instalar();
        await comprobar('recarga pierde referencia y conserva ocho muestras', `agroConexion.estado().estado==='interrumpida' && agroConexion.exportar().muestras.length===8 && cantidad===0`);
        await comprobar('no permite continuar con otro detalle', `agroConexion.capturar('60').then(()=>false,()=>cantidad===0)`);
        await comprobar('exportacion sin ruta ni identidad', `!JSON.stringify(agroConexion.exportar()).includes('/trabajadores/') && !JSON.stringify(agroConexion.exportar()).includes('ficticio')`);
        await comprobar('borrado exclusivo', `agroConexion.borrar() && localStorage.getItem('offline_ficticio')==='CONSERVAR' && localStorage.getItem('agrokodit.comparacion-conexiones.v1')===null`);
        await instalar();
        await evaluar(`(async()=>{for(const b of ['0-A','60','0-B'])await agroConexion.capturar(b);})()`);
        await comprobar('serie completa: 24 solicitudes sin duplicados', `cantidad===24 && agroConexion.estado().estado==='completa' && agroConexion.exportar().resumen.length===6`);
        await pagina(3); await instalar();
        await comprobar('serie completa tras recargar solo exporta', `agroConexion.estado().estado==='completa' && agroConexion.exportar().muestras.length===24 && cantidad===0`);
        await comprobar('series completas no vuelven a capturar', `agroConexion.capturar('0-A').then(()=>false,()=>cantidad===0)`);
        assert.ok(solicitudes.every(url => new URL(url).origin === `http://127.0.0.1:${puerto}`));
        console.log(JSON.stringify({comprobaciones: casos.length, casos,
            peticiones_servidor_habitual: 0, peticiones_atlas: 0, almacenamiento: 'Edge real; cuenta/origen ficticios',
            respuestas: 'simuladas; sin mediciones de rendimiento real'}, null, 2));
    } finally {
        if (navegador) await navegador.cerrar();
        await new Promise(resolve => servidor.close(resolve));
    }
})().catch(e => {console.error(e.stack || String(e));process.exitCode=1;});
