// Navegador real, únicamente contra la fixture SQLite de localhost:8012.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {iniciar, esperar} = require('./navegador_cdp.cjs');
const antes = process.argv.includes('--antes');
const soloSesion = process.argv.includes('--solo-sesion');
const soloTarjetas = process.argv.includes('--solo-tarjetas');
const salida = path.resolve('artefactos/revision_sesion_tarjetas_20261130');
const base = 'http://127.0.0.1:8012';

(async () => {
    fs.mkdirSync(salida, {recursive: true});
    const navegador = await iniciar(), {cdp} = navegador;
    let retardo = 0, solicitudes = 0, modo = 'normal';
    try {
        await cdp.enviar('Network.enable');
        await cdp.enviar('Emulation.setEmulatedMedia', {features:[{name:'prefers-reduced-motion', value:'reduce'}]});
        await cdp.enviar('Fetch.enable', {patterns: [{urlPattern: '*'}]});
        cdp.on('Fetch.requestPaused', evento => {
            const url = new URL(evento.request.url);
            const sesion = url.pathname.includes('/sesion/estado');
            if (sesion) solicitudes++;
            const responder = async () => {
                if (sesion && modo === 'error') return cdp.enviar('Fetch.failRequest', {requestId: evento.requestId, errorReason: 'Failed'});
                if (sesion && ['http500','html'].includes(modo)) return cdp.enviar('Fetch.fulfillRequest', {
                    requestId:evento.requestId,responseCode:modo==='http500'?500:200,
                    responseHeaders:[{name:'Content-Type',value:modo==='html'?'text/html':'application/json'}],
                    body:Buffer.from(modo==='html'?'<p>Respuesta ficticia</p>':'{}').toString('base64')});
                if (sesion && modo === 'caducada') return cdp.enviar('Fetch.fulfillRequest', {requestId: evento.requestId,
                    responseCode: 401, responseHeaders: [{name: 'Content-Type', value: 'application/json'}],
                    body: Buffer.from('{"autenticado":false}').toString('base64')});
                if (url.origin === base || url.hostname === 'cdn.jsdelivr.net') return cdp.enviar('Fetch.continueRequest', {requestId: evento.requestId});
                return cdp.enviar('Fetch.failRequest', {requestId: evento.requestId, errorReason: 'BlockedByClient'});
            };
            setTimeout(() => responder().catch(() => {}), sesion ? retardo : 0);
        });
        async function entrar(usuario, recordar = false) {
            await cdp.navegar(base + '/accounts/login/');
            await cdp.evaluar(`document.querySelector('[name="username"]').value=${JSON.stringify(usuario)};
                document.querySelector('[name="password"]').value='AgroKODIT-demo-2026!';
                document.querySelector('[name="mantener_sesion"]').checked=${recordar};
                document.querySelector('#formLogin').requestSubmit();`);
            await cdp.hasta("document.body.dataset.cuentaActiva === 'si' && !location.pathname.includes('/accounts/login')");
        }
        async function foto(nombre) { await cdp.captura(path.join(salida, (antes ? 'antes-' : 'despues-') + nombre + '.png')); }
        async function sinDesbordamiento() {
            assert.equal(await cdp.evaluar('document.documentElement.scrollWidth <= innerWidth'), true);
        }
        await entrar('88888888-8');
        for (const ancho of soloSesion ? [] : [1440, 390]) {
            await cdp.enviar('Emulation.setDeviceMetricsOverride', {width: ancho, height: ancho === 390 ? 844 : 1000, deviceScaleFactor: 1, mobile: ancho === 390});
            await cdp.navegar(base + '/cuadrillas/');
            await esperar(400); await foto('cuadrillas-' + ancho);
            await sinDesbordamiento();
            if (!antes) {
                await cdp.evaluar("document.querySelector('[data-detalle-cuadrilla]').click()");
                await cdp.hasta("document.querySelector('#modalDetalleCuadrilla.show') !== null");
                await esperar(200); await foto('cuadrilla-detalle-' + ancho);
                assert.equal(await cdp.evaluar("document.querySelector('#modalDetalleCuadrilla .detalle-lista').scrollHeight > document.querySelector('#modalDetalleCuadrilla .detalle-lista').clientHeight"), true);
                await sinDesbordamiento();
            }
            await cdp.navegar(base + '/trabajadores/');
            await esperar(400); await foto('personal-' + ancho);
            await sinDesbordamiento();
        }
        // Misma pantalla y mismo retardo para comparar el retorno a una pestaña.
        await cdp.enviar('Emulation.setDeviceMetricsOverride', {width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false});
        await cdp.navegar(base + '/trabajadores/');
        await esperar(2300);
        retardo = soloTarjetas ? 0 : 2200;
        const inicial = solicitudes;
        await cdp.evaluar("document.getElementById('filtroEstadoPersonal').value='inactivos'; document.dispatchEvent(new Event('visibilitychange'));");
        await esperar(400); await foto('regreso-pestana');
        const estado = await cdp.evaluar(`({oculta:document.documentElement.classList.contains('sesion-verificando'),
            reintentar:[...document.querySelectorAll('.sesion-aviso button')].some(b=>!b.hidden),
            filtro:document.getElementById('filtroEstadoPersonal').value})`);
        if (!antes && !soloTarjetas) {
            assert.equal(estado.oculta, false); assert.equal(estado.reintentar, false);
            assert.equal(estado.filtro, 'inactivos');
            await cdp.evaluar("document.dispatchEvent(new Event('visibilitychange')); window.dispatchEvent(new Event('online')); document.dispatchEvent(new Event('visibilitychange'));");
        }
        await esperar(2500);
        if (!antes && !soloTarjetas) assert.equal(solicitudes - inicial, 0, 'El GET privado reciente evita otro sondeo');
        console.log(JSON.stringify({fase: antes ? 'antes' : 'despues', retorno: estado, solicitudesRafaga: solicitudes - inicial}));
        if (!antes) {
            if (!soloTarjetas) {
            await cdp.evaluar("window.dispatchEvent(new PageTransitionEvent('pageshow',{persisted:true}))");
            await esperar(350);
            assert.equal(await cdp.evaluar("document.documentElement.classList.contains('sesion-verificando')"), true);
            assert.equal(await cdp.evaluar("document.querySelector('.sesion-aviso button').hidden"), true);
            await foto('restauracion-comprobando');
            await cdp.hasta("!document.documentElement.classList.contains('sesion-verificando')", 12000);
            modo = 'error';
            await cdp.evaluar("window.dispatchEvent(new PageTransitionEvent('pageshow',{persisted:true}))");
            await cdp.hasta("document.querySelector('.sesion-aviso button')?.hidden === false", 14000);
            assert.equal(await cdp.evaluar("document.querySelector('.sesion-aviso button').hidden"), false);
            assert.equal(await cdp.evaluar("location.pathname"), '/trabajadores/');
            await foto('restauracion-error');
            modo = 'normal'; retardo = 0;
            await cdp.evaluar("document.querySelector('.sesion-aviso button').click()");
            await cdp.hasta("!document.documentElement.classList.contains('sesion-verificando')");
            for (const [estado, codigo] of [['http500','HTTP_500'], ['html','RESPUESTA_NO_JSON']]) {
                modo=estado;retardo=0;
                await cdp.evaluar("window.dispatchEvent(new PageTransitionEvent('pageshow',{persisted:true}))");
                await cdp.hasta("document.querySelector('.sesion-aviso button')?.hidden===false");
                assert.equal(await cdp.evaluar("window.AgroSesion.diagnostico().eventos.at(-1).resultado"),codigo);
                assert.equal(await cdp.evaluar('location.pathname'),'/trabajadores/');
                modo='normal';
                await cdp.evaluar("document.querySelector('.sesion-aviso button').click()");
                await cdp.hasta("!document.documentElement.classList.contains('sesion-verificando')");
            }
            }
            if (!soloSesion) {
                await cdp.evaluar("document.documentElement.dataset.bsTheme='dark'");
                await foto('personal-dark-1440');
                await cdp.evaluar("document.querySelector('.personal-tarjeta [data-bs-target^=\"#modalDetalles\"]').click()");
                await cdp.hasta("document.querySelector('.detalle-personal.show') !== null");
                await esperar(200); await foto('personal-detalle-dark-1440');
                await cdp.evaluar("document.querySelector('.detalle-personal.show .btn-close').click()");
                await cdp.hasta("!document.querySelector('.detalle-personal.show')");
                await esperar(400);
                // Temas y tamaños reales, listas largas, estado vacío y borrador de creación.
                for (const ancho of [1440, 768, 390]) for (const tema of ['light', 'dark']) {
                    await cdp.enviar('Emulation.setDeviceMetricsOverride', {width: ancho, height: ancho === 390 ? 844 : 1000, deviceScaleFactor: 1, mobile: ancho === 390});
                    await cdp.navegar(base + '/cuadrillas/');
                    await cdp.evaluar(`document.documentElement.dataset.bsTheme=${JSON.stringify(tema)};document.querySelector('#formCuadrilla [name="nombre"]').value='Borrador ficticio conservado'`);
                    if (ancho < 992) await cdp.evaluar("document.querySelector('.cuadrilla-tarjeta').scrollIntoView({block:'start'})");
                    await foto('cuadrillas-' + tema + '-' + ancho); await sinDesbordamiento();
                    await cdp.evaluar("document.querySelector('[data-detalle-cuadrilla]').click()");
                    await cdp.hasta("document.querySelector('#modalDetalleCuadrilla.show') !== null");
                    await esperar(200); await foto('cuadrilla-detalle-' + tema + '-' + ancho); await sinDesbordamiento();
                    await esperar(400);
                    await cdp.evaluar("document.querySelector('#modalDetalleCuadrilla .detalle-lista').focus()");
                    assert.equal(await cdp.evaluar("document.activeElement === document.querySelector('#modalDetalleCuadrilla .detalle-lista')"), true);
                    await cdp.enviar('Input.dispatchKeyEvent', {type:'keyDown', key:'PageDown', code:'PageDown', windowsVirtualKeyCode:34, nativeVirtualKeyCode:34});
                    await cdp.enviar('Input.dispatchKeyEvent', {type:'keyUp', key:'PageDown', code:'PageDown', windowsVirtualKeyCode:34, nativeVirtualKeyCode:34});
                    await esperar(250);
                    assert.equal(await cdp.evaluar("document.querySelector('#modalDetalleCuadrilla .detalle-lista').scrollTop > 0"), true);
                    await cdp.evaluar("document.querySelector('#modalDetalleCuadrilla .btn-close').click()");
                    await cdp.hasta("!document.querySelector('#modalDetalleCuadrilla.show')");
                    await esperar(400);
                    await cdp.evaluar("[...document.querySelectorAll('.cuadrilla-tarjeta')].find(t=>t.innerText.includes('Cuadrilla vacía ficticia')).querySelector('[data-detalle-cuadrilla]').click()");
                    await cdp.hasta("document.querySelector('#modalDetalleCuadrilla.show') !== null");
                    assert.equal(await cdp.evaluar("document.querySelector('#modalDetalleCuadrilla .modal-body').innerText.includes('Sin trabajadores asignados.')"), true);
                    await cdp.evaluar("document.querySelector('#modalDetalleCuadrilla .btn-close').click()");
                    await cdp.hasta("!document.querySelector('#modalDetalleCuadrilla.show')");
                    await esperar(400);
                    assert.equal(await cdp.evaluar("document.querySelector('#formCuadrilla [name=nombre]').value"), 'Borrador ficticio conservado');
                    await cdp.navegar(base + '/trabajadores/');
                    await cdp.evaluar(`document.documentElement.dataset.bsTheme=${JSON.stringify(tema)}`);
                    const jefe = "[...document.querySelectorAll('.personal-tarjeta')].find(t=>t.innerText.includes('Jefe ficticio'))";
                    await cdp.evaluar(jefe + ".scrollIntoView({block:'center'})");
                    await foto('personal-' + tema + '-' + ancho); await sinDesbordamiento();
                    await cdp.evaluar(jefe + ".querySelector('[data-bs-target^=\"#modalDetalles\"]').click()");
                    await cdp.hasta("document.querySelector('.detalle-personal.show') !== null");
                    await esperar(200); await foto('jefe-detalle-' + tema + '-' + ancho); await sinDesbordamiento();
                    console.log('Tarjetas y modales: ' + ancho + 'px, ' + tema + ', teclado, vacío y borrador correctos.');
                }
                // RR. HH. comparte tarjetas, filtros y detalle, con su propio alcance.
                await cdp.navegar(base + '/trabajadores/');
                await cdp.evaluar("[...document.forms].find(f=>f.action.endsWith('/accounts/logout/')).requestSubmit()");
                await cdp.hasta("location.pathname === '/accounts/login/'");
                await entrar('15151515-0');
                await cdp.navegar(base + '/recursos-humanos/?estado=inactivos&asignacion=pendientes');
                assert.equal(await cdp.evaluar("document.getElementById('filtroEstadoPersonal').value"), 'inactivos');
                assert.equal(await cdp.evaluar("document.getElementById('filtroAsignacionPersonal').value"), 'pendientes');
                assert.equal(await cdp.evaluar("document.body.innerText.includes('No hay trabajadores pendientes de asignación')"), true);
                await cdp.navegar(base + '/recursos-humanos/');
                await foto('rrhh-390');
            }
            // Caducar realmente la sesión ficticia: falsear solo un 401 dejaría
            // al login redirigiendo al panel porque Django aún vería sesión válida.
            await cdp.evaluar(`fetch('/__pruebas/sesion/caducar/', {method:'POST',
                headers:{'X-CSRFToken':document.querySelector('[name="csrfmiddlewaretoken"]').value}}).then(r=>{if(!r.ok)throw Error('No caducó la sesión ficticia')})`);
            modo = 'normal';
            await cdp.evaluar("window.dispatchEvent(new PageTransitionEvent('pageshow',{persisted:true}))");
            await cdp.hasta("location.pathname === '/accounts/login/'");
            assert.equal(await cdp.evaluar("new URLSearchParams(location.search).get('next')"), soloSesion ? '/trabajadores/' : '/recursos-humanos/');
        }
        console.log('Capturas:', salida);
    } finally { await navegador.cerrar(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
