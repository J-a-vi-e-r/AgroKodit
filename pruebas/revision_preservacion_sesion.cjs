// Flujo de navegador real con la fixture aislada de SQLite, nunca puerto 8000.
const assert = require('node:assert/strict');
const {iniciar, esperar} = require('./navegador_cdp.cjs');
const base = 'http://127.0.0.1:8012';

(async () => {
    const navegador = await iniciar(), {cdp} = navegador;
    try {
        await cdp.enviar('Network.enable');
        await cdp.enviar('Emulation.setEmulatedMedia', {features:[{name:'prefers-reduced-motion',value:'reduce'}]});
        async function entrar(usuario, recordar = false) {
            await cdp.navegar(base + '/accounts/login/');
            await cdp.evaluar(`document.querySelector('[name=username]').value=${JSON.stringify(usuario)};
                document.querySelector('[name=password]').value='AgroKODIT-demo-2026!';
                document.querySelector('[name=mantener_sesion]').checked=${recordar};document.getElementById('formLogin').requestSubmit()`);
            await cdp.hasta("document.body.dataset.cuentaActiva === 'si' && !location.pathname.includes('accounts/login')");
        }
        await entrar('88888888-8');
        await cdp.navegar(base + '/cuadrillas/');
        await cdp.evaluar("document.querySelector('#formCuadrilla [name=nombre]').value='Borrador sin enviar'; document.querySelector('.editar-cuadrilla').click()");
        await cdp.hasta("document.querySelector('#formEditarCuadrilla [name=nombre]') !== null");
        await esperar(2200);
        await cdp.evaluar("document.querySelector('#formEditarCuadrilla [name=nombre]').value='Edición sin enviar'; document.querySelector('#formEditarCuadrilla [name=nombre]').focus();window.__scrollOriginal=scrollY;window.__modalOriginal=document.getElementById('modalEditarCuadrilla')");
        await cdp.enviar('Fetch.enable', {patterns:[{urlPattern:'*sesion/estado/*'}]});
        let solicitudes = 0;
        cdp.on('Fetch.requestPaused', evento => { solicitudes++; setTimeout(()=>cdp.enviar('Fetch.continueRequest', {requestId:evento.requestId}).catch(()=>{}),1200); });
        await cdp.evaluar("document.dispatchEvent(new Event('visibilitychange'));window.dispatchEvent(new Event('online'));document.dispatchEvent(new Event('visibilitychange'))");
        await esperar(300);
        assert.equal(await cdp.evaluar("document.documentElement.classList.contains('sesion-verificando')"), false);
        const preservado = await cdp.evaluar(`document.querySelector('#formCuadrilla [name=nombre]').value==='Borrador sin enviar'
            && document.querySelector('#formEditarCuadrilla [name=nombre]').value==='Edición sin enviar'
            && document.getElementById('modalEditarCuadrilla')===window.__modalOriginal
            && document.getElementById('modalEditarCuadrilla').classList.contains('show')
            && scrollY===window.__scrollOriginal && document.activeElement.name==='nombre'`);
        assert.equal(preservado, true);
        await esperar(1600); assert.equal(solicitudes, 0, 'No repetir la comprobación de un GET privado reciente');
        assert.equal(await cdp.evaluar("document.querySelector('#formEditarCuadrilla [name=nombre]').value"), 'Edición sin enviar');
        console.log('Retorno: modal, foco, posición y dos borradores conservados; cero sondeos adicionales.');
        await cdp.enviar('Fetch.disable');
        await cdp.evaluar("window.addEventListener('pageshow',e=>window.__retornoReal={persisted:e.persisted,oculta:document.documentElement.classList.contains('sesion-verificando')})");
        const historial = await cdp.enviar('Page.getNavigationHistory');
        const entrada = historial.entries[historial.currentIndex].id;
        await cdp.navegar(base + '/predios/');
        await cdp.enviar('Page.navigateToHistoryEntry', {entryId:entrada});
        await cdp.hasta("location.pathname==='/cuadrillas/' && document.readyState==='complete'");
        await cdp.hasta("!document.documentElement.classList.contains('sesion-verificando')");
        const retorno = await cdp.evaluar("window.__retornoReal || {persisted:false,recarga:true}");
        if (retorno.persisted) assert.equal(retorno.oculta, true);
        console.log('Atrás real del navegador:', JSON.stringify(retorno));
        await cdp.navegar(base + '/cuadrillas/');
        await cdp.evaluar("[...document.forms].find(f=>f.action.endsWith('/accounts/logout/')).requestSubmit()");
        await cdp.hasta("location.pathname==='/accounts/login/'");
        await entrar('11111111-1', true);
        await cdp.navegar(base + '/planillera/');
        await cdp.hasta("document.getElementById('preparacionVisible')?.textContent.includes('Listo para trabajar sin conexión')", 45000);
        await cdp.hasta("navigator.serviceWorker.controller !== null");
        await cdp.enviar('Network.emulateNetworkConditions', {offline:true,latency:0,downloadThroughput:0,uploadThroughput:0});
        await cdp.evaluar("document.dispatchEvent(new Event('visibilitychange'))");
        await cdp.hasta("document.getElementById('jornadaOffline')?.dataset.publica==='si'",15000);
        await cdp.hasta("[...document.querySelector('#id_trabajador').options].some(o=>o.textContent.includes('Trabajador de demostración'))");
        await cdp.evaluar(`const selector=document.getElementById('id_trabajador');selector.value=[...selector.options].find(o=>o.textContent.includes('Trabajador de demostración')).value;
            selector.dispatchEvent(new Event('change'));document.getElementById('id_cantidad').value='1';document.getElementById('formRegistroCosecha').requestSubmit()`);
        await cdp.hasta("document.getElementById('contadorPendientes').textContent==='1'");
        const cola = `new Promise((resolve,reject)=>{const r=indexedDB.open('agrokodit-jornada-v1',1);r.onsuccess=()=>{const db=r.result;const t=db.transaction('pendientes','readonly');const q=t.objectStore('pendientes').getAll();q.onsuccess=()=>{resolve(q.result.map(p=>p.uuid));db.close()};q.onerror=reject};r.onerror=reject})`;
        const uuids = await cdp.evaluar(cola); assert.equal(uuids.length, 1);
        // El start_url puede resolver a la carcasa pública: no exigir que la
        // barra conserve literalmente '/' durante esa redirección autorizada.
        await cdp.enviar('Page.navigate', {url:base + '/'});
        try {
            await cdp.hasta("document.readyState==='complete' && document.getElementById('jornadaOffline')?.dataset.publica==='si'");
        } catch (error) {
            console.log('Arranque ficticio:', await cdp.evaluar(`({ruta:location.pathname,estado:document.readyState,
                online:navigator.onLine,publica:document.getElementById('jornadaOffline')?.dataset.publica,
                version:window.AgroSesion?.version,diagnostico:window.AgroSesion?.diagnostico?.()})`));
            throw error;
        }
        await cdp.hasta("document.getElementById('contadorPendientes').textContent==='1'");
        assert.deepEqual(await cdp.evaluar(cola), uuids);
        assert.equal(await cdp.evaluar("document.documentElement.classList.contains('sesion-verificando')"), false);
        console.log('PWA preparada: entrada offline, entrega ficticia local, recarga y UUID pendiente conservados.');
    } finally { await navegador.cerrar(); }
})().catch(error => { console.error(error); process.exitCode=1; });
