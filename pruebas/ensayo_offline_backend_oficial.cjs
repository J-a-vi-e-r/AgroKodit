// Edge real, perfil nuevo y servidor exclusivo 8012. Sin sesión habitual.
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const readline = require('node:readline');
const {iniciar} = require('./navegador_cdp.cjs');

(async () => {
    const entrada = readline.createInterface({input:process.stdin});
    const mensajes = entrada[Symbol.asyncIterator]();
    const cfg = JSON.parse((await mensajes.next()).value);
    const navegador = await iniciar(), {cdp} = navegador;
    const resultado = {fase:'login', respuestas:[], captura_offline:false};
    let responder;
    const preparacion = new Promise(resolve => {responder = resolve;});
    const sincronizaciones = [];
    let confirmarEnvio;
    const primerEnvio = new Promise(resolve => {confirmarEnvio = resolve;});
    let entrega;
    const avisarBase = async evento => {
        const uuid = entrega.uuid;
        console.log(JSON.stringify({evento, uuid}));
        assert.equal((await mensajes.next()).value, 'continuar', 'La base no confirmó el paso');
    };
    try {
        await cdp.enviar('Network.enable');
        cdp.on('Network.responseReceived', ({requestId,response}) => {
            const ruta = new URL(response.url).pathname;
            if (['/planillera/', '/planillera/offline/preparar/'].includes(ruta)) {
                resultado.respuestas.push({ruta, estado:response.status});
                if (ruta.endsWith('/preparar/') || response.status >= 500) responder(response.status);
            }
            if (ruta === '/planillera/offline/sincronizar/') sincronizaciones.push({id:requestId, estado:response.status});
        });
        cdp.on('Network.loadingFinished', async ({requestId}) => {
            const envio = sincronizaciones.find(item => item.id === requestId);
            if (!envio) return;
            try {
                const cuerpo = await cdp.enviar('Network.getResponseBody', {requestId});
                confirmarEnvio({estado:envio.estado, datos:JSON.parse(cuerpo.body)});
            } catch (error) {confirmarEnvio({estado:envio.estado, error:error.message});}
        });
        await cdp.navegar('http://127.0.0.1:8012/accounts/login/');
        await cdp.evaluar(`document.querySelector('[name=username]').value=${JSON.stringify(cfg.usuario)};
            document.querySelector('[name=password]').value=${JSON.stringify(cfg.clave)};
            document.querySelector('[name=mantener_sesion]').checked=true;
            document.getElementById('formLogin').requestSubmit()`);
        resultado.fase = 'preparacion';
        let reloj;
        const estado = await Promise.race([preparacion, new Promise((_, reject) => {
            reloj = setTimeout(() => reject(new Error('No llegó la respuesta de preparación en el límite del ensayo')), 45000);
        })]).finally(() => clearTimeout(reloj));
        resultado.estado_preparacion = estado;
        resultado.estado_visible = await cdp.evaluar("document.getElementById('preparacionVisible')?.textContent || document.title");
        await cdp.captura(path.join(cfg.salida, 'planillera-preparacion.png'));
        assert.equal(estado, 200, 'Planillera o preparación devuelve error; no capturar una entrega sin catálogo válido');
        await cdp.hasta("document.getElementById('preparacionVisible')?.dataset.estado === 'lista'", 45000);
        resultado.estado_visible = await cdp.evaluar("document.getElementById('preparacionVisible').textContent");
        resultado.preparada = true;
        await cdp.hasta('navigator.serviceWorker.controller !== null');
        await cdp.captura(path.join(cfg.salida, 'lista-offline.png'));
        resultado.fase = 'captura_offline';
        await cdp.enviar('Network.emulateNetworkConditions', {offline:true,latency:0,downloadThroughput:0,uploadThroughput:0});
        await cdp.evaluar("document.dispatchEvent(new Event('visibilitychange'))");
        await cdp.hasta("document.getElementById('jornadaOffline')?.dataset.publica === 'si'", 15000);
        await cdp.hasta("[...document.querySelector('#id_trabajador').options].some(o => o.textContent.includes('FICTICIO'))");
        await cdp.evaluar(`const campo=document.getElementById('id_trabajador');
            campo.value=[...campo.options].find(o => o.textContent.includes('FICTICIO')).value;
            campo.dispatchEvent(new Event('change'));document.getElementById('id_cantidad').value='1';
            document.getElementById('formRegistroCosecha').requestSubmit()`);
        await cdp.hasta("document.getElementById('contadorPendientes').textContent === '1'");
        entrega = await cdp.evaluar(`new Promise((resolve,reject) => {
            const r=indexedDB.open('agrokodit-jornada-v1',1);
            r.onerror=reject;r.onsuccess=() => {const db=r.result;
                const q=db.transaction('pendientes','readonly').objectStore('pendientes').getAll();
                q.onerror=reject;q.onsuccess=() => {if(q.result.length!==1){db.close();reject(new Error('No hay exactamente un pendiente'));return;}
                    const p=q.result[0];
                    db.close();resolve({firma:p.firma,uuid:p.uuid,qr:p.qr,cantidad:p.cantidad,fecha:p.fecha});};};})`);
        resultado.captura_offline = true;
        await cdp.captura(path.join(cfg.salida, 'un-pendiente.png'));
        await avisarBase('offline');
        resultado.fase = 'sincronizacion';
        await cdp.enviar('Network.emulateNetworkConditions', {offline:false,latency:0,downloadThroughput:-1,uploadThroughput:-1});
        try {
            let limite;
            const respuesta = await Promise.race([primerEnvio, new Promise((_, reject) => {
                limite = setTimeout(() => reject(new Error('No llegó el acuse real de sincronización')), 25000);
            })]).finally(() => clearTimeout(limite));
            resultado.primer_acuse = {estado:respuesta.estado, creado:respuesta.datos?.creado,
                confirmado:respuesta.datos?.confirmado === entrega.uuid};
            if (respuesta.datos?.error) resultado.error_sincronizacion = respuesta.datos.error;
            assert.deepEqual(resultado.primer_acuse,{estado:200,creado:true,confirmado:true});
            await cdp.hasta("document.getElementById('contadorPendientes')?.textContent === '0'", 25000);
        } catch (error) {
            resultado.diagnostico_visible = await cdp.evaluar("document.getElementById('estadoJornada')?.textContent || document.body.innerText.slice(-700)");
            throw error;
        }
        await cdp.captura(path.join(cfg.salida, 'sincronizada.png'));
        await avisarBase('sincronizada');
        resultado.fase = 'reintento';
        resultado.reintento = await cdp.evaluar(`(async () => {
            const s=await (await fetch('/planillera/offline/estado/',{cache:'no-store'})).json();
            const r=await fetch('/planillera/offline/sincronizar/',{method:'POST',
                headers:{'Content-Type':'application/json','X-CSRFToken':s.csrf},body:JSON.stringify(${JSON.stringify(entrega)})});
            const datos=await r.json();return {estado:r.status,creado:datos.creado,
                confirmado:datos.confirmado===${JSON.stringify(entrega.uuid)}};})()`);
        assert.deepEqual(resultado.reintento, {estado:200,creado:false,confirmado:true});
        await avisarBase('reintento');
        resultado.fase = 'historial';
        await cdp.evaluar("[...document.forms].find(f => f.action.endsWith('/accounts/logout/')).requestSubmit()");
        await cdp.hasta("location.pathname === '/accounts/login/'");
        await cdp.evaluar(`document.querySelector('[name=username]').value=${JSON.stringify(cfg.temporero)};
            document.querySelector('[name=password]').value=${JSON.stringify(cfg.clave)};
            document.getElementById('formLogin').requestSubmit()`);
        await cdp.hasta("location.pathname === '/' && document.body.dataset.cuentaActiva === 'si'");
        await cdp.navegar('http://127.0.0.1:8012/historial/');
        await cdp.hasta("document.querySelector('#detalleHistorialDia .valor-ingreso') !== null");
        resultado.importe_historial = await cdp.evaluar("document.querySelector('#detalleHistorialDia .valor-ingreso').textContent.trim()");
        assert.equal(resultado.importe_historial.replace(/\s/g,''), '$500');
        resultado.historial_500 = true;
        await cdp.evaluar("document.getElementById('detalleHistorialDia').scrollIntoView({block:'start',behavior:'instant'})");
        await cdp.captura(path.join(cfg.salida, 'historial-500.png'));
        resultado.fase = 'completo';
    } finally {
        if (resultado.fase !== 'completo') await cdp.captura(path.join(cfg.salida, 'bloqueo-recorrido.png')).catch(() => {});
        fs.writeFileSync(path.join(cfg.salida, 'navegador.json'), JSON.stringify(resultado, null, 2));
        console.log(JSON.stringify({evento:'resultado',datos:resultado}));
        await navegador.cerrar();
        entrada.close();
    }
})().catch(error => {console.error(error.message); process.exitCode = 1;});
