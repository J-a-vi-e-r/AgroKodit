// Solo UI real en la fixture SQLite de localhost:8012; perfil Edge nuevo.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {iniciar, esperar} = require('./navegador_cdp.cjs');
const antes = process.argv.includes('--antes');
const salida = path.resolve('artefactos/ajuste_cuadrillas_barra_20261130');
function contraste(a,b) {
    const luminancia = color => color.match(/[\d.]+/g).slice(0,3).map(Number).map(v=>v/255)
        .map(v=>v<=.04045?v/12.92:((v+.055)/1.055)**2.4).reduce((s,v,i)=>s+v*[.2126,.7152,.0722][i],0);
    const x=luminancia(a), y=luminancia(b);
    return (Math.max(x,y)+.05)/(Math.min(x,y)+.05);
}

(async()=>{
    fs.mkdirSync(salida,{recursive:true});
    const navegador=await iniciar(), {cdp}=navegador;
    try {
        await cdp.enviar('Emulation.setEmulatedMedia',{features:[{name:'prefers-reduced-motion',value:'reduce'}]});
        await cdp.navegar('http://127.0.0.1:8012/accounts/login/');
        await cdp.evaluar("document.querySelector('[name=username]').value='88888888-8';document.querySelector('[name=password]').value='AgroKODIT-demo-2026!';document.getElementById('formLogin').requestSubmit()");
        await cdp.hasta("document.body.dataset.cuentaActiva==='si'");
        const foto=nombre=>cdp.captura(path.join(salida,(antes?'antes-':'despues-')+nombre+'.png'));
        for(const ancho of (antes?[1440,390]:[1440,768,390,320])) for(const tema of ['light','dark']) {
            await cdp.enviar('Emulation.setDeviceMetricsOverride',{width:ancho,height:ancho<992?844:1000,deviceScaleFactor:1,mobile:ancho<992});
            await cdp.navegar('http://127.0.0.1:8012/cuadrillas/');
            await cdp.evaluar(`document.documentElement.dataset.bsTheme=${JSON.stringify(tema)};document.activeElement?.blur()`);
            await cdp.enviar('Input.dispatchMouseEvent',{type:'mouseMoved',x:ancho-100,y:20});
            await esperar(120);
            await foto('crear-'+tema+'-'+ancho+'-contraida');
            assert.equal(await cdp.evaluar('document.documentElement.scrollWidth<=innerWidth'),true);
            if(ancho===1440) {
                assert.equal(await cdp.evaluar("Math.round(document.querySelector('.sidebar-animada').getBoundingClientRect().width)"),70);
                await cdp.enviar('Input.dispatchMouseEvent',{type:'mouseMoved',x:35,y:200});
                await esperar(150); await foto('crear-'+tema+'-'+ancho+'-expandida');
                assert.equal(await cdp.evaluar("Math.round(document.querySelector('.sidebar-animada').getBoundingClientRect().width)"),260);
                if(!antes) {
                    const estilos=await cdp.evaluar(`(()=>{const b=document.querySelector('.sidebar-animada');const a=b.querySelector('a.nav-item-animado:not(.activo)');return {fondo:getComputedStyle(b).backgroundColor,icono:getComputedStyle(a.querySelector('i')).color,texto:getComputedStyle(a.querySelector('.nav-texto')).color}})()`);
                    assert.equal(estilos.icono,estilos.texto);
                    assert.ok(contraste(estilos.texto,estilos.fondo)>=4.5);
                    assert.equal(await cdp.evaluar("document.querySelector('.sidebar-animada .activo').getAttribute('aria-current')"),'page');
                    await cdp.evaluar("document.querySelector('.sidebar-animada a.nav-item-animado').focus()");
                    await cdp.enviar('Input.dispatchMouseEvent',{type:'mouseMoved',x:1000,y:20});
                    assert.equal(await cdp.evaluar("Math.round(document.querySelector('.sidebar-animada').getBoundingClientRect().width)"),260);
                    console.log('Barra',tema,estilos);
                }
            } else assert.equal(await cdp.evaluar("getComputedStyle(document.querySelector('.sidebar-animada')).display"),'none');
            if(!antes) {
                const ayudaEstilo=await cdp.evaluar("(()=>{const a=document.querySelector('#formCuadrilla .cuadrilla-ayuda');return {texto:getComputedStyle(a).color,fondo:getComputedStyle(a.closest('.card')).backgroundColor}})()");
                assert.ok(contraste(ayudaEstilo.texto,ayudaEstilo.fondo)>=4.5);
                const crear=await cdp.evaluar("document.getElementById('formCuadrilla').innerText");
                assert.equal(crear.includes('integrantes actuales'),false);
                assert.equal(crear.includes('jornadas anteriores'),false);
                await cdp.evaluar("document.querySelector('#formCuadrilla [name=modalidad_pago]').value='COLECTIVO_BIN';document.querySelector('#formCuadrilla [name=modalidad_pago]').dispatchEvent(new Event('change'))");
                assert.equal(await cdp.evaluar("document.querySelector('#formCuadrilla [data-ayuda-pago=COLECTIVO_BIN]').hidden"),false);
                assert.equal(await cdp.evaluar("document.querySelector('#formCuadrilla [data-ayuda-pago=INDIVIDUAL]').hidden"),true);
                await cdp.evaluar("document.querySelector('#formCuadrilla [name=modalidad_pago]').value='INDIVIDUAL';document.querySelector('#formCuadrilla [name=modalidad_pago]').dispatchEvent(new Event('change'))");
                const ayuda=await cdp.evaluar("document.querySelector('#formCuadrilla [name=modalidad_pago]').getAttribute('aria-describedby')");
                assert.ok(ayuda.includes('ayuda_modalidad_pago'));
                await cdp.evaluar("document.querySelector('#formCuadrilla details summary').focus()");
                await cdp.enviar('Page.bringToFront');
                await cdp.enviar('Input.dispatchKeyEvent',{type:'keyDown',key:' ',code:'Space',windowsVirtualKeyCode:32});
                await cdp.enviar('Input.dispatchKeyEvent',{type:'keyUp',key:' ',code:'Space',windowsVirtualKeyCode:32});
                await cdp.hasta("document.querySelector('#formCuadrilla details').open");
                await cdp.evaluar("document.querySelector('#formCuadrilla details').open=false");
                await cdp.evaluar("document.querySelector('#formCuadrilla details').scrollIntoView({block:'center'})");
                await foto('ayudas-'+tema+'-'+ancho);
                await cdp.evaluar("scrollTo(0,0)");
            }
            await cdp.evaluar("document.querySelector('.editar-cuadrilla').click()");
            await cdp.hasta("document.querySelector('#formEditarCuadrilla [name=nombre]')!==null");
            await esperar(250); await foto('editar-'+tema+'-'+ancho);
            if(!antes) {
                const editar=await cdp.evaluar("document.getElementById('formEditarCuadrilla').innerText");
                assert.equal(editar.includes('integrantes actuales'),true);
                assert.equal(editar.includes('hoy'),true);
                const error=await cdp.evaluar(`fetch(document.getElementById('formEditarCuadrilla').action,{method:'POST',headers:{'X-Requested-With':'XMLHttpRequest'},body:(()=>{const d=new FormData(document.getElementById('formEditarCuadrilla'));d.set('nombre','');return d})()}).then(async r=>({status:r.status,contenido:await r.text()}))`);
                assert.equal(error.status,400); assert.ok(error.contenido.includes('role="alert"'));
                await cdp.evaluar("document.querySelector('#formEditarCuadrilla details').scrollIntoView({block:'center'})");
                await foto('editar-ayudas-'+tema+'-'+ancho);
                assert.equal(await cdp.evaluar("document.querySelector('#formEditarCuadrilla').scrollWidth<=document.querySelector('#modalEditarCuadrilla .modal-body').clientWidth"),true);
            }
            console.log((antes?'Antes':'Después')+': '+tema+', '+ancho+' px; creación/edición y navegación correctas.');
        }
        console.log('Capturas:',salida);
    } finally {await navegador.cerrar();}
})().catch(e=>{console.error(e);process.exitCode=1;});
